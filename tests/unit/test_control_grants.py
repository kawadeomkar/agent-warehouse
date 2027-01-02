"""The controller's authorization, checked whole against one spec written by hand
(docs/architecture/engine/11-control.md §16.11; the verify skill is .claude/skills/verify-control-grants/SKILL.md).

The spec below says who may ask for each method of the service's API (ADMITTED) and, for each kind of job, what its
grant holds (GRANTED): the names it may get, put, sign with and read as settings, the rest of what it may do, and how
its hosts are given: every host, the hosts its plan's reached names, the one host its target names, or none. The tests
hold the code to it, every case of a bounded domain run through the real code, none of it a model:

- who may ask: admission.table over the service's own registry of operations (main.parts), every method by every seat;
- the hosts a job opens equal the hosts the service grants it: each kind launched by each seat that may ask for it, over
  every set of hosts its arguments can name, by the service's own Jobs.launch, its plan's reached and the starter's
  Units._opened, the grant.open that sends taken as the key holder takes it; the job's context read from the inputs file
  launch wrote, by the job's own reader (main.Job._named), and each host put to opening.Fleet.opened's check;
- a grant releases only what its kind lists, and a host's own entry only for those hosts: every grant so opened,
  redeemed by its job, asked secret.get, secret.put, sign.jwt and setting.get for every name the store knows, bare and
  with every owner, and status.facts and status.keyed for every host;
- opening.hosted_plans names exactly the kinds the spec gives hosts by their plan, each with the service's own reached.

The bound: three hosts, pve, nuc and controller (a host may be named as the controller's own target), and machines, the
listed machines' place (verbs.ALONE, status_read.LISTED); two devices, laptop and pve (a device may be named as a host).
Each kind's arguments are made as the service hands them to launch (_given), past its API's own checks.
"""

from __future__ import annotations

import asyncio
import dataclasses
import itertools
import json
import os
import secrets
import tempfile
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_control_keys import SERVICE, _unit, _unsealed
from test_control_keys import _group as _slice
from test_control_wiring import ALIAS, IDENTITY, LISTED, LISTED_PLACE, PLACE, Fleet, _service

from claude_vm.control import names
from claude_vm.control.job import github, images, opening, status_read, verbs
from claude_vm.control.job import main as job
from claude_vm.control.keys import client, store
from claude_vm.control.keys import service as keys
from claude_vm.control.keys.service import Allowed, Holder, Peer
from claude_vm.control.names import Role
from claude_vm.control.service import admission, api, jobs, schedule, signins, starter
from claude_vm.fleet.opened import Refused as Unopened
from claude_vm.fleet.secrets import ROWS
from claude_vm.runs import job as runs

# ------------------------------------------------------------------------------------------------------ the spec ----

Seat = tuple[str, str | None]
ROOT: Seat = ("root", None)
JOB: Seat = ("job", None)
COMPUTER: Seat = ("bridge", "computer")
AGENT: Seat = ("bridge", "agent")
EDITOR: Seat = ("bridge", "editor")
PAGE: Seat = ("service", None)
SEATS = frozenset({ROOT, JOB, COMPUTER, AGENT, EDITOR, PAGE})
NO_ONE: frozenset[Seat] = frozenset()


# Who may ask for each method of the service's API, by seat: root (the updater), a job, a device the bridge attached by
# its kind, and the page. A method no seat asks for is the service's own (its scheduler's, or a chain's step). A Claude
# sign-in is started by a computer, an agent or the page, and completed by a computer or the page alone (card L27), and
# cancelled so too (card L21e). The saves a destroy sealed are listed and collected by a computer alone (card L23). The
# GitHub App's making is a computer's alone, through the bridge (card L46f), and so are the retire's hand-back and key
# job (cards L68, L68b). Tailscale's web login (card L21m) and GitHub's renewal (card L21l) are a computer's or the
# page's (card B6), the page reading Tailscale's login page only for its own start on its own computer (D1).
def _each(methods: str, seats: frozenset[Seat]) -> dict[str, frozenset[Seat]]:
    return dict.fromkeys(methods.split(), seats)


ADMITTED: Mapping[str, frozenset[Seat]] = {
    "hello": SEATS,
    **_each(
        "deploy destroy health job.cancel job.follow logs settings settings.set signin.read signin.start status",
        frozenset({COMPUTER, AGENT, PAGE}),
    ),
    **_each("approval.read host", frozenset({COMPUTER, AGENT})),
    **_each(
        "controller.reboot credentials.renew device.add device.enrol retire.lift secret.replace signin.cancel"
        " signin.complete tailscale.check tailscale.start",
        frozenset({COMPUTER, PAGE}),
    ),
    "github.repos": frozenset({COMPUTER, PAGE}),
    "secret.remove": frozenset({COMPUTER, PAGE}),
    **_each(
        "controller.update credentials.app credentials.app.complete device.set devices.reviewed"
        " machine.prove machine.released machine.road machine.scan machine.take machines.listed retire.drained"
        " retire.given_up retire.handed retire.hold retire.keyed retire.told save.collected save.list store.rekey"
        " taken.read vault",
        frozenset({COMPUTER}),
    ),
    **_each(
        "agents.free apikey.check approval.approve approval.get audit.list device.list device.machines device.revoke"
        " job.list passkey.remove push.subscribe saves.kept saves.unkeep setup.answer setup.tasks status.refresh",
        frozenset({PAGE}),
    ),
    **_each("approval.list approval.refuse", frozenset({PAGE})),
    "inbox.read": frozenset({PAGE}),
    "push.unsubscribe": frozenset({PAGE}),
    **_each("device.first enrol.link enrol.signers saves.keep scheduler.kick", frozenset({ROOT})),
    "fleet.opted": frozenset({JOB}),
    **_each("backup.export credentials.mint image.build image.collect pool.read status.read store.sweep", NO_ONE),
}

# How a kind's job is given its hosts: every host (Allowed.every_host), the hosts its plan's reached names
# (Allowed.hosted), the one host its grant's target names, or none, whatever its target is.
EVERY, REACHED, TARGET, NONE = "every host", "its plan's reached", "its target", "none"
# The secrets that are a host's own, kept as <name>@<host>; every other is the fleet's.
HOSTS_OWN = frozenset({"token", "audit_token"})


@dataclasses.dataclass(frozen=True)
class Granted:
    """What a kind's grant holds: how its hosts are given, the names it may get, put, sign with and read as settings,
    and the rest of Allowed's flags that are true."""

    hosts: str
    get: frozenset[str] = frozenset()
    put: frozenset[str] = frozenset()
    sign: frozenset[str] = frozenset()
    settings: frozenset[str] = frozenset()
    flags: frozenset[str] = frozenset()

    def allowed(self) -> Allowed:
        flags = {flag: True for flag in self.flags}
        hosted = {"every_host": self.hosts == EVERY, "hosted": self.hosts == REACHED}
        return Allowed(self.get, self.put, self.sign, settings=self.settings, **hosted, **flags)


def _of(*given: str) -> frozenset[str]:
    return frozenset(given)


SIGNIN = Granted(NONE, get=_of("hop_key"), flags=_of("agent"))
CHANGE = Granted(REACHED, get=_of("hop_key", "token"), flags=_of("agent"))
GITHUB = _of("github_login", "github_access", "github_refused", "github_delivered")
TAILSCALE_API = _of("tailscale_api_token", "tailscale_oauth_client_id", "tailscale_oauth_client_secret")
GRANTED: Mapping[str, Granted] = {
    "status.read": Granted(REACHED, get=_of("audit_token", "probe_key", "hop_key"), flags=_of("facts", "public")),
    "apikey.check": Granted(NONE),
    "github.repos": Granted(NONE, get=_of("github_access", "github_token")),
    "signin.start": SIGNIN,
    "signin.complete": SIGNIN,
    "signin.cancel": SIGNIN,
    "machine.take": Granted(NONE, get=_of("hop_key"), flags=_of("agent")),
    "retire.keyed": CHANGE,
    "tailscale.start": CHANGE,
    "tailscale.check": CHANGE,
    "machine.scan": Granted(NONE),
    "machine.prove": Granted(NONE, flags=_of("agent", "file", "unfile", "reader")),
    "credentials.renew": Granted(
        NONE, get=GITHUB | {"hop_key"}, put=GITHUB | {"github_expires"}, flags=_of("agent", "handed")
    ),
    "credentials.mint": Granted(
        NONE, get=_of("github_app_id", "hop_key"), sign=_of("github_app_key"), flags=_of("agent")
    ),
    "credentials.app": Granted(NONE, get=_of("github_app_id"), put=_of("github_app_started")),
    "credentials.app.complete": Granted(
        NONE,
        get=_of("github_app_id", "github_app_started"),
        put=_of("github_app_id", "github_app_key", "github_app_started"),
    ),
    "image.build": Granted(TARGET, get=_of("token"), flags=_of("agent", "file", "unfile", "public")),
    "image.collect": Granted(EVERY, get=_of("token")),
    "pool.read": Granted(EVERY, get=_of("token")),
    "backup.export": Granted(NONE, flags=_of("export")),
    "retire.handed": Granted(NONE, flags=_of("export", "wrap")),
    "deploy": Granted(
        TARGET,
        get=_of("token", "vm_password", "anthropic_api_key", "github_token", "tailscale_auth_key", "hop_key"),
        settings=_of("claude_code_settings"),
        flags=_of("agent", "file", "handed", "listed", "public", "reader"),
    ),
    "destroy": Granted(
        TARGET,
        get=_of("token", "vm_password", "github_token", "hop_key") | TAILSCALE_API,
        flags=_of("agent", "unfile", "handed"),
    ),
}

# ---------------------------------------------------------------------------------------------------- the bound ----

HOSTS = ("pve", "nuc", "controller")
PLACES = (*HOSTS, verbs.ALONE)
DEVICES = ("laptop", "pve")
# Each verb that releases a name on a grant (keys/service.py's _granted), and what it is asked beside the name: a put's
# value no secret takes, so that a put let through writes nothing, and a signing's issuer.
WIRE_VERBS = {
    "get": (keys.GET, {}),
    "put": (keys.PUT, {"value": "\x00"}),
    "sign": (keys.SIGN, {"issuer": "spec"}),
    "settings": (keys.SETTING_GET, {}),
}
FACTS = (keys.STATUS_FACTS, keys.STATUS_KEYED)
UNGRANTED = frozenset({"grant.refused", "secret.unknown"})


Given = tuple[dict[str, object], frozenset[str]]


def _given(kind: str) -> list[Given]:
    """Every arguments of kind's the service can launch it with in the bound, as launch is handed them (its own
    arguments and a machine's place as _placing gives it; the sweep adds the asker's device), each with the places the
    spec says they name: a read's settings' hosts but the listed machines, a machine's place's host, a deploy's or a
    build's host."""
    places = [{**PLACE, "host": host} for host in HOSTS]
    placed: list[Given] = [({"machine": ALIAS, "place": place}, frozenset({str(place["host"])})) for place in places]
    unplaced: Given = ({"machine": ALIAS, "place": {k: v for k, v in PLACE.items() if k != "host"}}, frozenset())
    if kind == names.READ_STATUS:
        subsets = itertools.chain.from_iterable(itertools.combinations(PLACES, n) for n in range(1, len(PLACES) + 1))
        read = [({status_read.SETTINGS: json.dumps({"hosts": dict.fromkeys(each, {})})}, each) for each in subsets]
        return [(given, frozenset(each) - {status_read.LISTED}) for given, each in read] + [({}, frozenset())]
    if kind in (names.RETIRE_KEYED, names.START_TAILSCALE, names.CHECK_TAILSCALE):
        return [*placed, unplaced]
    if kind in (names.DEPLOY, names.DESTROY):
        return [({verbs.HOSTED: host, "names": ["alpha"]}, frozenset({host})) for host in PLACES]
    if kind == names.BUILD_IMAGES:
        return [({images.HOST: host}, frozenset({host})) for host in HOSTS]
    if kind in (names.COLLECT_IMAGES, names.READ_POOLS):
        return [({}, frozenset(PLACES))]
    if kind in (signins.START, signins.COMPLETE, signins.CANCEL):
        attempt = {} if kind == signins.START else {signins.ATTEMPT: "b" * 32}
        return [({signins.MACHINE: "alpha", signins.IDENTITY: IDENTITY, **attempt}, frozenset())]
    if kind == names.MINT_GITHUB:
        named = [({"machine": machine, "place": place}, frozenset[str]()) for place in places for machine in HOSTS]
        return [({"machine": IDENTITY, "place": places[0]}, frozenset()), *named]
    if kind == names.TAKE_MACHINE:
        return [(given, frozenset()) for given, _ in placed]
    if kind == names.RENEW_GITHUB:
        return [({}, frozenset()), ({"signin": True}, frozenset()), ({github.CHECK: True}, frozenset())]
    if kind == names.SCAN_MACHINE:
        return [({"machine": LISTED, "place": dict(LISTED_PLACE)}, frozenset())]
    if kind == names.PROVE_MACHINE:
        return [({"machine": LISTED, "key": "ssh-ed25519 AAAA", "place": dict(LISTED_PLACE)}, frozenset())]
    return [({}, frozenset())]


# ---------------------------------------------------------------------------------------- the code, run whole ----


@pytest.fixture
def short() -> Iterator[Path]:
    """A folder short enough for a socket's path, the service's parts' key holder's."""
    with tempfile.TemporaryDirectory(prefix="grants-", dir="/tmp") as folder:
        yield Path(folder)


class _Past(Exception):
    """Fleet.opened went past its check of the host against the job's grant: the next thing it does is the home."""


@dataclasses.dataclass
class Opened:
    """One grant.open the service sent the key holder for a job, as the wire carried it, and the grant it was answered
    with, or the refusal's code."""

    params: dict[str, object]
    grant: str | None = None
    refused: str | None = None


class _Forwarded:
    """The key holder's client (keys/client.py's Keys) as the starter's Units._opened asks it: each request taken by
    holder's own dispatch from the service's peer, its params as the wire carries them; each grant.open kept by job."""

    def __init__(self, holder: Holder, opened: dict[str, Opened]) -> None:
        self.holder, self.opened = holder, opened

    async def ask(self, method: str, params: Mapping[str, object]) -> Mapping[str, object]:
        said = json.loads(json.dumps(dict(params)))
        reply = await self.holder.dispatch(api.Request(method, said), SERVICE)
        kept = self.opened.setdefault(str(said.get("job_id")), Opened(said)) if method == keys.OPEN else None
        if "error" in reply:
            code = reply["error"]["data"]["code"]
            if kept is not None:
                kept.refused = code
            raise api.Refused(code)
        if kept is not None:
            kept.grant = reply["result"]["grant"]
        return reply["result"]

    async def aclose(self) -> None:
        return None


class _Starting:
    """The service's starter (jobs.Starter) up to the grant: the real Units opens each job's grant for its unit through
    the key holder; each job's folder kept, and the job lives on, so the service never settles it."""

    def __init__(self, granted: starter.Grants) -> None:
        self.units = starter.Units(grants=granted)
        self.folders: dict[str, Path] = {}

    async def start(
        self, job_id: str, folder: Path, method: str, arguments: Mapping[str, object], hosts: tuple[str, ...] = ()
    ) -> None:
        self.folders[job_id] = Path(folder)
        await self.units._opened(job_id, _unit(job_id), method, arguments, hosts)

    def busy(self) -> bool:
        return False

    async def alive(self, job_id: str) -> bool:
        return True

    async def cancel(self, job_id: str, by: str) -> bool:
        return False


@dataclasses.dataclass
class Case:
    """One kind launched for one seat (and its device) with one arguments: the places the spec says they name, the
    grant.open the service sent, the places the job's Fleet.opened lets through, and what failed on the way."""

    kind: str
    seat: Seat | None
    device: str | None
    given: dict[str, object]
    named: frozenset[str]
    opened: Opened | None = None
    opens: frozenset[str] = frozenset()
    failed: str = ""

    def said(self) -> str:
        """The case in the code's words: the kind, who asked, and its arguments, a machine's place by its host."""
        seat = "the service itself" if self.seat is None else "/".join(filter(None, self.seat))
        device = f" (device {self.device})" if self.device else ""
        shown = {k: f"<a place on {v.get('host', 'no host')}>" if k == "place" else v for k, v in self.given.items()}
        return f"{self.kind} asked by {seat}{device} with {json.dumps(shown, sort_keys=True)}"

    def sent(self) -> str:
        """The grant.open the service sent for the case's job: its target and hosts, and the key holder's answer."""
        if self.opened is None:
            return "no grant.open sent"
        params, answer = self.opened.params, self.opened.refused or "opened"
        return f"grant.open target {params.get('target')!r} hosts {params.get('hosts', '')!r}: {answer}"

    def spec(self) -> frozenset[str]:
        """The places the spec says the job opens: every one, those its arguments name, or none."""
        rule = GRANTED[self.kind].hosts
        return frozenset(PLACES) if rule == EVERY else frozenset() if rule == NONE else self.named

    def served(self) -> frozenset[str] | None:
        """The places the service's grant.open names, read as the key holder reads them: every one for an every-host
        kind, its hosts for a hosted one, else its target; None where it opened none."""
        if self.opened is None or self.opened.grant is None:
            return None
        allowed, params = keys.GRANTS[self.kind], self.opened.params
        if allowed.every_host:
            return frozenset(PLACES)
        if allowed.hosted:
            return frozenset(filter(None, str(params.get("hosts", "")).split(",")))
        return frozenset({str(params["target"])})


Callers = list[tuple[Seat | None, str | None]]


def _callers(kind: str) -> Callers:
    """Each seat the spec lets ask for kind (None: the service's own), with each device of the bound where the seat is
    a device's."""
    seats: list[Seat | None] = [*sorted(ADMITTED.get(kind, NO_ONE), key=str)] or [None]
    devices: dict[Seat | None, Sequence[str | None]] = dict.fromkeys((COMPUTER, AGENT, EDITOR, PAGE), DEVICES)
    return [(seat, device) for seat in seats for device in devices.get(seat, [None])]


async def _opens(folder: Path, job_id: str, home: Path) -> tuple[frozenset[str], str]:
    """The places of PLACES the job's opening.Fleet.opened lets past its check against its grant, its context read from
    the inputs file launch wrote by the job's own reader (main.Job._named), and any other refusal it said."""
    home.mkdir(parents=True)
    ran = job.Job(None, _unit(job_id), invocation="0" * 32, runtime=home, home=str(home), account=os.getuid() + 1)
    handle = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        ran._named({"id": job_id}, [handle])
        ctx = job.Context(ran)
        let, said = set[str](), ""
        for place in PLACES:
            try:
                await opening.Fleet().opened(ctx, place, ())
            except _Past:
                let.add(place)
            except Unopened as refused:
                if not str(refused).startswith(opening.UNNAMED.split("{target}")[0].format(host=place)):
                    said += f" {place}: {refused};"
        return frozenset(let), said
    finally:
        os.close(handle)


async def _released(holder: Holder, grant: str, job_id: str) -> dict[tuple[str, str], bool]:
    """What the key holder answers grant's job, redeemed from its own unit, for every verb and entry, and status.facts
    and status.keyed for every place: true where the call was let past the grant's check."""
    peer = Peer(103, Role.JOB, _slice(job_id))
    redeemed = await holder.dispatch(api.Request(keys.REDEEM, {"grant": grant}), peer)
    assert "result" in redeemed, redeemed
    calls = [
        (verb, entry, method, {"name": entry, **extra})
        for verb, (method, extra) in WIRE_VERBS.items()
        for entry in _entries()
    ] + [(method, place, method, {"host": place}) for method in FACTS for place in PLACES]
    answered: dict[tuple[str, str], bool] = {}
    for verb, entry, method, params in calls:
        reply = await holder.dispatch(api.Request(method, params), peer)
        answered[verb, entry] = "result" in reply or reply["error"]["data"]["code"] not in UNGRANTED
    return answered


def _entries() -> list[str]:
    """Every name the key holder's store knows, the fleet's bare and with a host as its owner, a host's bare and with
    each place as its owner, and a name it does not know."""
    found = ["no_such_secret"]
    for name in sorted({row.name for row in ROWS} | set(store.ADDED)):
        found += [name, *(f"{name}@{place}" for place in (PLACES if name in HOSTS_OWN else HOSTS[:1]))]
    return found


def _spec_releases(kind: str, verb: str, entry: str, opens: frozenset[str]) -> tuple[bool, bool]:
    """What the spec says of kind's grant and entry by verb, or of status's facts of a place: whether it may be released
    (its name listed for verb, of its own scope, and a host's own only for a place the job opens: the property) and
    whether it must be (so, and its owner a name a host can have, which the listed machines' place is not)."""
    spec = GRANTED[kind]
    if verb in FACTS:
        may = "facts" in spec.flags and entry in opens
        return may, may and entry in HOSTS
    name, at, owner = entry.partition("@")
    may = name in getattr(spec, verb) and (name in HOSTS_OWN) == bool(at) and (not at or owner in opens)
    return may, may and (not at or owner in HOSTS)


@dataclasses.dataclass
class Swept:
    """Every case, and the key holder's answers for each grant of its own (kind, target, hosts), with the case that
    opened it."""

    cases: list[Case]
    answers: list[tuple[Case, dict[tuple[str, str], bool]]]


async def _swept(tmp_path: Path, short: Path, monkeypatch: pytest.MonkeyPatch) -> Swept:
    """Every kind, for every seat the spec lets ask for it, with every arguments of the bound, launched by the service's
    own jobs, plans and grants (main.parts' Jobs.launch, the starter's Units._opened) against a real key holder; each
    job's hosts put to Fleet.opened; each grant of its own redeemed and asked every call."""
    holder = _unsealed(tmp_path / "keys")
    opened: dict[str, Opened] = {}

    async def connect(*_: object, **__: object) -> _Forwarded:
        return _Forwarded(holder, opened)

    def past(ctx: object) -> object:
        raise _Past

    monkeypatch.setattr(client.Keys, "connect", connect)
    monkeypatch.setattr(opening, "home", past)
    made: list[_Starting] = []

    def units(granted: starter.Grants) -> _Starting:
        made.append(_Starting(granted))
        return made[-1]

    swept = Swept([], [])
    seen: set[tuple[str, str, str]] = set()
    async with _service(tmp_path, short, SimpleNamespace(made=units, work=job.WORK), Fleet(), monkeypatch) as parts:
        for kind in sorted(parts.jobs.plans):
            plan = parts.jobs.plans[kind]
            for seat, device in _callers(kind):
                for given, named in _given(kind):
                    given = {**given, **({jobs.ASKER: device or ""} if plan.asker else {})}
                    case = Case(kind, seat, device, given, named)
                    swept.cases.append(case)
                    job_id = secrets.token_hex(runs.ID_HEX // 2)
                    try:
                        await parts.jobs.launch(job_id, kind, given, agent=seat == AGENT)
                    except Exception as error:
                        case.failed = f" launch raised {type(error).__name__}: {error};"
                    case.opened = opened.get(job_id)
                    folder = made[-1].folders.get(job_id)
                    if folder is None:
                        case.failed += " the starter was never asked;"
                        continue
                    case.opens, said = await _opens(folder, job_id, tmp_path / "homes" / job_id)
                    case.failed += said
                    if case.opened is None or case.opened.grant is None:
                        continue
                    params = case.opened.params
                    key = (kind, str(params["target"]), str(params.get("hosts", "")))
                    if key not in seen:
                        seen.add(key)
                        swept.answers.append((case, await _released(holder, case.opened.grant, job_id)))
    return swept


# ----------------------------------------------------------------------------------------------------- the tests ----


def test_grants_is_the_spec_s_and_the_spec_names_every_kind_and_every_host_s_own_secret() -> None:
    """GRANTS holds, for each kind, exactly what the spec grants it (in place of a copy of GRANTS kept by hand); the
    spec names every kind of job and every secret that is a host's own; and no kind is both given hosts by its plan and
    handed machines, which grant.open's hosts would then name in two senses."""
    assert set(GRANTED) == set(keys.GRANTS) == set(names.JOB_KINDS)
    assert {kind: spec.allowed() for kind, spec in GRANTED.items()} == dict(keys.GRANTS)
    added = {name for name, (scope, _) in store.ADDED.items() if scope == "host"}
    assert {row.name for row in ROWS if row.scope == "host"} | added == HOSTS_OWN
    assert [kind for kind, allowed in keys.GRANTS.items() if allowed.hosted and allowed.handed] == []


async def _admitted(
    tmp_path: Path, short: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[dict[str, str | None], dict[Seat, frozenset[str]]]:
    """The verb of each method of the service's own registry of operations (main.parts), and admission.table over it
    by seat."""
    made = SimpleNamespace(made=_Starting, work=job.WORK)
    async with _service(tmp_path, short, made, Fleet(), monkeypatch) as parts:
        seats = admission.table(parts.api.operations)
        verbs = {method: operation.verb for method, operation in parts.api.operations.items()}
        return verbs, {(str(role), kind and str(kind)): m for (role, kind), m in seats.items()}


def test_each_method_is_admitted_to_exactly_the_seats_the_spec_names(
    tmp_path: Path, short: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Over the service's own registry of operations (main.parts), every method by every seat: admission.table admits
    it exactly where ADMITTED names the seat, the seats are the table's, and every method is in the spec, none else."""
    verbs, seats = asyncio.run(_admitted(tmp_path, short, monkeypatch))
    methods = set(verbs)
    assert set(seats) == SEATS
    assert sorted(methods ^ set(ADMITTED)) == [], "a method the service serves and the spec names not, or the reverse"
    wrong = [
        f"{method} by {'/'.join(filter(None, seat))}: {'admitted' if method in seats[seat] else 'refused'}"
        for method in sorted(methods)
        for seat in sorted(SEATS, key=str)
        if (method in seats[seat]) != (seat in ADMITTED[method])
    ]
    assert wrong == [], "admission differs from the spec:\n" + "\n".join(wrong)


def test_the_seats_keep_the_rules_the_spec_is_written_to(
    tmp_path: Path, short: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The rules ADMITTED keeps, over the same table: an agent is admitted to nothing a computer is not, an editor to
    hello alone; the scheduler's kick and the fleet's opt-in are root's and a job's alone, and neither is admitted to a
    person's verb (admission.PERSONS); the page is admitted to no verb BARRED keeps from it, and what is barred as a
    secret, by its verb or its name (aw vault's list, a method of no verb), is a computer's alone."""
    verbs, seats = asyncio.run(_admitted(tmp_path, short, monkeypatch))

    def of(said: frozenset[str], named: bool = False) -> frozenset[str]:
        return frozenset(m for m, verb in verbs.items() if verb in said or (named and verb is None and m in said))

    assert seats[AGENT] <= seats[COMPUTER] and seats[EDITOR] == {"hello"}
    assert {seat for seat in SEATS if seats[seat] & {schedule.KICK, api.FLEET_OPTED}} <= {ROOT, JOB}
    assert not (seats[ROOT] | seats[JOB]) & of(admission.PERSONS)
    assert not seats[PAGE] & of(frozenset().union(*admission.BARRED.values()))
    secret = of(admission.BARRED[admission.Barred.SECRET], named=True)
    assert secret and [seat for seat in sorted(SEATS, key=str) if seats[seat] & secret] == [COMPUTER]


def test_the_job_reads_a_hosted_kind_s_hosts_by_the_service_s_own_plan(
    tmp_path: Path, short: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """opening.hosted_plans names exactly the kinds the spec gives hosts by their plan's reached, which GRANTS marks
    hosted, and for each the very reached the service's own plan for that kind calls (card L68b)."""

    async def plans() -> dict[str, object]:
        made = SimpleNamespace(made=_Starting, work=job.WORK)
        async with _service(tmp_path, short, made, Fleet(), monkeypatch) as parts:
            return {kind: plan.reached for kind, plan in parts.jobs.plans.items()}

    reached = asyncio.run(plans())
    spec = {kind for kind, granted in GRANTED.items() if granted.hosts == REACHED}
    assert set(opening.hosted_plans()) == spec == {kind for kind, allowed in keys.GRANTS.items() if allowed.hosted}
    unshared = sorted(kind for kind, plan in opening.hosted_plans().items() if plan.reached is not reached[kind])
    assert unshared == [], "the job reads these kinds' hosts by another function than the service's plan"


def test_every_job_opens_the_hosts_its_grant_names_and_is_released_only_what_its_kind_lists(
    tmp_path: Path, short: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every kind, for every seat that may ask for it, with every arguments of the bound: (1) the places its job's
    Fleet.opened lets through are the hosts the spec says its arguments name, and the service's grant.open names the
    same, read as the key holder reads it; (2) the key holder releases, on each grant redeemed by its job, a name only
    where the spec lists it for the verb, and a host's own entry, and status's facts, only for those hosts."""
    swept = asyncio.run(_swept(tmp_path, short, monkeypatch))
    hosts: list[str] = []
    for case in swept.cases:
        spec, served = case.spec(), case.served()
        if case.failed:
            hosts.append(f"{case.said()}:{case.failed}")
        elif case.opens != spec:
            opens = f"its job opens {sorted(case.opens)}, the spec's {sorted(spec)}"
            hosts.append(f"{case.said()}: {opens} ({case.sent()})")
        elif served is None:
            hosts.append(f"{case.said()}: no grant was opened ({case.sent()})")
        elif GRANTED[case.kind].hosts != NONE and served != spec:
            hosts.append(f"{case.said()}: its grant names {sorted(served)}, the spec's {sorted(spec)}")
    released: list[str] = []
    for case, answered in swept.answers:
        for (verb, entry), answer in sorted(answered.items()):
            may, must = _spec_releases(case.kind, verb, entry, case.spec())
            if answer and not may:
                released.append(f"{case.said()}: {verb} {entry} released, which the spec never grants")
            elif must and not answer:
                released.append(f"{case.said()}: {verb} {entry} refused, which the spec grants")
    assert {case.kind for case, _ in swept.answers} == set(GRANTED), "a grant of every kind, asked"
    assert hosts == [], "(1) the hosts a job opens and the hosts its grant names differ:\n" + "\n".join(hosts)
    assert released == [], "(2) the key holder releases other than the spec:\n" + "\n".join(released)
