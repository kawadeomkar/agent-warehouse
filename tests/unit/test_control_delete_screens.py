"""The delete screen and the approval's page, lib/claude_vm/control/service/page/deleting.py
(docs/architecture/engine/11-control.md §16.11).

/delete draws the machines named, each with its host and VM ID and what goes with it, the names typed in one field
above them, and asks destroy through the API's one dispatch with those names as typed; the service's answer of an
approval sends the browser to /approvals/<id>, the one page an approval is given on whoever asked. That page draws the
approval as approval.get answers it, asks the names where the request gave none (an agent's), and its script relays the
passkey's assertion and the names through /call to approval.approve: the check receives both byte for byte, the page
computing nothing it reads. The service is the real one in this process - approvals, jobs and admission over a store -
with a software passkey (test_control_approvals.py's) in the browser's place; the browser's own run of the script is
L41's.
"""

from __future__ import annotations

import contextlib
import json
import re
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, cast

import httpx2
import pytest
from test_control_approvals import BY_COMPUTER, RP, Soft, Unit

from claude_vm.control import names, restore
from claude_vm.control.job import verbs
from claude_vm.control.names import Role
from claude_vm.control.service import (
    admission,
    api,
    approvals,
    audit,
    controller,
    controls,
    credentials,
    jobs,
    passkeys,
    retiring,
    saves,
    settings,
    store,
)
from claude_vm.control.service.page import app as page_app
from claude_vm.control.service.page import deleting, runs, screens, session

NOW = 1_800_000_000
PHONE = "100.64.0.7"
JOB = "3f9a0c1e7b2d4a58"
FORM = "application/x-www-form-urlencoded"
FLEET = {
    "alpha": approvals.Machine("alpha", "4a1f0c3e-0000-4000-8000-00000000000a", 4010),
    "beta": approvals.Machine("beta", "4a1f0c3e-0000-4000-8000-00000000000b", 4011),
}
AGENT = api.Caller(frozenset({names.DESTROY}), 1000, Role.BRIDGE, "agent1", agent=True)
LAPTOP = api.Caller(frozenset({names.DESTROY}), 1000, Role.BRIDGE, "laptop1")
ACTING = frozenset(
    {passkeys.REVOKE, controller.ADD, controller.UPDATE, controller.REBOOT, controls.REMOVE, controls.MACHINES}
    | {credentials.REPLACE, credentials.REMOVE, controller.SET, names.START_SIGNIN, controls.FREE, saves.UNKEEP}
    | {retiring.LIFT, retiring.REKEY, names.MAKE_GITHUB_APP, names.RETIRE_HANDED}
)
SETTING = api.Caller(frozenset({settings.SET}), 1000, Role.BRIDGE, "agent1", agent=True)
LONG = [f"machine-with-a-rather-long-name-{at:05d}" for at in range(8)]
APPROVAL = re.compile(r"/approvals/([0-9a-f]{32})")


def _vm(name: str, vmid: int, state: str = "running", kind: str = "vm") -> dict[str, object]:
    return {"name": name, "vmid": vmid, "kind": kind, "state": state, "status": state, "needs_ssh": False}


def _status() -> dict[str, object]:
    pve = [_vm("alpha", 4010), _vm("beta", 4011, "stopped"), _vm("pi", 0, kind="machine"), _vm("a,b", 4012)]
    nuc = [_vm("alpha", 5010), _vm("web", 5011)]
    hosts = {
        host: {"read_job": JOB, "read_at": NOW - 60, "report": {"vms": vms}}
        for host, vms in (("pve", pve), ("nuc", nuc))
    }
    return {"now": NOW, "read_job": JOB, "hosts": hosts, "failed": None}


async def _untold(device: str, name: str) -> None:
    raise AssertionError("no approval of a secret is spent here")


async def _unremoved(name: str) -> None:
    raise AssertionError("no approval of a removal is spent here")


async def _machines(verb: str, arguments: Mapping[str, object]) -> Sequence[approvals.Machine]:
    named = arguments.get("names")
    return [FLEET[str(one)] for one in (named if isinstance(named, list) else [])]


@dataclass
class Browser:
    client: httpx2.AsyncClient
    served: api.Api
    unit: Unit
    store: store.Store
    answers: list[object]
    admitted: admission.Admission
    checked: list[tuple[object, object]] = field(default_factory=list[tuple[object, object]])
    gated: list[Mapping[str, object]] = field(default_factory=list[Mapping[str, object]])

    def headers(self, kind: str | None = None) -> dict[str, str]:
        sent = {"x-forwarded-for": PHONE, "x-forwarded-host": RP, "cookie": self.cookie}
        posted = {"origin": f"https://{RP}", "sec-fetch-site": "same-origin", "content-type": kind} if kind else {}
        return {**sent, **posted}

    cookie: str = ""

    async def get(self, path: str) -> httpx2.Response:
        return await self.client.get(path, headers=self.headers())

    async def form(self, path: str, body: str) -> httpx2.Response:
        return await self.client.post(path, content=body.encode(), headers=self.headers(FORM))

    async def call(self, method: str, body: str) -> dict[str, Any]:
        answer = await self.client.post(
            f"/call/{method}", content=body.encode(), headers=self.headers("application/json")
        )
        assert answer.status_code == 200, answer.text
        return cast("dict[str, Any]", answer.json())

    async def approvals(self) -> int:
        rows = await self.store.read(lambda connection: connection.execute("SELECT COUNT(*) FROM approvals").fetchone())
        return int(rows[0])


@contextlib.asynccontextmanager
async def _browser(tmp_path: Path, fleet: Sequence[str] = ("pve", "nuc")) -> AsyncIterator[Browser]:
    folder = tmp_path / "state"
    (folder / "jobs").mkdir(parents=True)
    answers: list[object] = [_status()]

    async def status(given: Mapping[str, object], caller: api.Caller) -> object:
        answer = answers[-1]
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def whois(address: str) -> str | None:
        return {PHONE: "nPHONE1"}.get(address)

    async def rewrite(devices: object) -> None:
        return None

    async def act(*said: object) -> None:
        return None

    def put(connection: Any) -> None:
        for name, kind, node in (
            ("phone1", "computer", "nPHONE1"),
            ("agent1", "agent", None),
            ("laptop1", "computer", None),
        ):
            connection.execute(
                "INSERT INTO devices (name, kind, node, public_key, fingerprint, added_at, enrolled_by)"
                f" VALUES (?, ?, ?, ?, ?, 0, {BY_COMPUTER})",
                (name, kind, node, f"ssh-ed25519 {name}", f"SHA256:{name}"),
            )

    async def hosts() -> Sequence[str]:
        return fleet

    gated: list[Mapping[str, object]] = []

    async with await store.Store.open(folder / "store.sqlite") as opened:
        await opened.write(put)
        trail = await audit.Trail.open(opened, str(folder / "journal"), lambda: NOW, lambda error: None)
        made = approvals.Approvals(opened, trail.job, _machines, RP, lambda: NOW)
        unit = Unit()

        async def gate(method: str, verb: str | None, given: Mapping[str, object], *rest: Any) -> object:
            gated.append(dict(given))
            return await made.gate(method, verb, given, *rest)

        work = jobs.Jobs(opened, unit, trail.job, folder / "jobs", 0.01, lambda: NOW, gate=cast(Any, gate))
        destroy = verbs.operation(work, hosts, names.DESTROY)

        def free(given: Mapping[str, object], connection: Any) -> str | None:
            return None

        async def ran(given: Mapping[str, object], caller: api.Caller) -> Mapping[str, object]:
            return {}

        value = api.Own("value", None, True)
        acts = (
            made.act(passkeys.REVOKE, approvals.Act(free, ran), {"device": value}, {}),
            made.act(controller.ADD, approvals.Act(free, ran, approvals.Reason.ENROL), {controller.KIND: value}, {}),
            made.act(
                controller.UPDATE,
                approvals.Act(free, ran, approvals.Reason.CONTROLLER),
                {controller.VERSION: value},
                {},
            ),
            made.act(controller.REBOOT, approvals.Act(free, ran, approvals.Reason.CONTROLLER), {}, {}),
            made.act(controls.REMOVE, approvals.Act(free, ran), {"passkey": value}, {}),
            made.act(controls.MACHINES, approvals.Act(free, ran), {"device": value, "machines": value}, {}),
            made.act(controls.FREE, approvals.Act(free, ran), {"name": value}, {}),
            made.act(saves.UNKEEP, approvals.Act(free, ran), {"fingerprint": value}, {}),
            credentials.operation(made, _untold),
            credentials.removal(made, _unremoved),
            made.act(controller.SET, approvals.Act(free, ran), {"device": value, "approve": value}, {}),
            made.act(names.START_SIGNIN, approvals.Act(free, ran, approvals.Reason.CHANGE), {"machine": value}, {}),
            made.act(retiring.LIFT, approvals.Act(free, ran), {"holder": value}, {}),
            made.act(retiring.REKEY, approvals.Act(free, ran), {}, {}),
            made.act(names.MAKE_GITHUB_APP, approvals.Act(free, ran), {}, {}),
            made.act(names.RETIRE_HANDED, approvals.Act(free, ran), {"device": value}, {}),
        )
        operations = (
            api.Operation(screens.STATUS, "status", status),
            destroy,
            *settings.operations(opened, made),
            *acts,
        )
        served = api.Api("3.1.0", (*operations, *made.operations(work)))
        admitted = admission.Admission(served, opened, {}, rewrite, clock=lambda: NOW)
        page = page_app.Page(RP, served, admitted, work, cast(Any, None), act, whois)
        token = await session.opened(opened, "phone1", "nPHONE1", clock=lambda: NOW)
        assert token is not None
        registration, options = await made.enrol("phone1")
        await made.enrolled(registration, Soft().registered(options))
        checked: list[tuple[object, object]] = []
        kept = made._approved

        def spied(*given: Any, **named: Any) -> object:
            checked.append((given[2], given[3]))
            return kept(*given, **named)

        made._approved = spied  # type: ignore[method-assign]
        transport = httpx2.ASGITransport(app=page_app.application(page))
        try:
            async with httpx2.AsyncClient(transport=transport, base_url="http://localhost") as client:
                browser = Browser(client, served, unit, opened, answers, admitted, checked, gated)
                browser.cookie = f"{session.COOKIE}={token}"
                yield browser
        finally:
            await work.aclose()
            await trail.aclose()


class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.inputs: dict[str, dict[str, str | None]] = {}
        self.buttons: dict[str, dict[str, str | None]] = {}
        self.copies: list[str] = []
        self.text: list[str] = []
        self.items: list[str] = []
        self.item: list[str] | None = None
        self.states: list[str] = []
        self.refusing: list[list[str]] = []
        self.forms: dict[str, dict[str, str | None]] = {}
        self.asked: dict[str, dict[str, str | None]] = {}
        self.dialogs: list[tuple[str | None, str | None]] = []
        self.ceremony: str | None = None
        self.within = False
        self.hrefs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        said = dict(attrs)
        if tag == "li":
            self.item = []
        key = said.get("id") or said.get("name") or ""
        if tag == "body":
            self.ceremony = said.get("data-ceremony")
        if tag == "form":
            self.forms[key] = said
            self.within = key == "asked"
        if self.within and tag in ("input", "button") and key:
            self.asked[key] = said
        if said.get("data-dialog") is not None:
            self.dialogs.append((said.get("href"), said.get("data-dialog")))
        if tag == "a" and said.get("href"):
            self.hrefs.append(str(said["href"]))
        if tag == "input":
            self.inputs[key] = said
        if tag == "button" and said.get("id"):
            self.buttons[key] = said
        if said.get("data-copy") is not None:
            self.copies.append(str(said["data-copy"]))
        if said.get("data-state") is not None:
            self.states.append(str(said["data-state"]))
        if tag == "button" and said.get("form") == "refusing":
            self.refusing.append(str(said.get("class")).split())

    def handle_data(self, data: str) -> None:
        self.text.append(data)
        if self.item is not None:
            self.item.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "form":
            self.within = False
        if tag == "li" and self.item is not None:
            self.items.append(" ".join("".join(self.item).split()))
            self.item = None

    @property
    def words(self) -> str:
        return " ".join(" ".join(self.text).split())


def _read(body: str) -> _Page:
    page = _Page()
    page.feed(body)
    page.close()
    return page


ID = "request_id"


def _fields(page: _Page) -> dict[str, dict[str, str | None]]:
    """The delete form's inputs and buttons with their attributes, but the request's fresh ID and the field a dialog
    puts its focus in."""
    return {
        key: {name: value for name, value in said.items() if name != "autofocus" and (key, name) != (ID, "value")}
        for key, said in page.asked.items()
    }


def _approval(answer: httpx2.Response) -> str:
    assert answer.status_code == 303, answer.text
    found = APPROVAL.fullmatch(answer.headers["location"])
    assert found is not None, answer.headers["location"]
    return found.group(1)


async def _signed(browser: Browser, approval: str, counter: int) -> str:
    given = await browser.call(approvals.GET, json.dumps({"approval": approval}))
    challenge = given["result"]["publicKey"]["challenge"]
    return json.dumps(json.loads(Soft().asserted(challenge, counter)), indent=2)


@pytest.mark.anyio
async def test_the_delete_screen_types_the_names_above_each_vm_and_the_approval_page_relays_the_assertion_unread(
    tmp_path: Path,
) -> None:
    async with _browser(tmp_path) as browser:
        opened = await browser.get("/delete?names=alpha,beta&host=pve")
        assert opened.status_code == 200, opened.text
        page = _read(opened.text)
        words = page.words
        assert words.index("Type the names to delete") < words.index("alpha pve · VM 4010") < words.index("beta pve")
        assert "beta pve · VM 4011" in words and f"Stopped: {deleting.STOPPED}" in words
        assert deleting.SAVED in words and deleting.RELEASED in words
        assert page.copies == ["aw destroy alpha beta --host pve"]
        assert "disabled" in page.buttons["go"] and page.inputs["typed"]["data-names"] == "alpha,beta"
        request = str(page.inputs["request_id"]["value"])
        again = _read((await browser.get("/delete?names=alpha,beta&host=pve")).text)
        assert again.inputs["request_id"]["value"] not in (request, None)
        body = f"names=alpha%2Cbeta&host=pve&confirm=beta%2Calpha%2C&request_id={request}"
        approval = _approval(await browser.form("/delete", body))
        assert _approval(await browser.form("/delete", body)) == approval and await browser.approvals() == 1
        assert [given["confirm"] for given in browser.gated] == ["beta,alpha,"] * 2

        shown = await browser.get(f"/approvals/{approval}")
        drawn = _read(shown.text)
        assert shown.status_code == 200 and "Delete 2 machines on pve?" in drawn.words
        assert f"phone1, {deleting.KINDS['computer']}" in drawn.words and "08:05 UTC" in drawn.words
        assert f"alpha · VM 4010 · id {FLEET['alpha'].identity}" in drawn.words
        age = "read 1 m ago"
        assert f"alpha pve · VM 4010 · running, {age}" in drawn.words, drawn.words
        assert f"beta pve · VM 4011 · stopped, {age}" in drawn.words
        assert "typed" not in drawn.inputs and "disabled" not in drawn.buttons["go"]
        assert drawn.buttons["go"]["data-approval"] == approval
        assert "aw destroy alpha beta --confirm beta,alpha, --host pve" in drawn.words
        assert deleting.SAVED in drawn.words and deleting.RELEASED in drawn.words

        response = await _signed(browser, approval, 1)
        sent = json.dumps({"approval": approval, "response": response})
        answer = await browser.call(approvals.APPROVE, sent)
        assert answer["result"]["approval"] == approval and browser.unit.started == [answer["result"]["id"]]
        assert browser.checked == [(response, None)]
        resent = await browser.form("/delete", body)
        after = _read(resent.text)
        assert deleting.STARTED.format(job=answer["result"]["id"]) in after.words
        assert resent.status_code == 200
        assert "go" not in after.buttons and "typed" not in after.inputs

        # A machine's page draws /delete's form in its dialog, field for field: the same action, names, host and
        # controls, a request's ID of its own, its Delete a link to /delete that opens the dialog with a script.
        for machine, delete in (("/vm/pve/beta", "/delete?names=beta&host=pve"),):
            dialog, page = _read((await browser.get(machine)).text), _read((await browser.get(delete)).text)
            mine, theirs = _fields(dialog), _fields(page)
            assert mine == theirs and dialog.forms["asked"] == page.forms["asked"], (mine, theirs)
            assert dialog.asked["request_id"]["value"] != page.asked["request_id"]["value"]
            assert (dialog.ceremony, page.ceremony) == ("delete", "delete")
            assert (delete, "delete") in dialog.dialogs and "autofocus" in dialog.asked["typed"]

        # While a rebuild's review is owed the session is offered no destroy: no Delete, in the menu or the dialog, on
        # the machine's page or the fleet, and no ceremony.
        await browser.store.write(
            lambda connection: connection.execute(
                "INSERT INTO settings (name, value, changed_at) VALUES (?, 'phone1', 0)", (restore.REVIEW,)
            )
        )
        for path in ("/vm/pve/alpha", "/"):
            answer = await browser.get(path)
            seen = _read(answer.text)
            assert answer.status_code == 200 and seen.ceremony == "" and not seen.dialogs, path
            assert not [href for href in seen.hrefs if href.startswith("/delete")], (path, seen.hrefs)


@pytest.mark.anyio
async def test_refuse_ends_a_waiting_approval_with_no_passkey_and_the_page_says_it_is_refused_and_nothing_ran(
    tmp_path: Path,
) -> None:
    """Card S7: the approval's page posts Refuse as a form, its request ID the page's own for each draw, Refuse and its
    confirm in --bad text, never the delete's fill, and approval.refuse ends the approval with no passkey: the answer
    draws the refused state with the asked facts and no Approve, nothing started, a later GET is no longer waiting, the
    same refusal sent again is answered as the first and a fresh one is not; each refusal of the route has its status
    and words."""
    async with _browser(tmp_path) as browser:
        approval = _approval(await browser.form("/delete", "names=alpha&host=pve&confirm=alpha&request_id=refuse-1"))
        waiting = _read((await browser.get(f"/approvals/{approval}")).text)
        request = str(waiting.inputs["request_id"]["value"])
        again = _read((await browser.get(f"/approvals/{approval}")).text)
        assert waiting.states == ["waiting"] and again.inputs["request_id"]["value"] not in (request, None)
        # Refuse and its dialog's confirm are --bad text: DESIGN keeps the --bad fill for a delete's confirmation.
        assert waiting.refusing == [["btn", "bad"], ["btn", "bad"]], waiting.refusing
        refusing = runs.refuse_path(approval)
        answer = await browser.form(refusing, f"request_id={request}")
        drawn = _read(answer.text)
        assert answer.status_code == 200 and drawn.states == ["refused"], answer.text
        assert "go" not in drawn.buttons and "request_id" not in drawn.inputs and "Delete alpha on pve?" in drawn.words
        assert browser.unit.started == [] and await browser.approvals() == 1
        gone = await browser.get(f"/approvals/{approval}")
        assert gone.status_code == 404 and deleting.UNWAITING in _read(gone.text).words
        unknown = await browser.call(approvals.GET, json.dumps({"approval": approval}))
        assert unknown["error"]["data"]["code"] == "approval.unknown"
        resent = await browser.form(refusing, f"request_id={request}")
        assert resent.status_code == 200 and _read(resent.text).states == ["refused"]
        fresh = await browser.form(refusing, "request_id=refuse-again")
        assert fresh.status_code == 404 and deleting.UNWAITING in _read(fresh.text).words

        held = _approval(await browser.form("/delete", "names=alpha&host=pve&confirm=alpha&request_id=refuse-2"))
        elsewhere = {**browser.headers(FORM), "origin": "https://elsewhere.example"}
        refused = {
            "unsigned": ("", runs.refuse_path(held), "request_id=r", None, 401),
            "another origin": (browser.cookie, runs.refuse_path(held), "request_id=r", elsewhere, 403),
            "an extra field": (browser.cookie, runs.refuse_path(held), "request_id=r&go=1", None, 400),
            "a request ID off its pattern": (browser.cookie, runs.refuse_path(held), "request_id=a%20b", None, 400),
            "an ID off its pattern": (browser.cookie, f"/approvals/{'A' * 32}/refuse", "request_id=r", None, 404),
        }
        signed = browser.cookie
        for why, (cookie, path, body, headers, status) in refused.items():
            browser.cookie = cookie
            sent = headers or browser.headers(FORM)
            assert (await browser.client.post(path, content=body.encode(), headers=sent)).status_code == status, why
        browser.cookie = signed
        holding = "INSERT INTO settings (name, value, changed_at) VALUES (?, 'laptop2', 0)"
        await browser.store.write(lambda connection: connection.execute(holding, (jobs.HOLD,)))
        under = await browser.form(runs.refuse_path(held), "request_id=refuse-3")
        assert under.status_code == 409 and browser.served.error(api.HELD)["message"] in _read(under.text).words
        assert (await browser.get(f"/approvals/{held}")).status_code == 200 and browser.unit.started == []


def test_an_approval_s_page_shows_each_machine_s_state_as_the_newest_read_had_it_never_in_what_is_signed() -> None:
    """Card L38/L10, found live at L43's sitting: the approval page drew each machine with no state, so the approver
    could not see that a deploy would start a stopped VM. Each row says its state and the read's age, or that no read
    found it; what the approval signs, its operation and digest, holds no state."""
    fleet = screens.fleet({"result": _status()}, NOW)
    machines = [
        {"name": name, "identity": mark * 32, "vmid": vmid}
        for name, mark, vmid in (("alpha", "a", 4010), ("beta", "b", 4011), ("gone", "c", 4099))
    ]
    operation = {"verb": "deploy", "method": "deploy", "arguments": {"names": ["alpha", "beta", "gone"], "host": "pve"}}
    result = {"approval": "d" * 32, "operation": {**operation, jobs.MACHINES: machines}, "digest": "e" * 64}
    drawn = deleting.asked(result, "agent", NOW, fleet)
    ages = {group.host: group.age.words[:1].lower() + group.age.words[1:] for group in fleet.groups}
    age = ages["pve"]
    states = [(one.name, one.state) for one in drawn.going]
    assert states == [("alpha", f"running, {age}"), ("beta", f"stopped, {age}"), ("gone", screens.NOT_READ)]
    assert [one.state for one in deleting.asked(result, "agent", NOW).going] == [screens.NOT_READ] * 3
    unhosted = {**operation, "arguments": {"names": ["alpha"]}, jobs.MACHINES: [{**machines[0], "vmid": 5010}]}
    (nuc,) = deleting.asked({**result, "operation": unhosted}, "agent", NOW, fleet).going
    assert nuc.state == f"running, {ages['nuc']}" and ages["nuc"].startswith("read "), ages
    assert "state" not in json.dumps(result["operation"])


@pytest.mark.anyio
async def test_an_agent_s_request_asks_the_person_for_the_names_and_hands_them_to_the_check_as_typed(
    tmp_path: Path,
) -> None:
    async with _browser(tmp_path) as browser:
        asked = {"names": ["alpha"], "host": "pve", "request_id": "agent-1"}
        error = (await browser.served.dispatch(api.Request(names.DESTROY, asked), AGENT))["error"]
        approval = error["data"]["approval"]
        shown = _read((await browser.get(f"/approvals/{approval}")).text)
        assert f"agent1, {deleting.KINDS['agent']}" in shown.words
        assert shown.inputs["typed"]["data-names"] == "alpha" and "disabled" in shown.buttons["go"]

        unnamed = await browser.call(
            approvals.APPROVE, json.dumps({"approval": approval, "response": await _signed(browser, approval, 1)})
        )
        assert unnamed["error"]["data"]["code"] == "confirm.needed" and browser.unit.started == []
        response = await _signed(browser, approval, 1)
        sent = json.dumps({"approval": approval, "response": response, "confirm": "alpha,"})
        answer = await browser.call(approvals.APPROVE, sent)
        assert browser.unit.started == [answer["result"]["id"]]
        assert browser.checked[-1] == (response, "alpha,")
        given = await browser.get(f"/approvals/{approval}")
        assert given.status_code == 404 and deleting.UNWAITING in _read(given.text).words

        asked = {"names": ["beta"], "host": "pve", "request_id": "agent-2"}
        error = (await browser.served.dispatch(api.Request(names.DESTROY, asked), AGENT))["error"]
        assert await browser.admitted.revoke("agent1")
        gone = await browser.get(f"/approvals/{error['data']['approval']}")
        assert gone.status_code == 404 and deleting.UNWAITING in _read(gone.text).words


@pytest.mark.anyio
async def test_a_terminal_s_request_shows_its_aw_line_its_host_and_what_it_does_to_the_sessions(tmp_path: Path) -> None:
    async with _browser(tmp_path, ("pve",)) as browser:
        words = ["destroy_save_sessions=FALSE", "destroy_allow_unrecorded=true"]
        asked = {"names": ["alpha"], "confirm": "alpha", "set": words, "take_over": True, "request_id": "laptop-1"}
        error = (await browser.served.dispatch(api.Request(names.DESTROY, asked), LAPTOP))["error"]
        shown = _read((await browser.get(f"/approvals/{error['data']['approval']}")).text).words
        assert "Delete alpha on pve?" in shown and "alpha pve · VM 4010" in shown
        assert "aw destroy alpha --confirm alpha --take-over --set destroy_save_sessions=FALSE" in shown
        assert "--set destroy_allow_unrecorded=true --host pve" in shown
        for said in (
            deleting.UNSAVED.format(said=words[0]),
            deleting.RELEASED,
            deleting.UNRECORDED_SET.format(said=words[1]),
            deleting.TAKEN_OVER,
        ):
            assert said in shown, said


@pytest.mark.anyio
async def test_an_act_s_approval_is_titled_by_the_act_and_lists_what_it_approves_with_no_aw_line(
    tmp_path: Path,
) -> None:
    laptop = api.Caller(ACTING, 1000, Role.BRIDGE, "laptop1")
    acts = {
        settings.SET: ({"name": "github_projects", "value": "someone-else/private-repo"}, SETTING),
        passkeys.REVOKE: ({"device": "laptop2"}, laptop),
        controller.ADD: ({controller.KIND: "agent"}, laptop),
        controller.UPDATE: ({controller.VERSION: "3.1.1"}, laptop),
        controller.REBOOT: ({}, laptop),
        controls.REMOVE: ({"passkey": "ab" * 32}, laptop),
        controls.MACHINES: ({"device": "editor1", "machines": "alpha,beta"}, laptop),
        controls.FREE: ({"name": "alpha"}, laptop),
        credentials.REPLACE: ({"name": "github_token"}, laptop),
        credentials.REMOVE: ({"name": "anthropic_api_key"}, laptop),
        controller.SET: ({controller.DEVICE: "agent2", controller.APPROVE: approvals.EVERY}, laptop),
        names.START_SIGNIN: ({"machine": "alpha"}, laptop),
        saves.UNKEEP: ({"fingerprint": "0123456789abcdef"}, laptop),
        retiring.LIFT: ({"holder": "laptop2"}, laptop),
        retiring.REKEY: ({}, laptop),
        names.MAKE_GITHUB_APP: ({}, laptop),
        names.RETIRE_HANDED: ({"device": "laptop2"}, laptop),
    }
    assert set(acts) == set(deleting.ACTED)
    async with _browser(tmp_path) as browser:
        for number, (method, (given, caller)) in enumerate(acts.items()):
            asked = {**given, "request_id": f"act-{number}"}
            error = (await browser.served.dispatch(api.Request(method, asked), caller))["error"]
            shown = await browser.get(f"/approvals/{error['data']['approval']}")
            page = _read(shown.text)
            words, title = page.words, deleting.ACTED[method].format_map(given)
            assert shown.status_code == 200 and title in words and "aw control" not in words, method
            assert deleting.SAVED not in words and deleting.RELEASED not in words, method
            assert page.items == [f"{name}: {value}" for name, value in sorted(given.items())], method
            assert ("Arguments none" in words) is not bool(given), method


@pytest.mark.anyio
async def test_the_delete_screen_says_what_stops_a_deletion_and_refuses_what_is_not_its_own(tmp_path: Path) -> None:
    async with _browser(tmp_path) as browser:
        said = {
            "/delete?names=gone&host=pve": deleting.NOT_FOUND.format(name="gone", where="pve's newest status read"),
            "/delete?names=alpha": deleting.SEVERAL.format(name="alpha"),
            "/delete?names=pi&host=pve": deleting.ADOPTED.format(name="pi"),
            "/delete?names=beta,web": deleting.HOSTS,
        }
        for path, words in said.items():
            page = _read((await browser.get(path)).text)
            assert words in page.words and "go" not in page.buttons, path
        refused = ["/delete?names=-x", "/delete?names=a,,b", "/delete?names=a,a", "/delete?names=alpha&host=PVE"]
        assert [(await browser.get(path)).status_code for path in refused] == [404] * 4
        assert (await browser.get("/delete?names=alpha&go=1")).status_code == 400

        body = "names=alpha&host=pve&confirm=alpah&request_id=page-1"
        differs = await browser.form("/delete", body)
        assert (
            differs.status_code == 422 and "the arguments break destroy's rule destroy.2" in _read(differs.text).words
        )
        assert await browser.approvals() == 0
        assert (await browser.form("/delete", "names=alpha&host=pve")).status_code == 400
        spaced = await browser.form("/delete", "names=alpha&host=pve&confirm=%20alpha&request_id=page-2")
        assert spaced.status_code == 422 and await browser.approvals() == 0
        unposted = await browser.client.post("/delete", content=body.encode(), headers=browser.headers())
        assert unposted.status_code == 403 and await browser.approvals() == 0
        alpha, pi = (await browser.get("/vm/pve/alpha")).text, (await browser.get("/vm/pve/pi")).text
        assert 'href="/delete?names=alpha&amp;host=pve"' in alpha and "/delete" not in pi
        comma = await browser.get(screens.path("pve", "a,b"))
        assert comma.status_code == 200 and "/delete" not in comma.text
        browser.cookie = ""
        assert (await browser.get("/delete?names=alpha&host=pve")).headers["location"] == "/signin"
        assert (await browser.form("/delete", body)).status_code == 401
        assert (await browser.get(f"/approvals/{'0' * 32}")).headers["location"] == f"/signin#/approvals/{'0' * 32}"
        assert (await browser.get("/approvals/0x")).headers["location"] == "/signin"


@pytest.mark.anyio
async def test_the_approval_page_says_an_approval_it_cannot_give_and_the_screens_are_down_when_status_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with _browser(tmp_path) as browser:
        unknown = await browser.get(f"/approvals/{'0' * 32}")
        assert unknown.status_code == 404 and deleting.UNWAITING in _read(unknown.text).words
        assert (await browser.get("/approvals/7c21e9")).status_code == 404
        browser.answers.append(api.Refused("status.set"))
        down = await browser.get("/delete?names=alpha&host=pve")
        assert down.status_code == 503 and deleting.UNANSWERED in _read(down.text).words
        differs = await browser.form("/delete", "names=alpha&host=pve&confirm=alpah&request_id=page-3")
        said = _read(differs.text).words
        assert differs.status_code == 503 and "the arguments break destroy's rule destroy.2" in said

        def broken(*given: object) -> object:
            raise RuntimeError

        monkeypatch.setattr(approvals, "_shown", broken)
        assert (await browser.get(f"/approvals/{'0' * 32}")).status_code == 503


@pytest.mark.anyio
async def test_under_typed_the_named_computer_s_page_session_still_asks_its_passkey(tmp_path: Path) -> None:
    """approvals_cli typed:phone1, the page session's own computer: its Delete, a listed setting and the controller's
    reboot asked from the page each wait for an approval, and nothing runs; typed is the bridge's alone."""
    cli = "INSERT INTO settings (name, value, changed_at) VALUES (?, '\"typed:phone1\"', 0)"
    async with _browser(tmp_path) as browser:
        await browser.store.write(lambda connection: connection.execute(cli, (approvals.CLI,)))
        body = "names=alpha&host=pve&confirm=alpha&request_id=typed-1"
        deleted = await browser.form("/delete", body)
        setting = await browser.call(
            settings.SET, json.dumps({"request_id": "typed-2", "name": "vm_user", "value": "x"})
        )
        reboot = await browser.call(controller.REBOOT, json.dumps({"request_id": "typed-3"}))
        asked = await browser.approvals()
        typed = await browser.store.read(
            lambda c: c.execute("SELECT count(*) FROM audit WHERE subject = ?", (approvals.BY_TYPED,)).fetchone()
        )
    _approval(deleted)
    assert [answer["error"]["data"]["code"] for answer in (setting, reboot)] == [approvals.REQUIRED] * 2
    assert browser.unit.started == [] and asked == 3 and typed == (0,)


RETURN = re.compile(r'location\.assign\(/(.+?)/\.test\(location\.hash\) \? location\.hash\.slice\(1\) : "/"\);')


def test_the_sign_in_returns_to_an_approval_s_own_page_alone() -> None:
    """ceremony.js's sign-in opens the fragment the signed-out redirect gave only where it is /approvals/ and an ID."""
    script = (Path(deleting.__file__).parent / "static" / "ceremony.js").read_text()
    [pattern] = RETURN.findall(script)
    held = re.compile(pattern.replace("\\/", "/"))
    assert held.search(f"#/approvals/{'a' * 32}")
    for fragment in (f"#/approvals/{'a' * 31}", f"#/approvals/{'a' * 32}/x", "#//elsewhere", "#/vm/pve/alpha", "#/"):
        assert not held.search(fragment), fragment


def test_the_delete_path_holds_each_name_and_the_host_to_their_patterns() -> None:
    assert screens.delete_path("dev-2.lab", "pve") == "/delete?names=dev-2.lab&host=pve"
    for name, host in (("a,b", "pve"), ("-x", "pve"), ("alpha", "PVE"), ("a/../b", "pve"), (None, "pve")):
        with pytest.raises(ValueError):
            screens.delete_path(name, host)
    assert deleting.named("alpha,dev_2") == ("alpha", "dev_2")
    assert [deleting.named(given) for given in ("", "alpha,", "a,a", "a b", None)] == [None] * 5
    machine = {"name": "alpha", "vmid": 4010, "identity": FLEET["alpha"].identity}
    arguments = {"names": ["alpha"], "confirm": "-x", "hosted": "pve", "many": True, "set": ["destroy_release=no"]}
    operation = {"verb": "destroy", "method": "destroy", "device": "laptop1", "arguments": arguments}
    drawn = deleting.asked({"operation": {**operation, "machines": [machine]}}, "computer", NOW)
    assert drawn.command == "" and drawn.title == "Delete alpha on pve?"
    assert drawn.arguments == ("confirm: -x", "host: pve", "names: alpha", "set: destroy_release=no")
    assert drawn.effects == (deleting.SAVED, deleting.UNRELEASED.format(said="destroy_release=no"))
    for words in (["destroy_save_sessions= false"], ["destroy_save_sessions=true", "destroy_save_sessions=false"]):
        assert deleting.effects({"set": words}) == (deleting.UNREAD_SET.format(said=" ".join(words)),)
    arguments = {"names": LONG, "confirm": ",".join(LONG), "take_over": True, "set": ["destroy_release=false"]}
    long = deleting.asked({"operation": {**operation, "arguments": {**arguments, "hosted": "pve"}}}, "computer", NOW)
    assert long.command.endswith("--take-over --set destroy_release=false --host pve") and len(long.command) > 400
