"""inbox.read, lib/claude_vm/control/service/inbox.py: the page's one read of what waits for a person, and /inbox,
lib/claude_vm/control/service/page/inbox.py, the screen drawn from it (docs/architecture/engine/11-control.md §16.11;
cards B3, S6).

Each section comes from its own producer over one store: an agent's create waiting for its approval, a sign-in that
signins.start began and its job moved to waiting, a status read's report with one of its problems dismissed, and the
setup list of a new controller. The answer holds each once, the dismissed problem and the tasks not left out, and its
counts are its sections'. An agent's device is refused the method by admission, which is ADMITTED's row in
test_control_grants.py, not a case here. The screen draws each section's items once, in that order, each with its
button: Review and Refuse by the approval's paths, Open by the start's run, a line's road (S1's screens.road) or Copy,
and Set up; with nothing waiting, it says so.
"""

from __future__ import annotations

import contextlib
import functools
import tempfile
from collections.abc import AsyncIterator, Iterator, Mapping
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, cast

import httpx2
import pytest
from test_control_schedule import _found
from test_control_signins import AGENT, LAPTOP, Gated, Service, _code, _polled, _service

from claude_vm.control import names, restore
from claude_vm.control.job import main
from claude_vm.control.names import Role
from claude_vm.control.service import admission, api, approvals, attention, inbox, jobs, setup
from claude_vm.control.service.page import app as page_app
from claude_vm.control.service.page import operations, runs, screens, session
from claude_vm.status import model
from claude_vm.text import one_line


def _unread() -> dict[str, Any]:
    """_found's fleet with two VMs more whose items are of level unread: one Proxmox did not answer for, which the inbox
    leaves out, and one whose read key pins another release's probe, whose item carries the command that mends it."""
    found: dict[str, Any] = _found()
    found["localhost"]["fleet"]["vms"].append({"name": "gamma", "vmid": 103, "read": True, "config": {}})
    found["localhost"]["fleet"]["vms"].append(
        {"name": "delta", "vmid": 104, "read": True, "status": "running", "address": "192.0.2.14", "config": {}}
    )
    found["delta"] = {"api": {"state": "running"}, "ssh": {"refusal": "unpinned", "unreachable": "refused"}}
    return found


REPORT = model.status_report(_unread(), read_at="12:00", now=1000)
ASKED = {"names": ["alpha"], "start": True, "request_id": "create-1"}
READ = jobs.Plan(lambda arguments: {}, lambda arguments: ["read"])


class _Documents:
    async def read(self, job: str) -> Mapping[str, object]:
        return {"pve": REPORT}


async def _sealed() -> bool:
    return True


async def _unheld() -> None:
    return None


async def _uncounted() -> int | None:
    return None


async def _unacted(caller: api.Caller, method: str, outcome: str, subject: str | None) -> None:
    raise AssertionError("a read audits nothing")


async def _unremoved(name: str) -> None:
    raise AssertionError("a read removes nothing")


async def _read(ctx: main.Context) -> str:
    return "succeeded"


@pytest.fixture
def short() -> Iterator[Path]:
    """A folder short enough for the key holder stand-in's socket."""
    with tempfile.TemporaryDirectory(prefix="b3-", dir="/tmp") as folder:
        yield Path(folder)


def _page(device: str) -> api.Caller:
    return api.Caller(frozenset({inbox.READ, approvals.WAITING}), None, Role.SERVICE, device)


@dataclass
class Seeded:
    """The composition each section's producer seeds: the service, the approval agent1's create waits for, the
    waiting sign-in's start job and its read, the sign-in read before its start's end, the attention list with its
    first problem dismissed, the setup list, and the inbox's operation over them."""

    service: Service
    waits: dict[str, Any]
    start: str
    shown: dict[str, object]
    starting: list[Mapping[str, object]]
    listed: attention.Attention
    problems: list[attention.Item]
    tasks: setup.Setup
    operation: api.Operation


@contextlib.asynccontextmanager
async def _seeded(tmp_path: Path, short: Path) -> AsyncIterator[Seeded]:
    gated = Gated()
    gated.gates["start-before"].clear()
    kinds = {**gated.works(), names.READ_STATUS: _read}
    async with _service(tmp_path, short, None, kinds, approving=True) as service:
        assert service.approving is not None
        waits = _code(await service.api.dispatch(api.Request("deploy", ASKED), AGENT))
        assert isinstance(waits, dict) and waits["code"] == approvals.REQUIRED, waits
        attempt, start = await service.started()
        starting = await service.signins.waiting()
        gated.opened()
        shown = await service.until(attempt, "waiting")
        reading = service.jobs.operation(names.READ_STATUS, None, READ)
        read = await reading.handler({jobs.REQUEST_ID: "read-1"}, LAPTOP)
        assert isinstance(read, dict), read

        async def landed() -> bool:
            return await service.jobs.state(str(read["id"])) == "succeeded"

        assert await _polled(landed)
        listed = attention.Attention(service.store, _Documents(), _sealed)
        items = await listed.items()
        problems = [item for item in items if item.line["level"] == "problem" and item.kind != attention.SEALED]
        assert problems, [item.line for item in items]
        assert await listed.dismiss(problems[0].kind, problems[0].machine)
        tasks = setup.Setup(service.store, _unacted, _unheld, _uncounted, _unremoved)
        operation = inbox.operation(service.approving.waiting, service.signins.waiting, listed.items, tasks.listed)
        yield Seeded(service, waits, start, shown, list(starting), listed, problems, tasks, operation)


@pytest.mark.anyio
async def test_the_inbox_holds_each_thing_that_waits_once_leaves_the_dismissed_out_and_counts_its_sections(
    tmp_path: Path, short: Path
) -> None:
    """A computer's page reads the approval that waits as approval.list gives it, the waiting sign-in by its machine,
    job and expiry alone from its start's end to its expiry, the problems and to-dos but the one dismissed, the unread
    line that carries a command and not the one that carries none, and the setup tasks not started or with a problem,
    writing nothing; a device that is no computer reads the same but no approval. Past approvals.LISTED_MOST waiting,
    the approvals' count stops there, said capped."""
    async with _seeded(tmp_path, short) as seeded:
        service, waits, start, shown = seeded.service, seeded.waits, seeded.start, seeded.shown
        starting, listed, problems = seeded.starting, seeded.listed, seeded.problems
        tasks, operation = seeded.tasks, seeded.operation
        assert service.approving is not None
        asked = ASKED
        waiting = next(one for one in service.approving.operations(service.jobs) if one.method == approvals.WAITING)
        served = api.Api("3.1.0", (operation, waiting))
        audited = await service.rows("SELECT count(*) FROM audit")
        laptop = (await served.dispatch(api.Request(inbox.READ, {}), _page("laptop1")))["result"]
        agent = (await served.dispatch(api.Request(inbox.READ, {}), _page("agent1")))["result"]
        approval_list = (await served.dispatch(api.Request(approvals.WAITING, {}), _page("laptop1")))["result"]
        unchanged = await service.rows("SELECT count(*) FROM audit")
        setup_listed = (await tasks.listed())["tasks"]
        service.now[0] = int(shown["expires_at"])
        lapsed = (await served.dispatch(api.Request(inbox.READ, {}), _page("laptop1")))["result"]
        for number in range(2, approvals.LISTED_MOST + 2):
            again = api.Request("deploy", {**asked, "request_id": f"create-{number}"})
            more = _code(await service.api.dispatch(again, AGENT))
            assert isinstance(more, dict) and more["code"] == approvals.REQUIRED, more
        pending = await service.rows("SELECT count(*) FROM approvals WHERE state = 'pending'")
        crowded = (await served.dispatch(api.Request(inbox.READ, {}), _page("laptop1")))["result"]
        offering = setup.Setup(service.store, _unacted, _unheld, _uncounted, _unremoved, notifies=True)
        on = '{"answers":{"on":"on"}}'
        await service.store.write(functools.partial(setup._keep, setup.NOTIFICATIONS, on, 0, device="laptop1"))
        offer = inbox.operation(service.approving.waiting, service.signins.waiting, listed.items, offering.listed)
        offered = api.Api("3.1.0", (offer,))
        told, untold = [
            (await offered.dispatch(api.Request(inbox.READ, {}), _page(device)))["result"]
            for device in ("laptop1", "agent1")
        ]
    assert isinstance(laptop, dict) and isinstance(agent, dict) and isinstance(approval_list, dict), (laptop, agent)
    assert audited == unchanged
    assert laptop["approvals"] == approval_list["approvals"]
    assert [item["approval"] for item in laptop["approvals"]] == [waits["approval"]]
    assert laptop["waiting"] == [{"machine": "alpha", "job_id": start, "expires_at": shown["expires_at"]}]
    dismissed = dict(problems[0].line)
    assert dismissed in REPORT["attention"]
    todo = [attention.line("problem", attention.SEALED_SAID)]
    unread = [line for line in REPORT["attention"] if line["level"] == "unread"]
    assert [(line["vm"], bool(line["command"])) for line in unread] == [("gamma", False), ("delta", True)], unread
    todo += [line for line in REPORT["attention"] if line not in (dismissed, unread[0])]
    assert sorted(laptop["todo"], key=repr) == sorted(todo, key=repr)
    left = {setup.Status.NOT_STARTED, setup.Status.PROBLEM}
    assert {task["status"] for task in setup_listed} - left, setup_listed
    assert laptop["setup"] == [
        {"task": task["task"], "status": task["status"]} for task in setup_listed if task["status"] in left
    ]
    sections = {"approvals": 1, "waiting": 1, "todo": len(todo), "setup": len(laptop["setup"])}
    assert laptop["counts"] == {**sections, "total": sum(sections.values())}
    unasked = {**sections, "approvals": 0, "total": sum(sections.values()) - 1}
    assert agent == {**laptop, "approvals": [], "counts": unasked}
    assert lapsed["waiting"] == [] and lapsed["counts"]["waiting"] == 0
    assert starting == [] and laptop["capped"] is False
    assert pending == [(approvals.LISTED_MOST + 1,)]
    assert crowded["counts"]["approvals"] == approvals.LISTED_MOST and crowded["capped"] is True
    offered_left = {"task": setup.NOTIFICATIONS, "status": setup.Status.NOT_STARTED}
    assert [task for task in untold["setup"] if task not in told["setup"]] == [offered_left]
    assert told["counts"]["setup"] == untold["counts"]["setup"] - 1


NAME = "control.stand-in.ts.net"
FORWARDED = {"x-forwarded-for": "100.64.0.7", "x-forwarded-host": NAME}


@dataclass
class _Row:
    """A row of the Inbox: its words, its links, each form it posts (its action and fields but the request's ID), and
    what each Copy copies."""

    text: str = ""
    hrefs: list[str] = field(default_factory=list[str])
    forms: list[tuple[str, dict[str, str]]] = field(default_factory=list[tuple[str, dict[str, str]]])
    copies: list[str] = field(default_factory=list[str])


class _Sections(HTMLParser):
    """The main region's sections of rows, in order, by their IDs, and the IDs of the main region's elements; the
    body's poll, and the text of each Inbox badge shown."""

    def __init__(self) -> None:
        super().__init__()
        self.sections: list[tuple[str, list[_Row]]] = []
        self.ids: list[str] = []
        self.main = False
        self.row: _Row | None = None
        self.poll: str | None = None
        self.badges: list[str] = []
        self.badge = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        given = {key: value or "" for key, value in attrs}
        if tag == "body":
            self.poll = given.get("data-poll")
        if tag == "span" and "data-inbox" in given and "hidden" not in given:
            self.badges.append("")
            self.badge = True
        self.main = self.main or tag == "main"
        if not self.main:
            return
        if "id" in given:
            self.ids.append(given["id"])
        if tag == "section":
            self.sections.append((given.get("id", ""), []))
        elif tag == "li" and "inrow" in given.get("class", "").split() and self.sections:
            self.row = _Row()
            self.sections[-1][1].append(self.row)
        elif self.row is not None and tag == "a":
            self.row.hrefs.append(given["href"])
        elif self.row is not None and tag == "form":
            self.row.forms.append((given["action"], {}))
        elif self.row is not None and tag == "input" and given.get("name") != "request_id" and self.row.forms:
            self.row.forms[-1][1][given["name"]] = given.get("value", "")
        elif self.row is not None and tag == "button" and "data-copy" in given:
            self.row.copies.append(given["data-copy"])

    def handle_data(self, data: str) -> None:
        if self.badge:
            self.badges[-1] += data
        if self.row is not None:
            self.row.text = " ".join(f"{self.row.text} {data}".split())

    def handle_endtag(self, tag: str) -> None:
        if tag == "span":
            self.badge = False
        if tag == "li":
            self.row = None
        if tag == "main":
            self.main = False


def _sections(body: str) -> _Sections:
    found = _Sections()
    found.feed(body)
    found.close()
    return found


async def _unlisted(device: str | None) -> None:
    return None


async def _none() -> list[Any]:
    return []


async def _untasked(device: str | None) -> Mapping[str, object]:
    return {"tasks": []}


async def _whois(address: str) -> str | None:
    return {"100.64.0.7": "nLAPTOP1"}.get(address)


async def _rewrite(devices: object) -> None:
    return None


async def _acted(*said: object) -> None:
    return None


async def _hosts() -> tuple[str, ...]:
    return ("pve",)


@contextlib.asynccontextmanager
async def _paged(service: Service, operations_given: tuple[api.Operation, ...]) -> AsyncIterator[httpx2.AsyncClient]:
    """The page's application over the service's operations and operations_given, its one host pve, with laptop1's
    session on its node: a client whose requests come from that node."""
    kept = tuple(one for name, one in service.api.operations.items() if name != api.HELLO)
    served = api.Api("3.1.0", (*kept, *operations_given))
    admitted = admission.Admission(served, service.store, {}, _rewrite)
    none = cast(Any, None)
    clock = functools.partial(float, service.now[0])
    page = page_app.Page(NAME, served, admitted, service.jobs, none, _acted, _whois, hosts=_hosts, clock=clock)
    token = await session.opened(service.store, "laptop1", "nLAPTOP1")
    assert token is not None
    transport = httpx2.ASGITransport(app=page_app.application(page))
    headers = {**FORWARDED, "cookie": f"{session.COOKIE}={token}"}
    async with httpx2.AsyncClient(transport=transport, base_url="http://localhost", headers=headers) as client:
        yield client


@pytest.mark.anyio
async def test_the_inbox_draws_each_section_s_items_once_in_order_with_their_buttons_and_says_when_none_waits(
    tmp_path: Path, short: Path
) -> None:
    """laptop1's /inbox: the approval with Review to its page and Refuse posting to its refusal, the sign-in that waits
    with Open to its start's run, each line of the attention list once with its road where screens.road gives one on
    the fleet's one host, else Copy, each setup task left with Set up, and this device's notifications switch, in that
    order, writing no audit row, its badge what needs the person (the setup tasks not counted), "N+" past
    approvals.LISTED_MOST waiting; while a rebuild's review is owed, the approvals alone, with no switch, no poll and no
    audit row; an answer with nothing in it says that nothing needs you; no session goes to /signin."""
    async with _seeded(tmp_path, short) as seeded:
        service = seeded.service
        await service.store.write(
            lambda connection: connection.execute("UPDATE devices SET node = 'nLAPTOP1' WHERE name = 'laptop1'")
        )
        offered = screens.offers(api.Caller(frozenset({"deploy", names.START_SIGNIN}), None, Role.SERVICE, "laptop1"))
        assert service.approving is not None
        offering = setup.Setup(service.store, _unacted, _unheld, _uncounted, _unremoved, notifies=True)
        operation = inbox.operation(
            service.approving.waiting, service.signins.waiting, seeded.listed.items, offering.listed
        )
        alone = api.Api("3.1.0", (operation,))
        async with _paged(service, (operation, *offering.operations())) as client:
            audited = await service.rows("SELECT count(*) FROM audit")
            answer = await alone.dispatch(api.Request(inbox.READ, {}), _page("laptop1"))
            drawn = await client.get("/inbox")
            unchanged = await service.rows("SELECT count(*) FROM audit")
            unsigned = await client.get("/inbox", headers={"cookie": ""})
            owed = "INSERT INTO settings (name, value, changed_at) VALUES (?, 'laptop1', 0)"
            await service.store.write(lambda connection: connection.execute(owed, (restore.REVIEW,)))
            reviewing = await client.get("/inbox")
            reviewed = await service.rows("SELECT count(*) FROM audit")
            paid = "DELETE FROM settings WHERE name = ?"
            await service.store.write(lambda connection: connection.execute(paid, (restore.REVIEW,)))
            for number in range(2, approvals.LISTED_MOST + 2):
                again = api.Request("deploy", {**ASKED, "request_id": f"create-{number}"})
                more = _code(await service.api.dispatch(again, AGENT))
                assert isinstance(more, dict) and more["code"] == approvals.REQUIRED, more
            crowded = (await alone.dispatch(api.Request(inbox.READ, {}), _page("laptop1")))["result"]["counts"]
            full = await client.get("/inbox")
        empty = inbox.operation(_unlisted, _none, _none, _untasked)
        async with _paged(service, (empty,)) as client:
            nothing = await client.get("/inbox")
    read = answer["result"]
    found = _sections(drawn.text)
    assert drawn.status_code == 200 and audited == unchanged
    assert [section for section, _ in found.sections] == ["approvals", "waiting", "todo", "left", "notify"]
    assert found.badges == [str(read["counts"]["total"] - read["counts"]["setup"])] * 2 and found.poll is not None
    under = _sections(reviewing.text)
    assert reviewing.status_code == 200 and reviewed == unchanged
    assert ([section for section, _ in under.sections], under.badges, under.poll) == (["approvals"], [], None)
    assert _sections(full.text).badges == [f"{crowded['total'] - crowded['setup']}+"] * 2
    rows = dict(found.sections)
    approval = seeded.waits["approval"]
    assert [(row.hrefs, row.forms) for row in rows["approvals"]] == [
        ([runs.approval_path(approval)], [(runs.refuse_path(approval), {})])
    ]
    assert [row.hrefs for row in rows["waiting"]] == [[runs.path(seeded.start)]]
    assert "alpha waits for its Claude sign-in" in rows["waiting"][0].text
    assert len(rows["todo"]) == len(read["todo"]) > 0
    for row, line in zip(rows["todo"], read["todo"], strict=True):
        held = screens.held(line.get("command"))
        road = screens.road(held, "pve", offered) if held else None
        posted = screens.path(road.host, road.name) if road and road.name else road and operations.path(road.method)
        assert one_line(line["text"], screens.FIELD_MOST) in row.text, (row, line)
        assert row.forms == ([(posted, dict(road.fields))] if road else []), (row, line)
        assert row.copies == ([held] if held and road is None else []), (row, line)
    assert any(row.forms for row in rows["todo"]), rows["todo"]
    assert [row.hrefs for row in rows["left"]] == [["/setup"]] * len(read["setup"]) != []
    assert (unsigned.status_code, unsigned.headers["location"]) == (303, "/signin")
    assert nothing.status_code == 200 and _sections(nothing.text).sections == []
    assert "nothing" in _sections(nothing.text).ids
