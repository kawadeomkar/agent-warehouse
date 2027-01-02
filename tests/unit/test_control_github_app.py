"""The kind credentials.mint, lib/claude_vm/control/job/github_app.py, the kinds credentials.app and
credentials.app.complete that make the App, lib/claude_vm/control/job/github_manifest.py, the client's page of
lib/claude_vm/control/client/app.py, and the GitHub App's calls of lib/claude_vm/vendors/github.py
(docs/architecture/engine/11-control.md §16.11).

Under the GitHub App opt-in a machine's token is the App installation's, minted for an hour and narrowed to the
machine's repositories: its own list where it has one, else github_projects, and never minted for none. The key holder
signs the App's JWT by the App's key, which the kind's grant may sign with and never get; the job exchanges the JWT for
the token and offers it to gh on that machine by layer 2's github-auth step. A token reaches only the repositories it
was minted for, and a later mint after the list changed reaches the new list alone. It reads them alone (contents:
read) unless the machine's record in Proxmox gives it push (deploy --push on, L29d): a read token's push is 403, as X15
found, and a machine with no choice made pushes nothing.

The App is made by GitHub's manifest flow as two jobs, neither waiting on a person: the start keeps the digest of the
state the asking computer keeps and says the manifest; the client's page on that computer's loopback posts it to
GitHub, and GitHub's redirect brings a code back to the page, which hands the state and the code to the complete, which
spends the start, converts the code and puts the App's ID and key in the key holder alone. A redirect of another state
is never handed on, a complete of no start, another state or a stale start converts nothing, a refused code keeps
nothing, and a start with an App kept is refused unless it is asked to replace it, when its complete puts the new App's
key and ID over the kept ones.

GitHub is tests/molecule/fake_github_api.py with --app and --manifest, answering as GitHub did in X15; the owner's
browser is stood in by the test over HTTP; the machine is F30's stand-in (tests/unit/aw_machine.py), reached through
B3's runner; the key holder is stood in, held to the kind's grant.
"""

from __future__ import annotations

import asyncio
import base64
import calendar
import concurrent.futures
import gc
import hashlib
import html
import http.client
import io
import json
import os
import re
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import urllib.parse
from collections.abc import Awaitable, Callable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from aw_machine import Machine, filed, machine, ssh_stand_in, target
from harness import FAKES, GIT_ENV, REPO, _bare_repos, _start, _stop
from pki import proxmox_pki
from test_control_github import JOB, _context, _delivered, _events, _given, _opted, _scopes, _signed_in, stood_in
from test_control_github import Keys as Renewing

from claude_vm.control import layer, names
from claude_vm.control.client import app as client_app
from claude_vm.control.client import control as client_control
from claude_vm.control.client import follow, transport
from claude_vm.control.client import state as client_state
from claude_vm.control.job import github, github_app, github_manifest, main, reach, units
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
from claude_vm.schema.words import EXITS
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
    holder holds it, a value put to its store's rule, a put of a name in refused refused, a get of one in unread
    refused, the JWT signed by the key holder's own code, and input.take from inputs, each once; every call kept in
    asked."""

    def __init__(
        self,
        kept: Mapping[str, str],
        kind: str = names.MINT_GITHUB,
        refused: frozenset[str] = frozenset(),
        unread: frozenset[str] = frozenset(),
    ) -> None:
        self.kept = dict(kept)
        self.refused, self.unread = refused, unread
        self.asked: list[tuple[str, str]] = []
        self.signed: list[str] = []
        self.allowed = service.GRANTS[kind]
        self.inputs: dict[str, str] = {}
        self.watch: Callable[[], int] | None = None
        self.shields: list[int] = []

    async def ask(self, method: str, params: Mapping[str, object]) -> Mapping[str, object]:
        name = params["name"]
        assert isinstance(name, str)
        self.asked.append((method, name))
        if method == "secret.get" and name in self.unread:
            raise api.Refused("internal")
        if method in ("secret.get", "sign.jwt") and name in self.allowed.get | self.allowed.sign:
            if name not in self.kept:
                raise api.Refused("secret.unset")
        if method == "secret.get" and name in self.allowed.get:
            return {"value": self.kept[name], "version": 1}
        if method == "secret.put" and name in self.allowed.put:
            value = params["value"]
            if not isinstance(value, str) or not store.rule(name).allows(value):
                raise api.Refused("secret.value")
            if self.watch is not None:
                self.shields.append(self.watch())
            if name in self.refused:
                raise api.Refused("internal")
            self.kept[name] = value
            return {"version": 1}
        if method == "sign.jwt" and name in self.allowed.sign:
            issuer = params["issuer"]
            assert isinstance(issuer, str) and service.ISSUER.fullmatch(issuer)
            self.signed.append(service._jwt(Secret(self.kept[name]), issuer, int(time.time())))
            return {"jwt": self.signed[-1]}
        if method == "input.take":
            if name not in self.inputs:
                raise api.Refused("input.none")
            return {"value": self.inputs.pop(name)}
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


def _mint(reached: step.Context) -> github_app.Mint:
    """A mint of reached, opted in as handed and as the service answers again."""
    return github_app.Mint(opted=_opted(True), again=_opted(True), machine=_reaching(reached))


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
                await _mint(unheld)(ctx)
    assert not (alpha.home / ".config" / "gh" / "fake-token").exists()
    keys.asked.clear()
    reached = _machine(run_job, alpha, fake, vm_repos=["alpha", "Zeta"])
    ran: list[main.Job] = []
    async with _context(tmp_path, keys, ran, machine=alpha.identity) as ctx:
        assert await _mint(reached)(ctx) == "succeeded"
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
        assert await _mint(later)(ctx) == "succeeded"
    assert _held(alpha) != first and fake.reached(_held(alpha)) == ["fresh"]
    assert (fake.pushes(_held(alpha), "fresh"), fake.pushes(_held(alpha), "alpha")) == (200, 404)


@pytest.mark.anyio
async def test_a_mint_reached_as_a_controller_s_job_narrows_the_token_to_the_record_s_own_repositories_and_push(
    tmp_path: Path, fake: Fake, alpha: Machine, run_job: runs.Job
) -> None:
    """A controller's mint builds its machine's settings by the controller's reach (reach.layered, then
    reach.step_settings, from the fleet's layer), which carried neither the record's push nor its own repositories: a
    machine deployed with --push was minted a token that only reads, and one deployed with --repos a token for the
    fleet's github_projects. The place the service finds a machine at carries both, as configure.settings_of reads them
    from the record: a machine whose record says push is minted contents: write on its own list, one whose record does
    not contents: read on its own, each on the account the fleet's file names."""
    keys = Keys({store.GITHUB_APP_ID: APP, store.GITHUB_APP_KEY: fake.key})
    fleet_file = {
        "vm_user": alpha.account, "github_username": OWNER, "github_projects": ["secret"],
        "github_app_api_url": fake.base, "github_auth": True, "github_auth_method": "token",
    }  # fmt: skip
    given = {layer.FLEET: fleet_file, layer.MACHINES: {}, layer.HOSTS: {"lab": {}}}
    jobbed = SimpleNamespace(values=lambda host=None, machine=None: layer.resolved(given, host, machine))
    place = {
        "host": "lab", "name": alpha.name, "address": "127.0.0.1", "vmid": 100, "hop_address": "127.0.0.1",
        "hop_account": "aw-hop", "hop_port": 22, "vm_ssh_route": "direct", "vm_ssh_options": {},
        "network_proxy": "none", "tls_ca_file": str(fake.ca), "hop_keys": [], "automation": "",
    }  # fmt: skip
    minted: list[tuple[object, object]] = []
    tokens: list[str] = []
    owners: list[str] = []
    for recorded in ({"repositories": ["alpha", "Zeta"], "push": True}, {"repositories": ["fresh"], "push": False}):
        where = reach.placed({**place, **recorded})
        settings = reach.step_settings(await reach.layered(cast("main.Context", jobbed), where), where)
        reached = step.Context(run_job, target(alpha), alpha.identity, settings, dict(os.environ), threading.Event())
        async with _context(tmp_path, keys, machine=alpha.identity) as ctx:
            assert await _mint(reached)(ctx) == "succeeded"
        [*_, said] = [event["data"] for event in _events(tmp_path) if event["kind"] == "github.minted"]
        minted.append((said["repositories"], said["push"]))
        tokens.append(_held(alpha))
        owners.append(github_app.listed(alpha.identity, settings)[0])
    assert minted == [(["alpha", "Zeta"], True), (["fresh"], False)], minted
    assert [fake.reached(token) for token in tokens] == [["alpha", "Zeta"], ["fresh"]]
    # test: the installation's answer holds exactly the permissions asked (vendors/github.py's PUSH, else READ)
    assert (fake.pushes(tokens[0], "alpha"), fake.pushes(tokens[1], "fresh")) == (200, 403)
    assert (vendor.PUSH["contents"], vendor.READ["contents"]) == ("write", "read") and owners == [OWNER, OWNER]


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
            assert await _mint(reached)(ctx) == "succeeded"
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
        assert await _mint(reached)(ctx) == "succeeded"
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
    said = len(_events(tmp_path))
    async with _context(tmp_path, keys, machine=alpha.identity) as ctx:
        with pytest.raises(github.Failed, match="turned off while .* was minted: it is delivered to no machine"):
            await github_app.Mint(opted=_opted(True), again=_opted(False), machine=_reaching(reached))(ctx)
    assert _held(alpha) == login and _delivered(_events(tmp_path)[said:]) == []


@pytest.mark.anyio
async def test_the_mint_s_second_read_of_the_opt_in_is_the_service_s_answer_then(tmp_path: Path) -> None:
    """The mint's opt-in read again before it delivers is asked of the service then, on its API's socket as the job's
    account (api.FLEET_OPTED, github.opted_now), never the layer handed at the start, which here says on: off, the
    mint delivers nothing; a refusal, an answer of no boolean or no service there fails it closed."""
    answers: list[object] = [{"opted": True}, {"opted": False}, {"opted": "yes"}, {}, None]

    async def answer(arguments: Mapping[str, object], caller: api.Caller) -> object:
        given = answers.pop(0)
        if given is None:
            raise api.Refused("fleet.unread")
        return given

    async def admit(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> api.Caller:
        return api.Caller(frozenset({api.FLEET_OPTED}), role=names.Role.JOB)

    served = api.Api("3.1.0", (api.Operation(api.FLEET_OPTED, None, answer),))
    with tempfile.TemporaryDirectory(prefix="opt-", dir="/tmp") as folder:
        path = Path(folder) / "s"
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.bind(str(path))
            sock.listen()
            async with await api.serve(sock, served, admit), _context(tmp_path, Renewing()) as ctx:
                ctx._job.api_path = path
                said = [await github.opted_now(ctx) for _ in range(4)]
                with pytest.raises(main.Refused, match=r"The service did not answer fleet.opted \(internal\)"):
                    await github.opted_now(ctx)
                assert said == [True, False, False, False] and answers == []
                ctx._job.api_path = Path(folder) / "gone"
                with pytest.raises(main.Refused, match="The service is not reached for fleet.opted"):
                    await github.opted_now(ctx)


ASKED = (
    ({"machine": "agent-warehouse-1"}, "agent-warehouse-1"),
    ({"machine": "agent-warehouse-1", "place": {"host": "lab"}}, "agent-warehouse-1"),
    ({"place": {"host": "lab"}}, None),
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
    anything is read. The job's table reaches its machine by identity (job/reach.py), its hop by the hop's key."""
    worked = main.WORK[names.MINT_GITHUB]
    assert isinstance(worked, github_app.Mint) and worked.opted is github_app.mint.opted
    assert worked.machine is not github_app.mint.machine
    assert names.MINT_GITHUB in names.JOB_KINDS
    allowed = service.GRANTS[names.MINT_GITHUB]
    assert (allowed.get, allowed.sign, allowed.put) == (
        {store.GITHUB_APP_ID, store.HOP_KEY},
        {store.GITHUB_APP_KEY},
        frozenset(),
    )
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
            with pytest.raises(github.Failed, match="takes machine, a machine.s identity, and its place alone"):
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
    host = SimpleNamespace(name="pve", secrets={}, host_flag="", values={}, own={})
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
        work = _mint(reached)  # type: ignore[arg-type]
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
                await _mint(reached)(ctx)  # type: ignore[arg-type]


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


async def _none(ctx: main.Context) -> Mapping[str, object]:
    return {}


async def _someone(ctx: main.Context) -> Mapping[str, object]:
    return {"github_username": "someone"}


def _digest(state: str) -> str:
    return hashlib.sha256(state.encode()).hexdigest()


def _told(folder: Path) -> list[dict[str, object]]:
    return [event for event in _events(folder) if event["kind"] == github_manifest.EVENT]


def _data(event: Mapping[str, object]) -> dict[str, object]:
    data = event["data"]
    assert isinstance(data, dict)
    return data


class Asking:
    """The computer that asks, stood in: the start and the complete each a job of its own kind on settings in a
    context under folder, on keys held to that kind's grant, the complete's input the state with the code it is handed;
    what the client says kept in said."""

    def __init__(self, folder: Path, keys: Keys, settings: github_manifest.Settings) -> None:
        self.folder, self.keys = folder, keys
        self.starting = github_manifest.Start(settings=settings)
        self.completing = github_manifest.Complete(settings=settings)
        self.ran: list[main.Job] = []
        self.said: list[str] = []

    async def start(self, digest: str, port: int) -> tuple[str, str]:
        self.keys.allowed = service.GRANTS[names.MAKE_GITHUB_APP]
        async with _context(self.folder / "start", self.keys, digest=digest, port=port) as ctx:
            assert await self.starting(ctx) == "succeeded"
        data = _data(_told(self.folder / "start")[-1])
        return str(data["form"]), str(data["manifest"])

    async def complete(self, handed: Secret) -> str:
        self.keys.allowed = service.GRANTS[names.COMPLETE_GITHUB_APP]
        self.keys.inputs.update({github_manifest.HANDED: handed.reveal()})
        async with _context(self.folder / "complete", self.keys, self.ran) as ctx:
            await self.completing(ctx)
        return str(_data(_told(self.folder / "complete")[-1])["install"])

    async def made(self) -> str:
        return await client_app.made(self.start, self.complete, self.said.append)


def _page(said: list[str]) -> str:
    """The page the client said to open, polled until it is said."""
    for _ in range(200):
        for words in list(said):
            found = re.search(r"open (http://\S+) in a browser", words)
            if found is not None:
                return found[1]
        time.sleep(0.05)
    raise AssertionError("the client said no page to open")


def _get(url: str) -> tuple[int, dict[str, str], str]:
    """GET url on this computer's loopback as the owner's browser asks it: the status, the headers and the body."""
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


def _browser(said: list[str], fake: Fake) -> tuple[dict[str, object], str, str, str]:
    """The owner's browser, stood in: the page the client said opened, its form posted to GitHub (the fake, where the
    owner makes the App), and GitHub's redirect followed back to the page; the manifest posted, the page's state,
    GitHub's redirect and where the page then sends the browser."""
    status, headers, body = _get(_page(said))
    assert status == 200 and f"form-action {fake.base};" in headers["Content-Security-Policy"]
    action, manifest = _form(body)
    path, _, query = action.removeprefix(f"{fake.base}/").partition("?")
    assert path == "settings/apps/new" and set(urllib.parse.parse_qs(query)) == {"state"}
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cafile=fake.ca)
    with Transport(fake.base, context=context, user_agent="browser") as browser:
        posted = browser.request("POST", action.removeprefix(f"{fake.base}/"), form={"manifest": json.dumps(manifest)})
    back = posted.header("Location")
    assert posted.status == 302 and back is not None
    status, headers, _ = _get(back)
    assert status == 303
    return manifest, urllib.parse.parse_qs(query)["state"][0], back, headers["Location"]


@pytest.mark.anyio
async def test_the_owner_s_browser_makes_the_app_by_a_start_and_a_complete_and_a_mint_works_after_it(
    tmp_path: Path, fake: Fake, alpha: Machine, run_job: runs.Job
) -> None:
    """The start ends once it has said the manifest, its redirect the client's page; GitHub's redirect brings the code
    to the page, which hands it with its state to the complete: the start spent, the code converted, and the App's key,
    then its ID, go into the key holder and nowhere else. No event or file of either job holds the key, the code or the
    state, and the browser is sent to the App's install page. A mint after it gives the machine its token."""
    keys = Keys({}, names.MAKE_GITHUB_APP)
    asking = Asking(tmp_path, keys, _settings(fake))
    install, (said, state, back, location) = await asyncio.gather(
        asking.made(), asyncio.to_thread(_browser, asking.said, fake)
    )
    assert install == location == f"{fake.base}/apps/agent-warehouse-fake/installations/new"
    assert said["public"] is False and said["default_permissions"] == {"contents": "write", "metadata": "read"}
    assert said["hook_attributes"] == {"url": github_manifest.HOOK, "active": False} and said["default_events"] == []
    assert str(said["redirect_url"]).startswith("http://127.0.0.1:") and back.startswith(f"{said['redirect_url']}?")
    spent = {store.GITHUB_APP_STARTED: store.SPENT}
    assert keys.kept == {**spent, store.GITHUB_APP_KEY: fake.key, store.GITHUB_APP_ID: APP}
    assert keys.asked == [
        ("secret.get", store.GITHUB_APP_ID),
        ("secret.put", store.GITHUB_APP_STARTED),
        ("input.take", github_manifest.HANDED),
        ("secret.get", store.GITHUB_APP_STARTED),
        ("secret.put", store.GITHUB_APP_STARTED),
        ("secret.get", store.GITHUB_APP_ID),
        ("secret.put", store.GITHUB_APP_KEY),
        ("secret.put", store.GITHUB_APP_ID),
    ]
    assert main._said(f"{fake.key} {CODE} {state}", asking.ran[-1].events.secrets) == f"{MARK} {MARK} {MARK}"
    body = fake.key.splitlines()[1]
    for path in (*(tmp_path / "start").rglob("*"), *(tmp_path / "complete").rglob("*")):
        assert not path.is_file() or all(each not in path.read_text() for each in (body, CODE, state)), path
    told = [*_told(tmp_path / "start"), *_told(tmp_path / "complete")]
    assert [_data(event)["state"] for event in told] == ["started", "made"]
    assert f" on {OWNER}'s account, " in str(told[-1]["text"]) and "github_username names" not in str(told[-1]["text"])
    with GitHub(fake.base, tls_ca_file=fake.ca) as hub, pytest.raises(Refused) as spent:
        hub.converted(Secret(CODE))
    assert spent.value.status == 404
    reached = _machine(run_job, alpha, fake, vm_repos=["alpha"])
    async with _context(tmp_path, Keys(keys.kept), machine=alpha.identity) as ctx:
        assert await _mint(reached)(ctx) == "succeeded"
    assert fake.reached(_held(alpha)) == ["alpha"]


@pytest.mark.anyio
async def test_a_start_keeps_its_state_s_digest_alone_says_the_manifest_and_ends_with_nothing_waiting(
    tmp_path: Path,
) -> None:
    """The start keeps in the key holder its state's digest, its time and whether it replaces an App, says GitHub's
    form and the manifest whose redirect is the asking computer's port, and ends leaving no task. Handed no fleet's
    layer it asks nothing; an API it cannot use ends it before anything is asked; with an App kept and no
    replace, it keeps no start and says what replaces one."""
    digest, keys = _digest(STATE), Keys({}, names.MAKE_GITHUB_APP)
    work = github_manifest.Start(settings=_none, client=Converting(PEM), clock=lambda: AT)

    async def unusable(ctx: main.Context) -> Mapping[str, object]:
        return {"github_app_api_url": "https://127.0.0.1:1", "tls_ca_file": str(tmp_path / "absent-ca.crt")}

    async with _context(tmp_path, keys, digest=digest, port=43210) as ctx:
        with pytest.raises(main.Refused, match="no fleet's settings"):
            await github_manifest.Start()(ctx)
        with pytest.raises(github.Failed, match="cannot be used from the controller") as bad:
            await github_manifest.Start(settings=unusable)(ctx)
        assert keys.asked == [] and "https://127.0.0.1:1" in str(bad.value)
        before = asyncio.all_tasks()
        assert await work(ctx) == "succeeded"
        assert asyncio.all_tasks() == before
    assert keys.kept == {store.GITHUB_APP_STARTED: f"{digest} {AT} 0"}
    (told,) = _told(tmp_path)
    assert _data(told)["state"] == "started" and _data(told)["form"] == "https://github.com/settings/apps/new"
    assert json.loads(str(_data(told)["manifest"]))["redirect_url"] == "http://127.0.0.1:43210/made"
    assert f"within 60 minutes, which completes it ({names.COMPLETE_GITHUB_APP})" in str(told["text"])
    held = Keys({store.GITHUB_APP_ID: APP}, names.MAKE_GITHUB_APP)
    async with _context(tmp_path / "kept", held, digest=digest, port=43210) as ctx:
        with pytest.raises(github.Failed, match="kept on the controller already") as kept:
            await work(ctx)
    assert f"replaced by a start asked to replace one ({names.MAKE_GITHUB_APP} with replace)" in str(kept.value)
    assert held.kept == {store.GITHUB_APP_ID: APP} and held.asked == [("secret.get", store.GITHUB_APP_ID)]


STATE = "the-state-the-asking-computer-keeps"
AT = 1_766_000_000


async def _completing(
    folder: Path, keys: Keys, work: github_manifest.Complete, inputs: Mapping[str, str], **arguments: object
) -> str | BaseException:
    """work run as a complete in a context under folder, on keys, inputs put for it: its outcome, or how it failed."""
    keys.allowed = service.GRANTS[names.COMPLETE_GITHUB_APP]
    keys.inputs.update(inputs)
    stopped = arguments.pop("stopped", False)
    ran = cast(list[main.Job] | None, arguments.pop("ran", None))
    async with _context(folder, keys, ran, **arguments) as ctx:
        if stopped:
            ctx.stopping.set()
        try:
            return await work(ctx)
        except github.Failed as failed:
            return failed


@pytest.mark.anyio
async def test_a_complete_of_no_start_a_spent_one_another_state_or_a_stale_one_is_refused_and_converts_nothing(
    tmp_path: Path,
) -> None:
    """A complete converts a code only for the last start, unspent, of its state's digest, and FRESH seconds old at
    most; it takes no argument, ends when no state with a code is handed within its one deadline or a stop is asked,
    and leaves a start another state or a stale one met unspent; a spend refused converts nothing. Each refusal names
    the App GitHub made. Its first conversion spends the start, so a second hand is no start; the conversion and its
    puts are shielded. The App is said made under the account GitHub made it under, not github_username's."""
    stub, now = Converting(PEM, owner="octo"), [AT]
    work = github_manifest.Complete(settings=_someone, client=stub, clock=lambda: now[0], take=0.05, step=0.01)
    record = {store.GITHUB_APP_STARTED: f"{_digest(STATE)} {AT} 0"}
    given = {github_manifest.HANDED: f"{STATE}:c0de5"}
    kind = names.COMPLETE_GITHUB_APP
    unspendable = frozenset({store.GITHUB_APP_STARTED})
    cases: dict[str, tuple[Keys, Mapping[str, str], dict[str, object]]] = {
        "none": (Keys({}, kind), given, {}),
        "spent": (Keys({store.GITHUB_APP_STARTED: store.SPENT}, kind), given, {}),
        "another": (Keys(record, kind), {github_manifest.HANDED: "another:c0de5"}, {}),
        "unhanded": (Keys(record, kind), {}, {}),
        "codeless": (Keys(record, kind), {github_manifest.HANDED: STATE}, {}),
        "unspent": (Keys(record, kind, refused=unspendable), given, {}),
        "argued": (Keys(record, kind), given, {"replace": True}),
        "stopped": (Keys(record, kind), {}, {"stopped": True}),
    }
    said = {
        name: await _completing(tmp_path / name, keys, work, inputs, **arguments)
        for name, (keys, inputs, arguments) in cases.items()
    }
    now[0] = AT + github_manifest.FRESH + 1
    stale = Keys(record, kind)
    said["stale"] = await _completing(tmp_path / "stale", stale, work, given)
    assert {name: str(outcome) for name, outcome in said.items()} == {
        "none": github_manifest.NO_START.format(web="https://github.com"),
        "spent": github_manifest.NO_START.format(web="https://github.com"),
        "another": github_manifest.ANOTHER.format(web="https://github.com"),
        "unhanded": github_manifest.UNHANDED.format(seconds=0, web="https://github.com"),
        "codeless": github_manifest.UNHANDED.format(seconds=0, web="https://github.com"),
        "unspent": github_manifest.UNSPENT.format(web="https://github.com"),
        "argued": github_manifest.UNARGUED,
        "stopped": "cancelled",
        "stale": github_manifest.STALE.format(minutes=60, web="https://github.com"),
    }
    named = [name for name in cases if "https://github.com/settings/apps" in str(said[name])]
    assert named == [name for name in cases if name not in ("argued", "stopped")]
    assert stub.codes == [] and cases["another"][0].kept == stale.kept == record
    now[0] = AT + github_manifest.FRESH
    keys, ran = Keys(record, kind), []
    stub.watch = keys.watch = lambda: ran[-1].shielded
    first = await _completing(tmp_path / "first", keys, work, given, ran=ran)
    again = await _completing(tmp_path / "again", keys, work, given)
    assert first == "succeeded" and str(again) == github_manifest.NO_START.format(web="https://github.com")
    assert stub.codes == ["c0de5"] and stub.shields == [1] and keys.shields[:3] == [0, 1, 1]
    assert stub.deadlines == [github_manifest.CONVERT]
    waited = time.monotonic()
    late = github_manifest.Complete(settings=_someone, client=stub, take=0.2, step=5.0)
    assert "within 0 s" in str(await _completing(tmp_path / "late", Keys(record, kind), late, {}))
    assert time.monotonic() - waited < 2

    async def unusable(ctx: main.Context) -> Mapping[str, object]:
        return {"github_app_api_url": "https://127.0.0.1:1", "tls_ca_file": str(tmp_path / "absent-ca.crt")}

    bad = await _completing(tmp_path / "bad", Keys(record, kind), github_manifest.Complete(settings=unusable), given)
    assert str(bad).endswith(github_manifest.LEFT.format(web="https://127.0.0.1:1"))
    assert keys.kept == {store.GITHUB_APP_STARTED: store.SPENT, store.GITHUB_APP_KEY: PEM, store.GITHUB_APP_ID: APP}
    made_said = str(_told(tmp_path / "first")[-1]["text"])
    assert " on octo's account, " in made_said
    assert github_manifest.ELSEWHERE.format(owner="octo", user="someone") in made_said


async def _replaced(
    folder: Path, keys: Keys, replace: bool = True, since: Mapping[str, str] | None = None
) -> str | BaseException:
    """A start, asked to replace where replace, and its complete, GitHub's API stood in, on keys, since kept between
    the two: the complete's outcome, or how it failed."""
    stub = Converting(PEM)
    keys.allowed = service.GRANTS[names.MAKE_GITHUB_APP]
    async with _context(folder / "start", keys, digest=_digest(STATE), port=1, replace=replace) as ctx:
        assert await github_manifest.Start(settings=_none, client=stub)(ctx) == "succeeded"
    keys.kept.update(since or {})
    given = {github_manifest.HANDED: f"{STATE}:c0de4"}
    return await _completing(folder / "complete", keys, github_manifest.Complete(settings=_none, client=stub), given)


@pytest.mark.anyio
async def test_a_start_asked_to_replace_has_its_complete_put_a_new_app_over_the_kept_one_and_say_what_a_failed_put_left(
    tmp_path: Path,
) -> None:
    """A start asked to replace is kept with an App kept, and its complete puts the new App's key, then its ID, over the
    kept ones. Where the ID's put is refused after the key's, it says the new key is left beside the kept ID, or, with
    no App kept, that the key is never read without an ID; where the key's is refused, to make it again with replace. A
    complete whose start was not asked to replace, an App kept since, puts nothing."""
    kept = {store.GITHUB_APP_ID: "987654321", store.GITHUB_APP_KEY: "the kept App's key"}
    keys = Keys(kept, names.MAKE_GITHUB_APP)
    assert await _replaced(tmp_path / "replaced", keys) == "succeeded"
    assert keys.kept == {store.GITHUB_APP_STARTED: store.SPENT, store.GITHUB_APP_KEY: PEM, store.GITHUB_APP_ID: APP}
    beside = Keys(kept, names.MAKE_GITHUB_APP, refused=frozenset({store.GITHUB_APP_ID}))
    unkept = Keys({}, names.MAKE_GITHUB_APP, refused=frozenset({store.GITHUB_APP_ID}))
    keyless = Keys(kept, names.MAKE_GITHUB_APP, refused=frozenset({store.GITHUB_APP_KEY}))
    runs = {"beside": beside, "unkept": unkept, "keyless": keyless}
    said = {name: str(await _replaced(tmp_path / name, each)) for name, each in runs.items()}
    assert "put in the key holder over the kept App's, but its ID was not kept" in said["beside"]
    assert said["beside"].endswith("then make it again with replace")
    assert "the key left is never read without an ID" in said["unkept"] and "over the kept App's" not in said["unkept"]
    assert said["keyless"].endswith(
        "its key was not kept on the controller: delete it at https://github.com/settings/apps/agent-warehouse-x,"
        " then make it again with replace"
    )
    spent = {store.GITHUB_APP_STARTED: store.SPENT}
    assert beside.kept == {**kept, **spent, store.GITHUB_APP_KEY: PEM}
    assert unkept.kept == {**spent, store.GITHUB_APP_KEY: PEM}
    assert keyless.kept == {**kept, **spent}
    since = Keys({}, names.MAKE_GITHUB_APP)
    since_said = str(await _replaced(tmp_path / "since", since, False, {store.GITHUB_APP_ID: APP}))
    assert since_said == github_manifest.KEPT_SINCE.format(web="https://github.com")
    assert since.kept == {**spent, store.GITHUB_APP_ID: APP}


def _refused_browser(said: list[str]) -> tuple[tuple[int, str], tuple[int, str]]:
    """A redirect to the client's page with another state, then one with the page's state and a code GitHub does not
    hold: what the page answers each."""
    action, manifest = _form(_get(_page(said))[2])
    state = urllib.parse.parse_qs(urllib.parse.urlsplit(action).query)["state"][0]
    back = str(manifest["redirect_url"])
    other = _get(f"{back}?code={CODE}&state=another")
    refused = _get(f"{back}?code=notgithubs&state={state}")
    return (other[0], html.unescape(other[2])), (refused[0], html.unescape(refused[2]))


@pytest.mark.anyio
async def test_a_redirect_of_another_state_and_a_refused_code_are_said_and_only_the_start_is_spent(
    tmp_path: Path, fake: Fake
) -> None:
    """A redirect whose state is not the page's is refused at the client, said once, and never handed on. A code GitHub
    refuses ends the complete saying so, with what to delete at GitHub, answered to the browser: the start is spent and
    nothing else is put in the key holder."""
    keys = Keys({}, names.MAKE_GITHUB_APP)
    asking = Asking(tmp_path, keys, _settings(fake))
    failed, browsed = await asyncio.gather(
        asking.made(), asyncio.to_thread(_refused_browser, asking.said), return_exceptions=True
    )
    assert isinstance(failed, github.Failed) and "GitHub refused the code" in str(failed) and "(404)" in str(failed)
    assert f"{fake.base}/settings/apps" in str(failed)
    assert isinstance(browsed, tuple)
    (other, other_said), (refused, refused_said) = browsed
    assert other == 400 and client_app.OTHER in other_said and asking.said.count(client_app.OTHER) == 1
    assert refused == 502 and str(failed) in refused_said
    assert keys.kept == {store.GITHUB_APP_STARTED: store.SPENT}
    with GitHub(fake.base, tls_ca_file=fake.ca) as hub:
        assert hub.converted(Secret(CODE)).id == int(APP)


class Converting:
    """GitHub's API stood in for a conversion: the App of any code, under owner, or failing where given; each code it
    was given kept, and the deadline of each."""

    def __init__(self, pem: str, owner: str | None = None, failing: Exception | None = None) -> None:
        self.pem, self.owner, self.failing = pem, owner, failing
        self.codes: list[str] = []
        self.deadlines: list[float] = []
        self.watch: Callable[[], int] | None = None
        self.shields: list[int] = []

    def __call__(self, settings: Mapping[str, object]) -> Converting:
        return self

    def __enter__(self) -> Converting:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def converted(self, code: Secret, deadline: float = vendor.DEADLINE) -> Made:
        self.codes.append(code.reveal())
        self.deadlines.append(deadline)
        if self.watch is not None:
            self.shields.append(self.watch())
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
    (b"GET / HTTP/1.1\r\n" + b"X: y\r\n" * client_app.HEADERS_MOST, None),
)


def _request(given: bytes) -> tuple[str, str] | None:
    async def read() -> tuple[str, str] | None:
        reader = asyncio.StreamReader()
        reader.feed_data(given)
        reader.feed_eof()
        try:
            return await client_app.request(reader)
        except ValueError:
            return None

    return asyncio.run(read())


def test_the_two_kinds_grants_locks_and_what_each_reads_and_answers() -> None:
    """The job's table holds both kinds; the start's grant gets the App's ID and puts a start alone, the complete's gets
    the ID and the start and puts the three, neither getting the key or signing; both hold the App's own lock, held by
    no mint, for their own run. The start takes a digest, a port and replace alone, refusing before anything is read
    where it is handed no fleet's layer. The start is kept in the key holder alone, never exported. GitHub's web address
    follows its API's; the manifest is X15's; a conversion's answer is an App only with an ID, a slug and an RSA key,
    and an owner's login only GitHub's; the client's page reads one HTTP/1 request with its headers bounded. The
    conversion and its two puts end within a stop's grace."""
    assert main.WORK[names.MAKE_GITHUB_APP] is github_manifest.start
    assert main.WORK[names.COMPLETE_GITHUB_APP] is github_manifest.complete
    assert vendor.PEM.pattern == store.APP_KEY.pattern
    assert github_manifest.CONVERT + 2 * keys_client.WAIT < units.GRACE
    assert github_manifest.TAKE <= 10 and github_manifest.Complete().take == github_manifest.TAKE
    assert client_app.SERVED == github_manifest.FRESH
    assert github_manifest._STARTED.pattern == store.START
    assert store.rule(store.GITHUB_APP_STARTED).allows(_digest(STATE) + " 1 1")
    assert {names.MAKE_GITHUB_APP, names.COMPLETE_GITHUB_APP} <= set(names.JOB_KINDS)
    started, completing = service.GRANTS[names.MAKE_GITHUB_APP], service.GRANTS[names.COMPLETE_GITHUB_APP]
    assert (started.get, started.put) == ({store.GITHUB_APP_ID}, {store.GITHUB_APP_STARTED})
    app_names = {store.GITHUB_APP_ID, store.GITHUB_APP_KEY, store.GITHUB_APP_STARTED}
    assert (completing.get, completing.put) == ({store.GITHUB_APP_ID, store.GITHUB_APP_STARTED}, app_names)
    for allowed in (started, completing):
        assert allowed.sign == frozenset() and not allowed.export and not allowed.every_host and not allowed.agent
    assert store.GITHUB_APP_STARTED in store.UNEXPORTED and store.ADDED[store.GITHUB_APP_STARTED][0] == "global"
    assert store.rule(store.GITHUB_APP_STARTED).allows(store.SPENT)
    assert not store.rule(store.GITHUB_APP_STARTED).allows(_digest(STATE))
    for kind in (names.MAKE_GITHUB_APP, names.COMPLETE_GITHUB_APP):
        assert github_manifest.grant(kind, {}) == (kind, github.CONTROLLER)
    assert github_manifest.grant(names.MINT_GITHUB, {"machine": "m"}) is None
    locks = {github_manifest.LOCK: jobs.Mode.EXCLUSIVE}
    assert github_manifest.PLAN.locks({}) == github_manifest.COMPLETE_PLAN.locks({}) == locks
    assert github_manifest.LOCK not in {github.LOCK, github_app.lock("m"), jobs.machine("m")}
    digest = _digest(STATE)
    asked = github_manifest.asked({"digest": digest, "port": 1, "replace": True})
    assert asked == github_manifest.Asked(digest, 1, True)
    assert github_manifest.asked({"digest": digest, "port": 65535}) == github_manifest.Asked(digest, 65535, False)
    wrong = ({}, {"digest": digest}, {"digest": digest.upper(), "port": 1}, {"digest": digest, "port": 0})
    wrong += ({"digest": digest, "port": True}, {"digest": digest, "port": 1, "replace": 1})
    wrong += ({"digest": digest, "port": 1, jobs.REQUEST_ID: "r"},)
    for given in (*wrong, {"digest": digest, "port": 65536}, {"digest": digest, "port": 1, "code": "c"}):
        with pytest.raises(github.Failed, match="takes digest, a SHA-256 in hexadecimal, port"):
            github_manifest.asked(given)
    layered = SimpleNamespace(settings=lambda: {"github_app_api_url": "https://ghe.example/api/v3"})
    assert asyncio.run(github_manifest.fleet(layered)) == layered.settings()  # type: ignore[arg-type]
    assert github_manifest.Start().settings is github_manifest.fleet is github_manifest.Complete().settings
    assert (github_app.Mint().opted, github_app.Mint().again) == (github.opted_in, github.opted_now)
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
    for given_request, expected_request in REQUESTS:
        assert _request(given_request) == expected_request, given_request


@pytest.mark.anyio
async def test_the_client_s_page_answers_its_own_address_and_hands_one_redirect_of_its_state_on() -> None:
    """In process: the page at its own address alone, by GET alone; a redirect of another state, or of two, is refused
    and said once; one with no code is refused; the first of the page's state is handed on with the code and sends
    the browser to the install page; a second is refused, nothing handed again. The start is handed the state's
    digest alone, and a target that is no URL is answered as unread."""
    handed: list[str] = []
    install = "https://github.com/apps/agent-warehouse-x/installations/new"

    async def complete(given: Secret) -> str:
        handed.append(given.reveal())
        return install

    said: list[str] = []
    page = client_app.Page(complete, said.append, asyncio.get_running_loop().create_future())
    page.form = page.web = "https://github.com/settings/apps/new"
    page.manifest = '{"name":"aw-x"}'
    state, back = page.state, client_app.BACK
    answered = [
        await page.routed(method, target)
        for method, target in (
            ("POST", page.page),
            ("GET", "/"),
            ("GET", f"{page.page}?x=1"),
            ("GET", page.page),
            ("GET", f"{back}?code=c"),
            ("GET", f"{back}?code=c&state=another"),
            ("GET", f"{back}?code=c&state={state}&state={state}"),
            ("GET", f"{back}?state={state}"),
            ("GET", f"{back}?code=c0de1&state={state}"),
            ("GET", f"{back}?code=c0de2&state={state}"),
            ("GET", "//[x/made"),
        )
    ]
    assert [answer.status for answer in answered] == [405, 404, 404, 200, 400, 400, 400, 400, 303, 409, 400]
    assert answered[8].location == install and page.done.result() == install
    assert f"state={state}" in answered[3].body and 'method="post"' in answered[3].body
    assert handed == [f"{state}:c0de1"] and page.refused == 3 and said == [client_app.OTHER]
    assert page.digest == _digest(state) and answered[10].body == client_app.shown(client_app.UNREAD)
    encoded = answered[8].encoded("https://github.com").decode()
    assert encoded.startswith("HTTP/1.1 303 See Other\r\n") and f"\r\nLocation: {install}\r\n" in encoded
    assert "form-action https://github.com;" in encoded and "Cache-Control: no-store" in encoded


async def _redirects(page: str, count: int) -> None:
    """count redirects to page's port of a state not its own, each read to its end."""
    port = urllib.parse.urlsplit(page).port
    for _ in range(count):
        reader, writer = await asyncio.open_connection(client_app.LOOPBACK, port)
        writer.write(f"GET {client_app.BACK}?code=c&state=another HTTP/1.1\r\n\r\n".encode())
        await writer.drain()
        await reader.read()
        writer.close()


@pytest.mark.anyio
async def test_the_client_s_port_taken_no_redirect_and_a_failed_complete_each_end_it_saying_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A port not free ends the client before the start is asked; a redirect that never comes ends it naming where an
    App made since is left; a complete that fails is answered to the browser and ends it, the refusals before it said
    once and counted. A connection that sends nothing within READ is answered as unread."""
    form = "https://github.com/settings/apps/new"
    started: list[tuple[str, int]] = []
    failed = github.Failed("GitHub refused the code its redirect brought (404)")

    async def start(digest: str, port: int) -> tuple[str, str]:
        started.append((digest, port))
        return form, "{}"

    async def complete(given: Secret) -> str:
        raise failed

    said: list[str] = []
    with socket.socket() as taken:
        taken.bind((client_app.LOOPBACK, 0))
        taken.listen()
        with pytest.raises(github.Failed, match="is not free"):
            await client_app.made(start, complete, said.append, port=taken.getsockname()[1])
    assert started == []
    with pytest.raises(github.Failed, match="did not come back within 0 minutes") as late:
        await client_app.made(start, complete, said.append, served=0.05)
    assert "left at https://github.com/settings/apps, to delete there" in str(late.value)
    monkeypatch.setattr(client_app, "READ", 0.05)
    said.clear()
    run = asyncio.ensure_future(client_app.made(start, complete, said.append))
    page = await asyncio.to_thread(_page, said)
    await _redirects(page, 3)
    reader, writer = await asyncio.open_connection(client_app.LOOPBACK, urllib.parse.urlsplit(page).port)
    idle = await asyncio.wait_for(reader.read(), 5)
    writer.close()
    action, _ = _form((await asyncio.to_thread(_get, page))[2])
    state = urllib.parse.parse_qs(urllib.parse.urlsplit(action).query)["state"][0]
    status, _, body = await asyncio.to_thread(_get, f"{page.rsplit('/', 1)[0]}{client_app.BACK}?code=c&state={state}")
    with pytest.raises(github.Failed) as ended:
        await run
    assert ended.value is failed and status == 502 and str(failed) in html.unescape(body)
    assert said.count(client_app.OTHER) == 1 and said[-1] == client_app.MORE.format(more=2)
    assert idle.startswith(b"HTTP/1.1 400 ") and idle.endswith(client_app.shown(client_app.UNREAD).encode())
    assert [port for _, port in started[1:]] == [urllib.parse.urlsplit(page).port]


def _redirected(said: list[str]) -> tuple[int, str]:
    """The owner's browser back from GitHub to the client's page with its state: what the page answers."""
    page = _page(said)
    action, _ = _form(_get(page)[2])
    state = urllib.parse.parse_qs(urllib.parse.urlsplit(action).query)["state"][0]
    status, _, body = _get(f"{page.rsplit('/', 1)[0]}{client_app.BACK}?code=c&state={state}")
    return status, html.unescape(body)


@pytest.mark.anyio
async def test_a_complete_that_raises_anything_else_is_said_by_its_kind_and_one_outlasting_the_page_awaited() -> None:
    """A complete that raises other than Failed is answered 502 and ends the client with a Failed of its kind alone,
    naming the App to delete; one still under way when the page's wait ends is awaited to its end, its install page
    answered and returned."""
    install = "https://github.com/apps/agent-warehouse-x/installations/new"

    async def start(digest: str, port: int) -> tuple[str, str]:
        return "https://github.com/settings/apps/new", "{}"

    def completing(raised: Exception | None) -> client_app.Complete:
        async def complete(given: Secret) -> str:
            if raised is not None:
                raise raised
            await asyncio.sleep(0.8)
            return install

        return complete

    outcomes = []
    for raised in (RuntimeError("the code c0de"), ConnectionResetError(), None):
        said: list[str] = []
        run = client_app.made(start, completing(raised), said.append, served=0.5)
        both = asyncio.gather(run, asyncio.to_thread(_redirected, said), return_exceptions=True)
        ended, browsed = await asyncio.wait_for(both, 10)
        outcomes.append((str(ended), browsed))
    for (ended, (status, body)), kind in zip(outcomes[:2], ("RuntimeError", "ConnectionResetError"), strict=True):
        assert ended == client_app.BROKEN.format(kind=kind, web="https://github.com") and status == 502
        assert ended in body and "c0de" not in ended
    assert outcomes[2] == (install, (303, client_app.shown(install)))


APPROVAL = "a" * 32
REFUSAL = "this device may not ask it"
STAND_IN = "the stand-in has nothing more to say"
WORD_MOST = 30
NAMED = "GitHub refused the code its redirect brought (404): delete the App GitHub made at {web}/settings/apps"
SKEWED = (
    "error: the controller ctl.example runs release 3.9.0, whose API is schema 9; this aw speaks schema 1: bring the"
    " two to one release"
)
APPROVAL_PAGE = f"https://ctl.example/approvals/{APPROVAL}"
KEPT_ID = "kept-app-id"  # a kept secret is masked wherever it is said: no digit of an address


class Served:
    """The controller stood in for the client's word app, in this process: credentials.app and credentials.app.complete
    each answered with a job of its own, run at its job.follow as a job of that kind on keys held to its grant, in a
    context under folder on a thread of its own, its events relayed and its end said as the job says it; the input
    channel opened, or unopened raised; input.put on it puts the complete's input, or raises unput before, or put_then
    after, the put; a replace waits for approval.read to give it where approves, and no approval is read elsewhere;
    refusing, a method answered as the controller refuses one; job.cancel ends the job followed cancelled. Each of a
    method's faults by its set: its first answer lost and its repeat spent (lost), an answer with no job (jobless), its
    follow met by a controller of another schema (skewed), interrupted by Ctrl-Cs (presses), lost before its end
    (unended) or run whole and then closed lost with no end of its own (endless). With most, each connection ends after
    that many calls. Every call kept in calls, by channel."""

    def __init__(
        self,
        folder: Path,
        keys: Keys,
        settings: github_manifest.Settings,
        refusing: str | None = None,
        approves: bool = False,
    ) -> None:
        self.folder, self.keys, self.refusing, self.approves = folder, keys, refusing, approves
        self.lost: set[str] = set()
        self.jobless: set[str] = set()
        self.skewed: set[str] = set()
        self.unended: set[str] = set()
        self.endless: set[str] = set()
        self.presses: dict[str, int] = {}
        self.pressing = 0
        self.spent: set[object] = set()
        self.ran: set[str] = set()
        self.cancels: list[str] = []
        self.unput: Exception | None = None
        self.put_then: BaseException | None = None
        self.unopened: Exception | None = None
        self.most: int | None = None
        self.connects = 0
        self.works: dict[str, Callable[[main.Context], Awaitable[str]]] = {
            names.MAKE_GITHUB_APP: github_manifest.Start(settings=settings),
            names.COMPLETE_GITHUB_APP: github_manifest.Complete(settings=settings),
        }
        self.hello = transport.Hello("3.1.0", 1, frozenset({follow.CANCEL}))
        self.calls: list[tuple[str, str, dict[str, object]]] = []
        self.answers: dict[int, object] = {}
        self.notices: list[dict[str, object]] = []
        self.started: dict[str, tuple[str, dict[str, object]]] = {}
        self.reads = 0

    def connect(self, controller: client_state.Controller, control_dir: Path) -> Served | Served.Bridge:
        self.connects += 1
        return self if self.most is None else Served.Bridge(self, self.most)

    class Bridge:
        """One connection of the bridge to served, ended after most calls or once closed, as a session that died while
        the person was at GitHub."""

        def __init__(self, served: Served, most: int) -> None:
            self.served, self.left = served, most

        @property
        def hello(self) -> transport.Hello:
            return self.served.hello

        def send(self, method: str, params: Mapping[str, object]) -> int:
            if self.left <= 0:
                raise transport.Lost("the session ended while the person was at GitHub")
            self.left -= 1
            return self.served.send(method, params)

        def answer(self, ident: int) -> object:
            return self.served.answer(ident)

        def call(self, method: str, params: Mapping[str, object]) -> object:
            return self.answer(self.send(method, params))

        def notice(self) -> dict[str, object]:
            return self.served.notice()

        def close(self) -> None:
            self.left = 0

        def end(self) -> None:
            self.left = 0

    def opened(self, controller: client_state.Controller, control_dir: Path) -> Served.Input:
        if self.unopened is not None:
            raise self.unopened
        return Served.Input(self)

    class Input:
        """The key holder's input channel: input.put alone, the complete's input put."""

        def __init__(self, served: Served) -> None:
            self.served = served

        def call(self, method: str, params: Mapping[str, object]) -> object:
            self.served.calls.append(("input", method, dict(params)))
            assert method == client_app.INPUT_PUT and params["name"] == github_manifest.HANDED
            assert params["job_id"] in self.served.started
            if self.served.unput is not None:
                raise self.served.unput
            self.served.keys.inputs[github_manifest.HANDED] = str(params["value"])
            if self.served.put_then is not None:
                raise self.served.put_then
            return {}

        def close(self) -> None:
            return None

    def send(self, method: str, params: Mapping[str, object]) -> int:
        self.calls.append(("bridge", method, dict(params)))
        self.answers[len(self.calls)] = self._answered(method, dict(params))
        return len(self.calls)

    def _answered(self, method: str, params: dict[str, object]) -> object:
        if method == self.refusing:
            return transport.Answered("role.refused", REFUSAL, {})
        if method == client_control.READ:
            assert self.approves, "no approval is read here"
            self.reads += 1
            return {"approval": APPROVAL, "state": "pending" if self.reads == 1 else "approved", "link": APPROVAL_PAGE}
        if method == names.MAKE_GITHUB_APP and params.get(github_manifest.REPLACE) and self.reads < 2:
            return transport.Answered(client_control.REQUIRED, "waits", {"approval": APPROVAL, "link": APPROVAL_PAGE})
        if method in self.works and params.get("request_id") in self.spent:
            return transport.Answered(client_control.REUSED, "this request was asked already", {})
        if method in self.jobless:
            return {"state": "running"}
        if method in self.works:
            job = f"{len(self.started) + 1:016x}"
            self.started[job] = (method, {name: each for name, each in params.items() if name != "request_id"})
            if method in self.lost:
                self.lost.discard(method)
                self.spent.add(params.get("request_id"))
                return transport.Lost("the connection ended once the start was asked")
            return {"id": job, "state": "running"}
        if method == follow.CANCEL:
            self.cancels.append(str(params["id"]))
            self.notices = [{"method": follow.ENDED, "params": {"id": params["id"], "state": "cancelled"}}]
            return {"sent": True}
        if method == follow.FOLLOW:
            job = str(params["id"])
            kind = self.started[job][0]
            if kind in self.skewed:
                return transport.Skewed(SKEWED)
            if job not in self.ran:
                self.ran.add(job)
                ran = self._ran(job)
                if kind in self.endless:
                    ended = {"method": follow.ENDED, "params": {"id": job, "state": "lost"}}
                    ran = [each for each in ran[:-1] if each["params"]["event"]["kind"] != "end"] + [ended]
                self.notices += ran[:-1] if kind in self.unended else ran
                self.pressing = self.presses.get(kind, 0)
            return {}
        raise AssertionError(method)

    def _ran(self, job: str) -> list[dict[str, object]]:
        method, arguments = self.started[job]
        self.keys.allowed = service.GRANTS[method]

        async def run() -> tuple[str, str]:
            async with _context(self.folder / job, self.keys, **arguments) as ctx:
                return await main._outcome(self.works[method](ctx))

        with concurrent.futures.ThreadPoolExecutor(1) as pool:
            outcome, why = pool.submit(asyncio.run, run()).result(60)
        ended = {"kind": "end", "machine": None, "text": why, "data": {"outcome": outcome}}
        events = [*_events(self.folder / job), ended]
        relayed = [
            {"method": follow.EVENT, "params": {"id": job, "seq": seq, "event": each}}
            for seq, each in enumerate(events, 1)
        ]
        return [*relayed, {"method": follow.ENDED, "params": {"id": job, "state": outcome}}]

    def answer(self, ident: int) -> object:
        answer = self.answers.pop(ident)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def call(self, method: str, params: Mapping[str, object]) -> object:
        return self.answer(self.send(method, params))

    def notice(self) -> dict[str, object]:
        if self.pressing:
            self.pressing -= 1
            raise KeyboardInterrupt
        if not self.notices:
            raise transport.Lost(STAND_IN)
        return self.notices.pop(0)

    def close(self) -> None:
        return None

    def end(self) -> None:
        return None


class Said(io.StringIO):
    """A run's standard error, each write kept in lines too, for the browser stood in to read as it comes."""

    def __init__(self) -> None:
        super().__init__()
        self.lines: list[str] = []

    def write(self, text: str) -> int:
        self.lines.append(text)
        return super().write(text)


def _app(served: Served, folder: Path, fake: Fake | None = None, **values: object) -> tuple[int, str, Said]:
    """`aw control app` asked at a client of the controller served stands in, on a clock each sleep advances, so that a
    wait fails at its bound and never hangs (review 639's L6), on a thread of its own joined for WORD_MOST seconds, so
    that a word that hangs fails its test (review 643's M2), and with the owner's browser where fake is given: its
    status, out and err."""
    out, err, now = io.StringIO(), Said(), [0.0]
    ended: list[int] = []
    raised: list[BaseException] = []

    def sleep(seconds: float) -> None:
        now[0] += seconds

    def word() -> None:
        try:
            ended.append(client_control.asked(
                controller, folder, values, connect=served.connect, opened=served.opened, out=out, err=err,
                sleep=sleep, clock=lambda: now[0],
            ))  # fmt: skip
        except BaseException as error:
            raised.append(error)

    controller = client_state.Controller("6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b", "ctl.example", "laptop1", folder)
    browser = _browsing(fake, err)[0] if fake is not None else None
    asking = threading.Thread(target=word, daemon=True)
    asking.start()
    asking.join(WORD_MOST)
    if raised:
        raise raised[0]
    assert ended, f"aw control app did not end within {WORD_MOST} s: {err.getvalue()}"
    if browser is not None:
        browser.join(30)
    return ended[0], out.getvalue(), err


async def _unserved(ctx: main.Context) -> Mapping[str, object]:
    """The fleet's settings of a GitHub no test reaches: for a start, which reads them and asks GitHub nothing."""
    return {"github_app_api_url": "https://ghe.example/api/v3", "tls_ca_file": "", "network_proxy": "none"}


def _browsing(fake: Fake, err: Said) -> tuple[threading.Thread, dict[str, object]]:
    """The owner's browser stood in on a thread of its own, from the page err says: what it saw, or what it raised."""
    seen: dict[str, object] = {}

    def browse() -> None:
        try:
            seen["browsed"] = _browser(err.lines, fake)
        except Exception as error:
            seen["raised"] = error

    browser = threading.Thread(target=browse, daemon=True)
    browser.start()
    return browser, seen


def test_aw_control_app_makes_the_app_through_the_controller_s_start_and_complete_and_the_owner_s_browser(
    tmp_path: Path, fake: Fake, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Card L46h: the client's word asks the start with its page's port and its state's digest, follows it to the
    manifest, serves the page the owner's browser makes the App from, asks the complete, hands it GitHub's redirect on
    the key holder's input channel alone and follows it to its end, the App's ID and key kept in the key holder and its
    sentence said. No approval is asked, and neither the state nor the code is said or sent in any argument. The
    page listens on this computer's loopback alone (review 639's L1)."""
    keys = Keys({}, names.MAKE_GITHUB_APP)
    served = Served(tmp_path, keys, _settings(fake))
    hosts: list[object] = []
    serving = asyncio.start_server

    async def bound(*args: object, **kwargs: object) -> asyncio.Server:
        hosts.append(args[1])
        return await serving(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(asyncio, "start_server", bound)
    out, err = io.StringIO(), Said()
    controller = client_state.Controller("6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b", "ctl.example", "laptop1", tmp_path)
    browser, seen = _browsing(fake, err)
    status = client_control.asked(
        controller, tmp_path, {"word": "app"}, connect=served.connect, opened=served.opened, out=out, err=err
    )
    browser.join(30)
    _, state, back, location = cast("tuple[dict[str, object], str, str, str]", seen["browsed"])
    install = f"{fake.base}/apps/agent-warehouse-fake/installations/new"
    assert (status, location) == (EXITS["done"], install), err.getvalue()
    assert out.getvalue().startswith("the GitHub App agent-warehouse-fake is made") and install in out.getvalue()
    assert keys.kept == {
        store.GITHUB_APP_STARTED: store.SPENT,
        store.GITHUB_APP_KEY: fake.key,
        store.GITHUB_APP_ID: APP,
    }
    asked = [(channel, method) for channel, method, _ in served.calls]
    assert asked == [
        ("bridge", names.MAKE_GITHUB_APP),
        ("bridge", follow.FOLLOW),
        ("bridge", names.COMPLETE_GITHUB_APP),
        ("input", client_app.INPUT_PUT),
        ("bridge", follow.FOLLOW),
    ]
    started, complete = served.calls[0][2], served.calls[2][2]
    port = urllib.parse.urlsplit(back).port
    assert {**started, "request_id": ""} == {
        github_manifest.DIGEST: _digest(state),
        github_manifest.PORT: port,
        github_manifest.REPLACE: False,
        "request_id": "",
    }
    assert list(complete) == ["request_id"] and complete["request_id"] != started["request_id"]
    assert all(re.fullmatch("[0-9a-f]{32}", str(each["request_id"])) for each in (started, complete))
    assert served.calls[3][2]["value"] == f"{state}:{CODE}" and served.reads == 0
    said = (
        out.getvalue()
        + err.getvalue()
        + json.dumps([params for _, method, params in served.calls if method != "input.put"])
    )
    assert state not in said and CODE not in said and hosts == ["127.0.0.1"]


def test_aw_control_app_replace_waits_for_its_approval_then_puts_a_new_app_over_the_kept_one(
    tmp_path: Path, fake: Fake
) -> None:
    """Card L46h: --replace asks the start to replace the App kept, which waits for a secret's approval: the client
    says the approval and its page, reads it until a person gives it and asks the start again with its request_id;
    the complete then puts the new App's key and ID over the kept ones."""
    keys = Keys({store.GITHUB_APP_ID: KEPT_ID, store.GITHUB_APP_KEY: "the kept key"}, names.MAKE_GITHUB_APP)
    served = Served(tmp_path, keys, _settings(fake), approves=True)
    out, err = io.StringIO(), Said()
    controller = client_state.Controller("6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b", "ctl.example", "laptop1", tmp_path)
    browser, seen = _browsing(fake, err)
    values = {"word": "app", "replace": True}
    status = client_control.asked(
        controller, tmp_path, values, connect=served.connect, opened=served.opened, out=out, err=err,
        sleep=lambda _: None,
    )  # fmt: skip
    browser.join(30)
    assert status == EXITS["done"] and "browsed" in seen, err.getvalue()
    assert keys.kept[store.GITHUB_APP_ID] == APP and keys.kept[store.GITHUB_APP_KEY] == fake.key
    asked = [method for _, method, _ in served.calls]
    assert asked == [
        names.MAKE_GITHUB_APP,
        client_control.READ,
        client_control.READ,
        names.MAKE_GITHUB_APP,
        follow.FOLLOW,
        names.COMPLETE_GITHUB_APP,
        client_app.INPUT_PUT,
        follow.FOLLOW,
    ]
    first, again = served.calls[0][2], served.calls[3][2]
    assert first == again and first[github_manifest.REPLACE] is True
    linked = client_control.LINKED.format(approval=APPROVAL, controller=controller.controller, link=APPROVAL_PAGE)
    assert err.getvalue().splitlines()[0] == linked


def test_aw_control_app_s_refusals_say_one_line_and_serve_no_page_past_a_start_that_fails(tmp_path: Path) -> None:
    """--replace without app, or beside another word, is refused with nothing asked; a start the controller refuses is
    said in its words; a start whose job fails, an App kept and no replace asked, or fails after saying its manifest,
    ends the word in the job's own sentence before any page is said. No GitHub is reached, and none runs."""
    nothing = Served(tmp_path / "none", Keys({}), _unserved)
    for values in ({"replace": True}, {"word": "unlock", "replace": True}):
        status, out, err = _app(nothing, tmp_path, **values)
        assert (status, out, err.getvalue(), nothing.calls) == (
            EXITS["refused"],
            "",
            client_app.REPLACE_ALONE + "\n",
            [],
        )
    refusing = Served(tmp_path / "refused", Keys({}), _unserved, refusing=names.MAKE_GITHUB_APP)
    status, out, err = _app(refusing, tmp_path, word="app")
    said = client_control.REFUSED.format(
        controller="6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b", message="this device may not ask it"
    )
    assert (status, out, err.getvalue().splitlines()) == (EXITS["refused"], "", [said])
    kept = Served(tmp_path / "kept", Keys({store.GITHUB_APP_ID: KEPT_ID}, names.MAKE_GITHUB_APP), _unserved)
    status, out, err = _app(kept, tmp_path, word="app")
    why = client_app.ENDED.format(
        job="0000000000000001", method=names.MAKE_GITHUB_APP, state="failed", why=github_manifest.KEPT
    )
    assert (status, out, err.getvalue()) == (EXITS["failed"], "", f"error: {why}\n")
    assert [method for _, method, _ in kept.calls] == [names.MAKE_GITHUB_APP, follow.FOLLOW]
    late = Served(tmp_path / "late", Keys({}, names.MAKE_GITHUB_APP), _unserved)
    real = late.works[names.MAKE_GITHUB_APP]

    async def failing(ctx: main.Context) -> str:
        await real(ctx)
        raise github.Failed("the start's record was not kept")

    late.works[names.MAKE_GITHUB_APP] = failing
    status, out, err = _app(late, tmp_path, word="app")
    why = client_app.ENDED.format(
        job="0000000000000001", method=names.MAKE_GITHUB_APP, state="failed", why="the start's record was not kept"
    )
    assert (status, out, err.getvalue()) == (EXITS["failed"], "", f"error: {why}\n")


def test_a_ctrl_c_while_the_complete_is_asked_stops_the_word_saying_what_is_left_and_keeps_no_app(
    tmp_path: Path, fake: Fake, caplog: pytest.LogCaptureFixture
) -> None:
    """A Ctrl-C that lands while the complete is handed its input, in the page's own connection, ends the word as
    cancelled once the page is closed, saying that no App of this run's is completed and one made at GitHub is left
    there: nothing more is asked, the key holder keeps nothing but the spent start, the page's port is closed, and
    no task the Ctrl-C ended is logged."""
    keys = Keys({}, names.MAKE_GITHUB_APP)
    served = Served(tmp_path, keys, _settings(fake))

    def interrupted(controller: client_state.Controller, control_dir: Path) -> Served.Input:
        raise KeyboardInterrupt

    out, err = io.StringIO(), Said()
    controller = client_state.Controller("6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b", "ctl.example", "laptop1", tmp_path)
    browser, _ = _browsing(fake, err)
    status = client_control.asked(
        controller, tmp_path, {"word": "app"}, connect=served.connect, opened=interrupted, out=out, err=err
    )
    browser.join(30)
    assert (status, out.getvalue(), err.getvalue().splitlines()[-1]) == (EXITS["cancelled"], "", client_app.STOPPED)
    assert [method for _, method, _ in served.calls][-1] == names.COMPLETE_GITHUB_APP
    assert store.GITHUB_APP_ID not in keys.kept and not browser.is_alive()
    page = next(word for line in err.lines for word in line.split() if word.startswith("http://"))
    with pytest.raises(ConnectionRefusedError):
        socket.create_connection((client_app.LOOPBACK, urllib.parse.urlsplit(page).port), timeout=5).close()
    gc.collect()
    assert [record.getMessage() for record in caplog.records if record.name == "asyncio"] == []


def test_a_ctrl_c_in_either_follow_or_a_job_ended_cancelled_exits_cancelled_saying_what_is_left(
    tmp_path: Path, fake: Fake
) -> None:
    """Review 639's M1: a Ctrl-C in the start's follow, pressed once (its job cancelled) or twice (no longer
    followed), ends the word as cancelled saying STOPPED, its made task never run again (the hang the builder found,
    failed by _app's bound); from the complete's input put on, the complete may keep the App all the same, and the
    word says so with the App to delete where it did not and the command that says which (AGAIN): pressed in the
    complete's follow, here once the complete kept it, as one converted under its shield does, or as the put's answer
    is read (review 643's U2)."""
    ended = []
    cases = (
        (names.MAKE_GITHUB_APP, 1, None),
        (names.MAKE_GITHUB_APP, 2, None),
        (names.COMPLETE_GITHUB_APP, 1, None),
        (names.COMPLETE_GITHUB_APP, 0, KeyboardInterrupt()),
    )
    for kind, presses, put_then in cases:
        keys = Keys({}, names.MAKE_GITHUB_APP)
        served = Served(tmp_path / f"{kind}-{presses}", keys, _settings(fake))
        served.presses[kind], served.put_then = presses, put_then
        complete = kind == names.COMPLETE_GITHUB_APP
        status, out, err = _app(served, tmp_path, fake if complete else None, word="app")
        lines = err.getvalue().splitlines()
        said = tuple(lines[-2:] if complete else lines[-1:])
        ended.append((status, out, said, len(served.cancels), store.GITHUB_APP_ID in keys.kept))
    stopped, handed = client_app.STOPPED, client_app.HANDED_STOPPED.format(web=fake.base)
    assert ended == [
        (EXITS["cancelled"], "", (stopped,), 1, False),
        (EXITS["cancelled"], "", (stopped,), 1, False),
        (EXITS["cancelled"], "", (handed, client_app.again()), 1, True),
        (EXITS["cancelled"], "", (handed, client_app.again()), 0, False),
    ]


def test_aw_control_app_asks_the_complete_on_a_session_of_its_own_after_the_person_was_at_github(
    tmp_path: Path, fake: Fake
) -> None:
    """Review 639's M2: the start's session is closed once the start is asked, so the complete, asked after the person
    was at GitHub for as long as it took, connects afresh: here each connection ends after its first call, as one that
    died meanwhile, and the App is made all the same, on four connections (the start, its follow, the complete and
    its follow)."""
    keys = Keys({}, names.MAKE_GITHUB_APP)
    served = Served(tmp_path, keys, _settings(fake))
    served.most = 1
    status, out, err = _app(served, tmp_path, fake, word="app")
    assert (status, served.connects) == (EXITS["done"], 4), err.getvalue()
    assert keys.kept[store.GITHUB_APP_ID] == APP and out.startswith("the GitHub App agent-warehouse-fake is made")


def test_aw_control_app_s_failures_after_github_made_the_app_each_name_it_and_none_before_names_one(
    tmp_path: Path, fake: Fake
) -> None:
    """Review 639's M3 and L2, review 643's M1, L1 and L2: once GitHub made the App, every failure of the client's
    own, and every end of the complete's job whose own words do not, names it at <web>/settings/apps: kept by the
    controller nowhere where the complete was refused, answered with no job or never handed its input, and otherwise
    not known here, AGAIN then said. The start's failures of the client's own say no App is made, its answer lost
    and its repeat spent saying it in START_LOST, and a controller of another schema is said once as it is. The fake
    GitHub converts its one code once, so the complete unended keeps the App and the endless one is refused at GitHub,
    unseen by the word. A complete's end that names the App itself is said in its own words alone."""
    web, complete, start = fake.base, names.COMPLETE_GITHUB_APP, names.MAKE_GITHUB_APP
    unkept, unknown = client_app.UNKEPT.format(web=web), client_app.UNKNOWN.format(web=web)

    def ran(name: str, change: Callable[[Served], None], browsed: bool = True) -> tuple[int, str, bool, bool]:
        keys = Keys({}, start, unread=frozenset({store.GITHUB_APP_STARTED}) if name == "unread" else frozenset())
        served = Served(tmp_path / name, keys, _settings(fake))
        change(served)
        status, _, err = _app(served, tmp_path, fake if browsed else None, word="app")
        lines = err.getvalue().splitlines()
        failed = [line for line in lines if line.startswith("error: ")][-1]
        return status, failed, lines[-1] == client_app.again(), store.GITHUB_APP_ID in keys.kept

    def unsaying(served: Served) -> None:
        async def said_nothing(ctx: main.Context) -> str:
            return "succeeded"

        served.works[complete] = said_nothing

    def naming(served: Served) -> None:
        async def refused_at_github(ctx: main.Context) -> str:
            raise github.Failed(NAMED.format(web=web))

        served.works[complete] = refused_at_github

    cases = {
        "refused": (lambda served: setattr(served, "refusing", complete), True),
        "jobless": (lambda served: served.jobless.add(complete), True),
        "unopened": (lambda served: setattr(served, "unopened", transport.Lost("the relay ended")), True),
        "unput": (lambda served: setattr(served, "unput", transport.Answered("arguments", "arguments", {})), True),
        "unput-lost": (lambda served: setattr(served, "unput", transport.Lost("the relay ended")), True),
        "put-lost": (lambda served: setattr(served, "put_then", transport.Lost("the relay ended")), True),
        "unended": (lambda served: served.unended.add(complete), True),
        "endless": (lambda served: served.endless.add(complete), True),
        "unread": (lambda served: None, True),
        "skewed-complete": (lambda served: served.skewed.add(complete), True),
        "unsaid": (unsaying, True),
        "named": (naming, True),
        "start-lost": (lambda served: served.lost.add(start), False),
        "start-jobless": (lambda served: served.jobless.add(start), False),
        "skewed": (lambda served: served.skewed.add(start), False),
    }
    said = {name: ran(name, change, browsed) for name, (change, browsed) in cases.items()}
    made, failed = "0000000000000002", EXITS["failed"]
    lost = client_app.UNCONFIRMED.format(why="the relay ended") + unknown
    assert said == {
        "refused": (
            failed,
            "error: " + client_app.REFUSED.format(method=complete, message=REFUSAL) + unkept,
            False,
            False,
        ),
        "jobless": (failed, "error: " + client_app.JOBLESS.format(method=complete) + unkept, False, False),
        "unopened": (failed, "error: " + client_app.UNHANDED.format(why="the relay ended", web=web), False, False),
        "unput": (failed, "error: " + client_app.UNHANDED.format(why="arguments", web=web), False, False),
        "unput-lost": (failed, "error: " + lost, True, False),
        "put-lost": (failed, "error: " + lost, True, False),
        "unended": (
            failed,
            "error: " + client_app.UNFOLLOWED.format(job=made, method=complete, why=STAND_IN) + unknown,
            True,
            True,
        ),
        "endless": (
            failed,
            "error: "
            + client_app.ENDED.format(job=made, method=complete, state="lost", why="it said no more")
            + unknown,
            True,
            False,
        ),
        "unread": (
            failed,
            "error: "
            + client_app.ENDED.format(job=made, method=complete, state="failed", why="Refused: internal")
            + unknown,
            True,
            False,
        ),
        "unsaid": (failed, "error: " + client_app.UNSAID.format(job=made, method=complete) + unknown, True, False),
        "skewed-complete": (failed, SKEWED + unknown, True, False),
        "named": (
            failed,
            "error: " + client_app.ENDED.format(job=made, method=complete, state="failed", why=NAMED.format(web=web)),
            False,
            False,
        ),
        "start-lost": (failed, "error: " + client_app.START_LOST.format(method=start), False, False),
        "start-jobless": (
            failed,
            "error: " + client_app.JOBLESS.format(method=start) + client_app.UNMADE,
            False,
            False,
        ),
        "skewed": (failed, SKEWED + client_app.UNMADE, False, False),
    }
