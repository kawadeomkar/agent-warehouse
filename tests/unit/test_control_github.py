"""The kind credentials.renew, lib/claude_vm/control/job/github.py (docs/architecture/engine/11-control.md §16.11).

The owner's GitHub login is gh's hosts.yml alone, kept in the key holder's store (X34). A renewal writes it into the
job's private folder, runs gh there with nothing of the job's environment, and puts back the login, the token and the
expiry gh recorded only where gh auth token exits 0, before it delivers the token to each running machine by layer 2's
github-auth step in the same job, since a refresh ends the delivered token at once. A refusal of the spent refresh token
puts nothing back of what gh left, keeps the refused login's digest, and every later renewal says to sign in again
without presenting it. A machine is offered the token under the method auto, never where its github_auth is off, and one
the delivery missed is offered it at the next run. A run with nothing to refresh and no machine to give it to writes
nothing and delivers nothing. The first sign-in is gh's device flow on the controller, its code and page the events of
an observed sign-in, and it ends once its login is kept. A check, github_check.py (card L8, Credentials' Test), asks
GitHub alone whether it still takes the login, and renews and delivers nothing.

gh is tests/molecule/fake_gh.sh, answering as GitHub did in X34 from a folder that stands for GitHub, with a clock the
test owns; the machines are F30's stand-ins (tests/unit/aw_machine.py), reached through B3's runner; the key holder is
stood in, held to the kind's grant and each name's rule.

The kind github.repos, lib/claude_vm/control/job/github_repos.py (card B7), lists the fleet's account's repositories
for the New VM form, by name alone: GitHub is stood in in process, answering by token, the key holder by the kind's
grant; its start's hour rule runs on the scheduler's clock over a store of the test's own.
"""

from __future__ import annotations

import asyncio
import dataclasses
import functools
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator, Mapping, Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import hypothesis
import pytest
from aw_machine import Machine, filed, machine, says, ssh_stand_in, target
from harness import REPO
from hypothesis import strategies as st

from claude_vm.control import layer, names
from claude_vm.control.job import github, github_app, github_check, github_repos, main, reach, units
from claude_vm.control.keys import service, store
from claude_vm.control.service import api, jobs, schedule, signins
from claude_vm.control.service import main as service_main
from claude_vm.control.service import store as service_store
from claude_vm.fleet import paths
from claude_vm.guest.layer2 import github as layer2
from claude_vm.guest.layer2 import step
from claude_vm.runs import job as runs
from claude_vm.secret import MARK, Secret
from claude_vm.vendors.github import Account, Denied, GitHubError, Listing, Repository

FAKE = REPO / "tests" / "molecule" / "fake_gh.sh"
JOB = "0123456789abcdef"
UNIT = names.JOB_UNIT.replace("@", "@0-4242-990")
START = 1_800_000_000
LIFE = 28800
CODE = "FAKE-C0DE"
GITHUB_WORDS = "remote: Invalid username or token. Password authentication is not supported for Git operations."
REFUSAL = "the token for github.com has expired; please run 'gh auth login' to re-authenticate"
OWN = "gho_persons0own0token0000000000000000000"


class GitHub:
    """The folder that stands for GitHub, its clock the test's: tokens told live from github.json as the fake tells
    them, and gh by its path for the controller, each call and its environment recorded, a file a call."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        folder.mkdir()
        self.gh = folder / "bin" / "gh"
        self.gh.parent.mkdir()
        self.gh.write_text(
            "#!/bin/sh\n"
            f'printf "%s\\n" "$*" >> "{folder}/gh.log"\n'
            f'env > "{folder}/gh.env.$(wc -l < "{folder}/gh.log" | tr -d " ")"\n'
            f'FAKE_GITHUB="{folder}" FAKE_GH_PYTHON="{sys.executable}" exec /bin/sh "{FAKE}" "$@"\n'
        )
        self.gh.chmod(0o755)
        self.at(START)

    def at(self, now: float) -> None:
        (self.folder / "now").write_text(str(now))

    def now(self) -> float:
        return float((self.folder / "now").read_text())

    def live(self, token: str) -> bool:
        held = json.loads((self.folder / "github.json").read_text())["access"].get(token)
        return held is not None and not held["ended"] and self.now() < held["issued"] + LIFE

    def calls(self) -> list[str]:
        log = self.folder / "gh.log"
        return log.read_text().splitlines() if log.exists() else []

    def environments(self) -> list[dict[str, str]]:
        def read(path: Path) -> dict[str, str]:
            return dict(line.split("=", 1) for line in path.read_text().splitlines() if "=" in line)

        return [read(self.folder / f"gh.env.{call}") for call in range(1, len(self.calls()) + 1)]

    def run(self, home: Path, *words: str, program: Path | None = None) -> subprocess.CompletedProcess[str]:
        """gh (or the fake's git) run as a machine whose home is home, its config in home/.config/gh."""
        env = {"HOME": str(home), "PATH": os.environ["PATH"], "FAKE_GITHUB": str(self.folder)}
        env["FAKE_GH_PYTHON"] = sys.executable
        argv = ["/bin/sh", str(program or FAKE), *words]
        return subprocess.run(argv, env=env, capture_output=True, text=True, check=False, timeout=30)


class Keys:
    """The key holder, stood in: secret.get and secret.put on a dict, held to the renewal's grant and each name's rule
    as the key holder holds them; a put of the login waits on gate where one is set."""

    def __init__(self, kept: Mapping[str, str] | None = None) -> None:
        self.kept = dict(kept or {})
        self.versions = dict.fromkeys(self.kept, 1)
        self.puts: list[str] = []
        self.gate: asyncio.Event | None = None
        self.waiting = False
        self.allowed = service.GRANTS[names.RENEW_GITHUB]

    async def ask(self, method: str, params: Mapping[str, object]) -> Mapping[str, object]:
        name, value = params["name"], params.get("value")
        assert isinstance(name, str)
        if method == "secret.get":
            if name not in self.allowed.get:
                raise api.Refused("grant.refused")
            if name not in self.kept:
                raise api.Refused("secret.unset")
            return {"value": self.kept[name], "version": self.versions[name]}
        assert method == "secret.put" and isinstance(value, str)
        if name not in self.allowed.put:
            raise api.Refused("grant.refused")
        if not store.rule(name).allows(value):
            raise api.Refused("secret.value")
        if self.gate is not None and name == store.GITHUB_LOGIN:
            self.waiting = True
            await self.gate.wait()
        self.puts.append(name)
        self.kept[name] = value
        self.versions[name] = self.versions.get(name, 0) + 1
        return {"version": self.versions[name]}

    async def aclose(self) -> None:
        return None


@asynccontextmanager
async def _context(
    tmp_path: Path,
    keys: Keys,
    ran: list[main.Job] | None = None,
    agents: Sequence[str] = (),
    signed: Sequence[str] = (),
    **arguments: object,
) -> AsyncIterator[main.Context]:
    """The context a renewal's work is handed in its unit: the job of JOB, its events in its folder, its runtime
    directory, its home (private), keys for its redeemed grant, and the fleet's facts the service hands it, agents the
    machines an agent made and signed those a person signed in; the job added to ran where given."""
    state, runtime, home = tmp_path / "jobs", tmp_path / "run", tmp_path / "private"
    (state / JOB).mkdir(parents=True, exist_ok=True)
    runtime.mkdir(exist_ok=True)
    home.mkdir(mode=0o700, exist_ok=True)
    here, there = socket.socketpair()
    with here, there:
        job = main.Job(here, UNIT, invocation="0f" * 16, runtime=runtime, home=str(home))
        if ran is not None:
            ran.append(job)
        folder = os.open(state / JOB, os.O_RDONLY | os.O_DIRECTORY)
        job.id, job.method, job.arguments, job.folder = JOB, names.RENEW_GITHUB, arguments, folder
        job.inputs = {github.FACTS: github.Facts((), tuple(agents), tuple(signed)).said()}
        job.events = main.Events.opened(folder)
        job.keys = keys  # type: ignore[assignment]
        job.stopped = asyncio.get_running_loop().create_future()
        try:
            yield main.Context(job)
        finally:
            job.events.close()
            os.close(folder)


def _events(tmp_path: Path) -> list[dict[str, object]]:
    return [json.loads(line) for line in (tmp_path / "jobs" / JOB / jobs.EVENTS).read_text().splitlines()]


@pytest.fixture
def hub(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> GitHub:
    return stood_in(tmp_path, monkeypatch)


def stood_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> GitHub:
    """GitHub stood in, and gh's folders made in the job's home with the fake's device flow approving at once (its
    default waits two seconds)."""
    made = github._home

    def home(folder: Path) -> Path:
        gh = made(folder)
        (gh / github.CONFIG / "fake-approve-after").write_text("0")
        return gh

    monkeypatch.setattr(github, "_home", home)
    return GitHub(tmp_path / "github")


@pytest.fixture
def run_job(home: Path) -> Iterator[runs.Job]:
    """A base run of this process's own, which the stand-in machines' steps report to; dropped after the test."""
    made = runs.create(
        paths.jobs_dir(paths.home(REPO)), "deploy", "deploy alpha", None, ["alpha"], {"kind": "terminal"}, True
    )
    yield made
    runs.drop(made)


@pytest.fixture
def alpha(tmp_path: Path, hub: GitHub, engine_guard) -> Machine:
    """A running machine, alpha, its gh the fake answering from hub, reached through the stand-in ssh."""
    root = tmp_path / "machines"
    made = machine(root, "alpha", gh={"fake-github": str(hub.folder)})
    filed(made)
    engine_guard.first_on_path(ssh_stand_in(root, [made]))
    return made


def _machine(run_job: runs.Job, made: Machine, **over: object) -> step.Context:
    settings = {"github_auth": True, "github_auth_method": "auto", "github_login_scopes": (), "vm_name": made.name}
    settings.update(over)
    return step.Context(run_job, target(made), made.identity, settings, dict(os.environ), threading.Event())


def _held(made: Machine) -> str:
    return (made.home / ".config" / "gh" / "fake-token").read_text().strip()


async def _signed_in(tmp_path: Path, hub: GitHub, keys: Keys, reached: list[step.Context]) -> None:
    """The first sign-in, the device flow approved at once: a renewal with signin, the fleet's scopes [workflow]."""
    fleet = github.Renew(opted=_opted(False), auth=_opted(True), scopes=_scopes(("workflow",)))
    work = dataclasses.replace(fleet, gh=str(hub.gh), machines=_given(reached))
    async with _context(tmp_path, keys, signin=True) as ctx:
        assert await work(ctx) == "succeeded"


def _given(reached: list[step.Context]) -> github.Machines:
    """The renewal's running machines stood in, each reached as given wherever it is asked."""

    def reach(each: step.Context) -> Callable[[], Awaitable[step.Context]]:
        async def reaching() -> step.Context:
            return each

        return reaching

    async def machines(ctx: main.Context) -> list[github.Running]:
        named = [str(getattr(each, "settings", {}).get("vm_name", each.machine)) for each in reached]
        return [github.Running(name, each.machine, reach(each)) for name, each in zip(named, reached, strict=True)]

    return machines


def _opted(on: bool) -> github.Opted:
    async def opted(ctx: main.Context) -> bool:
        return on

    return opted


def _scopes(asked: Sequence[str]) -> github.Scopes:
    async def scopes(ctx: main.Context) -> Sequence[str]:
        return asked

    return scopes


def _kept(keys: Keys, name: str, value: str) -> None:
    keys.kept[name], keys.versions[name] = value, keys.versions.get(name, 0) + 1


def _delivered(said: list[dict[str, object]]) -> list[tuple[object, object]]:
    return [(event["machine"], event["data"]["outcome"]) for event in said if event["kind"] == "github.delivered"]


def _field(login: str, name: str) -> str:
    return next(line.split(": ", 1)[1] for line in login.splitlines() if line.strip().startswith(f"{name}: "))


def _stamp(at: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(at)) + ".000000000Z"


def test_the_fake_answers_as_github_did_in_x34(tmp_path: Path, hub: GitHub) -> None:
    """X34's item 5, in its order: an expiring login anchored to the flow's start; a read with nothing due changes
    nothing; a refresh rotates both tokens, anchors its expiry to the request's start and ends the old access token at
    once, which then says Bad credentials, git exiting 128, gh's status state error and exit 0; nothing refreshed on a
    401; a spent refresh token refused, exit 1, the credential deleted, the chain's newer token and another login
    working; a token past its eight hours answering as one a refresh ended."""
    controller, other, copy, seen = tmp_path / "ctl", tmp_path / "other", tmp_path / "copy", tmp_path / "seen"
    for home in (controller, other, seen):
        (home / ".config" / "gh").mkdir(parents=True)
        (home / ".config" / "gh" / "fake-approve-after").write_text("0")
    flow = ("auth", "login", "--hostname", "github.com", "--git-protocol", "https", "--web", "--skip-ssh-key")
    assert hub.run(controller, *flow, "--expiring").returncode == 0
    hub.at(START + 90)
    assert hub.run(other, *flow, "--expiring").returncode == 0
    hosts = controller / ".config" / "gh" / "hosts.yml"
    first = hosts.read_text()
    assert github.expiry(first) == _stamp(START + LIFE)

    def token(home: Path) -> str:
        said = hub.run(home, "auth", "token", "--hostname", "github.com")
        assert said.returncode == 0, said.stderr
        return said.stdout.strip()

    a = token(controller)
    assert hosts.read_text() == first
    shutil.copytree(controller, copy)
    hosts.write_text(first.replace(github.expiry(first), _stamp(START - 60)))
    hub.at(START + 120)
    b = token(controller)
    second = hosts.read_text()
    assert b != a and github.expiry(second) == _stamp(START + 120 + LIFE)
    assert _field(second, "refresh_token") != _field(first, "refresh_token")
    assert (hub.live(a), hub.live(b)) == (False, True)
    (seen / ".config" / "gh" / "fake-token").write_text(a + "\n")
    api_user = hub.run(seen, "api", "user")
    assert (api_user.returncode, api_user.stderr.strip()) == (1, "gh: Bad credentials (HTTP 401)")
    git = seen / "git"
    git.symlink_to(FAKE)
    pushed = hub.run(seen, "ls-remote", "https://github.com/x/y.git", program=git)
    assert pushed.returncode == 128 and pushed.stderr.splitlines()[0] == GITHUB_WORDS
    status = hub.run(seen, "auth", "status", "--hostname", "github.com", "--json", "hosts")
    assert status.returncode == 0 and '"state":"error","error":"HTTP 401: Bad credentials' in status.stdout
    assert token(copy) == a and (copy / ".config" / "gh" / "hosts.yml").read_text() == first
    copied = copy / ".config" / "gh" / "hosts.yml"
    copied.write_text(first.replace(github.expiry(first), _stamp(START - 60)))
    replayed = hub.run(copy, "auth", "token", "--hostname", "github.com")
    assert (replayed.returncode, replayed.stdout, replayed.stderr.strip()) == (1, "", REFUSAL)
    assert "        molecule: {}\n" in copied.read_text() and not github.credential(copied.read_text())
    assert hub.live(b) and hub.live(token(other))
    (seen / ".config" / "gh" / "fake-token").write_text(b + "\n")
    hub.at(START + 120 + LIFE)
    assert not hub.live(b)
    assert hub.run(seen, "api", "user").stderr.strip() == "gh: Bad credentials (HTTP 401)"
    assert hub.run(seen, "ls-remote", "https://github.com/x/y.git", program=git).returncode == 128


@pytest.mark.anyio
async def test_the_row_refreshes_and_delivers_before_the_delivered_token_dies(
    tmp_path: Path, hub: GitHub, alpha: Machine, run_job: runs.Job
) -> None:
    """The first sign-in shows the code and GitHub's page, keeps the login, the token and its expiry, and delivers it;
    then the row's runs, every PERIOD seconds, refresh within gh's ten minutes before the recorded expiry and deliver
    in the same job, so the machine's token never dies, each delivery's base run registered with the job, and both
    refresh tokens struck from what the refreshing job says; gh, the sign-in's included, ran with its config and state
    in the job's private home, its state writable, no telemetry and nothing of the job's environment, and left nothing
    there; the sign-in asked the scope a brokered login takes and the fleet's."""
    keys, reached = Keys(), [_machine(run_job, alpha)]
    os.environ["L28_JOB_ONLY"] = "kept from gh"
    try:
        await _signed_in(tmp_path, hub, keys, reached)
    finally:
        del os.environ["L28_JOB_ONLY"]
    said = _events(tmp_path)
    waiting = [event for event in said if event["kind"] == "signin" and event["data"]["state"] == "waiting"]
    assert [(event["machine"], event["data"]["code"], event["data"]["page"]) for event in waiting] == [
        ("controller", CODE, "https://github.com/login/device")
    ]
    first = _held(alpha)
    assert hub.live(first) and keys.kept[store.GITHUB_ACCESS] == first
    assert keys.puts == [store.GITHUB_LOGIN, store.GITHUB_ACCESS, store.GITHUB_EXPIRES, store.GITHUB_DELIVERED]
    expires, login = keys.kept[store.GITHUB_EXPIRES], keys.kept[store.GITHUB_LOGIN]
    assert expires == github.expiry(login)
    assert hub.calls()[0].endswith(" --expiring --insecure-storage --scopes read:public_key,workflow")
    runtime = str(tmp_path / "private")
    for given in hub.environments():
        assert {name: given.get(name) for name in ("HOME", "GH_CONFIG_DIR", "GH_TELEMETRY")} == {
            "HOME": runtime,
            "GH_CONFIG_DIR": f"{runtime}/.config/gh",
            "GH_TELEMETRY": "false",
        }
        assert "L28_JOB_ONLY" not in given and not any(name.startswith("XDG_") for name in given)
    assert len(hub.environments()) == 2
    assert github.PERIOD <= github.LEEWAY < github.PERIOD * 6
    work = github.Renew(opted=_opted(False), gh=str(hub.gh), machines=_given(reached))
    due, ends = START, START + LIFE
    deliveries: list[str] = []
    ran: list[main.Job] = []
    while due < ends + github.PERIOD:
        if due >= ends - 3 * github.LEEWAY:
            hub.at(due)
            logins = keys.puts.count(store.GITHUB_LOGIN)
            async with _context(tmp_path, keys, ran) as ctx:
                assert await work(ctx) == "succeeded"
            if keys.puts.count(store.GITHUB_LOGIN) > logins:
                refreshes = [_field(each, "refresh_token") for each in (login, keys.kept[store.GITHUB_LOGIN])]
                assert main._said(" ".join(refreshes), ran[-1].events.secrets) == f"{MARK} {MARK}"
            deliveries.append(_held(alpha))
            for moment in (due, due + github.PERIOD - 1):
                hub.at(moment)
                assert hub.live(_held(alpha)), (due, moment)
        due = schedule.next_due(due, github.PERIOD, due) or due
    assert len(set(deliveries)) == 2 and deliveries[0] == first
    assert keys.puts.count(store.GITHUB_LOGIN) == 2 and keys.kept[store.GITHUB_EXPIRES] > expires
    delivered = _delivered(_events(tmp_path))
    assert delivered == [(alpha.identity, "took")] * 2
    assert [run for job in ran for run in job.runs] == [run_job] * (len(delivered) - 1)
    assert not any((tmp_path / "private").iterdir())
    for value in (first, *deliveries):
        assert value not in (tmp_path / "jobs" / JOB / jobs.EVENTS).read_text()


@pytest.mark.anyio
async def test_a_job_that_dies_between_github_s_answer_and_the_put_back_leaves_the_store_as_it_was(
    tmp_path: Path, hub: GitHub, alpha: Machine, run_job: runs.Job
) -> None:
    """GitHub has rotated the chain when gh exits, and the job dies at the put of the login, the first: the store
    keeps every entry as it was, nothing of the token or its expiry put ahead of the login, the machine still holds the
    token it was given, since nothing is delivered before the put-back, and the job's gh home is gone; its refresh token
    is the one GitHub spent."""
    keys, reached = Keys(), [_machine(run_job, alpha)]
    await _signed_in(tmp_path, hub, keys, reached)
    first = _held(alpha)
    kept, versions = dict(keys.kept), dict(keys.versions)
    refresh = _field(kept[store.GITHUB_LOGIN], "refresh_token")
    hub.at(START + LIFE - 60)
    keys.gate = asyncio.Event()
    async with _context(tmp_path, keys) as ctx:
        task = asyncio.create_task(github.Renew(opted=_opted(False), gh=str(hub.gh), machines=_given(reached))(ctx))
        for _ in range(600):
            if keys.waiting:
                break
            await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert (keys.kept, keys.versions, keys.puts[4:]) == (kept, versions, [])
    assert _held(alpha) == first
    assert not any((tmp_path / "private").iterdir())
    assert json.loads((hub.folder / "github.json").read_text())["refresh"][refresh]["spent"]


@pytest.mark.anyio
async def test_a_refused_refresh_raises_the_sign_in_once_and_puts_nothing_back(tmp_path: Path, hub: GitHub) -> None:
    """A gh that fails and leaves its copy as it was, as one cut off from GitHub does, fails the job and keeps nothing
    as refused. A store left holding a spent refresh token: gh is refused and empties its copy; nothing of it is put
    back, the refused login's digest is kept, the job fails saying to sign in again, and the next renewal says so
    without running gh, so the spent token is never presented again."""
    keys = Keys()
    await _signed_in(tmp_path, hub, keys, [])
    stale = keys.kept[store.GITHUB_LOGIN]
    down = tmp_path / "down"
    down.write_text("#!/bin/sh\necho 'error connecting to api.github.com' >&2\nexit 1\n")
    down.chmod(0o755)
    puts = len(keys.puts)
    hub.at(START + LIFE - 60)
    async with _context(tmp_path, keys) as ctx:
        with pytest.raises(github.Failed, match="gh auth token exited 1: error connecting to api.github.com"):
            await github.Renew(opted=_opted(False), gh=str(down), machines=_given([]))(ctx)
    assert len(keys.puts) == puts and store.GITHUB_REFUSED not in keys.kept
    async with _context(tmp_path, keys) as ctx:
        assert await github.Renew(opted=_opted(False), gh=str(hub.gh), machines=_given([]))(ctx) == "succeeded"
    keys.kept[store.GITHUB_LOGIN] = stale
    puts, calls = len(keys.puts), len(hub.calls())
    hub.at(START + 2 * LIFE - 60)
    for again in (False, True):
        async with _context(tmp_path, keys) as ctx:
            with pytest.raises(github.SignInAgain, match="sign in to GitHub on the controller again"):
                await github.Renew(opted=_opted(False), gh=str(hub.gh), machines=_given([]))(ctx)
        assert len(hub.calls()) == calls + 1, again
    assert keys.puts[puts:] == [store.GITHUB_REFUSED]
    assert keys.kept[store.GITHUB_LOGIN] == stale and keys.kept[store.GITHUB_REFUSED] == github.digest(stale)


@pytest.mark.anyio
async def test_a_dead_token_on_a_machine_is_read_from_state_and_its_step_is_a_delivery(
    tmp_path: Path, hub: GitHub, alpha: Machine, run_job: runs.Job
) -> None:
    """A machine given the controller's token, then the token past its eight hours: gh's status JSON exits 0 with
    state error, which the probe reads; its line and attention item name a delivery, or under the GitHub App opt-in a
    mint now, never gh's own refresh."""
    keys = Keys()
    await _signed_in(tmp_path, hub, keys, [_machine(run_job, alpha)])
    hub.at(START + LIFE + 60)
    found = await layer2.read(_machine(run_job, alpha))
    assert (found.status, found.state, found.refused, found.ours) == (0, "error", True, True)
    said = github.dead(alpha.identity, found, app=False)
    assert said == github.deliver_said(alpha.identity) and "deliver" in said and "auth refresh" not in said
    made = github.item(alpha.identity, found, app=False)
    assert made is not None and made.line["text"] == said and made.line["vm"] == alpha.identity
    minted = github.item(alpha.identity, found, app=True)
    assert minted is not None and minted.line["text"] == github.mint_said(alpha.identity)
    assert names.MINT_GITHUB in github.mint_said(alpha.identity)
    hub.at(START + 60)
    assert github.dead(alpha.identity, await layer2.read(_machine(run_job, alpha)), app=True) is None


@pytest.mark.anyio
async def test_a_run_with_nothing_to_refresh_writes_nothing_and_delivers_nothing(tmp_path: Path, hub: GitHub) -> None:
    """Hours from the recorded expiry, gh reads the token and changes nothing, and the one machine reached has taken it
    by the record: no put, no delivery (the machine would fail at any use), and gh's folders are gone once it ends,
    what else of the job's is in its home kept."""
    keys = Keys()
    await _signed_in(tmp_path, hub, keys, [])
    _kept(keys, store.GITHUB_DELIVERED, github.recorded(Secret(keys.kept[store.GITHUB_ACCESS]), frozenset({"ghost"})))
    puts = list(keys.puts)
    hub.at(START + 3600)
    own = tmp_path / "private" / ".config" / "git" / "config"
    own.parent.mkdir(parents=True)
    own.write_text("[user]\n")
    untouchable: list[step.Context] = [SimpleNamespace(machine="ghost")]  # type: ignore[list-item]
    async with _context(tmp_path, keys) as ctx:
        assert await github.Renew(opted=_opted(False), gh=str(hub.gh), machines=_given(untouchable))(ctx) == "succeeded"
    assert keys.puts == puts
    assert _events(tmp_path)[-1]["data"] == {"refreshed": False, "expires": keys.kept[store.GITHUB_EXPIRES]}
    assert sorted(str(path.relative_to(tmp_path / "private")) for path in (tmp_path / "private").rglob("*")) == [
        ".config",
        ".config/git",
        ".config/git/config",
    ]


@pytest.mark.anyio
async def test_a_machine_the_reach_refuses_fails_alone_after_gh_ran_and_the_others_take_the_token(
    tmp_path: Path, hub: GitHub, alpha: Machine, run_job: runs.Job
) -> None:
    """Review 632's M2: a running machine the reach refuses, or reaches as another, is that machine's failed delivery
    with its next step and its why, said after gh has run and the machines it reaches have taken the token; it stays
    out of the record, so the next run offers it the token again. The scheduler's run asks no delivery and ends
    succeeded, its token kept (live check F10); a delivery asked that names the machine fails at its end naming it."""
    keys = Keys()
    await _signed_in(tmp_path, hub, keys, [])
    calls = len(hub.calls())
    machines = _given([_machine(run_job, alpha)])

    async def refused() -> step.Context:
        raise main.Refused("beta was stopped since the service's last read.")

    async def elsewhere() -> step.Context:
        return SimpleNamespace(machine="agent-warehouse-other")  # type: ignore[return-value]

    async def listed(ctx: main.Context) -> list[github.Running]:
        beta, gamma = (
            github.Running("beta", "agent-warehouse-beta", refused),
            github.Running("gamma", "agent-warehouse-gamma", elsewhere),
        )
        return [beta, *await machines(ctx), gamma]

    work = github.Renew(opted=_opted(False), gh=str(hub.gh), machines=listed)
    async with _context(tmp_path, keys) as ctx:
        assert await work(ctx) == "succeeded"
    assert len(hub.calls()) > calls and _held(alpha) == keys.kept[store.GITHUB_ACCESS]
    said = _events(tmp_path)
    assert _delivered(said)[-3:] == [
        ("agent-warehouse-beta", "failed"),
        ("agent-warehouse-gamma", "failed"),
        (alpha.identity, "took"),
    ]
    nexts = {event["machine"]: event["data"].get("why") for event in said if event["kind"] == "next"}
    assert nexts == {
        "agent-warehouse-beta": "beta was stopped since the service's last read.",
        "agent-warehouse-gamma": github.ELSEWHERE,
    }
    record = github.given(keys.kept[store.GITHUB_DELIVERED], Secret(keys.kept[store.GITHUB_ACCESS]))
    assert record == frozenset({alpha.identity})
    async with _context(tmp_path, keys, deliver=True, names="beta") as ctx:
        with pytest.raises(github.Failed, match="agent-warehouse-beta"):
            await work(ctx)
    assert _delivered(_events(tmp_path)[len(said) :]) == [("agent-warehouse-beta", "failed")]


@pytest.mark.anyio
@pytest.mark.parametrize("app", [False, True], ids=["delivered", "the App's"])
async def test_a_renewal_narrowed_by_names_delivers_to_those_alone_each_said_by_name_and_one_not_running_fails(
    tmp_path: Path, hub: GitHub, alpha: Machine, run_job: runs.Job, app: bool
) -> None:
    """Card L21l: login --only github at a client is a renewal with deliver narrowed to the VMs named: a running VM
    named takes the token, said by its name, one running but not named is not reached, and a name the fleet holds no
    running VM of fails that name alone, said so, after the others took it. Under the GitHub App opt-in (review 680's
    M1) each running VM named is said not given, its token the App's to mint, and the renewal fails."""
    keys = Keys()
    await _signed_in(tmp_path, hub, keys, [])
    on = _machine(run_job, alpha)
    machines = _given([on])
    name = str(on.settings.get("vm_name", on.machine))

    async def unasked() -> step.Context:
        raise AssertionError("a VM not named is not reached")

    async def listed(ctx: main.Context) -> list[github.Running]:
        return [*await machines(ctx), github.Running("beta", "agent-warehouse-beta", unasked)]

    async with _context(tmp_path, keys, deliver=True, names=f"{name},nowhere,{name}") as ctx:
        with pytest.raises(github.Failed) as failed:
            await github.Renew(opted=_opted(app), gh=str(hub.gh), machines=listed)(ctx)
    said = [(event["machine"], event["data"]) for event in _events(tmp_path) if event["kind"] == "github.delivered"]
    nowhere, took = (None, {"outcome": "failed", "name": "nowhere"}), (on.machine, {"outcome": "took", "name": name})
    if app:
        assert str(failed.value) == f"the token was not delivered to nowhere, {name}"
        texts = [event["text"] for event in _events(tmp_path) if event["kind"] == "github.delivered"]
        assert said == [nowhere, (None, {"outcome": "failed", "name": name})]
        assert texts[-1] == github.MINTS.format(name=name, mint=names.MINT_GITHUB)
        assert not (alpha.home / ".config" / "gh" / "fake-token").exists()
        return
    assert str(failed.value) == "the token was not delivered to nowhere"
    assert _held(alpha) == keys.kept[store.GITHUB_ACCESS]
    assert said[-2:] == [nowhere, took]
    assert github.narrowed({}) is None and github.narrowed({"names": "a,b,a"}) == ("a", "b")
    for given in ("", "a b", "a,,b", ["a"]):
        with pytest.raises(github.Failed):
            github.narrowed({"names": given})


@pytest.mark.anyio
async def test_a_vm_an_agent_made_is_given_the_token_by_every_renewal_once_a_person_signed_it_in_and_by_none_before(
    tmp_path: Path, hub: GitHub, alpha: Machine, run_job: runs.Job
) -> None:
    """Card L13: alpha, an agent's, is left out by the schedule's renewal, by one that delivers to the whole fleet, by
    the controller's own sign-in, and by one that refreshes a token an older release gave it, whose record says it
    took it. Once a person signed it in, though stopped then, the next renewal to find it running gives it the
    current token, and so after one under the GitHub App's opt-in. Under the opt-in the person's renewal says the App
    mints for it and ends well, with no login kept on the controller."""
    keys, on = Keys(), _machine(run_job, alpha)
    await _signed_in(tmp_path, hub, keys, [])
    stored = alpha.home / ".config" / "gh" / "fake-token"
    theirs: list[str] = []

    async def renewed(running: list[step.Context], app: bool = False, **asked: object) -> list[tuple[object, object]]:
        before = len(_events(tmp_path))
        fleet = github.Renew(opted=_opted(app), auth=_opted(True), scopes=_scopes(()))
        work = dataclasses.replace(fleet, gh=str(hub.gh), machines=_given(running))
        async with _context(tmp_path, keys, agents=[alpha.identity], signed=theirs, **asked) as ctx:
            assert await work(ctx) == "succeeded"
        return _delivered(_events(tmp_path)[before:])

    for asked in ({}, {"deliver": True}, {"signin": True}):
        assert await renewed([on], **asked) == [] and not stored.exists(), asked
    first = keys.kept[store.GITHUB_ACCESS]
    _kept(keys, store.GITHUB_DELIVERED, f"{github.digest(first)}\n{alpha.identity}")
    hub.at(START + LIFE - 60)
    assert await renewed([on]) == [] and not stored.exists() and keys.kept[store.GITHUB_ACCESS] != first
    theirs.append(alpha.identity)
    took = [(alpha.identity, "took")]
    assert await renewed([]) == [] and await renewed([on]) == took and await renewed([on]) == []
    assert _held(alpha) == keys.kept[store.GITHUB_ACCESS]
    assert await renewed([on], app=True) == [] and await renewed([on]) == took
    keys = Keys()
    assert await renewed([on], app=True, deliver=True, names=alpha.name) == [(None, "minted")]
    assert "within 20 minutes" in str(_events(tmp_path)[-1]["text"])


@pytest.mark.anyio
async def test_a_delivery_to_a_machine_reached_as_a_controller_s_job_builds_its_settings_reaches_gh_s_sign_in(
    tmp_path: Path, hub: GitHub, alpha: Machine, run_job: runs.Job
) -> None:
    """Card L21l, found live at L43's sitting: a controller's delivery ran layer 2's github-auth step with no vm_name,
    which the step reads, so every delivery failed before any step, its log saying only "not delivered". The machine's
    settings built as the controller's reach builds them (reach.step_settings, from the fleet's layer) carry the run's
    own, and the token reaches gh there; a delivery that fails says why on its line."""
    keys = Keys()
    await _signed_in(tmp_path, hub, keys, [])
    given = {layer.FLEET: {"vm_user": alpha.account}, layer.MACHINES: {}, layer.HOSTS: {"lab": {}}}
    jobbed = SimpleNamespace(values=lambda host=None, machine=None: layer.resolved(given, host, machine))
    where = reach.placed({
        "host": "lab", "name": alpha.name, "address": "127.0.0.1", "vmid": 100, "hop_address": "127.0.0.1",
        "hop_account": "aw-hop", "hop_port": 22, "vm_ssh_route": "direct", "vm_ssh_options": {},
        "network_proxy": "none", "tls_ca_file": "", "hop_keys": [], "automation": "",
    })  # fmt: skip
    hosted = await reach.layered(cast("main.Context", jobbed), where)
    settings = reach.step_settings(hosted, where)
    on = step.Context(run_job, target(alpha), alpha.identity, settings, dict(os.environ), threading.Event())
    token = Secret(keys.kept[store.GITHUB_ACCESS])
    async with _context(tmp_path, keys) as ctx:
        assert await github.delivered(ctx, [on], token) == (frozenset({alpha.identity}), [])
    assert (settings["vm_name"], settings["host_flag"]) == (alpha.name, "") and _held(alpha) == token.reveal()
    older = {key: value for key, value in settings.items() if key not in ("vm_name", "host_flag")}
    unnamed = step.Context(run_job, target(alpha), alpha.identity, older, dict(os.environ), threading.Event())
    async with _context(tmp_path, keys) as ctx:
        assert await github.delivered(ctx, [unnamed], token, called={alpha.identity: alpha.name})
    assert _events(tmp_path)[-1]["data"]["outcome"] == "took", _events(tmp_path)[-1]
    unscoped = {key: value for key, value in settings.items() if key != "github_login_scopes"}
    gone = step.Context(run_job, target(alpha), alpha.identity, unscoped, dict(os.environ), threading.Event())
    async with _context(tmp_path, keys) as ctx:
        assert await github.delivered(ctx, [gone], token) == (frozenset(), [alpha.identity])
    [*_, text] = [event["text"] for event in _events(tmp_path) if event["kind"] == "github.delivered"]
    assert (
        text == f"{github.OFFERED['failed']}: the run's settings hold no github_login_scopes, which gh's sign-in reads"
    )


@pytest.mark.anyio
async def test_a_renewal_with_no_login_kept_says_a_sign_in_is_wanted_as_an_event_for_a_client(
    tmp_path: Path, hub: GitHub
) -> None:
    """Card L21l: a renewal that finds no login kept on the controller says so in a signin event of GitHub's, state
    wanted, before it ends, so a client asks the first sign-in at its terminal; the words are UNKEPT's."""
    async with _context(tmp_path, Keys(), deliver=True) as ctx:
        with pytest.raises(github.SignInAgain):
            await github.Renew(opted=_opted(False), gh=str(hub.gh), machines=_given([]))(ctx)
    [said] = [event for event in _events(tmp_path) if event["kind"] == "signin"]
    assert (said["text"], said["data"]) == (github.UNKEPT, {"provider": "github", "state": "wanted"})


GIVEN = github.GIVEN.format(minutes=5)


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("settings", "agents", "said"),
    [
        ({}, (), GIVEN),
        ({"github_app": True}, (), github.GIVEN_BY_APP),
        ({"github_auth": False}, (), github.GIVEN_OFF),
        ({}, ("agent-warehouse-a",), GIVEN + github.AGENTS_UNGIVEN),
        ({"github_app": True}, ("agent-warehouse-a",), github.GIVEN_BY_APP + github.AGENTS_UNGIVEN),
    ],
)
async def test_a_sign_in_ends_once_its_login_is_kept_saying_when_a_vm_is_given_its_token(
    tmp_path: Path,
    hub: GitHub,
    monkeypatch: pytest.MonkeyPatch,
    settings: dict[str, object],
    agents: tuple[str, ...],
    said: str,
) -> None:
    """Card L8: a sign-in with no VM named is signed in only once the key holder keeps its login, and says then whether
    and when a VM is given its token; one the key holder does not keep never says it is signed in. Card L13: so too on
    a fleet of agents' VMs alone, each running, which it gives none and says so."""
    monkeypatch.setattr(main.Context, "settings", lambda self: settings)
    work = github.Renew(gh=str(hub.gh), machines=_given([]))
    keys, unkept = Keys(), Keys()
    unkept.allowed = service.GRANTS[names.LIST_GITHUB]
    running: list[step.Context] = [SimpleNamespace(machine=each) for each in agents]  # type: ignore[misc]
    work = dataclasses.replace(work, machines=_given(running))
    async with _context(tmp_path, keys, agents=agents, signin=True) as ctx:
        assert await work(ctx) == "succeeded"
    assert _delivered(_events(tmp_path)) == []
    ends = [event for event in _events(tmp_path) if event["kind"] == "signin"]
    assert [event["data"]["state"] for event in ends] == ["waiting", "signed_in"]  # type: ignore[index]
    assert ends[-1]["text"] == github.SIGNED.format(next=said) and store.GITHUB_LOGIN in keys.kept
    (tmp_path / "jobs" / JOB / jobs.EVENTS).unlink()
    async with _context(tmp_path, unkept, signin=True) as ctx:
        with pytest.raises(api.Refused):
            await work(ctx)
    assert "signed_in" not in [event["data"].get("state") for event in _events(tmp_path)]  # type: ignore[attr-defined]


class _Asked:
    """GitHub's API asked by a check: the settings it was opened with, the tokens asked of, and how it answers (None
    for an account, else the error raised)."""

    def __init__(self, answer: Exception | None) -> None:
        self.answer, self.closed = answer, 0
        self.settings: list[Mapping[str, object]] = []
        self.tokens: list[str] = []

    def __call__(self, settings: Mapping[str, object]) -> _Asked:
        self.settings.append(settings)
        return self

    def account(self, token: Secret) -> Account:
        self.tokens.append(token.reveal())
        if self.answer is not None:
            raise self.answer
        return Account("octo", None, 1, "User")

    def repositories(self, name: str, *_: object, **__: object) -> Listing:
        raise AssertionError("a check lists nothing")

    def close(self) -> None:
        self.closed += 1


DENIED, DOWN = Denied("GET /user"), GitHubError("GET /user was not answered: the connection timed out")
CHECKS = (
    # what GitHub answers, hours past the sign-in, whether a renewal's refusal is kept before -> the end, the state said
    ("works", None, 1, False, "", "works"),
    # Also a controller's clock an hour behind, and a 401 of GitHub's own: the renewals go on.
    ("revoked", DENIED, 1, False, github_check.TURNED, "wanted"),
    ("its token ended", DENIED, 9, False, "which runs every 5 minutes, asks GitHub for a new one", ""),
    ("its token ended, github_auth off", DENIED, 9, False, "github_auth is off, so nothing renews the login", ""),
    ("GitHub down", DOWN, 1, False, "GitHub did not say whether it still takes", ""),
    ("refused before", None, 1, True, github_check.MARKED.format(takes="takes"), "wanted"),
    ("refused before and still", DENIED, 1, True, github_check.MARKED.format(takes="does not take"), "wanted"),
    # A renewal cut between its puts: the login new, the token kept beside it the old, dead one.
    ("cut renewal", None, 1, False, "", "works"),
    ("none kept", None, 1, False, github.UNKEPT, "wanted"),
)


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("case", "answer", "hours", "marked", "why", "state"), CHECKS, ids=[case for case, *_ in CHECKS]
)
async def test_a_check_asks_github_alone_whether_it_takes_the_login_and_renews_and_delivers_nothing(
    tmp_path: Path,
    hub: GitHub,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
    answer: Exception | None,
    hours: int,
    marked: bool,
    why: str,
    state: str,
) -> None:
    """Card L8 (finding F14): Credentials' Test passed a login revoked at GitHub, as it read gh's expiry alone, and
    failed over a VM it did not reach. A check asks github.com's API, whatever the fleet's own, each time, with the
    login's own token, and says what GitHub answered, and that no renewal runs where one found the login refused or
    github_auth is off; it keeps and clears nothing, so the renewals go on as they did (review L8-1's H1); no gh is
    run, no machine reached, and the account is never said."""
    keys = Keys()
    await _signed_in(tmp_path, hub, keys, [])
    if case == "none kept":
        keys = Keys()
    elif marked:
        _kept(keys, store.GITHUB_REFUSED, github.digest(keys.kept[store.GITHUB_LOGIN]))
    token = keys.kept.get(store.GITHUB_ACCESS)
    if case == "cut renewal":
        _kept(keys, store.GITHUB_ACCESS, "ghu_old")
    before, calls, puts = dict(keys.kept), hub.calls(), len(keys.puts)
    (tmp_path / "jobs" / JOB / jobs.EVENTS).unlink()
    off = {"github_auth": False} if case.endswith("off") else {}
    monkeypatch.setattr(main.Context, "settings", lambda self: {**ENTERPRISE, **off})
    asked = _Asked(answer)
    check = github_check.Checker(client=asked, clock=lambda: START + hours * 3600)

    async def machines(ctx: main.Context) -> Sequence[github.Running]:
        raise AssertionError("a check reaches no machine")

    work = github.Renew(opted=_opted(False), gh=str(hub.gh), machines=machines, check=check)
    async with _context(tmp_path, keys, check=True) as ctx:
        if why:
            with pytest.raises((github.SignInAgain, github.Failed)) as ended:
                await work(ctx)
            assert why in str(ended.value)
        else:
            assert await work(ctx) == "succeeded"
    asks = case != "none kept"
    assert asked.tokens == [token] * asks and asked.closed == len(asked.tokens)
    assert [each["github_projects_api_url"] for each in asked.settings] == [github_repos.API] * asks
    assert hub.calls() == calls and keys.puts[puts:] == [] and keys.kept == before
    said = [(event["text"], event["data"]) for event in _events(tmp_path)]
    assert "octo" not in str(said)
    refused = {} if why == github.UNKEPT else {"refused": True, "expires": before[store.GITHUB_EXPIRES]}
    if state == "works":
        data = {"provider": "github", "state": state, "expires": before[store.GITHUB_EXPIRES]}
        assert said == [(github_check.WORKS, data)]
    else:
        assert said == ([(why, {"provider": "github", "state": state, **refused})] if state else [])


def test_a_check_is_handed_no_machine_of_the_fleet_s_so_its_grant_opens_no_host_key() -> None:
    """Card L8: the service hands a check's job no running machine, so the grant it opens names none of them, as the
    renewal's names each."""
    place, alias = {"host": "lab", "name": "alpha"}, "agent-warehouse-0123abcd-0123-4567-89ab-0123456789ab"

    class Fleet:
        async def renewing(self) -> github.Facts:
            return github.Facts((("alpha", alias, place),))

    class Store:
        async def read(self, _: object) -> frozenset[str]:
            return frozenset()

    plan = service_main.renewal(cast("service_main.Fleet", Fleet()), cast("service_store.Store", Store()))
    assert plan.inputs is not None and plan.reached is not None
    handed = [plan.reached(asyncio.run(plan.inputs(given))) for given in ({}, {"check": True})]  # type: ignore[arg-type]
    assert handed == [(alias,), ()]


@pytest.mark.anyio
async def test_an_opt_in_the_renewal_cannot_read_ends_it_before_gh_runs(tmp_path: Path, hub: GitHub) -> None:
    """Review 632's L2: the renewal reads the opt-in it was handed before anything else, so one it cannot read ends it
    with gh never run: no machine's token is ended by a refresh the run then fails after."""
    keys = Keys()
    await _signed_in(tmp_path, hub, keys, [])
    calls, puts = len(hub.calls()), list(keys.puts)
    hub.at(START + LIFE)

    async def unread(ctx: main.Context) -> bool:
        raise main.Refused("The service handed the job no fleet's settings.")

    async with _context(tmp_path, keys) as ctx:
        with pytest.raises(main.Refused, match="no fleet's settings"):
            await github.Renew(opted=unread, gh=str(hub.gh), machines=_given([]))(ctx)
    assert (len(hub.calls()), keys.puts) == (calls, puts)


@pytest.mark.anyio
async def test_each_machine_is_offered_the_token_by_its_own_choice_and_one_missed_takes_it_at_the_next_run(
    tmp_path: Path, hub: GitHub, alpha: Machine, run_job: runs.Job, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first sign-in, as login --only github asks it with the VMs named, offers the token under the method auto
    whatever a machine's own: alpha, set to web, takes it; delta keeps a login of its own; gamma, whose github_auth is
    off, is given nothing; beta, not reached, fails the job by name with its next step, its delivery asked (live check
    F10), the token kept. Each machine's base run is registered first, each event says which. The next renewal, with
    nothing to refresh, delivers to beta alone."""
    root = tmp_path / "machines"
    beta = machine(root, "beta", gh={"fake-github": str(hub.folder)})
    gamma = machine(root, "gamma", gh={"fake-github": str(hub.folder)})
    delta = machine(root, "delta", gh={"fake-token": f"{OWN}\n"})
    for made in (beta, gamma, delta):
        filed(made)
    ssh_stand_in(root, [alpha, beta, gamma, delta])
    says(beta, "ssh: connect to host beta port 22: Connection timed out")
    reached = [
        _machine(run_job, alpha, github_auth_method="web"),
        _machine(run_job, beta),
        _machine(run_job, gamma, github_auth=False),
        _machine(run_job, delta),
    ]
    ran: list[main.Job] = []
    registered: list[bool] = []
    steps = step.run_steps

    async def checked(given: step.Context, each: Sequence[step.AnyStep]) -> step.Ran:
        registered.append(any(run is given.job for run in ran[-1].runs))
        return await steps(given, each)

    monkeypatch.setattr(step, "run_steps", checked)
    keys = Keys()
    fleet = github.Renew(opted=_opted(False), auth=_opted(True), scopes=_scopes(()))
    work = dataclasses.replace(fleet, gh=str(hub.gh), machines=_given(reached))
    named = ",".join(made.name for made in (alpha, beta, gamma, delta))
    async with _context(tmp_path, keys, ran, signin=True, deliver=True, names=named) as ctx:
        with pytest.raises(github.Failed, match=f"{beta.identity}$"):
            await work(ctx)
    token, said = keys.kept[store.GITHUB_ACCESS], _events(tmp_path)
    assert _delivered(said) == [
        (alpha.identity, "took"),
        (beta.identity, "failed"),
        (gamma.identity, "off"),
        (delta.identity, "kept"),
    ]
    told = [event for event in said if event["kind"] == "next"]
    assert [(event["machine"], event["text"]) for event in told] == [
        (beta.identity, github.undelivered_said(beta.identity))
    ]
    assert told[0]["data"]["why"] and registered == [True, True, True]
    assert (_held(alpha), _held(delta), (gamma.home / ".config" / "gh" / "fake-token").exists()) == (token, OWN, False)
    taken = {alpha.identity, gamma.identity, delta.identity}
    assert github.given(keys.kept[store.GITHUB_DELIVERED], Secret(token)) == taken
    (beta.directory / "says").unlink()
    hub.at(START + github.PERIOD)
    async with _context(tmp_path, keys, ran) as ctx:
        assert await work(ctx) == "succeeded"
    assert _delivered(_events(tmp_path)[len(said) :]) == [(beta.identity, "took")]
    assert _held(beta) == token and keys.puts.count(store.GITHUB_LOGIN) == 1


@pytest.mark.anyio
async def test_a_stop_asked_while_gh_refreshes_waits_for_the_login_s_put(tmp_path: Path, hub: GitHub) -> None:
    """A stop asked between GitHub's answer and the login's put: the ladder waits for the put, within its grace, so the
    chain GitHub rotated is kept and the next renewal is not refused; the job ends cancelled, delivering nothing."""
    keys = Keys()
    await _signed_in(tmp_path, hub, keys, [])
    hub.at(START + LIFE - 60)
    keys.gate = asyncio.Event()
    ran: list[main.Job] = []
    signed = len(_events(tmp_path))
    async with _context(tmp_path, keys, ran) as ctx:
        job = ran[0]
        renewing = github.Renew(opted=_opted(False), gh=str(hub.gh), machines=_given([]))
        job.work, job.grace = {names.RENEW_GITHUB: renewing}, 5.0
        task = asyncio.create_task(job._worked())
        for _ in range(600):
            if keys.waiting:
                break
            await asyncio.sleep(0.05)
        job.stop("the owner")
        await asyncio.sleep(0.2)
        assert not task.done()
        keys.gate.set()
        assert await task == ("cancelled", "Stopped by the owner.")
    assert keys.puts[3:] == [store.GITHUB_LOGIN, store.GITHUB_ACCESS, store.GITHUB_EXPIRES]
    assert [event["kind"] for event in _events(tmp_path)[signed:]] == ["job.stop"]
    keys.gate = None
    async with _context(tmp_path, keys) as ctx:
        assert await github.Renew(opted=_opted(False), gh=str(hub.gh), machines=_given([]))(ctx) == "succeeded"


ASKED = (
    ({}, (False, False)),
    ({"signin": True}, (True, False)),
    ({"deliver": True}, (False, True)),
    ({"signin": "yes"}, None),
    ({"names": ["alpha"]}, None),
    ({"deliver": True, "names": "alpha,beta"}, (False, True)),
    ({"other": True}, None),
    ({"check": True}, (False, False)),
    ({"check": False, "deliver": True}, (False, True)),
    ({"check": True, "signin": True}, None),
    ({"check": True, "names": "alpha"}, None),
    ({"check": "yes"}, None),
)


class _Inputs:
    """A renewal's context, stood in: its method and what the service wrote in its inputs beside its arguments."""

    def __init__(self, given: object) -> None:
        self.method, self.given = names.RENEW_GITHUB, given

    def input(self, name: str) -> object:
        return self.given if name == github.FACTS else None


def test_a_renewal_reads_the_fleet_s_facts_the_service_handed_it_and_reaches_each_running_machine_by_identity() -> None:
    """The renewal's running machines are the facts the service wrote in its inputs (github.Facts, read of the opened
    fleet at its start): each listed with nothing reached, and reached only when asked, by its identity, its name and
    the place handed with it, an empty one where the service found none (review 632's M1); facts out of their form, or
    none, fail it; the job's table with no reach takes each machine's place from its facts, and lists none where none
    runs. Its scopes and opt-in are the fleet's layer's, as every job's settings are."""
    place = {"host": "lab", "name": "alpha", "address": "10.0.0.5", "vmid": 101}
    handed = (("alpha", "agent-warehouse-a", place), ("beta", "agent-warehouse-b", None))
    facts = github.Facts(handed, ("agent-warehouse-b", "agent-warehouse-c"), ("agent-warehouse-c",))
    ctx, asked = _Inputs(json.loads(json.dumps(facts.said()))), list[tuple[str, str | None, object]]()

    async def reaching(
        ctx: main.Context, identity: str, name: str | None = None, place: Mapping[str, object] | None = None
    ) -> step.Context:
        asked.append((identity, name, place))
        return SimpleNamespace(machine=identity)  # type: ignore[return-value]

    listed = asyncio.run(github.running(reaching)(ctx))  # type: ignore[arg-type]
    assert github.facts(ctx) == facts and asked == []  # type: ignore[arg-type]
    assert [(each.name, each.identity) for each in listed] == [
        ("alpha", "agent-warehouse-a"),
        ("beta", "agent-warehouse-b"),
    ]
    reached = [asyncio.run(each.reach()).machine for each in listed]  # type: ignore[func-returns-value]
    assert reached == ["agent-warehouse-a", "agent-warehouse-b"]
    assert asked == [("agent-warehouse-a", "alpha", place), ("agent-warehouse-b", "beta", {})]
    unread = _Inputs(github.UNREAD.said())
    renewal = main.WORK[names.RENEW_GITHUB]
    assert isinstance(renewal, github.Renew) and asyncio.run(renewal.machines(unread)) == []  # type: ignore[arg-type]
    unplaced = asyncio.run(renewal.machines(ctx))  # type: ignore[arg-type]
    with pytest.raises(main.Refused, match="The job was given no place for its machine"):
        asyncio.run(unplaced[1].reach())
    bad = ({"name": "a", "identity": "i", "place": "lab"}, {"name": "a", "identity": "i", "place": []})
    for said in (None, [], {"running": 1}, {"running": [{"name": "a"}]}, {"running": [{"name": "a", "identity": 1}]}):
        with pytest.raises(github.Failed, match=github.UNFACTED):
            github.facts(_Inputs(said))  # type: ignore[arg-type]
    for one in bad:
        with pytest.raises(github.Failed, match=github.UNFACTED):
            github.facts(_Inputs({"running": [one], "agents": [], "signed": []}))  # type: ignore[arg-type]
    for more in ({}, {"agents": []}, {"agents": "a", "signed": []}, {"agents": [], "signed": [1]}):
        with pytest.raises(github.Failed, match=github.UNFACTED):
            github.facts(_Inputs({"running": [], **more}))  # type: ignore[arg-type]
    layered = SimpleNamespace(settings=lambda: {"github_login_scopes": ["repo"], "github_app": True})
    assert asyncio.run(github.fleet_scopes(layered)) == ["repo"]  # type: ignore[arg-type]
    off = SimpleNamespace(settings=lambda: {"github_login_scopes": "repo", "github_app": "yes"})
    assert asyncio.run(github.fleet_scopes(off)) == []  # type: ignore[arg-type]
    assert asyncio.run(github.opted_in(off)) is False  # type: ignore[arg-type]


def test_the_kind_its_grant_its_lock_and_what_it_reads() -> None:
    """The job's table holds the kind; its grant puts the five names and is opened for the controller; its lock is the
    login's, exclusive; its arguments are signin and deliver alone; the sign-in's scopes are a brokered login's and
    the fleet's; hosts.yml read for its token and expiry; the record of a delivery kept as the store allows; gh waits
    within the ladder's grace; a renewal with no machine reached refuses before anything is read; its scopes and opt-in
    are by default the fleet's as the service hands them."""
    renewal = main.WORK[names.RENEW_GITHUB]
    assert isinstance(renewal, github.Renew)
    assert (renewal.scopes, renewal.opted) == (github.fleet_scopes, github.opted_in)
    assert github.grant(names.RENEW_GITHUB, {}) == (names.RENEW_GITHUB, "controller")
    assert github.grant(names.READ_STATUS, {}) is None
    assert github.PLAN.locks({}) == {"login:github.com": jobs.Mode.EXCLUSIVE}
    assert [list(github.PLAN.stages(each)) for each in ({}, {"check": True})] == [["renew", "deliver"], ["check"]]
    for given, expected in ASKED:
        if expected is None:
            with pytest.raises(github.Failed):
                github.asked(given)
        else:
            assert github.asked(given) == expected
    for name in (
        store.GITHUB_LOGIN,
        store.GITHUB_ACCESS,
        store.GITHUB_EXPIRES,
        store.GITHUB_REFUSED,
        store.GITHUB_DELIVERED,
    ):
        assert name in service.GRANTS[names.RENEW_GITHUB].put
    assert github.scoped(["workflow", "read:public_key"]) == ("read:public_key", "workflow")
    for wrong in ("workflow", ["Workflow"], ["repo,admin:org"]):
        with pytest.raises(github.Failed, match="github_login_scopes"):
            github.scoped(wrong)  # type: ignore[arg-type]
    token = Secret("gho_" + "x" * 36)
    record = github.recorded(token, frozenset({"agent-warehouse-b", "agent-warehouse-a"}))
    assert store.rule(store.GITHUB_DELIVERED).allows(record)
    assert github.given(record, token) == {"agent-warehouse-a", "agent-warehouse-b"}
    assert github.given(record, Secret("gho_" + "y" * 36)) == frozenset() == github.given("", token)
    assert github.WAIT < units.GRACE
    login = "github.com:\n    users:\n        o:\n            oauth_token: gho_x\n    user: o\n"
    assert github.credential(login) and not github.credential(login.replace("oauth_token: gho_x", "{}"))
    with pytest.raises(github.Failed, match="no expiry"):
        github.expiry(login)
    with pytest.raises(github.Failed, match="no running machine"):
        asyncio.run(github.unwired(None))  # type: ignore[arg-type]
    layered = SimpleNamespace(settings=lambda: {"github_app": True})
    assert asyncio.run(github.opted_in(layered)) is True  # type: ignore[arg-type]
    off = SimpleNamespace(settings=lambda: {"github_app": "yes"})
    assert asyncio.run(github.opted_in(off)) is False  # type: ignore[arg-type]
    assert re.fullmatch(store.GH_EXPIRES.pattern, "2026-12-11T17:28:57.655501869Z")


# -------------------------------------------------------------- github.repos, the New VM form's list (card B7) ----

LOGIN_TOKEN, FLEET_TOKEN = "gho_login0token" + "0" * 25, "ghp_fleet0token" + "0" * 25
OWNED = (("app", False), ("lib", False), ("notes", True), (".github", False))


class _Hub:
    """GitHub's API, stood in for a listing and answering by token: each token's account, a refused one Denied (a 401),
    and every repository of an account to its own token, the public ones to any other or none; each client closed."""

    def __init__(self, accounts: Mapping[str, str], refused: frozenset[str] = frozenset(), **owned: object) -> None:
        self.accounts, self.refused, self.owned = accounts, refused, owned
        self.asked: list[tuple[str, str | None]] = []
        self.opened = self.closed = 0

    def __call__(self, settings: Mapping[str, object]) -> _Hub:
        self.opened += 1
        return self

    def account(self, token: Secret) -> Account:
        self.asked.append(("account", token.reveal()))
        if token.reveal() in self.refused:
            raise Denied("GET /user")
        return Account(self.accounts[token.reveal()], None, 1, "User")

    def repositories(
        self, name: str, token: Secret | None = None, include_forks: bool = False, include_archived: bool = False
    ) -> Listing:
        own = token is not None and self.account(token).login == name
        self.asked.append(("repositories", name))
        found = cast("Sequence[tuple[str, bool]]", self.owned.get(name, OWNED))
        made = [Repository(each, f"{name}/{each}", *(None,) * 3, False, False, hidden, False) for each, hidden in found]
        shown = tuple(each for each in made if own or not each.private)
        return Listing(shown, len(shown), None)

    def close(self) -> None:
        self.closed += 1


class _Listing:
    """A listing's context, stood in: the fleet's settings, the secrets the key holder keeps (each asked held to the
    kind's grant, an unkept one secret.unset), and the events it emits."""

    def __init__(self, settings: Mapping[str, object], kept: Mapping[str, str]) -> None:
        self.given, self.kept = {"github_username": "octo", **settings}, kept
        self.events: list[dict[str, object]] = []
        self.asked: list[str] = []

    def settings(self) -> dict[str, object]:
        return dict(self.given)

    async def secret(self, name: str) -> Secret:
        self.asked.append(name)
        if name not in service.GRANTS[names.LIST_GITHUB].get:
            raise api.Refused("grant.refused")
        if name not in self.kept:
            raise api.Refused("secret.unset")
        return Secret(self.kept[name])

    def emit(self, kind: str, machine: str | None = None, text: str = "", **data: object) -> int:
        self.events.append({"kind": kind, "machine": machine, "text": text, "data": data})
        return len(self.events)


def _listed(hub: _Hub, settings: Mapping[str, object], kept: Mapping[str, str]) -> tuple[str, list[dict[str, object]]]:
    """The work run over hub with settings and the secrets kept: its outcome, or the one line it failed with, and its
    events, each secret it asked for the last of them as {"asked": [...]}."""
    ctx = _Listing(settings, kept)
    try:
        outcome = asyncio.run(github_repos.Lister(client=hub)(ctx))  # type: ignore[arg-type]
    except github.Failed as failed:
        outcome = str(failed)
    return outcome, [*ctx.events, {"asked": ctx.asked}]


BOTH = {store.GITHUB_ACCESS: LOGIN_TOKEN, "github_token": FLEET_TOKEN}
OCTO = {LOGIN_TOKEN: "octo", FLEET_TOKEN: "octo"}
PUBLIC = ["app", "lib"]
EVERY = ["app", "lib", "notes"]
ENTERPRISE = {"github_projects_api_url": "https://ghe.example.test/api/v3"}
# (settings, kept, refused, accounts) -> the token used, whether private, those refused first, the names; or the line
TOKEN_ORDER = (
    ({}, BOTH, frozenset(), OCTO, ("login", True, [], EVERY)),
    ({}, BOTH, frozenset({LOGIN_TOKEN}), OCTO, ("token", True, ["login"], EVERY)),
    ({}, BOTH, frozenset({LOGIN_TOKEN, FLEET_TOKEN}), OCTO, ("none", False, ["login", "token"], PUBLIC)),
    ({}, {"github_token": FLEET_TOKEN}, frozenset(), OCTO, ("token", True, [], EVERY)),
    ({}, {}, frozenset(), OCTO, ("none", False, [], PUBLIC)),
    # the login is github.com's, so it is never sent to another API's address
    (ENTERPRISE, BOTH, frozenset(), OCTO, ("token", True, [], EVERY)),
    # every token lists github_username's, the account a deploy clones from: one not that account's, its public ones
    ({"github_username": "other"}, BOTH, frozenset(), OCTO, ("login", True, [], PUBLIC)),
    ({"github_username": "other"}, BOTH, frozenset({LOGIN_TOKEN}), OCTO, ("token", True, ["login"], PUBLIC)),
    ({"github_projects_exclude": ["lib"]}, BOTH, frozenset(), OCTO, ("login", True, [], ["app", "notes"])),
    # no account named: refused before any secret is asked, whatever is kept
    ({"github_username": ""}, {}, frozenset(), OCTO, github_repos.UNNAMED),
    ({"github_username": ""}, BOTH, frozenset(), OCTO, github_repos.UNNAMED),
    ({"github_projects_exclude": "lib"}, BOTH, frozenset(), OCTO, "github_projects_exclude"),
)


def test_the_list_takes_the_login_then_github_token_then_none_a_refused_one_passing_for_the_next() -> None:
    """github.repos's token order (D4): the controller's GitHub login, then github_token, then no token, each GitHub
    refuses (a 401) passed for the next and said by its state, never its value, in the one event, which holds
    github_username's names alone; no account named fails the job in one line before a secret is asked or GitHub
    reached, and the login is never asked for another API's address. Each client is closed. The kind's grant is for the
    controller, and the job's table holds its work."""
    for settings, kept, refused, accounts, expected in TOKEN_ORDER:
        hub = _Hub(accounts, refused)
        outcome, said = _listed(hub, settings, kept)
        events, asked = said[:-1], said[-1]["asked"]
        row = (settings, sorted(kept), sorted(refused))
        assert hub.opened == hub.closed, row
        if isinstance(expected, str):
            assert expected in outcome and events == [] and asked == [] and hub.opened == 0, (row, outcome)
            continue
        assert (store.GITHUB_ACCESS in asked) == (settings is not ENTERPRISE), row
        assert outcome == "succeeded" and [event["kind"] for event in events] == [github_repos.EVENT], row
        data = events[0]["data"]
        assert isinstance(data, dict) and set(data) == {"names", "private", "listed", "used", "refused"}, row
        assert (data["used"], data["private"], data["refused"], data["names"]) == expected, row
        assert data["listed"] == len(expected[3]) and events[0]["machine"] is None, row
        assert not any(token in json.dumps(events) for token in (LOGIN_TOKEN, FLEET_TOKEN)), row
    assert github_repos.grant(names.LIST_GITHUB, {}) == (names.LIST_GITHUB, github_repos.TARGET)
    assert github_repos.grant(names.READ_STATUS, {}) is None
    assert main.WORK[names.LIST_GITHUB] is github_repos.work
    assert main.works(cast("main.Reach", None))[names.LIST_GITHUB] is github_repos.work


def _repository_names() -> st.SearchStrategy[str]:
    shaped = st.text(alphabet="abcXYZ019._-", min_size=1, max_size=101)
    return st.one_of(shaped, st.sampled_from([".", "..", "a/b", "", "é", "x\n", "a" * 100, "a" * 101]), st.text())


@hypothesis.example(([".", "..", ".github", "app"], []))
@hypothesis.example((["a/b", "app"], []))
@hypothesis.example((["app", "lib"], ["lib"]))
@hypothesis.example(([f"r{each}" for each in range(github_repos.MOST + 1)], []))
@hypothesis.given(st.tuples(st.lists(_repository_names(), max_size=40), st.lists(_repository_names(), max_size=5)))
def test_the_list_holds_names_alone_each_of_the_pattern_none_excluded_and_every_fit_one_kept_up_to_the_cap(
    drawn: tuple[list[str], list[str]],
) -> None:
    """Both ways, over a listing GitHub gives: every name the event holds is of github_app.NAME's form, no leading dot,
    none github_projects_exclude names, at most MOST; and every listed name that fits and is not excluded is held, in
    GitHub's order, up to MOST, listed saying how many fit. The service reads back exactly those (github_repos.said)."""
    listed, exclude = drawn
    hub = _Hub(OCTO, octo=tuple((each, False) for each in listed))
    outcome, events = _listed(hub, {"github_projects_exclude": exclude}, {})
    events = events[:-1]
    assert outcome == "succeeded" and len(events) == 1
    data = events[0]["data"]
    assert isinstance(data, dict)
    shown = data["names"]
    assert isinstance(shown, list) and len(shown) <= github_repos.MOST
    for name in shown:
        assert github_app.NAME.fullmatch(name) and not name.startswith(".") and name not in exclude, name
    fit = [each for each in listed if github_app.NAME.fullmatch(each) and each[0] != "." and each not in exclude]
    assert shown == fit[: github_repos.MOST] and data["listed"] == len(fit)
    assert github_repos.said(events[0]) == tuple(shown)


async def _listing_answered(tmp_path: Path, rows: Sequence[tuple[str, str, int, object]], now: int) -> list[object]:
    """What github.repos's start answers at now by the scheduler's clock over the jobs rows (id, state, ended_at,
    the names its event holds), then with validate_only, and how many starts reached the job's own operation."""
    started: list[object] = []

    async def start(given: Mapping[str, object], caller: api.Caller) -> object:
        started.append(dict(given))
        return {"id": "started"}

    async with await service_store.Store.open(tmp_path / "store.sqlite") as opened:
        for job, state, ended, listed in rows:
            (tmp_path / job).mkdir()
            data = {"names": listed, "private": True, "listed": 0, "used": "login", "refused": []}
            event = {"seq": 1, "time": ended, "kind": github_repos.EVENT, "machine": None, "text": "", "data": data}
            (tmp_path / job / jobs.EVENTS).write_text(json.dumps(event) + "\n")
            await opened.write(functools.partial(_ended_job, (job, names.LIST_GITHUB, state, job, ended)))
        made = jobs.Jobs(opened, None, None, tmp_path)  # type: ignore[arg-type]
        inner = api.Operation(names.LIST_GITHUB, None, start)
        clock = SimpleNamespace(clock=lambda: now)
        wrapped = service_main._listing(inner, made, clock)  # type: ignore[arg-type]
        caller = api.Caller(frozenset(), role=names.Role.SERVICE)
        answers = [await wrapped.handler({jobs.REQUEST_ID: "r"}, caller)]
        answers.append(await wrapped.handler({jobs.REQUEST_ID: "v", jobs.VALIDATE_ONLY: True}, caller))
    return [*answers, len(started)]


def _ended_job(values: tuple[str, str, str, str, int], connection: sqlite3.Connection) -> None:
    columns = "id, kind, state, request_id, arguments, created_at, ended_at"
    connection.execute(f"INSERT INTO jobs ({columns}) VALUES (?, ?, ?, ?, '{{}}', 0, ?)", values)


ENDED = 1_800_000_000
OLD, NEW, BAD, FAILED = "0123456789abcdef", "0123456789abcde0", "0123456789abcde1", "0123456789abcde2"
STARTED = {"id": "started"}
# (rows, seconds past the newest end) -> the first answer
HOUR = (
    ([(OLD, "succeeded", ENDED, ["app"])], 10, {"names": ["app"], "job": OLD}),
    ([(OLD, "succeeded", ENDED, ["app"])], service_main.FRESH - 1, {"names": ["app"], "job": OLD}),
    ([(OLD, "succeeded", ENDED, ["app"])], service_main.FRESH, STARTED),
    ([(OLD, "succeeded", ENDED - 60, ["old"]), (NEW, "succeeded", ENDED, ["new"])], 10, {"names": ["new"], "job": NEW}),
    ([(OLD, "succeeded", ENDED - 60, ["old"]), (FAILED, "failed", ENDED, [])], 10, {"names": ["old"], "job": OLD}),
    ([(BAD, "succeeded", ENDED, ["app", ".."])], 10, STARTED),
    ([], 10, STARTED),
)


@pytest.mark.anyio
async def test_a_list_under_an_hour_old_is_answered_with_its_names_and_starts_no_job(tmp_path: Path) -> None:
    """github.repos's start, by the scheduler's clock (the seam): the newest job of the kind that succeeded under FRESH
    seconds ago answers recent with its names, its job and when it ended, nothing started; past the hour, with none, or
    with an event whose names are not the listing's form, the job is started. A failed job is passed over, and an ask
    with validate_only is always the job's own operation's."""
    for each, (rows, past, expected) in enumerate(HOUR):
        folder = tmp_path / str(each)
        folder.mkdir()
        first, validated, started = await _listing_answered(folder, rows, ENDED + past)
        assert validated == STARTED, each
        if expected is STARTED:
            assert first == STARTED and started == 2, each
        else:
            assert isinstance(expected, dict) and started == 1, each
            ended = next(row[2] for row in rows if row[0] == expected["job"])
            said = {"state": service_main.RECENT, "listed_at": ended, "names": expected["names"]}
            assert first == {**said, signins.JOB: expected["job"]}, each
