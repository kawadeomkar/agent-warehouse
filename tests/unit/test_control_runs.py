"""The screens of a new VM and of the runs, lib/claude_vm/control/service/page/runs.py, with its script, runs.js
(docs/architecture/engine/11-control.md §16.11; card L37).

/new is a form written by hand, held before the fact by the deploy operation's own validate_only, as the session's
caller, so a value off its pattern, a host the fleet has not and a lock another job holds are said before anything is
asked. Create asks deploy alone, with the form's request_id and `then: signin`: its admission refuses what
validate_only said, answers a repeat of the request (a second tap, a reload) with its own job though that job still
holds its locks, and names the approval a create waits for, whose page the form links. Each job answers 303 to its
run's screen. /runs lists the jobs L21d's logs answers, and /runs/<id> is one run, which the page's script draws from
its stream through textContent, resumed by its own cursor, a Cancel only while the job may be cancelled. The run's
screen reads the sign-in attempts its create started, so the create, the sign-in card and the paste field are one
screen with no further tap: three taps make a VM and reach the sign-in. A paste is held to the form of the code
claude.ai shows before it is sent, the card says how soon to paste it from claude_signin_code_seconds as the
controller keeps it, and the lines it offers name the host in a fleet of several. The jobs here are stand-ins that
write their events and exit record at once, in the test's own process; no browser runs (L41's browser job does), so
the script's own half is held by reading it alone.
"""

from __future__ import annotations

import contextlib
import dataclasses
import functools
import html
import html.parser
import json
import re
import urllib.parse
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

import httpx2
import pytest
from test_control_approvals import Unit
from test_control_screens import VMIDS, Standing, _words

from claude_vm.control import layer, names
from claude_vm.control.job import verbs
from claude_vm.control.service import (
    admission,
    api,
    approvals,
    audit,
    capacity,
    jobs,
    listing,
    main,
    settings,
    signins,
    store,
)
from claude_vm.control.service.page import app as page_app
from claude_vm.control.service.page import runs, session, stream
from claude_vm.fleet import overrides, registry
from claude_vm.secret import Secret

NAME = "control.stand-in.ts.net"
ORIGIN = f"https://{NAME}"
PHONE = "100.64.0.7"
NOW = 1_000_000
PAGE = "https://claude.ai/oauth/authorize?z-" + "c" * 43
GOOD = "l37-good-code#" + "s" * 43
REFUSED = (
    "Couldn't log in: That code wasn't accepted. It may be incomplete, expired, already used, or from an earlier"
    " sign-in attempt. Sign in again to get a new code."
)
IDENTITY = "agent-warehouse-" + "f" * 32
SCRIPT = (page_app.TEMPLATES.parent / "static" / "runs.js").read_text()


def _signin(job: str, given: Mapping[str, object], state: str, text: str) -> dict[str, object]:
    held = {
        "id": given["attempt"],
        "identity": given["identity"],
        "machine": given["machine"],
        "state": state,
        "page": PAGE,
        "full_page": "",
        "port": None,
        "again": False,
        "unit": f"aw-signin-{job}",
        "invocation": "",
        "began": 1.0,
        "login": None,
    }
    data = {"attempt": given["attempt"], "lasts": 600, "held": held}
    return {"kind": signins.EVENT, "machine": given["machine"], "text": text, "data": data}


@dataclass
class Starter:
    """The job units, stood in: each job writes its events and its exit record as it starts, a deploy's those of a
    create, a sign-in's start claude waiting with its page, and a code's claude's answer to the code put for it; a job
    named in held, or every job while kept, stays alive."""

    codes: dict[str, str] = field(default_factory=dict)
    held: set[str] = field(default_factory=set)
    kept: bool = False
    started: list[tuple[str, str]] = field(default_factory=list)

    async def start(
        self, job: str, folder: Path, method: str, arguments: Mapping[str, object], hosts: tuple[str, ...] = ()
    ) -> None:
        self.started.append((job, method))
        events: list[dict[str, object]] = []
        if method == names.DEPLOY:
            stages = [
                {"key": key, "label": label, "steps": [], "each_machine": False, "quiet": False}
                for key, label in (("provision", "Create and start"), ("configure", "Configure"))
            ]
            declared = {"verb": "deploy", "stages": stages, "title": "Create delta", "host": "", "check": False}
            events = [
                {"kind": "run.declared", "machine": None, "text": "", "data": {**declared, "started": None}},
                {"kind": "stage", "machine": None, "text": "provision", "data": {}},
                {"kind": "stage", "machine": None, "text": "provision", "data": {"outcome": "done"}},
                {"kind": "end", "machine": None, "text": "", "data": {"outcome": "succeeded"}},
            ]
        elif method == signins.START:
            events = [_signin(job, arguments, "waiting", "claude waits for its code")]
        elif method == signins.COMPLETE:
            good = self.codes.pop(job) == GOOD
            events = [_signin(job, arguments, "signed_in" if good else "failed", "signed in" if good else REFUSED)]
        lines = [json.dumps({"seq": seq, "time": NOW, **event}) for seq, event in enumerate(events, 1)]
        (folder / jobs.EVENTS).write_text("".join(f"{line}\n" for line in lines))
        if job not in self.held and not self.kept:
            (folder / "job.json").write_text(json.dumps({"outcome": "succeeded"}))

    def busy(self) -> bool:
        return False

    async def alive(self, job: str) -> bool:
        return job in self.held or self.kept

    async def cancel(self, job: str, by: str) -> bool:
        return True


@dataclass
class Screens:
    client: httpx2.AsyncClient
    store: store.Store
    starter: Starter
    folder: Path
    cookie: dict[str, str]
    logs: list[object]
    fleet: list[str]
    reported: dict[str, object]

    async def get(self, path: str, cookie: bool = True) -> httpx2.Response:
        headers = {"x-forwarded-for": PHONE, "x-forwarded-host": NAME}
        return await self.client.get(path, headers={**headers, **(self.cookie if cookie else {})})

    async def post(self, path: str, body: str | bytes, kind: str = runs.FORM) -> httpx2.Response:
        headers = {
            "x-forwarded-for": PHONE,
            "x-forwarded-host": NAME,
            "origin": ORIGIN,
            "sec-fetch-site": "same-origin",
        }
        return await self.client.post(path, content=body, headers={**headers, **self.cookie, "content-type": kind})

    async def call(self, method: str, **params: object) -> dict[str, Any]:
        answer = await self.post(f"/call/{method}", json.dumps(params), "application/json")
        return answer.json()

    async def attempts(self, job: str, until: str, most: int = 400) -> dict[str, Any]:
        import asyncio

        for _ in range(most):
            said = (await self.get(f"/runs/{job}/signins")).json()
            if said["attempts"] and said["attempts"][-1]["state"] == until:
                return said
            await asyncio.sleep(0.01)
        raise AssertionError(f"no attempt of {job} came to {until}: {said}")

    async def rows(self, query: str) -> list[tuple[object, ...]]:
        return await self.store.read(lambda connection: connection.execute(query).fetchall())


WAITED = "a" * 32


async def _gate(
    method: str, verb: str | None, given: Mapping[str, object], request: str, caller: api.Caller, made: jobs.Jobs
) -> Mapping[str, object] | None:
    if given.get("repos") == "then-differs":
        raise api.Refused(approvals.THEN_DIFFERS, approval=WAITED)
    if given.get("repos") != "needs-approval":
        return None
    link = f"{ORIGIN}{approvals.PAGE}{WAITED}"
    raise api.Refused(approvals.REQUIRED, approval=WAITED, link=link, operation=method, digest="0" * 64)


@contextlib.asynccontextmanager
async def _screens(
    tmp_path: Path, code_seconds: int = 120, read: Callable[[], Awaitable[Sequence[str] | None]] | None = None
) -> AsyncIterator[Screens]:
    folder = tmp_path / "jobs"
    folder.mkdir()
    starter = Starter()
    answers: list[object] = []
    fleet, reported = ["nuc", "pve"], {"pve": _pve(), "nuc": {}}

    async def status(given: Mapping[str, object], caller: api.Caller) -> object:
        return {"now": NOW, "hosts": dict(reported), "read_job": "0" * 16}

    async def documents() -> object:
        return {"hosts": dict(reported)}

    async def sizes(host: str) -> Mapping[str, object]:
        return capacity.sized(layer.of(None, {}), host)

    async def logs(given: Mapping[str, object], caller: api.Caller) -> object:
        if answers:
            raise api.Refused("internal")
        return await listed.handler(given, caller)

    async def hosts() -> list[str]:
        return list(fleet) if read is None else list(await read() or ())

    async def machines(verb: str, arguments: Mapping[str, object]) -> list[approvals.Machine]:
        named = arguments.get("names")
        return [approvals.Machine(name, IDENTITY, 106) for name in named or [] if name == "delta"]

    async def put(job: str, name: str, value: Secret) -> None:
        starter.codes[job] = value.reveal()

    async def whois(address: str) -> str | None:
        return {PHONE: "nPHONE1"}.get(address)

    async def rewrite(devices: object) -> None:
        return None

    async def seconds() -> int:
        return code_seconds

    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        await opened.write(
            lambda connection: connection.execute(
                "INSERT INTO devices (name, kind, node, added_at) VALUES ('phone1', 'computer', 'nPHONE1', 0)"
            )
        )
        trail = await audit.Trail.open(opened, path=str(tmp_path / "no-journal"), clock=lambda: NOW)
        made = jobs.Jobs(opened, starter, trail.job, folder=folder, step=0.01, gate=_gate)
        listed = listing.operation(opened, folder)
        held = signins.Signins(opened, made, trail.job, machines, put=put, wait=2.0)
        sized = main._sizing(verbs.operation(made, hosts), hosts, lambda identity: None, documents, sizes)
        deploy, differs = held.then(sized), approvals.REFUSALS[approvals.THEN_DIFFERS]
        operations = (
            made.follower(),
            made.canceller(starter.cancel),
            api.Operation("status", "status", status),
            api.Operation(settings.SHOWN, "settings", functools.partial(settings._shown, opened, settings.alone)),
            dataclasses.replace(listed, handler=logs),
            dataclasses.replace(deploy, refusals={**deploy.refusals, approvals.THEN_DIFFERS: differs}),
            *held.operations(),
        )
        served = api.Api("3.1.0", operations, audit=trail.refused)
        admitted = admission.Admission(served, opened, {}, rewrite, clock=lambda: NOW)
        page = page_app.Page(
            NAME, served, admitted, made, Keys(), trail.act, whois, signins=held, code_seconds=seconds, hosts=hosts
        )
        token = await session.opened(opened, "phone1", "nPHONE1")
        assert token is not None
        transport = httpx2.ASGITransport(app=page_app.application(page))
        async with httpx2.AsyncClient(transport=transport, base_url="http://localhost") as client:
            cookie = {"cookie": f"{session.COOKIE}={token}"}
            yield Screens(client, opened, starter, folder, cookie, answers, fleet, reported)
        await held.aclose()
        await made.aclose()
        await trail.aclose()


def _pve() -> dict[str, object]:
    """pve's newest document as its read wrote it: its one node, pve (16 threads, 64 GiB, 20 GiB in use), read whole by
    the read's own capacity rows, and alpha on it."""
    from claude_vm.status import model

    node = {"node": "pve", "status": "online", "maxcpu": 16, "cpu": 0.25, "maxmem": 64 << 30, "mem": 20 << 30}
    rows = model.status_clean(model.status_capacity([node], [], "", ""))
    return {"read_job": "0" * 16, "read_at": NOW - 120, "report": {"vms": [{"name": "alpha"}], "capacity": rows}}


class Keys:
    async def put(self, name: str, value: str) -> None:
        raise AssertionError("no secret is put here")

    async def input(self, job: str, name: str, value: str) -> None:
        raise AssertionError("no input is put here")


def _form(**given: str) -> str:
    import urllib.parse

    return urllib.parse.urlencode(given)


def _hrefs(body: str) -> list[str]:
    return re.findall(r'href="([^"]*)"', body)


class _Drawn(html.parser.HTMLParser):
    """A drawn form's fields said refused (each small class="err", by its data-for), each input's name, value and
    whether it is checked, in order, each host's room as its card says it (data-room), and the text of the elements
    SAID names by their id, and which of them are hidden."""

    SAID: Final = frozenset({"summary", "sizeheld", "login", "repos-default"})

    def __init__(self) -> None:
        super().__init__()
        self.refused: set[str] = set()
        self.inputs: list[tuple[str, str, bool]] = []
        self.rooms: dict[str, str] = {}
        self.said: dict[str, str] = {}
        self.hidden: set[str] = set()
        self.into: dict[str, str] | None = None
        self.key = ""
        self.form: dict[str, str | None] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        given = dict(attrs)
        if tag == "small" and given.get("class") == "err":
            self.refused.add(str(given.get("data-for")))
        elif tag == "input" and given.get("name"):
            self.inputs.append((str(given["name"]), str(given.get("value") or ""), "checked" in given))
        elif tag == "form" and given.get("id") == "new":
            self.form = given
        elif given.get("data-room") is not None:
            self.into, self.key = self.rooms, str(given["data-room"])
            self.rooms[self.key] = ""
        elif given.get("id") in self.SAID:
            self.into, self.key = self.said, str(given["id"])
            self.said[self.key] = ""
            if "hidden" in given:
                self.hidden.add(self.key)

    def handle_data(self, data: str) -> None:
        if self.into is not None:
            self.into[self.key] += data

    def handle_endtag(self, tag: str) -> None:
        self.into = None

    def offered(self, name: str) -> list[str]:
        """The values of the inputs of that name, in order."""
        return [value for each, value, _ in self.inputs if each == name]

    def value(self, name: str) -> str | None:
        """The value of the input of that name that a post sends: the checked one of a group, else the one."""
        found = [(value, checked) for each, value, checked in self.inputs if each == name]
        chosen = [value for value, checked in found if checked]
        return chosen[0] if chosen else found[0][0] if len(found) == 1 else None


def _drawn(body: str) -> _Drawn:
    drawn = _Drawn()
    drawn.feed(body)
    drawn.close()
    return drawn


class _Screen(html.parser.HTMLParser):
    """A runs screen's parts: its links in order, the filters' (each chip's link, the one current), each run's row
    (its job), each element by id (its attributes and words), each step (its mark, its time's datetime and words,
    a skip's words), each Ready card (its machine, whether hidden, its link), and the lines Copy gives."""

    VOID = frozenset({"input", "br", "img", "meta", "link", "hr", "source", "use"})

    def __init__(self) -> None:
        super().__init__()
        self.links: list[str] = []
        self.chips: list[str] = []
        self.current: list[str] = []
        self.rows: list[str] = []
        self.ids: dict[str, dict[str, str | None]] = {}
        self.said: dict[str, list[str]] = {}
        self.steps: list[list[str | None]] = []
        self.ready: list[list[object]] = []
        self.copies: list[str] = []
        self.within: list[tuple[str, dict[str, str | None]]] = []

    def _in(self, test: Callable[[str, dict[str, str | None]], bool]) -> bool:
        return any(test(tag, given) for tag, given in self.within)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        given = dict(attrs)
        href, classes = given.get("href"), str(given.get("class") or "").split()
        if tag == "a" and href is not None:
            self.links.append(href)
            if "chip" in classes:
                self.chips.append(href)
                self.current += [href] if given.get("aria-current") == "page" else []
            if given.get("data-job") is not None:
                self.rows.append(str(given["data-job"]))
            if self.ready and self._in(lambda _, one: one.get("data-ready") is not None):
                self.ready[-1][2] = href
        if given.get("data-copy") is not None:
            self.copies.append(str(given["data-copy"]))
        if given.get("data-ready") is not None:
            self.ready.append([str(given["data-ready"]), "hidden" in given, ""])
        if tag == "li" and self._in(lambda _, one: one.get("id") == "steps"):
            self.steps.append([str(given.get("class")), None, None, None])
        if tag == "time" and self.steps and self._in(lambda _, one: one.get("id") == "steps"):
            self.steps[-1][1:3] = [given.get("datetime"), ""]
        if given.get("id") is not None:
            self.ids[str(given["id"])] = given
            self.said[str(given["id"])] = []
        if tag not in self.VOID:
            self.within.append((tag, given))

    def handle_endtag(self, tag: str) -> None:
        while self.within:
            if self.within.pop()[0] == tag:
                break

    def handle_data(self, data: str) -> None:
        for tag, given in self.within:
            if given.get("id") is not None:
                self.said[str(given["id"])].append(data)
            if tag == "time" and self.steps:
                self.steps[-1][2] = f"{self.steps[-1][2] or ''}{data}"
            if tag == "small" and self.steps:
                self.steps[-1][3] = data

    def words(self, ident: str) -> str:
        return " ".join("".join(self.said.get(ident, [])).split())


def _screen(body: str) -> _Screen:
    parsed = _Screen()
    parsed.feed(body)
    parsed.close()
    return parsed


@pytest.mark.anyio
async def test_the_new_vm_form_offers_the_hosts_the_deploy_takes_never_the_listed_machines_section(
    tmp_path: Path,
) -> None:
    """Card L37, found live at L43's sitting (finding 16): the status read's hosts hold the listed machines' section,
    `machines`, which sorts first, so the form opened on it and Create with its defaults was refused
    deploy.host_unknown. Over a real opened fleet (service/opened.py) whose machines.yml lists a machine, the status
    read's hosts as it asks them (Fleet.fresh) and the deploy's (Fleet.hosts) each its own producer's: the form offers
    the deploy's hosts, its default one the deploy takes, and Create with the form's defaults is let in."""
    import test_control_opened as fleets

    from claude_vm.control.job import status_read
    from claude_vm.control.service import opened as opened_fleet
    from claude_vm.fleet import paths

    where = fleets._home(tmp_path / "fleet")
    (paths.fleet_dir(where) / "machines.yml").write_text("pi:\n  address: pi.example.net\n  user: pi\n")
    async with await store.Store.open(tmp_path / "fleet.sqlite") as kept:
        fleet = await opened_fleet.at(kept, status_read.Documents(tmp_path / "read"), tmp_path / "fleet", {})
        hosts, read = list(await fleet.hosts() or ()), set(await fleet.fresh())
        assert "machines" in read and "machines" not in hosts and hosts, (read, hosts)
        async with _screens(tmp_path, read=fleet.hosts) as screens:
            screens.reported.clear()
            screens.reported.update(dict.fromkeys(sorted(read), {}))
            shown = _drawn((await screens.get("/new")).text)
            request = shown.value("request_id")
            assert shown.offered("host") == hosts and shown.value("host") == hosts[0], shown.inputs
            assert request is not None and re.fullmatch("[0-9a-f]{32}", request), request
            created = await screens.post("/new", _form(name="delta", host=hosts[0], request_id=request))
    assert "No host of the fleet" not in created.text and created.status_code == 303, created.text


@pytest.mark.anyio
async def test_a_create_s_sign_in_no_status_read_finds_its_vm_for_is_said_on_the_run_s_card_with_its_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Card L37, found live at L43's sitting: a create's `Sign in to Claude when it is ready` whose VM no landed status
    read finds started nothing and said nothing. The run's sign-in card says it is waiting for the read, then, past
    CHAINED_MOST, that no sign-in was started, with the line that starts one."""
    monkeypatch.setattr(signins, "CHAINED_EVERY", 0.02)
    monkeypatch.setattr(signins, "CHAINED_MOST", 0.2)
    async with _screens(tmp_path) as screens:
        request = _drawn((await screens.get("/new")).text).value("request_id")
        assert request is not None
        created = await screens.post("/new", _form(name="zulu", host="pve", signin="on", request_id=request))
        job = created.headers["location"].removeprefix("/runs/")
        said = await screens.attempts(job, signins.UNSTARTED)
    (shown,) = said["attempts"]
    unfound = signins.UNFOUND_SAID.format(machine="zulu", most=0)
    login = "aw login zulu --only claude --host pve"
    assert (shown["machine"], shown["said"], shown["login"]) == ("zulu", unfound, login)


@pytest.mark.anyio
async def test_three_taps_make_a_vm_and_reach_the_sign_in_on_the_run_s_one_screen(tmp_path: Path) -> None:
    async with _screens(tmp_path) as screens:
        fleet = await screens.get("/")
        assert "/new" in _hrefs(fleet.text)
        opened = await screens.get("/new")
        assert opened.status_code == 200
        assert "Empty: the fleet's default VM." in _words(opened.text) and "with no sign-in after it" in runs.UNNAMED
        shown = _drawn(opened.text)
        request = shown.value("request_id")
        assert request is not None and "pve" in shown.offered("host") and shown.value("signin") == "on", shown.inputs
        created = await screens.post("/new", _form(name="delta", host="pve", signin="on", request_id=request))
        assert created.status_code == 303, created.text
        job = created.headers["location"].removeprefix("/runs/")
        assert created.headers["location"] == runs.path(job)
        given = (await screens.rows(f"SELECT kind, arguments FROM jobs WHERE id = '{job}'"))[0]
        assert given[0] == names.DEPLOY and json.loads(str(given[1]))["names"] == ["delta"]
        run = await screens.get(created.headers["location"])
        assert run.status_code == 200 and f'data-job="{job}"' in run.text and "/static/runs.js" in run.text
        said = await screens.attempts(job, "waiting")
        (attempt,) = said["attempts"]
        assert attempt["machine"] == "delta" and attempt["page"] == PAGE and attempt["offered"] is False
        assert said["paste"] == "2 minutes" and attempt["login"] == "aw login delta --only claude --host pve"
        assert 0 < attempt["left"] <= 600
        again = await screens.post("/new", _form(name="delta", host="pve", signin="on", request_id=request))
        assert again.headers["location"] == created.headers["location"]
        other = await screens.post("/new", _form(name="echo", host="nuc", request_id="r-echo"))
        echo = other.headers["location"].removeprefix("/runs/")
        assert echo != job and (await screens.get(f"/runs/{echo}/signins")).json()["attempts"] == []


@pytest.mark.anyio
async def test_a_second_tap_or_a_reload_while_the_create_runs_reaches_that_run_and_another_create_is_held(
    tmp_path: Path,
) -> None:
    async with _screens(tmp_path) as screens:
        screens.starter.kept = True
        body = _form(name="delta", host="pve", signin="on", request_id="r-kept")
        created = await screens.post("/new", body)
        job = created.headers["location"].removeprefix("/runs/")
        assert await screens.rows(f"SELECT state FROM jobs WHERE id = '{job}'") in ([("running",)], [("admitted",)])
        again = await screens.post("/new", body)
        assert (again.status_code, again.headers["location"]) == (303, runs.path(job))
        other = await screens.post("/new", _form(name="delta", host="pve", request_id="r-other"))
        assert other.status_code == 400
        assert runs.HELD.format(holder=job, kind="Create or configure", resource="vm:pve/delta") in other.text
        assert [one for one, _ in screens.starter.started].count(job) == 1
        assert len(await screens.rows("SELECT id FROM jobs")) == 1


@pytest.mark.anyio
async def test_the_form_is_held_by_the_deploy_operation_s_own_validate_only_before_anything_is_asked(
    tmp_path: Path,
) -> None:
    async with _screens(tmp_path) as screens:
        cases = {
            _form(name="delta", host="pve", cores="4", memory="8G", disk="64G", repos="my-app,my-lib"): ({}, []),
            _form(name="delta", host="pve", cores="16x"): (
                {"cores": "Not a whole number from 1 to 999 with no leading 0."},
                [],
            ),
            _form(name="", host="pve", signin="on"): ({"name": runs.UNNAMED}, []),
            _form(name="", host="pve"): ({}, []),
            _form(name="delta", host="nuc", repos="needs-approval"): ({}, []),
            _form(name="-delta", host="pve"): (
                {
                    "name": "Not " + "a VM's name: letters, digits, dots, underscores and"
                    " hyphens, starting with a letter or a digit."
                },
                [],
            ),
            _form(name="delta", host="elsewhere"): ({"host": runs.HOSTS["deploy.host_unknown"]}, []),
            _form(name="delta", host="pve", disk="64"): (
                {
                    "disk": "Not a whole number with G or T after it, capital"
                    " or small, the number from 1 to 999999 with no leading 0."
                },
                [],
            ),
        }
        for body, (refused, said) in cases.items():
            answer = (await screens.post("/new/check", body)).json()
            assert (answer["refused"], answer["said"]) == (refused, said), body
        line = (await screens.post("/new/check", next(iter(cases)))).json()["line"]
        assert line == "aw deploy delta --cores 4 --memory 8G --disk 64G --repos my-app,my-lib --host pve"
        assert (await screens.post("/new/check", _form(name="", host="pve"))).json()["line"] == "aw deploy --host pve"
        await screens.store.write(
            lambda connection: (
                connection.execute(
                    "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at)"
                    " VALUES ('1111222233334444', 'deploy', 'running', 'x', '{}', 0)"
                ),
                connection.execute(
                    "INSERT INTO job_locks (job, resource, mode)"
                    " VALUES ('1111222233334444', 'vm:pve/delta', 'exclusive')"
                ),
            )
        )
        held = (await screens.post("/new/check", _form(name="delta", host="pve"))).json()
        said = runs.HELD.format(holder="1111222233334444", kind="Create or configure", resource="vm:pve/delta")
        assert held["said"] == [said]
        assert await screens.rows("SELECT id FROM jobs") == [("1111222233334444",)]
        refused = await screens.post("/new", _form(name="delta", host="pve", cores="0", request_id="r1"))
        drawn = _drawn(refused.text)
        assert refused.status_code == 400 and drawn.refused == {"cores"}, drawn.refused
        assert (drawn.value("cores"), drawn.value("request_id"), drawn.value("size")) == ("0", "r1", "custom")
        locked = await screens.post("/new", _form(name="delta", host="pve", request_id="r2"))
        assert locked.status_code == 400
        assert said in _words(locked.text)
        waits = await screens.post("/new", _form(name="delta", host="nuc", repos="needs-approval", request_id="r3"))
        assert waits.status_code == 400 and runs.WAITING in _words(waits.text)
        assert (
            f"{approvals.PAGE}{WAITED}" in _hrefs(waits.text) and runs.approval_path(WAITED) == f"/approvals/{WAITED}"
        )
        assert await screens.rows("SELECT id FROM jobs") == [("1111222233334444",)]
        assert screens.starter.started == []
        assert (await screens.post("/new/check", "name=a&name=b")).status_code == 400
        assert (await screens.post("/new/check", "name=a&else=b")).status_code == 400


@pytest.mark.anyio
async def test_new_vm_takes_its_name_as_the_command_line_says_the_host_s_room_and_holds_a_size_no_node_could_hold(
    tmp_path: Path,
) -> None:
    """Card S3: the form's name is taken as `aw deploy` takes it (a_b made a-b, a word of two names refused, never
    half asked) and said free on its host or there already by that host's newest read, which Create configures at
    its own size, and said of no host whose names were not read; the host's room comes from the deploy's own
    validate_only, at its read; a size past the node's
    totals is refused under Size in deploy.too_large's words, Create held; nothing is asked of any of them. A list of
    the repositories running is followed, never asked again; the default a deploy with no --repos clones is
    github_projects' names, or every repository where the controller keeps none; and a redraw for a VM its host holds
    says its own size and no size sent, the sign-in's line, and the repositories uncut."""
    pve = runs.ROOM.format(free=12, threads=16, memory="44", total="64")
    too_large = runs.TOO_LARGE.format(host="pve", node="pve", threads="16", memory="64")
    rows = [
        (_form(name="delta", host="pve", size="large"), {}, runs.FREE.format(name="delta", host="pve")),
        (_form(name="alpha", host="pve", size="large"), {}, runs.THERE.format(name="alpha", host="pve")),
        (_form(name="ALPHA", host="pve"), {}, runs.THERE.format(name="ALPHA", host="pve")),
        (
            _form(name="a_b", host="pve"),
            {},
            f"{runs.HYPHENED.format(name='a-b')} {runs.FREE.format(name='a-b', host='pve')}",
        ),
        (_form(name="a,b", host="pve"), {"name": runs.SEVERAL}, ""),
        (_form(name="delta", host="pve", size="custom", cores="32", memory="8G"), {"size": too_large}, None),
        (_form(name="delta", host="pve", size="custom", cores="4", memory="96G"), {"size": too_large}, None),
        (_form(name="delta", host="nuc"), {}, ""),
    ]
    async with _screens(tmp_path) as screens:
        drawn = _drawn((await screens.get("/new")).text)
        assert drawn.offered("size") == list(runs.PRESETS) and drawn.value("size") == runs.SETTINGS, drawn.inputs
        assert drawn.rooms["pve"] == pve and drawn.rooms["nuc"] == runs.UNROOMED, drawn.rooms
        for body, refused, said in rows:
            answer = (await screens.post("/new/check", body)).json()
            assert (answer["refused"], answer["said"]) == (refused, []), body
            if said is not None:
                assert answer["name"] == said, (body, answer["name"])
            if "pve" in body and not refused:
                room = answer["room"]
                assert (room["host"], room["room"]) == ("pve", pve) and room["age"].startswith("read "), room
                assert answer["capacity"]["fits"] is True and answer["capacity"]["node"] == "pve", answer
            elif not refused:
                assert answer["room"] == {"host": "nuc", "room": runs.UNROOMED, "age": ""}, answer
        assert (await screens.post("/new/check", _form(name="delta", size="huge"))).status_code == 400
        read = runs.room(capacity.rooms({"hosts": {"pve": _pve()}})["pve"], NOW)
        assert read == runs.Place("pve", pve, "read 2 m ago"), read
        several = await screens.post("/new", _form(name="a,b", host="pve", request_id="r1"))
        assert several.status_code == 400 and _drawn(several.text).refused == {"name"}, several.text
        assert runs.SEVERAL in _words(several.text)
        assert await screens.rows("SELECT id FROM jobs") == [] and screens.starter.started == []
        assert drawn.form["data-list"] == names.LIST_GITHUB and drawn.form["data-following"] == "", drawn.form
        listing = "abcd000000000001"
        await screens.store.write(
            lambda connection: connection.execute(
                "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at, device)"
                " VALUES (?, ?, 'running', 'r-list', '{}', ?, 1)",
                (listing, names.LIST_GITHUB, NOW - 5),
            )
        )
        following = _drawn((await screens.get("/new")).text).form
        assert following["data-following"] == listing, following
        assert (following["data-projects"], following["data-default"]) == ("", runs.DEFAULT_ALL), following
        listed = ["my-app", "web"]
        await screens.store.write(
            lambda connection: connection.execute(
                "INSERT INTO settings (name, value, changed_at) VALUES (?, ?, 0)", (runs.PROJECTS, json.dumps(listed))
            )
        )
        named = runs.DEFAULT_NAMED.format(count="2 repositories")
        projected = _drawn((await screens.get("/new")).text)
        assert (projected.form["data-projects"], projected.form["data-default"]) == ("my-app,web", named), (
            projected.form
        )
        assert projected.said["summary"] == f"The host's settings · the default, {named} · signs in to Claude"
        assert {"sizeheld", "login"} <= projected.hidden, projected.hidden
        many = ",".join([*(f"repository-{number:02}" for number in range(45)), "-led"])
        body = _form(name="alpha", host="pve", size="large", repos=many, signin="on", request_id="r-held")
        held = _drawn((await screens.post("/new", body)).text)
        assert held.refused == {"repos"} and held.value("repos") == many, (held.refused, held.value("repos"))
        assert held.said["summary"] == f"{runs.HELD_SIZE} · 46 repositories · signs in to Claude", held.said
        assert "sizeheld" not in held.hidden and held.said["login"] == "aw login alpha --only claude --host pve"


@pytest.mark.anyio
async def test_new_vm_s_line_is_the_aw_deploy_the_form_asks_for_whole(tmp_path: Path) -> None:
    """Card S3: each form's command, whole, as the printer writes it, and the create it posts the same command: a
    preset's size, Custom's own, none for the host's settings or for a VM its host holds already, the repositories given
    exactly, the host given (left out of both lines where it is the fleet's one), the name as the command line takes it,
    and the sign-in's own line beside it while its box is ticked. A name that is a stage of deploy, which aw deploy at
    no terminal refuses, is refused under Name with no line and asks for nothing; a repository led by a hyphen, which
    --repos's pattern refuses, is refused under its field and makes no line."""
    login = "aw login delta --only claude --host pve"
    rows = [
        (_form(name="delta", host="pve", size="settings", signin="on"), "aw deploy delta --host pve", login),
        (_form(name="delta", host="pve", size="settings"), "aw deploy delta --host pve", ""),
        (
            _form(name="delta", host="pve", size="medium"),
            "aw deploy delta --cores 4 --memory 8G --disk 64G --host pve",
            "",
        ),
        (
            _form(name="delta", host="pve", size="large"),
            "aw deploy delta --cores 8 --memory 16G --disk 128G --host pve",
            "",
        ),
        (
            _form(name="delta", host="pve", size="medium", cores="2"),
            "aw deploy delta --cores 4 --memory 8G --disk 64G --host pve",
            "",
        ),
        (
            _form(name="delta", host="pve", size="custom", cores="2", memory="4G", disk="32G"),
            "aw deploy delta --cores 2 --memory 4G --disk 32G --host pve",
            "",
        ),
        (_form(name="delta", host="pve", size="custom", cores="2"), "aw deploy delta --cores 2 --host pve", ""),
        (_form(name="delta", host="pve", repos="my-app"), "aw deploy delta --repos my-app --host pve", ""),
        (
            _form(name="delta", host="pve", repos="my-app,my-lib,web"),
            "aw deploy delta --repos my-app,my-lib,web --host pve",
            "",
        ),
        (
            _form(name="delta", host="nuc", size="medium"),
            "aw deploy delta --cores 4 --memory 8G --disk 64G --host nuc",
            "",
        ),
        (_form(name="a_b", host="pve"), "aw deploy a-b --host pve", ""),
        (
            _form(name="alpha", host="pve", size="large", signin="on"),
            "aw deploy alpha --host pve",
            login.replace("delta", "alpha"),
        ),
        (_form(name="", host="pve", size="large"), "aw deploy --cores 8 --memory 16G --disk 128G --host pve", ""),
    ]
    staged = [_form(name=name, host="pve") for name in ("configure", "check", "ssh-config")]
    async with _screens(tmp_path) as screens:
        for number, (body, made, signs) in enumerate(rows):
            answer = (await screens.post("/new/check", body)).json()
            assert (answer["line"], answer["login"], answer["refused"]) == (made, signs, {}), body
            created = await screens.post("/new", f"{body}&request_id=r-line-{number}")
            assert created.status_code == 303, (body, created.text)
            job = created.headers["location"].removeprefix("/runs/")
            stored = json.loads(str((await screens.rows(f"SELECT arguments FROM jobs WHERE id = '{job}'"))[0][0]))
            asked = {
                name: value for name, value in stored.items() if name in ("names", "cores", "memory", "disk", "repos")
            }
            assert runs.line({**asked, "host": stored.get(verbs.HOSTED, "pve")}) == made, (body, stored)
            await screens.store.write(
                lambda connection: (
                    connection.execute("UPDATE jobs SET state = 'succeeded', ended_at = 1"),
                    connection.execute("DELETE FROM job_locks"),
                )
            )
        jobs_made = await screens.rows("SELECT count(*) FROM jobs")
        for body in staged:
            answer = (await screens.post("/new/check", body)).json()
            name = urllib.parse.parse_qs(body)["name"][0]
            assert (answer["line"], answer["refused"]) == ("", {"name": runs.stage_named(name)}), answer
            again = await screens.post("/new", f"{body}&request_id=r-{name}")
            assert again.status_code == 400 and _drawn(again.text).refused == {"name"}, again.text
        assert await screens.rows("SELECT count(*) FROM jobs") == jobs_made
        hyphened = (await screens.post("/new/check", _form(name="delta", host="pve", repos="-x,y"))).json()
        assert hyphened["line"] == "" and set(hyphened["refused"]) == {"repos"}, hyphened

    async def one() -> Sequence[str]:
        return ("pve",)

    (tmp_path / "one").mkdir()
    async with _screens(tmp_path / "one", read=one) as screens:
        opened = (await screens.get("/new")).text
        asked = _form(name="delta", host="pve", size="settings", signin="on")
        checked = (await screens.post("/new/check", asked)).json()
        typed = (await screens.post("/new/check", _form(name="delta", host="nuc", size="settings"))).json()
    assert '<code id="line">aw deploy</code>' in opened
    assert (checked["line"], checked["login"]) == ("aw deploy delta", "aw login delta --only claude")
    assert typed["line"] == "aw deploy delta --host nuc" and set(typed["refused"]) == {"host"}


@pytest.mark.anyio
async def test_a_paste_is_held_to_the_code_s_form_and_a_refused_code_offers_a_new_start_on_the_same_screen(
    tmp_path: Path,
) -> None:
    async with _screens(tmp_path, code_seconds=90) as screens:
        request = re.search(r'name="request_id" value="(\w+)"', (await screens.get("/new")).text)
        assert request is not None
        created = await screens.post("/new", _form(name="delta", host="pve", signin="on", request_id=request[1]))
        job = created.headers["location"].removeprefix("/runs/")
        first = (await screens.attempts(job, "waiting"))["attempts"][0]
        for pasted in ("not a code", "nohash", "#state", "code#", "a#b#c", "Paste code here if prompted > x#y"):
            answer = await screens.call(signins.COMPLETE, attempt=first["attempt"], code=pasted, request_id="c0")
            assert answer["error"]["data"]["code"] == f"{signins.COMPLETE}.{signins.CODE}:value", pasted
        assert [method for _, method in screens.starter.started].count(signins.COMPLETE) == 0
        wrong = "l37-wrong-code#" + "s" * 43
        sent = await screens.call(signins.COMPLETE, attempt=first["attempt"], code=wrong, request_id="c1")
        assert sent["result"]["state"] == "completing"
        said = await screens.attempts(job, "failed")
        assert said["paste"] == "90 seconds"
        assert (said["attempts"][0]["said"], said["attempts"][0]["offered"]) == (REFUSED, True)
        restarted = await screens.call(signins.START, machine="delta", request_id="s1")
        assert restarted["result"]["state"] == "starting"
        newest = (await screens.attempts(job, "waiting"))["attempts"]
        assert [one["attempt"] for one in newest] == [restarted["result"]["attempt"]]
        done = await screens.call(signins.COMPLETE, attempt=newest[0]["attempt"], code=GOOD, request_id="c2")
        assert done["result"]["state"] == "completing"
        ready = (await screens.attempts(job, "signed_in"))["attempts"][0]
        assert ready["code"] == "aw code delta --host pve" and ready["page"] == PAGE
        kept = [*await screens.rows("SELECT * FROM jobs"), *await screens.rows("SELECT * FROM signins")]
        assert GOOD not in repr(kept) and wrong not in repr(kept)


def test_a_code_s_form_is_one_word_of_two_parts_about_one_hash() -> None:
    cases = {
        GOOD: True,
        "x#y": True,
        "a-b_c.d~e#Z9": True,
        "": False,
        "x": False,
        "x#": False,
        "#y": False,
        "x#y#z": False,
        "x y#z": False,
        "x#y\n": False,
        "x#" + "y" * 4096: False,
        "https://claude.ai/oauth/code/callback?code=x#y": True,
    }
    assert {code: signins.coded(code) for code in cases} == cases
    assert re.compile(r"\^\[!-\"\$-~\]\{1,2047\}#\[!-\"\$-~\]\{1,2047\}\$").search(SCRIPT) is not None


@pytest.mark.anyio
async def test_runs_lists_what_logs_answers_and_a_run_s_screen_is_its_caller_s_with_cancel_only_while_open(
    tmp_path: Path,
) -> None:
    async with _screens(tmp_path) as screens:
        await screens.store.write(
            lambda connection: connection.executemany(
                "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at) VALUES (?, ?, ?, ?, '{}', ?)",
                [
                    ("aaaa000000000001", "deploy", "running", "r1", NOW - 120),
                    ("aaaa000000000002", "destroy", "failed", "r2", NOW - 60),
                    ("aaaa000000000003", signins.START, "failed", "r3", NOW - 30),
                ],
            )
        )
        screens.starter.held.add("aaaa000000000001")
        listed = await screens.get("/runs")
        assert listed.status_code == 200
        shown = _screen(listed.text)
        assert shown.rows == ["aaaa000000000003", "aaaa000000000002", "aaaa000000000001"]
        assert [link for link in shown.links if link.startswith("/runs/")] == [runs.path(one) for one in shown.rows]
        words = _words(listed.text)
        assert "Create or configure" in words and "Failed" in words and "aw logs" in shown.copies
        assert "Sign in to Claude" in words and signins.START not in words
        running = _screen((await screens.get("/runs/aaaa000000000001")).text)
        assert running.words("title") == "Create or configure" and "hidden" not in running.ids["cancel"]
        assert {"aw cancel aaaa000000000001", "aw logs aaaa000000000001 --follow"} <= set(running.copies)
        assert {"log", "steps", "live"} <= set(running.ids)
        ended = _screen((await screens.get("/runs/aaaa000000000002")).text)
        assert "hidden" in ended.ids["cancel"] and not [line for line in ended.copies if line.startswith("aw cancel")]
        for gone in ("/runs/aaaa000000000009", "/runs/AAAA000000000001", "/runs/x", "/runs/aaaa000000000009/signins"):
            assert (await screens.get(gone)).status_code == 404, gone
        for path in ("/runs", "/runs/aaaa000000000001", "/new"):
            unsigned = await screens.get(path, cookie=False)
            assert (unsigned.status_code, unsigned.headers["location"]) == (303, "/signin"), path
        assert (await screens.get("/runs/aaaa000000000001/signins", cookie=False)).status_code == 401
        # A job of every kind there is, each in plain words.
        await screens.store.write(
            lambda connection: connection.executemany(
                "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at)"
                " VALUES (?, ?, 'failed', ?, '{}', ?)",
                [(f"{at:016x}", kind, f"k{at}", NOW) for at, kind in enumerate(names.JOB_KINDS)],
            )
        )
        titled = TITLED.findall((await screens.get("/runs")).text)
        assert len(titled) == len(names.JOB_KINDS) + 3 and not set(titled) & set(names.JOB_KINDS), titled
        screens.logs.append("refused")
        unread = _words((await screens.get("/runs")).text)
        assert runs.UNLISTED.format(said="an internal error") in unread or "did not answer" in unread
        alone = await screens.get("/runs/aaaa000000000001")
        assert alone.status_code == 200 and _screen(alone.text).words("title") == "Create or configure"


# Each row's title in the runs' list.
TITLED = re.compile(r'<b class="runtitle">([^<]*)</b>')


def _declared(*stages: str) -> dict[str, object]:
    listed = [{"key": key, "label": key.capitalize()} for key in stages]
    return {"kind": "run.declared", "text": "", "data": {"title": "Create delta", "stages": listed}}


def _stage(key: str, at: object, outcome: str = "") -> dict[str, object]:
    return {"kind": "stage", "text": key, "time": at, "data": {"outcome": outcome} if outcome else {}}


def _ended(outcome: str = "succeeded") -> dict[str, object]:
    return {"kind": "end", "machine": None, "text": "", "data": {"outcome": outcome}}


# Each row: a create's state and its events, each with its own time as the job writes it (a missing time left out of
# its line, 10**400 an integer past a float's reach), and what its screen draws: each step's mark, with a skip's words,
# and datetime, whether
# "Cancelled before it started" shows, and whether delta's Ready card shows.
STEPS: Final = {
    "a stage that ended, half a second rounded up": (
        "succeeded",
        [_declared("provision", "configure"), _stage("provision", 10.25), _stage("provision", 48.75, "done")],
        [("done", "PT39S"), ("todo", None)],
        False,
        True,
    ),
    "one still running": ("running", [_declared("provision"), _stage("provision", 10)], [("now", None)], False, False),
    "one failed": (
        "failed",
        [_declared("provision"), _stage("provision", 10), _stage("provision", 114, "failed")],
        [("bad", "PT104S")],
        False,
        False,
    ),
    "one skipped, never started": (
        "succeeded",
        [_declared("template", "provision"), _stage("template", 9, "skipped"), _stage("provision", 10)],
        [("skip: skipped", None), ("now", None)],
        False,
        True,
    ),
    "a good end, its last two never begun": (
        "succeeded",
        [_declared("provision", "signin", "end"), _stage("provision", 10), _stage("provision", 20, "done"), _ended()],
        [("done", "PT10S"), ("skip: not run", None), ("skip: not run", None)],
        False,
        True,
    ),
    "a good run whose end is past the events read, so its last may have run": (
        "succeeded",
        [_declared("provision", "signin"), _stage("provision", 10), _stage("provision", 20, "done")],
        [("done", "PT10S"), ("todo", None)],
        False,
        True,
    ),
    "a failed end, its last never reached": (
        "failed",
        [_declared("provision", "signin"), _stage("provision", 20, "failed"), _ended("failed")],
        [("bad", None), ("todo", None)],
        False,
        False,
    ),
    "a missing time": (
        "succeeded",
        [_declared("provision"), {**_stage("provision", 0), "time": ...}, _stage("provision", 20, "done")],
        [("done", None)],
        False,
        True,
    ),
    "a time no float holds": (
        "succeeded",
        [_declared("provision"), _stage("provision", 10), _stage("provision", 10**400, "done")],
        [("done", None)],
        False,
        True,
    ),
    "a time that is no number, or before the start": (
        "succeeded",
        [_declared("a", "b"), _stage("a", "10"), _stage("a", 20, "done"), _stage("b", 30), _stage("b", 29, "done")],
        [("done", None), ("done", None)],
        False,
        True,
    ),
    "two machines began it, the first start counts": (
        "succeeded",
        [_declared("provision"), _stage("provision", 10), _stage("provision", 12), _stage("provision", 40, "done")],
        [("done", "PT30S")],
        False,
        True,
    ),
    "cancelled before its start": ("cancelled", [], [], True, False),
    "cancelled once it ran, declaring nothing": (
        "cancelled",
        [{"kind": "step", "text": "reading the host", "data": {}}],
        [],
        False,
        False,
    ),
}


@pytest.mark.anyio
async def test_a_step_s_time_is_its_events_and_a_run_cancelled_unstarted_says_so(
    tmp_path: Path,
) -> None:
    """The server draws a run's steps from logs' first page of its events by runs.js's rule (the browser job holds
    the two to one): a step's time is its outcome's less its first start's, and a time missing, out of a float's reach,
    not a number or out of order draws none, never a wrong one. A good create ends with its machine's Ready card."""
    async with _screens(tmp_path) as screens:
        for at, (row, (state, events, drawn, unstarted, ready)) in enumerate(STEPS.items()):
            job = f"bbbb{at:012d}"
            given = json.dumps({"names": ["delta"], verbs.HOSTED: "pve", verbs.MANY: True})
            await screens.store.write(
                lambda connection, job=job, state=state, given=given: connection.execute(
                    "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at)"
                    " VALUES (?, 'deploy', ?, ?, ?, ?)",
                    (job, state, f"r-{job}", given, NOW),
                )
            )
            (screens.folder / job).mkdir()
            lines = [{"seq": seq, "time": NOW, **event} for seq, event in enumerate(events, 1)]
            written = [json.dumps({key: value for key, value in line.items() if value is not ...}) for line in lines]
            (screens.folder / job / jobs.EVENTS).write_text("".join(f"{line}\n" for line in written))
            shown = _screen((await screens.get(f"/runs/{job}")).text)
            marked = [(f"{mark}: {note}" if note else mark, datetime) for mark, datetime, _, note in shown.steps]
            assert marked == drawn, row
            # Under its row's title, not the one its events declare.
            assert shown.words("title") == "Create or configure delta", row
            assert ("hidden" not in shown.ids["unstarted"]) is unstarted, row
            assert [(machine, not hidden) for machine, hidden, _ in shown.ready] == [("delta", ready)], row
        assert shown.ready[0][2] == "/vm/pve/delta" and "aw code delta --host pve" in shown.copies


@pytest.mark.anyio
async def test_the_runs_filters_keep_a_view_of_what_logs_answered_by_links_runs_path_makes_whole(
    tmp_path: Path,
) -> None:
    """All, Running, Failed and Mine keep the rows logs answered the caller, newest first, and a host's runs are
    logs' own of that host; each chip is a whole runs_path, the current one marked; an unknown show or host is
    ignored. Each row names its kind and machines, its host and the device that asked."""
    rows = [
        ("cccc000000000001", "deploy", "running", 1, {"names": ["alpha"], verbs.HOSTED: "pve"}),
        ("cccc000000000002", "deploy", "failed", None, {"names": ["beta"], verbs.HOSTED: "nuc"}),
        ("cccc000000000003", "destroy", "cancelling", 1, {"names": ["web"], verbs.HOSTED: "nuc"}),
        ("cccc000000000004", signins.START, "succeeded", None, {}),
    ]
    ones, twos, threes, fours = (one[0] for one in rows)
    every = [fours, threes, twos, ones]
    cases = {
        ("all", ""): every,
        ("running", ""): [threes, ones],
        ("failed", ""): [twos],
        ("mine", ""): [threes, ones],
        ("all", "nuc"): [threes, twos],
        ("running", "nuc"): [threes],
        ("failed", "pve"): [],
        ("mine", "nuc"): [threes],
        ("everything", ""): every,
        ("running", "NUC!"): [threes, ones],
        ("", "../x"): every,
    }
    made = [
        (job, kind, state, f"r-{job}", json.dumps(given), NOW + at, device)
        for at, (job, kind, state, device, given) in enumerate(rows)
    ]
    async with _screens(tmp_path) as screens:
        await screens.store.write(
            lambda connection: connection.executemany(
                "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at, device)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                made,
            )
        )
        seen: dict[tuple[str, str], list[str]] = {}
        for show, host in cases:
            asked = "&".join(f"{key}={value}" for key, value in (("show", show), ("host", host)) if value)
            page = await screens.get(f"/runs?{asked}" if asked else "/runs")
            shown, scope = _screen(page.text), host if host in ("pve", "nuc") else ""
            seen[(show, host)] = shown.rows
            assert shown.chips == [runs.runs_path(one, scope) for one in runs.SHOWS], (show, host)
            assert shown.current == [runs.runs_path(show if show in runs.SHOWS else "all", scope)], (show, host)
        assert seen == cases
        whole = (await screens.get("/runs")).text
        words = _words(whole)
        assert "Create or configure alpha pve · phone1" in words and "Delete web nuc · phone1" in words
        assert "Sign in to Claude — · the controller" in words
        # A run's page is under its row's title.
        pages = [_screen((await screens.get(runs.path(job))).text).words("title") for job in every]
        assert pages == TITLED.findall(whole)


# A GitHub renewal's stored arguments, and its title.
RENEWALS: Final = {
    "{}": "Renew GitHub's sign-in",
    '{"deliver": true, "names": "alpha"}': "Renew GitHub's sign-in",
    '{"signin": true}': "Sign in to GitHub",
    '{"check": true}': "Check GitHub's sign-in",
    "{not json": "Renew GitHub's sign-in",
}


@pytest.mark.anyio
async def test_a_github_renewal_is_titled_by_what_it_asks_in_the_list_and_on_its_page(tmp_path: Path) -> None:
    """Review L8-1's L3: Credentials' Test, which renews nothing, and a sign-in were each titled as a renewal."""
    made = [
        (f"{at:016x}", names.RENEW_GITHUB, "failed", f"r{at}", given, NOW - at) for at, given in enumerate(RENEWALS)
    ]
    async with _screens(tmp_path) as screens:
        await screens.store.write(
            lambda connection: connection.executemany(
                "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at) VALUES (?, ?, ?, ?, ?, ?)", made
            )
        )
        listed = re.findall(r'<b class="runtitle">([^<]*)</b>', (await screens.get("/runs")).text)
        pages = [_screen((await screens.get(runs.path(job))).text).words("title") for job, *_ in made]
    assert [html.unescape(one) for one in listed] == pages == list(RENEWALS.values())


def test_the_script_reopens_its_stream_by_its_own_cursor_and_draws_with_text_alone() -> None:
    stale = re.search(r"const STALE = (\d+);", (page_app.TEMPLATES.parent / "static" / "stream.js").read_text())
    assert stale is not None and int(stale[1]) > 2 * stream.HEARTBEAT * 1000
    for held in ('link.rel = "noopener noreferrer"', "PAGE.test(attempt.page)"):
        assert held in SCRIPT, held
    for unheld in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"):
        assert unheld not in SCRIPT, unheld
    assert re.search(r"const PAGE = /\^https:\\/\\/\(claude\[\.\]com\\/cai\|claude\[\.\]ai\)", SCRIPT)


def test_a_run_s_path_is_held_to_a_job_s_id_and_the_code_s_life_to_its_bracket() -> None:
    assert runs.path("3f9a0c1e7b2d4a58") == "/runs/3f9a0c1e7b2d4a58"
    for wrong in ("3F9A0C1E7B2D4A58", "../x", "3f9a0c1e7b2d4a5", None, "3f9a0c1e7b2d4a58/x"):
        with pytest.raises(ValueError):
            runs.path(wrong)
    row = registry.row(settings.CODE_SECONDS)
    assert (row.type, row.default, row.least, row.most, row.home, row.agent) == ("int", 120, 1, 300, "fleet", False)
    assert overrides.typed(row, "300") == 300
    for text, said in (("301", "of at most 300"), ("0", "of at least 1")):
        with pytest.raises(overrides.Refused, match=said):
            overrides.typed(row, text)
    cases = {120: "2 minutes", 60: "1 minute", 90: "90 seconds", 1: "1 second", 300: "5 minutes"}
    assert {seconds: runs.minutes(seconds) for seconds in cases} == cases


def test_an_attempt_s_link_is_claude_s_page_alone_and_its_lines_name_the_host_where_given() -> None:
    shown = {"attempt": "b" * 32, "machine": "delta", "state": "waiting", "page": PAGE, "expires_at": NOW + 90}
    drawn = runs.attempt(shown, NOW, "pve")
    assert (drawn["page"], drawn["left"], drawn["code"]) == (PAGE, 90, "aw code delta --host pve")
    assert runs.attempt(shown, NOW)["login"] == "aw login delta --only claude"
    for page in ("https://evil.example/oauth/authorize?x=1", "javascript:go()", PAGE + " x", 7):
        assert runs.attempt({**shown, "page": page}, NOW)["page"] == "", page
    gone = runs.attempt({**shown, "state": "failed", "said": signins.GONE.format(state=jobs.CANCELLED)}, NOW)
    assert (gone["said"], gone["ended"]) == ("", jobs.CANCELLED)
    assert (runs.attempt({**shown, "said": REFUSED}, NOW)["said"], runs.attempt(shown, NOW)["ended"]) == (REFUSED, "")
    for wrong in ("A" * 32, "a" * 31, "../x", None):
        with pytest.raises(ValueError):
            runs.approval_path(wrong)


@pytest.mark.anyio
async def test_the_code_s_life_is_read_from_the_controller_s_store_within_its_bracket_its_default_under_it(
    tmp_path: Path,
) -> None:
    async def otherwise() -> int:
        return 120

    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        assert await settings.whole(opened, settings.CODE_SECONDS, otherwise) == 120
        for kept, read in (("200", 200), ("301", 120), ("0", 120), ("true", 120), ("300", 300)):
            await opened.write(
                lambda connection, kept=kept: connection.execute(
                    "INSERT OR REPLACE INTO settings (name, value, changed_at) VALUES (?, ?, 0)",
                    (settings.CODE_SECONDS, kept),
                )
            )
            assert await settings.whole(opened, settings.CODE_SECONDS, otherwise) == read, kept
    assert settings.CODE_SECONDS in approvals.LISTED


@pytest.mark.anyio
async def test_a_refusal_that_is_the_request_s_own_draws_the_form_again_with_a_fresh_request_id_that_reaches_a_job(
    tmp_path: Path,
) -> None:
    async with _screens(tmp_path) as screens:
        first = await screens.post("/new", _form(name="delta", host="pve", request_id="r-a"))
        assert first.status_code == 303
        for body, kept in (
            (_form(name="echo", host="pve", request_id="r-a"), "r-a"),
            (_form(name="delta", host="nuc", repos="then-differs", request_id="r-b"), "r-b"),
        ):
            refused = await screens.post("/new", body)
            assert refused.status_code == 400 and runs.ANEW in refused.text, refused.text
            fresh = re.search(r'name="request_id" value="([^"]*)"', refused.text)
            assert fresh is not None and fresh[1] != kept and re.fullmatch("[0-9a-f]{32}", fresh[1])
        again = await screens.post("/new", _form(name="echo", host="pve", request_id=fresh[1]))
        assert again.status_code == 303 and again.headers["location"] != first.headers["location"]
        other = await screens.post("/new", _form(name="delta", host="pve", cores="0", request_id="r-c"))
        assert 'value="r-c"' in other.text and runs.ANEW not in other.text


@pytest.mark.anyio
async def test_a_sign_in_s_lines_name_its_host_by_the_create_s_rule_on_every_screen_that_draws_it(
    tmp_path: Path,
) -> None:
    with_host, alone = "aw login delta --only claude --host pve", "aw login delta --only claude"
    (tmp_path / "two").mkdir()
    async with _screens(tmp_path / "two") as screens:
        created = await screens.post("/new", _form(name="delta", host="pve", signin="on", request_id="r-c"))
        job = created.headers["location"].removeprefix("/runs/")
        assert (await screens.attempts(job, "waiting"))["attempts"][0]["login"] == with_host
        ((chained,),) = await screens.rows(f"SELECT id FROM jobs WHERE kind = '{signins.START}'")
        assert (await screens.attempts(str(chained), "waiting"))["attempts"][0]["login"] == with_host
    (tmp_path / "one").mkdir()
    async with _screens(tmp_path / "one") as screens:
        screens.fleet[:] = ["pve"]
        created = await screens.post("/new", _form(name="delta", host="pve", signin="on", request_id="r-c"))
        job = created.headers["location"].removeprefix("/runs/")
        said = (await screens.attempts(job, "waiting"))["attempts"][0]
        assert (said["login"], said["code"]) == (alone, "aw code delta")
    (tmp_path / "own").mkdir()
    async with _screens(tmp_path / "own") as screens:
        echo = (await screens.post("/new", _form(name="echo", host="nuc", request_id="r-e"))).headers["location"]
        for chained in (f"{signins.chain(echo.removeprefix('/runs/'))}0", "signin:x"):
            forged = await screens.call(signins.START, machine="delta", request_id=chained)
            assert forged["error"]["data"]["code"] == f"{signins.START}.{jobs.REQUEST_ID}:value", forged
        assert (await screens.get(f"{echo}/signins")).json()["attempts"] == []
        started = await screens.call(signins.START, machine="delta", request_id="r-own")
        own = started["result"][signins.JOB]
        delta = {"report": {"vms": [{"name": "delta"}]}}
        cases = (
            (["nuc", "pve"], {"pve": delta, "nuc": {}}, with_host),
            (["nuc", "pve"], {"pve": delta}, with_host),
            (["nuc", "pve"], {"pve": delta, "nuc": delta}, ""),
            (["nuc", "pve"], {"pve": {}, "nuc": {}}, ""),
            (["nuc", "pve"], {"elsewhere": delta}, ""),
            (["pve"], {"pve": {}}, alone),
        )
        for fleet, reported, login in cases:
            screens.fleet[:] = fleet
            screens.reported.clear()
            screens.reported.update(reported)
            said = (await screens.attempts(own, "waiting"))["attempts"][0]
            assert (said["login"], said["code"] == "") == (login, login == ""), (fleet, reported)


@pytest.mark.anyio
async def test_the_browser_job_s_new_vm_form_starts_a_deploy_naming_the_vms_its_fleet_holds_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The page's new-VM form, posted as the browser job posts it, through the service's own parts over that job's
    fleet (Standing): a VM the fleet does not hold yet starts a deploy whose inputs name none, one it holds its
    identity, as the service's own fleet answers (card L75: a stand-in that refused an unheld name failed the job)."""
    from claude_vm.control.service import main

    monkeypatch.setattr(admission, "accounts", lambda: {})
    folder, unit = tmp_path / "jobs", Unit()
    folder.mkdir()

    async def whois(address: str) -> str | None:
        return {PHONE: "nPHONE1"}.get(address)

    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        await opened.write(
            lambda connection: connection.execute(
                "INSERT INTO devices (name, kind, node, public_key, fingerprint, added_at)"
                " VALUES ('phone1', 'computer', 'nPHONE1', 'ssh-ed25519 AAAA', 'SHA256:phone1', 0)"
            )
        )
        trail = await audit.Trail.open(opened, path=str(tmp_path / "no-journal"))
        made = main.parts(opened, trail, NAME, "3.1.0", Standing(), lambda grants: unit, folder=folder)
        token = await session.opened(opened, "phone1", "nPHONE1")
        transport = httpx2.ASGITransport(app=page_app.application(dataclasses.replace(made.page, whois=whois)))
        headers = {
            "x-forwarded-for": PHONE,
            "x-forwarded-host": NAME,
            "origin": ORIGIN,
            "sec-fetch-site": "same-origin",
            "cookie": f"{session.COOKIE}={token}",
            "content-type": runs.FORM,
        }
        named: dict[str, object] = {}
        async with httpx2.AsyncClient(transport=transport, base_url="http://localhost") as client:
            for name in ("delta2", "alpha"):
                body = _form(name=name, host="pve", request_id=f"r-{name}")
                created = await client.post("/new", content=body, headers=headers)
                assert created.status_code == 303, created.text
                job = created.headers["location"].removeprefix("/runs/")
                named[name] = json.loads((folder / job / jobs.INPUTS).read_text())[verbs.NAMED_VMS]
        await made.jobs.aclose()
        await trail.aclose()
    alpha = {"name": "alpha", "identity": f"4a1f0c3e-0000-4000-8000-{VMIDS['alpha']:012d}", "vmid": VMIDS["alpha"]}
    assert named == {"delta2": [], "alpha": [alpha]} and len(unit.started) == 2


@pytest.mark.anyio
async def test_the_service_s_page_reads_the_code_s_life_from_its_store_on_the_run_s_screen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from claude_vm.control.service import main

    monkeypatch.setattr(admission, "accounts", lambda: {})
    job = "3f9a0c1e7b2d4a58"

    async def whois(address: str) -> str | None:
        return {PHONE: "nPHONE1"}.get(address)

    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        await opened.write(
            lambda connection: (
                connection.execute(
                    "INSERT INTO settings (name, value, changed_at) VALUES (?, '200', 0)", (settings.CODE_SECONDS,)
                ),
                connection.execute(
                    "INSERT INTO devices (name, kind, node, public_key, fingerprint, added_at)"
                    " VALUES ('phone1', 'computer', 'nPHONE1', 'ssh-ed25519 AAAA', 'SHA256:phone1', 0)"
                ),
                connection.execute(
                    "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at)"
                    f" VALUES ('{job}', 'deploy', 'succeeded', 'x', '{{}}', 0)"
                ),
            )
        )
        trail = await audit.Trail.open(opened, path=str(tmp_path / "no-journal"))
        made = main.parts(opened, trail, NAME, "3.1.0")
        token = await session.opened(opened, "phone1", "nPHONE1")
        transport = httpx2.ASGITransport(app=page_app.application(dataclasses.replace(made.page, whois=whois)))
        headers = {"x-forwarded-for": PHONE, "x-forwarded-host": NAME, "cookie": f"{session.COOKIE}={token}"}
        async with httpx2.AsyncClient(transport=transport, base_url="http://localhost") as client:
            got = await client.get(f"/runs/{job}/signins", headers=headers)
            assert token is not None and got.status_code == 200, got.text
            said = got.json()
        hosts = await made.page.hosts() if made.page.hosts is not None else ["unwired"]
        await trail.aclose()
    assert said == {"attempts": [], "paste": "200 seconds"} and hosts is None
