"""The kind credentials.mint, lib/claude_vm/control/job/github_app.py, the kind credentials.app that makes the App,
lib/claude_vm/control/job/github_manifest.py, and the GitHub App's calls of lib/claude_vm/vendors/github.py
(docs/architecture/engine/11-control.md §16.11).

Under the GitHub App opt-in a machine's token is the App installation's, minted for an hour and narrowed to the
machine's repositories: its own list where it has one, else github_projects, and never minted for none. The key holder
signs the App's JWT by the App's key, which the kind's grant may sign with and never get; the job exchanges the JWT for
the token and offers it to gh on that machine by layer 2's github-auth step. A token reaches only the repositories it
was minted for, and a later mint after the list changed reaches the new list alone. It reads them alone (contents:
read) unless the machine's record in Proxmox gives it push (deploy --push on, L29d): a read token's push is 403, as X15
found, and a machine with no choice made pushes nothing.

The App is made by GitHub's manifest flow: the job serves a page on the controller's loopback, the owner's browser posts
it to GitHub, and GitHub's redirect brings a code back to the page, which the job converts for the App's ID and key and
puts in the key holder alone. A redirect of another state is never converted, a refused code keeps nothing, and a run
with an App kept makes none unless it is asked to replace it, when it puts the new App's key and ID over the kept ones.

GitHub is tests/molecule/fake_github_api.py with --app and --manifest, answering as GitHub did in X15; the owner's
browser is stood in by the test over HTTP; the machine is F30's stand-in (tests/unit/aw_machine.py), reached through
B3's runner; the key holder is stood in, held to the kind's grant.
"""

from __future__ import annotations

import asyncio
import base64
import calendar
import html
import http.client
import json
import os
import re
import socket
import ssl
import subprocess
import threading
import time
import urllib.parse
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest
from aw_machine import Machine, filed, machine, ssh_stand_in, target
from harness import FAKES, GIT_ENV, REPO, _bare_repos, _start, _stop
from pki import proxmox_pki
from test_control_github import JOB, _context, _delivered, _events, _given, _opted, _scopes, _signed_in, stood_in
from test_control_github import Keys as Renewing

from claude_vm.control import names
from claude_vm.control.job import github, github_app, github_manifest, main, units
from claude_vm.control.keys import client as keys_client
from claude_vm.control.keys import service, store
from claude_vm.control.service import api, jobs, schedule
from claude_vm.engine import configure, fleet, record
from claude_vm.fleet import paths, registry
from claude_vm.guest.layer2 import github as layer2
from claude_vm.guest.layer2 import step
from claude_vm.guest.layer2.clones import Clones
from claude_vm.mcp import confirm
from claude_vm.runs import job as runs
from claude_vm.secret import MARK, Secret
from claude_vm.ssh import runner
from claude_vm.vendors import github as vendor
from claude_vm.vendors.github import Denied, GitHub, Made, Refused, made, narrowed
from claude_vm.vendors.transport import Transport

FAKE = FAKES / "fake_github_api.py"
APP = "424242"
OWNER = "dev"
SPECS = ("alpha", "Zeta", "fresh:fresh", "secret:private", "forked:fork")
CODE = "a1b2c3d4e5f6a7b8c9d0"
# A token of the shape GitHub mints an installation's now (experiment X78): ghs_, the App's ID, _, a JWT's three parts.
SHAPED = re.compile(rf"ghs_{APP}_[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")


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

    def pushes(self, token: str, name: str) -> int:
        """The status git's push of name with token is first answered: 200 where it may push, else GitHub's refusal."""
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_verify_locations(cafile=self.ca)
        basic = Secret(base64.b64encode(f"x-access-token:{token}".encode()).decode())
        with Transport(self.base, context=context, user_agent="test") as git:
            path, service = f"{OWNER}/{name}.git/info/refs", {"service": "git-receive-pack"}
            return git.request("GET", path, headers={"Authorization": ("Basic ", basic)}, query=service).status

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
    ca, public, pem = tmp_path / "ca.pem", tmp_path / "app.pub", tmp_path / "app.pem"
    ca.write_text(pki["ca"])
    private, said = _key()
    public.write_bytes(said)
    pem.write_text(private)
    tls = ("--tls", str(pki["cert"]), str(pki["key"]))
    app = ("--app", APP, str(public), "--manifest", CODE, str(pem))
    server, port = _start(FAKE, *tls, *app, OWNER, str(tmp_path / "git"), *SPECS)
    try:
        yield Fake(f"https://127.0.0.1:{port}", ca, private)
    finally:
        _stop(server)


class Keys:
    """The key holder, stood in: secret.get, secret.put and sign.jwt on a dict, held to the grant of kind as the key
    holder holds it, a value put to its store's rule, a put of a name in refused refused, the JWT signed by the key
    holder's own code; every call kept in asked."""

    def __init__(
        self, kept: Mapping[str, str], kind: str = names.MINT_GITHUB, refused: frozenset[str] = frozenset()
    ) -> None:
        self.kept = dict(kept)
        self.refused = refused
        self.asked: list[tuple[str, str]] = []
        self.signed: list[str] = []
        self.allowed = service.GRANTS[kind]

    async def ask(self, method: str, params: Mapping[str, object]) -> Mapping[str, object]:
        name = params["name"]
        assert isinstance(name, str)
        self.asked.append((method, name))
        if method in ("secret.get", "sign.jwt") and name in self.allowed.get | self.allowed.sign:
            if name not in self.kept:
                raise api.Refused("secret.unset")
        if method == "secret.get" and name in self.allowed.get:
            return {"value": self.kept[name], "version": 1}
        if method == "secret.put" and name in self.allowed.put:
            value = params["value"]
            if not isinstance(value, str) or not store.rule(name).allows(value):
                raise api.Refused("secret.value")
            if name in self.refused:
                raise api.Refused("internal")
            self.kept[name] = value
            return {"version": 1}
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
    assert minted.repositories == ("alpha",) and SHAPED.fullmatch(minted.token.reveal())
    jwt_part = minted.token.reveal().split("_", 2)[2]
    assert len(minted.token.reveal()) == 390 and "_" in jwt_part and "-" in jwt_part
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


def test_a_read_token_s_push_is_refused_403_and_a_push_token_s_lands_as_x15_found(tmp_path: Path, fake: Fake) -> None:
    """X15: a token minted with contents: read clones and fetches but is refused git's push, 403 "Write access to
    repository not granted.", and one minted with contents: write pushes, each answered its permissions exactly; a
    permission beyond the App's is a 422. git is the real client, over the fake's TLS, the token as Basic's password."""
    _bare_repos(tmp_path / "git", ["alpha"])
    hub, jwt = GitHub(fake.base, tls_ca_file=fake.ca), _jwt(fake)
    with hub:
        installation = hub.installation(OWNER, jwt)
        read, write = (hub.minted(jwt, installation, ["alpha"], push) for push in (False, True))
    assert (read.push, write.push) == (False, True)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cafile=fake.ca)
    with Transport(fake.base, context=context, user_agent="test") as minting:
        path, wider = f"app/installations/{installation}/access_tokens", {"permissions": {"administration": "write"}}
        assert minting.request("POST", path, headers={"Authorization": ("Bearer ", jwt)}, json=wider).status == 422
    env = {**os.environ, **GIT_ENV, "GIT_SSL_CAINFO": str(fake.ca), "GIT_TERMINAL_PROMPT": "0"}
    work, port = tmp_path / "work", fake.base.rsplit(":", 1)[1]
    url = [f"https://x-access-token:{each.token.reveal()}@127.0.0.1:{port}/{OWNER}/alpha.git" for each in (read, write)]

    def ran(*argv: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(["git", *argv], capture_output=True, text=True, env=env, timeout=60, check=False)

    cloned = ran("clone", "-q", url[0], str(work))
    assert cloned.returncode == 0, cloned.stderr
    assert ran("-C", str(work), "commit", "-q", "--allow-empty", "-m", "two").returncode == 0
    refused, landed = (ran("-C", str(work), "push", "-q", each, "HEAD:refs/heads/feat") for each in url)
    assert refused.returncode != 0 and "403" in refused.stderr, refused.stderr
    assert landed.returncode == 0, landed.stderr
    fetched = ran("-C", str(work), "fetch", "-q", url[0], "feat")
    assert fetched.returncode == 0, fetched.stderr
    head, feat = (ran("-C", str(work), "rev-parse", ref).stdout for ref in ("HEAD", "FETCH_HEAD"))
    assert head == feat and head.strip(), (head, feat)


@pytest.mark.anyio
async def test_a_mint_gives_its_machine_a_token_that_reaches_only_its_listed_repositories(
    tmp_path: Path, fake: Fake, alpha: Machine, run_job: runs.Job
) -> None:
    """The App not installed on the account, or a repository its installation lacks, fails naming it, and gh is given
    nothing. The machine's own list wins over github_projects: gh on it takes a token that reaches alpha and Zeta
    alone, minted at the App's API, the key holder asked for the App's ID and a signature, never the key, and the token
    and the JWT struck from the job's words; with no push chosen its push is refused. A mint after the list changed
    reaches the new list alone, and one after the record gave push may push."""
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
    assert minted == [{"repositories": ["alpha", "Zeta"], "push": False, "expires": minted[0]["expires"]}]
    assert fake.pushes(first, "alpha") == 403
    assert [(event["machine"], event["data"]["outcome"]) for event in said if event["kind"] == "github.delivered"] == [
        (alpha.identity, "took")
    ]
    written = (tmp_path / "jobs" / JOB / jobs.EVENTS).read_text()
    assert first not in written and "ghs_" not in written and "eyJ" not in written
    later = _machine(run_job, alpha, fake, vm_repos=["fresh"], vm_push=True)
    async with _context(tmp_path, keys, machine=alpha.identity) as ctx:
        assert await github_app.Mint(opted=_opted(True), machine=_reaching(later))(ctx) == "succeeded"
    assert _held(alpha) != first and fake.reached(_held(alpha)) == ["fresh"]
    assert (fake.pushes(_held(alpha), "fresh"), fake.pushes(_held(alpha), "alpha")) == (200, 404)


@pytest.mark.anyio
async def test_a_mint_then_a_base_run_clones_the_machine_s_list_as_the_app_s_bot_and_nothing_asks_user(
    tmp_path: Path, fake: Fake, alpha: Machine, run_job: runs.Job
) -> None:
    """A mint, then a base run under the opt-in: gh is signed in as the App's bot, the store's token neither signs in
    over it nor lists, the listing is the installation's, and the machine clones its own list and nothing else; a
    re-mint over the live login, after the list changed, replaces its token, and the next base run clones the new name,
    removing nothing; a name the list gained before that mint is said to wait for it. git on the machine clones through
    the fake's smart HTTP with gh's helper and the 390-character token as its password, which reaches no repository it
    was not minted for. No call asks /user."""
    _bare_repos(tmp_path / "git", SPECS)
    with (alpha.home / ".bashrc").open("a") as profile:
        profile.write(f'export SSL_CERT_FILE="{fake.ca}"\n')
    keys, heard = Keys({store.GITHUB_APP_ID: APP, store.GITHUB_APP_KEY: fake.key}), list[runs.Event]()
    run_job.listen(heard.append)
    base = {
        "github_app": True,
        "github_auth_method": "auto",
        "github_token": Secret("ghp_vault00000000"),
        "github_projects_api_url": fake.base,
        "github_projects_exclude": [],
        "github_projects_include_forks": False,
        "github_projects_include_archived": False,
        "github_projects_clone_protocol": "https",
        "git_user_name": "",
        "git_user_email": "",
        "vm_projects_dir": "",
    }
    tokens = []
    for listed, based in ((["alpha", "secret"], ["alpha", "secret", "Zeta"]), (["Zeta"], ["Zeta"])):
        reached = _machine(run_job, alpha, fake, vm_repos=listed, **base)
        async with _context(tmp_path, keys, machine=alpha.identity) as ctx:
            assert await github_app.Mint(opted=_opted(True), machine=_reaching(reached))(ctx) == "succeeded"
        tokens.append(_held(alpha))
        steps = [layer2.GitHubAuth(), Clones(python="python3")]
        ran = await step.run_steps(_machine(run_job, alpha, fake, vm_repos=based, **base), steps)
        assert ran.outcome == "succeeded", ran
    assert tokens[0] != tokens[1] and fake.reached(tokens[1]) == ["Zeta"]
    assert sorted(path.name for path in (alpha.home / "projects").iterdir()) == ["Zeta", "alpha", "secret"]
    reports = [event.text for event in heard if event.kind == "report"]
    signed = "already signed in to GitHub as agent-warehouse-fake[bot] with the GitHub App's hourly token"
    assert sum(signed in said for said in reports) == 2, reports
    waits = "the GitHub App's token reaches none by that name: Zeta. A name added to the list since the last mint"
    assert sum(waits in said for said in reports) == 1, reports
    port = fake.base.rsplit(":", 1)[1]
    helper, url = f"credential.https://127.0.0.1:{port}.helper", f"https://127.0.0.1:{port}/{OWNER}/Zeta.git"
    git = ["env", "GIT_TERMINAL_PROMPT=0", "git", "-c", f"http.sslCAInfo={fake.ca}"]
    git += ["-c", "credential.helper=", "-c", f"{helper}=!gh auth git-credential"]
    limits = runner.Limits(seconds=60.0, silent=None)
    cloned = await reached.run([*git, "clone", "-q", url, str(tmp_path / "over-https")], limits=limits)
    assert isinstance(cloned, runner.Done) and cloned.status == 0, cloned
    assert len(tokens[1]) == 390 and (tmp_path / "over-https" / ".git").is_dir()
    # The token git sent is the minted one, whole: a repository it was not minted for is not found.
    beyond = await reached.run([*git, "clone", "-q", url.replace("Zeta", "alpha"), str(tmp_path / "no")], limits=limits)
    assert isinstance(beyond, runner.Done) and beyond.status != 0 and "not found" in beyond.said, beyond
    said = fake.asked("fake/asked", "")[1]
    assert isinstance(said, list)
    asked = [urllib.parse.urlsplit(str(one["path"])).path for one in said]
    assert asked.count("/installation/repositories") == 2 and f"/users/{OWNER}" in asked
    assert [path for path in asked if path in ("/user", "/user/repos")] == []
    assert layer2.MINT == names.MINT_GITHUB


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
    repositories are the machine's own list, else github_projects, less the excluded, never none; it pushes only where
    its record says push, which configure hands it as vm_push; the App's API is a setting of its own no agent may
    change; the store takes the App's ID and key as GitHub gives them; a mint with no machine reached refuses before
    anything is read."""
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
    assert [github_app.pushes(given) for given in PUSHES] == [True, False, False, False]
    host = SimpleNamespace(secrets={}, host_flag="", values={})
    for pushed in (True, False):
        held = record.Record(kind="vm", uuid="5b0c1d2e-3f40-4a5b-8c6d-7e8f90a1b2c3", stage="finished", push=pushed)
        vm = fleet.Target("vm", "alpha", "id", "pve", "pve", 4013, "dev", "192.0.2.51", record=held)
        assert configure.settings_of(host, vm)["vm_push"] is pushed  # type: ignore[arg-type]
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


class Installation:
    """The App's API stood in, its installation holding held and granting contents: write where granted: a mint
    beyond either is refused 422 in GitHub's words; the push of every mint asked kept in asked."""

    def __init__(self, held: set[str], granted: bool) -> None:
        self.held, self.granted = held, granted
        self.asked: list[bool] = []

    def __enter__(self) -> Installation:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def installation(self, owner: str, jwt: Secret) -> int:
        return 7

    def minted(self, jwt: Secret, installation: int, repositories: tuple[str, ...], push: bool) -> object:
        self.asked.append(push)
        if not set(repositories) <= self.held:
            raise Refused(422, "There is at least one repository that does not exist", "POST access_tokens")
        if push and not self.granted:
            raise Refused(422, "The permissions requested are not granted to this installation.", "POST access_tokens")
        return SimpleNamespace(token=Secret(TOKEN), push=push)


UNPROCESSED = (
    (("a", "b"), False, True, "does not hold every repository m lists", [False]),
    (("a",), True, False, r"does not grant contents: write.*\(deploy m --push off\)", [True, False]),
    (("a", "b"), True, False, "does not hold every repository m lists", [True, False]),
    (("a", "b"), True, True, "does not hold every repository m lists", [True, False]),
)


def test_a_mint_refused_422_says_whether_a_repository_or_push_s_permission_is_what_the_installation_lacks() -> None:
    """A 422 where push was not asked is a repository the installation lacks. Where it was, a read mint of the same list
    tells the two apart, its token dropped: minted, the installation lacks contents: write, and the person is told to
    grant it or take the machine's push back; refused too, a repository is what it lacks."""
    for repositories, push, granted, said, asked in UNPROCESSED:
        hub = Installation({"a"}, granted)
        work = github_app.Mint(client=lambda _, stood_in=hub: stood_in)  # type: ignore[arg-type,misc,return-value]
        reached = SimpleNamespace(machine="m", settings={})
        with pytest.raises(github.Failed, match=said):
            work._minted(reached, Secret("jwt"), OWNER, repositories, push)  # type: ignore[arg-type]
        assert hub.asked == asked, (repositories, push, granted)


PUSHES = ({"vm_push": True}, {}, {"vm_push": "yes"}, {"vm_push": False})
TOKEN = "ghs_" + "a" * 36
READ, WRITE = {"contents": "read", "metadata": "read"}, {"contents": "write", "metadata": "read"}
ANSWER = {
    "token": TOKEN,
    "expires_at": "2026-12-15T13:00:00Z",
    "repository_selection": "selected",
    "repositories": [{"name": "alpha"}, {"name": "Zeta"}],
    "permissions": READ,
}
NARROWED = (
    ({}, ("alpha", "Zeta")),
    ({"repositories": [{"name": "ALPHA"}, {"name": "zeta"}]}, ("ALPHA", "zeta")),
    ({"permissions": WRITE}, None),
    ({"permissions": {"contents": "read"}}, None),
    ({"permissions": {**READ, "issues": "write"}}, None),
    ({"permissions": None}, None),
    ({"repository_selection": "all"}, None),
    ({"repositories": [{"name": "alpha"}]}, None),
    ({"repositories": [{"name": "alpha"}, {"name": "Zeta"}, {"name": "secret"}]}, None),
    ({"repositories": [{"name": "alpha"}, {"name": "secret"}]}, None),
    ({"repositories": None}, None),
    ({"token": "two words"}, None),
    ({"expires_at": "in an hour"}, None),
)


def test_an_answer_not_narrowed_to_exactly_the_repositories_asked_is_no_token() -> None:
    """A mint's answer is a token only where its selection is the repositories asked, exactly, in any case, and its
    permissions those asked, exactly: one wider, narrower or other, or whole, is refused and its token never kept."""
    for over, expected in NARROWED:
        found = narrowed({**ANSWER, **over}, ("alpha", "Zeta"))
        if expected is None:
            assert found is None, over
        else:
            assert found is not None and found.repositories == expected and found.token.reveal() == TOKEN
            assert found.push is False
    assert narrowed([ANSWER], ("alpha", "Zeta")) is None
    assert narrowed(ANSWER, ("alpha", "Zeta"), push=True) is None
    pushing = narrowed({**ANSWER, "permissions": WRITE}, ("alpha", "Zeta"), push=True)
    assert pushing is not None and pushing.push is True
    # A token of GitHub's shape now, 390 characters, is kept whole; one past the cap is none.
    head = f"ghs_{APP}_eyJhbGciOiJSUzI1NiJ9.eyJpc3MiOiI0MjQyNDIifQ."
    whole = head + ("_-" * 200)[: 390 - len(head)]
    shaped = narrowed({**ANSWER, "token": whole}, ("alpha", "Zeta"))
    assert shaped is not None and shaped.token.reveal() == whole and SHAPED.fullmatch(whole) and len(whole) == 390
    assert narrowed({**ANSWER, "token": "g" * 4097}, ("alpha", "Zeta")) is None


def _settings(fake: Fake) -> github_manifest.Settings:
    async def read(ctx: main.Context) -> Mapping[str, object]:
        return {"github_app_api_url": fake.base, "tls_ca_file": str(fake.ca), "network_proxy": "none"}

    return read


def _waiting(tmp_path: Path, count: int = 1) -> str:
    """The page the job said to open, read from its events as the owner reads it, polled until count are said: the
    last."""
    for _ in range(200):
        if (tmp_path / "jobs" / JOB / jobs.EVENTS).exists():
            told = [event for event in _events(tmp_path) if event["kind"] == github_manifest.EVENT]
            pages = [str(event["data"]["page"]) for event in told if event["data"].get("state") == "waiting"]
            if len(pages) >= count:
                return pages[-1]
        time.sleep(0.05)
    raise AssertionError("the job said no page to open")


def _get(url: str) -> tuple[int, dict[str, str], str]:
    """GET url on the controller's loopback as the owner's browser asks it: the status, the headers and the body."""
    parts = urllib.parse.urlsplit(url)
    connection = http.client.HTTPConnection(parts.hostname or "", parts.port, timeout=10)
    try:
        connection.request("GET", parts.path + (f"?{parts.query}" if parts.query else ""))
        answer = connection.getresponse()
        return answer.status, dict(answer.getheaders()), answer.read().decode()
    finally:
        connection.close()


def _form(body: str) -> tuple[str, dict[str, object]]:
    """The page's form: where it posts, and the manifest it posts."""
    action, said = re.search(r'action="([^"]*)"', body), re.search(r'name="manifest" value="([^"]*)"', body)
    assert action is not None and said is not None
    return html.unescape(action[1]), json.loads(html.unescape(said[1]))


def _browser(tmp_path: Path, fake: Fake) -> tuple[dict[str, object], str, str]:
    """The owner's browser, stood in: the page the job said opened, its form posted to GitHub (the fake, where the
    owner makes the App), and GitHub's redirect followed back to the page; the manifest posted, GitHub's redirect and
    where the page then sends the browser."""
    status, headers, body = _get(_waiting(tmp_path))
    assert status == 200 and f"form-action {fake.base};" in headers["Content-Security-Policy"]
    action, said = _form(body)
    path, _, query = action.removeprefix(f"{fake.base}/").partition("?")
    assert path == "settings/apps/new" and set(urllib.parse.parse_qs(query)) == {"state"}
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cafile=fake.ca)
    with Transport(fake.base, context=context, user_agent="browser") as browser:
        posted = browser.request("POST", action.removeprefix(f"{fake.base}/"), form={"manifest": json.dumps(said)})
    back = posted.header("Location")
    assert posted.status == 302 and back is not None
    status, headers, _ = _get(back)
    assert status == 303
    return said, back, headers["Location"]


@pytest.mark.anyio
async def test_the_owner_s_browser_makes_the_app_and_a_mint_works_after_it_with_nothing_put_by_hand(
    tmp_path: Path, fake: Fake, alpha: Machine, run_job: runs.Job
) -> None:
    """The page posts a private App's manifest to GitHub with its redirect to the page; GitHub's redirect brings the
    code back, which is converted, and the App's key, then its ID, go into the key holder and nowhere else: no event or
    file of the job holds the key or the code, and the browser is sent to the App's install page. The code is spent.
    A mint after it, its key holder the store the make filled, gives the machine its token."""
    keys = Keys({}, names.MAKE_GITHUB_APP)
    ran: list[main.Job] = []
    work = github_manifest.Make(settings=_settings(fake), port=0, wait=30)
    async with _context(tmp_path, keys, ran) as ctx:
        outcome, (said, back, install) = await asyncio.gather(work(ctx), asyncio.to_thread(_browser, tmp_path, fake))
    assert outcome == "succeeded"
    assert said["public"] is False and said["default_permissions"] == {"contents": "write", "metadata": "read"}
    assert said["hook_attributes"] == {"url": github_manifest.HOOK, "active": False} and said["default_events"] == []
    assert str(said["redirect_url"]).startswith("http://127.0.0.1:") and back.startswith(f"{said['redirect_url']}?")
    assert install == f"{fake.base}/apps/agent-warehouse-fake/installations/new"
    assert keys.kept == {store.GITHUB_APP_KEY: fake.key, store.GITHUB_APP_ID: APP}
    assert keys.asked == [
        ("secret.get", store.GITHUB_APP_ID),
        ("secret.put", store.GITHUB_APP_KEY),
        ("secret.put", store.GITHUB_APP_ID),
    ]
    assert main._said(f"{fake.key} {CODE}", ran[-1].events.secrets) == f"{MARK} {MARK}"
    body = fake.key.splitlines()[1]
    for folder in ("jobs", "run", "private"):
        for path in (tmp_path / folder).rglob("*"):
            assert not path.is_file() or (body not in path.read_text() and CODE not in path.read_text()), path
    told = [event for event in _events(tmp_path) if event["kind"] == github_manifest.EVENT]
    assert [event["data"]["state"] for event in told] == ["waiting", "made"]
    assert f" on {OWNER}'s account, " in str(told[-1]["text"]) and "github_username names" not in str(told[-1]["text"])
    with GitHub(fake.base, tls_ca_file=fake.ca) as hub, pytest.raises(Refused) as spent:
        hub.converted(Secret(CODE))
    assert spent.value.status == 404
    reached = _machine(run_job, alpha, fake, vm_repos=["alpha"])
    async with _context(tmp_path, Keys(keys.kept), machine=alpha.identity) as ctx:
        assert await github_app.Mint(opted=_opted(True), machine=_reaching(reached))(ctx) == "succeeded"
    assert fake.reached(_held(alpha)) == ["alpha"]


async def _replacing(folder: Path, keys: Keys) -> tuple[int, str, BaseException | None]:
    """A run asked to replace, its job's folders in folder and its key holder keys, through to GitHub's redirect with
    a code: the status and page the browser is answered, and how the run failed, None where it succeeded."""

    async def settings(ctx: main.Context) -> Mapping[str, object]:
        return {}

    folder.mkdir(exist_ok=True)
    async with _context(folder, keys, replace=True) as ctx:
        work = github_manifest.Make(settings=settings, client=Converting(PEM), port=0, wait=30)
        run = asyncio.ensure_future(work(ctx))
        action, said = _form((await asyncio.to_thread(_get, await asyncio.to_thread(_waiting, folder)))[2])
        state = urllib.parse.parse_qs(urllib.parse.urlsplit(action).query)["state"][0]
        status, _, page = await asyncio.to_thread(_get, f"{said['redirect_url']}?code=c0de4&state={state}")
        try:
            await run
        except github.Failed as failed:
            return status, html.unescape(page), failed
    return status, html.unescape(page), None


@pytest.mark.anyio
async def test_a_run_asked_to_replace_puts_a_new_app_over_the_kept_one_and_says_what_is_left_where_a_put_fails(
    tmp_path: Path,
) -> None:
    """A run asked to replace serves its page with an App kept, and GitHub's redirect puts the new App's key, then its
    ID, over the kept ones on the make's grant. Where the ID's put is refused after the key's, it says the new key is
    left beside the kept ID, so no mint works until a run replaces it again, or, with no App kept, that the key is
    never read without an ID; where the key's is refused, it says to make it again with replace."""
    kept = {store.GITHUB_APP_ID: "987654321", store.GITHUB_APP_KEY: "the kept App's key"}
    keys = Keys(kept, names.MAKE_GITHUB_APP)
    status, _, failed = await _replacing(tmp_path / "replaced", keys)
    assert (status, failed) == (303, None)
    assert keys.kept == {store.GITHUB_APP_KEY: PEM, store.GITHUB_APP_ID: APP}
    assert keys.asked == [
        ("secret.get", store.GITHUB_APP_ID),
        ("secret.put", store.GITHUB_APP_KEY),
        ("secret.put", store.GITHUB_APP_ID),
    ]
    beside = Keys(kept, names.MAKE_GITHUB_APP, refused=frozenset({store.GITHUB_APP_ID}))
    unkept = Keys({}, names.MAKE_GITHUB_APP, refused=frozenset({store.GITHUB_APP_ID}))
    keyless = Keys(kept, names.MAKE_GITHUB_APP, refused=frozenset({store.GITHUB_APP_KEY}))
    runs = {"beside": beside, "unkept": unkept, "keyless": keyless}
    said = {name: await _replacing(tmp_path / name, each) for name, each in runs.items()}
    assert all(status == 502 and str(failed) in page for status, page, failed in said.values()), said
    assert "put in the key holder over the kept App's, but its ID was not kept" in str(said["beside"][2])
    assert str(said["beside"][2]).endswith("then make it again with replace")
    assert "the key left is never read without an ID" in str(said["unkept"][2])
    assert "over the kept App's" not in str(said["unkept"][2])
    assert str(said["keyless"][2]).endswith(
        "its key was not kept on the controller: delete it at https://github.com/settings/apps/agent-warehouse-x,"
        " then make it again with replace"
    )
    assert (beside.kept, unkept.kept) == ({**kept, store.GITHUB_APP_KEY: PEM}, {store.GITHUB_APP_KEY: PEM})
    assert keyless.kept == kept


def _refused_browser(tmp_path: Path) -> tuple[tuple[int, str], tuple[int, str]]:
    """A redirect to the page with another state, then one with the page's state and a code GitHub does not hold: what
    the page answers each."""
    action, said = _form(_get(_waiting(tmp_path))[2])
    state = urllib.parse.parse_qs(urllib.parse.urlsplit(action).query)["state"][0]
    back = str(said["redirect_url"])
    other = _get(f"{back}?code={CODE}&state=another")
    refused = _get(f"{back}?code=notgithubs&state={state}")
    return (other[0], html.unescape(other[2])), (refused[0], html.unescape(refused[2]))


@pytest.mark.anyio
async def test_a_redirect_of_another_state_and_a_refused_code_are_said_and_nothing_is_kept(
    tmp_path: Path, fake: Fake
) -> None:
    """A redirect whose state is not the page's is refused, said, and its code never converted; the job waits on. A
    code GitHub refuses ends the job saying so, with what to delete at GitHub, and nothing is put in the key holder."""
    keys = Keys({}, names.MAKE_GITHUB_APP)
    work = github_manifest.Make(settings=_settings(fake), port=0, wait=30)
    async with _context(tmp_path, keys) as ctx:
        failed, browsed = await asyncio.gather(
            work(ctx), asyncio.to_thread(_refused_browser, tmp_path), return_exceptions=True
        )
    assert isinstance(failed, github.Failed) and "GitHub refused the code" in str(failed) and "(404)" in str(failed)
    assert f"{fake.base}/settings/apps" in str(failed)
    assert isinstance(browsed, tuple)
    (other, other_said), (refused, refused_said) = browsed
    assert other == 400 and github_manifest.OTHER in other_said
    assert refused == 502 and str(failed) in refused_said
    assert keys.kept == {} and keys.asked == [("secret.get", store.GITHUB_APP_ID)]
    states = [event["data"]["state"] for event in _events(tmp_path) if event["kind"] == github_manifest.EVENT]
    assert states == ["waiting", "refused"]
    with GitHub(fake.base, tls_ca_file=fake.ca) as hub:
        assert hub.converted(Secret(CODE)).id == int(APP)


class Converting:
    """GitHub's API stood in for a conversion: the App of any code, under owner, or failing where given; each code it
    was given kept, and the deadline of each."""

    def __init__(self, pem: str, owner: str | None = None, failing: Exception | None = None) -> None:
        self.pem, self.owner, self.failing = pem, owner, failing
        self.codes: list[str] = []
        self.deadlines: list[float] = []

    def __call__(self, settings: Mapping[str, object]) -> Converting:
        return self

    def __enter__(self) -> Converting:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def converted(self, code: Secret, deadline: float = vendor.DEADLINE) -> Made:
        self.codes.append(code.reveal())
        self.deadlines.append(deadline)
        if self.failing is not None:
            raise self.failing
        return Made(int(APP), "agent-warehouse-x", Secret(self.pem), self.owner)


WEBSITES = (
    ("https://api.github.com", "https://github.com"),
    ("https://api.github.com/", "https://github.com"),
    ("https://ghe.example/api/v3", "https://ghe.example"),
    ("https://127.0.0.1:8443", "https://127.0.0.1:8443"),
    ("http://api.github.com", None),
    ("https://api.github.com?x=1", None),
    ("https://user@api.github.com", None),
)
PEM = _key()[0]
CONVERSIONS = (
    ({"id": 7, "slug": "aw-1", "pem": PEM}, (7, "aw-1")),
    ({"id": 7, "slug": "aw-1", "pem": PEM.replace("RSA PRIVATE", "PRIVATE")}, (7, "aw-1")),
    ({"id": 0, "slug": "aw-1", "pem": PEM}, None),
    ({"id": True, "slug": "aw-1", "pem": PEM}, None),
    ({"id": 7, "slug": "AW/1", "pem": PEM}, None),
    ({"id": 7, "slug": "aw-1", "pem": "a key"}, None),
    ({"id": 7, "slug": "aw-1", "pem": PEM.replace("RSA PRIVATE", "OPENSSH PRIVATE")}, None),
    ([], None),
)
OWNERS = ({"login": "octo"}, {"login": "a/b"}, "octo")
REQUESTS = (
    (b"GET /page HTTP/1.1\r\nHost: x\r\n\r\n", ("GET", "/page")),
    (b"GET /page HTTP/1.0\r\n\r\n", ("GET", "/page")),
    (b"GET /page\r\n\r\n", None),
    (b"GET /page HTTP/2\r\n\r\n", None),
    (b"GET / HTTP/1.1\r\n" + b"X: y\r\n" * github_manifest.HEADERS_MOST, None),
)


def _request(given: bytes) -> tuple[str, str] | None:
    async def read() -> tuple[str, str] | None:
        reader = asyncio.StreamReader()
        reader.feed_data(given)
        reader.feed_eof()
        try:
            return await github_manifest.request(reader)
        except ValueError:
            return None

    return asyncio.run(read())


def test_the_make_s_kind_grant_lock_and_what_it_reads_and_answers() -> None:
    """The job's table holds the kind; its grant gets the App's ID and puts it and the key, never gets the key or signs;
    its lock is the App's own, held by no mint; it takes replace alone and refuses before anything is read until the
    fleet's settings reach a job. GitHub's web address follows its API's; the manifest is X15's; a conversion's answer
    is an App only with an ID, a slug and an RSA key, its rule the key holder's, and an owner's login only GitHub's;
    the page reads one HTTP/1 request with its headers bounded. The conversion and its two puts end within a stop's
    grace."""
    assert main.WORK[names.MAKE_GITHUB_APP] is github_manifest.make
    assert vendor.PEM.pattern == store.APP_KEY.pattern
    assert github_manifest.CONVERT + 2 * keys_client.WAIT < units.GRACE
    assert names.MAKE_GITHUB_APP in names.JOB_KINDS
    allowed = service.GRANTS[names.MAKE_GITHUB_APP]
    assert (allowed.get, allowed.put) == ({store.GITHUB_APP_ID}, {store.GITHUB_APP_ID, store.GITHUB_APP_KEY})
    assert allowed.sign == frozenset() and not allowed.export and not allowed.every_host and not allowed.agent
    assert github_manifest.grant(names.MAKE_GITHUB_APP, {}) == (names.MAKE_GITHUB_APP, github.CONTROLLER)
    assert github_manifest.grant(names.MINT_GITHUB, {"machine": "m"}) is None
    assert github_manifest.PLAN.locks({}) == {github_manifest.LOCK: jobs.Mode.EXCLUSIVE}
    assert github_manifest.LOCK not in {github.LOCK, github_app.lock("m"), jobs.machine("m")}
    asked = [github_manifest.asked(given) for given in ({}, {"replace": False}, {"replace": True})]
    assert asked == [False, False, True]
    for wrong in ({"port": 1}, {"replace": "yes"}, {"replace": 1}, {"replace": True, "port": 1}):
        with pytest.raises(github.Failed, match="takes replace alone, true or false"):
            github_manifest.asked(wrong)
    with pytest.raises(github.Failed, match="do not reach a job yet"):
        asyncio.run(github_manifest.unsettled(None))  # type: ignore[arg-type]
    for api_url, expected in WEBSITES:
        if expected is None:
            with pytest.raises(github.Failed, match="no https:// address"):
                github_manifest.website(api_url)
        else:
            assert github_manifest.website(api_url) == expected
    said = json.loads(github_manifest.manifest("https://github.com", "http://127.0.0.1:1/made", "aw-x"))
    assert said == {
        "name": "aw-x",
        "url": "https://github.com",
        "hook_attributes": {"url": github_manifest.HOOK, "active": False},
        "redirect_url": "http://127.0.0.1:1/made",
        "public": False,
        "default_permissions": {"contents": "write", "metadata": "read"},
        "default_events": [],
    }
    for found, expected in CONVERSIONS:
        app = made(found)
        assert (app if app is None else (app.id, app.slug)) == expected, found
    owners = [made({"id": 7, "slug": "aw-1", "pem": PEM, "owner": owner}) for owner in OWNERS]
    assert [app.owner if app else app for app in owners] == ["octo", None, None]
    for given, expected in REQUESTS:
        assert _request(given) == expected, given


@pytest.mark.anyio
async def test_the_page_answers_its_own_address_and_one_redirect_of_its_state(tmp_path: Path) -> None:
    """In process: the page at its own address alone, by GET alone; a redirect of another state, or of two, is refused
    and said; one with no code is refused; the first of the page's state is converted and kept and sends the browser
    to the install page, within the conversion's deadline, naming the account GitHub made it under and that it is not
    github_username's; a second is refused, nothing converted again. The first refusal is said, the rest counted."""
    keys = Keys({}, names.MAKE_GITHUB_APP)
    github_api = Converting(PEM, owner="octo")
    work = github_manifest.Make(client=github_api)
    async with _context(tmp_path, keys) as ctx:
        future, settings = asyncio.get_running_loop().create_future(), {"github_username": "someone"}
        flow = github_manifest.Flow(work, ctx, github_api, settings, github_manifest.GITHUB_WEB, future)
        state, back = flow.state, github_manifest.BACK
        answered = [
            await flow.routed(method, target)
            for method, target in (
                ("POST", flow.page),
                ("GET", "/"),
                ("GET", f"{flow.page}?x=1"),
                ("GET", flow.page),
                ("GET", f"{back}?code=c"),
                ("GET", f"{back}?code=c&state=another"),
                ("GET", f"{back}?code=c&state={state}&state={state}"),
                ("GET", f"{back}?state={state}"),
                ("GET", f"{back}?code=c0de1&state={state}"),
                ("GET", f"{back}?code=c0de2&state={state}"),
            )
        ]
    assert [answer.status for answer in answered] == [405, 404, 404, 200, 400, 400, 400, 400, 303, 409]
    install = "https://github.com/apps/agent-warehouse-x/installations/new"
    assert answered[8].location == install and flow.done.result() == install
    assert f"state={state}" in answered[3].body and 'method="post"' in answered[3].body
    assert github_api.codes == ["c0de1"] and keys.kept == {store.GITHUB_APP_KEY: PEM, store.GITHUB_APP_ID: APP}
    assert github_api.deadlines == [github_manifest.CONVERT] and flow.refused == 3
    encoded = answered[8].encoded("https://github.com").decode()
    assert encoded.startswith("HTTP/1.1 303 See Other\r\n") and f"\r\nLocation: {install}\r\n" in encoded
    assert "form-action https://github.com;" in encoded and "Cache-Control: no-store" in encoded
    told = [event for event in _events(tmp_path) if event["kind"] == github_manifest.EVENT]
    assert [event["data"]["state"] for event in told] == ["refused", "made"]
    assert " on octo's account, " in str(told[-1]["text"])
    assert github_manifest.ELSEWHERE.format(owner="octo", user="someone") in str(told[-1]["text"])


@pytest.mark.anyio
async def test_what_fails_once_github_made_the_app_names_it_and_a_request_unread_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In process: the ID's put refused after the key's ends the run naming the App to delete and saying the key is
    left; any other failure of the conversion ends it naming where to delete the App; each is answered to the browser.
    A target that is no URL, and a connection that sends nothing within READ, are answered as unread."""
    web = github_manifest.GITHUB_WEB
    keys = Keys({}, names.MAKE_GITHUB_APP, refused=frozenset({store.GITHUB_APP_ID}))
    work, broken = Converting(PEM), Converting(PEM, failing=RuntimeError("no context"))
    monkeypatch.setattr(github_manifest, "READ", 0.05)
    async with _context(tmp_path, keys) as ctx:
        loop = asyncio.get_running_loop()
        unkept = github_manifest.Flow(github_manifest.Make(), ctx, work, {}, web, loop.create_future())
        failing = github_manifest.Flow(github_manifest.Make(), ctx, broken, {}, web, loop.create_future())
        answered = [
            await unkept.routed("GET", f"{github_manifest.BACK}?code=c0de3&state={unkept.state}"),
            await failing.routed("GET", f"{github_manifest.BACK}?code=c0de3&state={failing.state}"),
            await failing.routed("GET", "//[x/made"),
        ]
        server = await asyncio.start_server(failing.answer, github_manifest.LOOPBACK, 0)
        async with server:
            reader, writer = await asyncio.open_connection(*server.sockets[0].getsockname()[:2])
            idle = await asyncio.wait_for(reader.read(), 5)
            writer.close()
    assert [answer.status for answer in answered] == [502, 502, 400]
    left, unconverted = unkept.done.exception(), failing.done.exception()
    assert isinstance(left, github.Failed) and isinstance(unconverted, github.Failed)
    assert "its ID was not kept" in str(left) and "the key left is never read without an ID" in str(left)
    assert f"{web}/settings/apps/agent-warehouse-x" in str(left) and str(left) in html.unescape(answered[0].body)
    assert keys.kept == {store.GITHUB_APP_KEY: PEM}
    assert "(RuntimeError)" in str(unconverted) and f"{web}/settings/apps," in str(unconverted)
    assert "no context" not in str(unconverted) and str(unconverted) in html.unescape(answered[1].body)
    assert answered[2].body == github_manifest.shown(github_manifest.UNREAD)
    assert idle.startswith(b"HTTP/1.1 400 ") and idle.endswith(github_manifest.shown(github_manifest.UNREAD).encode())


async def _redirects(page: str, count: int) -> None:
    """count redirects to page's controller of a state not its own, each read to its end."""
    port = urllib.parse.urlsplit(page).port
    for _ in range(count):
        reader, writer = await asyncio.open_connection(github_manifest.LOOPBACK, port)
        writer.write(f"GET {github_manifest.BACK}?code=c&state=another HTTP/1.1\r\n\r\n".encode())
        await writer.drain()
        await reader.read()
        writer.close()


@pytest.mark.anyio
async def test_a_run_with_an_app_kept_a_port_taken_no_redirect_and_a_stop_each_end_saying_so(tmp_path: Path) -> None:
    """Until the fleet's settings reach a job the run asks the key holder nothing; an API it cannot use ends it before
    any page; a run with an App kept makes none, saying what replaces it; a port not free, a redirect that never comes
    (naming where an App made since is left) and a stop each end the run with nothing put, the refusals before a stop
    said once and counted."""
    keys = Keys({store.GITHUB_APP_ID: APP}, names.MAKE_GITHUB_APP)
    stub = Converting(PEM)

    async def settings(ctx: main.Context) -> Mapping[str, object]:
        return {}

    async def unusable(ctx: main.Context) -> Mapping[str, object]:
        return {"github_app_api_url": "https://127.0.0.1:1", "tls_ca_file": str(tmp_path / "absent-ca.crt")}

    async with _context(tmp_path, keys) as ctx:
        with pytest.raises(github.Failed, match="do not reach a job yet"):
            await github_manifest.Make(port=0)(ctx)
        assert keys.asked == []
        with pytest.raises(github.Failed, match="cannot be used from the controller") as bad:
            await github_manifest.Make(settings=unusable, port=0)(ctx)
        assert keys.asked == [] and "https://127.0.0.1:1" in str(bad.value)
        with pytest.raises(github.Failed, match="kept on the controller already") as kept:
            await github_manifest.Make(settings=settings, client=stub, port=0)(ctx)
    assert f"replaced by this run asked to replace one ({names.MAKE_GITHUB_APP} with replace)" in str(kept.value)
    assert keys.asked == [("secret.get", store.GITHUB_APP_ID)] and keys.kept == {store.GITHUB_APP_ID: APP}
    empty = Keys({}, names.MAKE_GITHUB_APP)
    with socket.socket() as taken:
        taken.bind((github_manifest.LOOPBACK, 0))
        taken.listen()
        async with _context(tmp_path, empty) as ctx:
            with pytest.raises(github.Failed, match="is not free"):
                await github_manifest.Make(settings=settings, client=stub, port=taken.getsockname()[1])(ctx)
    async with _context(tmp_path, empty) as ctx:
        with pytest.raises(github.Failed, match="did not come back within 0 minutes") as late:
            await github_manifest.Make(settings=settings, client=stub, port=0, wait=0.05)(ctx)
    assert "left at https://github.com/settings/apps, to delete there" in str(late.value)
    async with _context(tmp_path, empty) as ctx:
        run = asyncio.ensure_future(github_manifest.Make(settings=settings, client=stub, port=0, wait=30)(ctx))
        await _redirects(await asyncio.to_thread(_waiting, tmp_path, 2), 3)
        ctx.stopping.set()
        assert await run == "cancelled"
    assert empty.kept == {} and stub.codes == []
    told = [(event["kind"], event["data"]) for event in _events(tmp_path)]
    assert [kind for kind, _ in told] == [github_manifest.EVENT] * 4
    assert [data["state"] for _, data in told] == ["waiting", "waiting", "refused", "refused"]
    assert told[-1][1]["more"] == 2
