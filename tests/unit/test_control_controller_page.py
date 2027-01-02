"""The controller's page, /control: lib/claude_vm/control/service/page/control.py over
lib/claude_vm/control/service/controls.py (docs/architecture/engine/11-control.md §16.11).

The page draws the controller's health, its devices with the machines each editor holds, its passkeys, the audit trail's
sign-ins and changes, and the jobs open now, each read through the API's one dispatch as the session's caller. Every act
it offers is a method of admission's PAGE posted to /call and run only behind a passkey's approval, as the page's module
drives it: the restart and a device's link at the asker's repeat once approved, a revoke, a passkey's removal, an
editor's machines and a recovery key's removal (saves.unkeep, listed by saves.kept) at the approval; each first ask
changes nothing, and two removals approved at once leave one passkey, or one recovery key.
An agent's link the page made is spent there with the agent's key. An editor device gets a jump
line only for a machine it holds whose address is known; the guard's refusals are audited, so many kept at most, and the
trail's counts are its own queries. Both weaker points of the five-program design are said where they bear. Driven in
this process through httpx's transport, the software passkey of test_control_approvals.py and a stand-in updater; L41's
browser job drives the page's module itself.
"""

from __future__ import annotations

import asyncio
import contextlib
import html.parser
import sqlite3
from collections.abc import AsyncIterator, Mapping, MutableMapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx2
import pytest
from test_control_approvals import COPY, CREDENTIAL, OTHER_SCALAR, RP, Soft, Unit
from test_control_keyfiles import _key
from test_control_passkeys import NODES, PHONE, STRANGER, Holder, Page, _code, _none, _put

from claude_vm.control.client import status as told
from claude_vm.control.names import RENEW_GITHUB, Role
from claude_vm.control.service import (
    admission,
    api,
    approvals,
    audit,
    controller,
    controls,
    health,
    jobs,
    keyfiles,
    passkeys,
    saves,
    store,
)
from claude_vm.control.service.audit import ADMITTED
from claude_vm.control.service.keyfiles import ADDRESS, Left
from claude_vm.control.service.page import app as page_app
from claude_vm.control.service.page import control, guard, runs, session
from claude_vm.fleet import sealed as sealing

NOW = 1_800_000_000
RUN, SIGNING, RENEWAL = "0123456789abcdef", "f" * 16, RENEW_GITHUB
JUMP = "/etc/agent-warehouse/jump_authorized_keys"
BRIDGE = "/etc/agent-warehouse/authorized_keys"
EDITOR_KEY = _key(2)
NEW_KEY = _key(11)
ADDRESSES = {"alpha": "192.0.2.20", "beta": "192.0.2.3"}
RECORD = {
    "release": "3.1.0",
    "uptime": 6 * 86400 + 5,
    "sealed": False,
    "restart_pending": True,
    "update_pending": False,
    "restart": [],
    "disk_free": 10 << 30,
}


STATE = (
    "SELECT name, kind, public_key, revoked_at FROM devices ORDER BY name",
    "SELECT id, revoked_at FROM passkeys ORDER BY id",
    "SELECT device, machine FROM editor_machines ORDER BY device, machine",
    "SELECT digest, kind, name FROM enrolments ORDER BY digest",
    "SELECT digest, device FROM sessions ORDER BY digest",
    "SELECT name, value FROM settings ORDER BY name",
)
SERVICE = api.Caller(frozenset(), None, Role.SERVICE)
AGENT = api.Caller(frozenset(), 1000, Role.BRIDGE, "agent1", agent=True)
DESK = api.Caller(frozenset({controller.ADD}), 1000, Role.BRIDGE, "desk1")


def _agent(connection: sqlite3.Connection) -> None:
    connection.execute(
        "INSERT INTO devices (name, kind, public_key, fingerprint, added_at, enrolled_by) "
        "VALUES ('agent1', 'agent', ?, 'SHA256:a', 0, (SELECT min(id) FROM devices WHERE kind = 'computer'))",
        (_key(12),),
    )


def _desk(connection: sqlite3.Connection) -> None:
    connection.execute(
        "INSERT INTO devices (name, kind, public_key, fingerprint, added_at) "
        "VALUES ('desk1', 'computer', ?, 'SHA256:d', 0)",
        (_key(13),),
    )


async def _three() -> int:
    return 3


async def _unread() -> frozenset[str] | None:
    return None


def _creates(connection: sqlite3.Connection) -> None:
    """agent1's creates: gamma's failed and running delta's, and one whose eps its record freed."""
    agent = connection.execute("SELECT id FROM devices WHERE name = 'agent1'").fetchone()[0]
    for job, state, creates, freed in (
        ("1" * 16, "failed", '["gamma"]', None),
        ("2" * 16, "running", '["delta"]', None),
        ("3" * 16, "lost", '["eps", "gamma"]', '["eps"]'),
    ):
        connection.execute(
            "INSERT INTO jobs (id, kind, state, device, request_id, arguments, creates, freed, created_at) "
            "VALUES (?, 'deploy', ?, ?, ?, '{}', ?, ?, 0)",
            (job, state, agent, job, creates, freed),
        )


@dataclass
class More:
    trail: audit.Trail | None = None
    asked: list[dict[str, object]] = field(default_factory=list[dict[str, object]])
    left: list[Left] = field(default_factory=list[Left])
    saves: saves.Saves | None = None


@contextlib.asynccontextmanager
async def _control(tmp_path: Path) -> AsyncIterator[tuple[Page, More]]:
    folder = tmp_path / "state"
    (folder / "jobs").mkdir(parents=True)
    clock = [NOW]
    sent: list[dict[str, tuple[str, ...]]] = []
    more, holder = More(), Holder()

    async def whois(address: str) -> str | None:
        return NODES.get(address)

    async def send(files: keyfiles.Files) -> None:
        sent.append(dict(files))

    async def left(part: Left) -> None:
        more.left.append(part)

    async def updater(request: Mapping[str, object]) -> str:
        more.asked.append(dict(request))
        return "the controller restarts"

    async def nothing(*given: object) -> None:
        return None

    async def revoke(device: str) -> bool:
        return await admitted.revoke(device, marked=True)

    async def record(arguments: Mapping[str, object], caller: api.Caller) -> object:
        return dict(RECORD)

    async with await store.Store.open(folder / "store.sqlite") as opened:
        await opened.write(_put)
        trail = more.trail = await audit.Trail.open(opened, str(folder / "journal"), lambda: clock[0])
        approving = approvals.Approvals(opened, trail.job, _none, RP, lambda: clock[0])
        capped = jobs.Cap(_three, _unread)
        work = jobs.Jobs(
            opened, Unit(), trail.job, folder / "jobs", 0.01, lambda: clock[0], gate=approving.gate, cap=capped
        )
        held = passkeys.Passkeys(
            opened, approving, trail.job, trail.act, revoke, holder.unlock, holder.sealed, lambda: clock[0]
        )
        writer = keyfiles.Keyfiles(opened, send, ADDRESSES.get, left)
        acting = controller.Controller(opened, approving, trail.job, writer, nothing, RP, updater, lambda: clock[0])
        calls = controls.Controls(
            opened, approving, trail.act, writer, ADDRESSES.get, lambda: clock[0], work.counted, work.freeing
        )
        more.saves = saves.Saves(opened, trail.act, folder / "jobs", approving, lambda: clock[0])
        operations = (
            work.follower(),
            api.Operation(health.HEALTH, None, record),
            *approving.operations(work),
            *held.operations(),
            *acting.operations(),
            *calls.operations(),
            *more.saves.operations(),
        )
        served = api.Api("3.1.0", operations, audit=trail.refused)
        admitted = admission.Admission(served, opened, {}, writer, clock=lambda: clock[0], revoked=nothing)
        made = page_app.Page(
            RP, served, admitted, work, holder, trail.act, whois, passkeys=held, clock=lambda: clock[0]
        )
        app = page_app.application(made)
        transport = httpx2.ASGITransport(app=app)
        try:
            async with httpx2.AsyncClient(
                transport=transport, base_url="http://localhost", headers={"x-forwarded-host": RP}
            ) as client:
                yield Page(client, app, opened, held, served, admitted, holder, clock, sent, [], folder, [False]), more
        finally:
            await work.aclose()
            await trail.aclose()


async def _state(page: Page, more: More) -> tuple[object, ...]:
    return (*[await page.rows(query) for query in STATE], len(page.sent), len(more.asked))


async def _signed(page: Page, soft: Soft, approval: str) -> dict[str, str]:
    shown = (await page.post(f"/call/{approvals.GET}", {"approval": approval})).json()["result"]
    return {"approval": approval, "response": soft.asserted(shown["publicKey"]["challenge"], 0)}


async def _acted(
    page: Page, more: More, soft: Soft, method: str, given: Mapping[str, object], request: str
) -> dict[str, Any]:
    """What the page's module does for an act: ask it, which answers approval.required with nothing changed, approve
    the approval it names with the passkey, then ask again where the approval marked it approved."""
    before = await _state(page, more)
    asked = (await page.post(f"/call/{method}", {**given, "request_id": request})).json()
    assert _code(asked) == approvals.REQUIRED and await _state(page, more) == before, (method, asked)
    signed = await _signed(page, soft, asked["error"]["data"]["approval"])
    approved = (await page.post(f"/call/{approvals.APPROVE}", signed)).json()
    if "error" in approved or approved["result"].get("state") != approvals.APPROVED:
        return approved
    return (await page.post(f"/call/{method}", {**given, "request_id": request})).json()


@pytest.mark.anyio
async def test_the_page_draws_health_devices_passkeys_trail_and_jobs_and_says_both_weaker_points(
    tmp_path: Path,
) -> None:
    async with _control(tmp_path) as (page, more):
        page.clock[0] = NOW - 7200
        await page.enrol(Soft())
        page.clock[0] = NOW
        refused = (await page.get("/control", STRANGER)).status_code
        assert more.trail is not None
        await page.store.write(_agent)
        asked, ticks = api.Request(passkeys.REVOKE, {"device": "laptop1", "request_id": "x1"}), [0.0]
        page.api.clock = lambda: ticks[0]
        page.clock[0] = NOW - 2 * controls.DAY
        await more.trail.act(SERVICE, passkeys.SIGNIN, "signin.none")
        await more.trail.act(SERVICE, guard.GUARDED, guard.STRANGER, "node:nOLD")
        await page.api.dispatch(asked, AGENT)
        page.clock[0], ticks[0] = NOW, api.SAID_EVERY + 1
        for _ in range(3):
            await page.api.dispatch(asked, AGENT)
        await more.trail.act(SERVICE, passkeys.SIGNIN, approvals.COUNTER)
        await more.trail.act(SERVICE, passkeys.REVOKE, passkeys.UNWRITTEN, "laptop1")
        reboot = (await page.post(f"/call/{controller.REBOOT}", {"request_id": "r0"})).json()
        refusing = {"approval": reboot["error"]["data"]["approval"], "request_id": "r1"}
        assert "result" in (await page.post(f"/call/{approvals.REFUSE}", refusing)).json()
        made = ((RUN, "deploy", "{}"), ("J1", "destroy", "{}"), (SIGNING, RENEWAL, '{"signin": true}'))
        for job, kind, given in made:
            await page.store.write(
                lambda connection, given=(job, kind, f"r{job}", given, NOW): connection.execute(
                    "INSERT INTO jobs (id, kind, state, device, request_id, arguments, created_at) VALUES "
                    "(?, ?, 'running', (SELECT id FROM devices WHERE name = 'phone1'), ?, ?, ?)",
                    given,
                )
            )
        shown = await page.get("/control")
        unsigned = await page.client.get("/control", headers={"x-forwarded-for": PHONE})
        stored = await page.rows(
            "SELECT devices.name, devices.kind, devices.fingerprint, max(sessions.created_at) FROM devices "
            "LEFT JOIN sessions ON sessions.device = devices.id WHERE devices.revoked_at IS NULL GROUP BY devices.name"
        )
    text = " ".join(shown.text.split())
    assert refused == 403 and unsigned.status_code == 303 and unsigned.headers["location"] == "/signin"
    assert shown.status_code == 200 and 'data-ceremony="control"' in text
    drawn = _drawn(shown.text)
    # The page's own links, above its heading: the shell's menus link both on every page.
    own = shown.text.partition("<main")[2].partition("<h1>")[0]
    assert {("/", "Fleet"), ("/operations", "All operations")} <= set(_drawn(own).links)
    assert [(words, kind.split()) for part, name, words, kind in drawn.rows if (part, name) == ("", "control")] == [
        ("Needs attention", ["pill", "warn"])
    ]
    [age] = [words for kind, words in drawn.spans if kind == "age" and words.startswith("Up ")]
    assert "6 days" in age and "3.1.0" in age
    devices = {name: words for part, name, words, _ in drawn.rows if part == "Devices" and name}
    for name, said in (
        ("laptop1", ("key SHA256:laptop1", "uses the page")),
        ("editor1", ("opens no machine", "key SHA256:editor1")),
        ("phone1", ("uses the page",)),
        ("agent1", ("asks, never approves",)),
    ):
        assert sum(each == name for part, each, _, _ in drawn.rows if part == "Devices") == 1
        assert all(words in devices[name] for words in said), (name, devices[name])
    cells = {name: (row["Kind"], row["This device"], row["Signed in"]) for part, name, row in drawn.table}
    kinds = {name: "phone" if (kind, key) == ("computer", None) else kind for name, kind, key, _ in stored}
    seen = {name: told.ago(NOW - at) if at is not None else control.UNSEEN for name, _, _, at in stored}
    assert {part for part, _, _ in drawn.table} == {"Devices"} and len(drawn.table) == len(stored) == 4
    this = {name: "This device" if name == "phone1" else "" for name in kinds}
    assert cells == {name: (kinds[name].capitalize(), this[name], seen[name]) for name in kinds}
    assert set(kinds.values()) == {"phone", "computer", "editor", "agent"} and seen["phone1"] != control.UNSEEN
    [passkey] = [words for part, name, words, _ in drawn.rows if (part, name) == ("Passkeys and recovery", "phone1")]
    assert "not used yet" in passkey
    trail = [(name, words) for part, name, words, _ in drawn.rows if part == "Sign-ins and changes"]
    for title, who in (
        ("Passkey enrolled", "phone1"),
        ("A sign-in refused", "counter.not_rising"),
        ("A restart asked, waiting for a passkey", "phone1"),
        ("Approval refused", "phone1"),
        ("Device revoked; its key file not yet written", "laptop1"),
    ):
        assert [name for name, words in trail if name == title and who in words] == [title], (title, trail)
    assert ("Sign-ins and changes", "1 refused in the last day") in drawn.summaries
    guarded = control.GUARDED_SAID.split("{count}")[0] + "1, the last"
    assert [line for line in drawn.warnings if line.startswith(guarded)] != []
    unadmitted = control.UNADMITTED_SAID.format(counts="agent1 1")
    assert [line for line in drawn.warnings if line.startswith(unadmitted)] != [] and control.RESTART in drawn.warnings
    jobs_drawn = {name: words for part, name, words, _ in drawn.rows if part == "Running now"}
    assert jobs_drawn.keys() == {"Create or configure", "Delete", "Sign in to GitHub"}
    assert jobs_drawn["Create or configure"].startswith("started by phone1")
    linked = [(href, words.split()[0]) for href, words in drawn.links if href.startswith("/runs/")]
    assert sorted(linked) == [(runs.path(RUN), "Create"), (runs.path(SIGNING), "Sign")]
    [(advanced, folded), (_, alone)] = drawn.within[controller.REBOOT]
    assert (advanced, folded, alone) == ("Advanced", False, False)
    assert drawn.within[passkeys.REVOKE] == (("Devices", True),)
    assert [said for part, said in drawn.summaries if part == "Advanced"] != []
    assert {"id": "enrol", "method": "post"}.items() <= drawn.forms["enrol"].items() and "link" in drawn.inputs
    assert "act" not in drawn.forms["enrol"].get("class", "").split()
    assert drawn.forms[controller.REBOOT]["data-wait"] == control.RESTART_WAIT
    notes = (control.REVOKE_NOTE, control.HELD_NOTE, control.PASSKEY_NOTE, control.APPROVE_NOTE)
    assert set(notes) <= set(drawn.notes)
    assert "Parts left out" not in text and "nSTRANGER" not in text and "method.not_admitted" not in text
    assert "editor devices, enrolled at it, stay" in control.REVOKE_NOTE
    acts = {"controller.reboot", "device.revoke", "device.machines", "passkey.remove", "device.add"}
    assert {method for method in acts if f'data-method="{method}"' in text} == acts
    assert acts <= admission.PAGE.own


@pytest.mark.anyio
async def test_a_recovery_key_is_removed_at_its_approval_audited_and_a_full_set_makes_room_for_the_hand_over(
    tmp_path: Path,
) -> None:
    """saves.unkeep (card L35d), the page's at its passkey's approval: the page lists each recovery key kept with
    Remove, whose form's own fields remove it and whose line the trail then says; a full set refuses a new computer's
    pair until one is removed, then keeps it; the computer's own key, a
    fingerprint not kept and the last recovery key are refused, and an agent's or a computer's ask is not admitted; the
    row names the fingerprint alone; a save sealed after opens with a key left and not with the one removed."""
    age = sealing.age()
    ids = [age.x25519.Identity.generate() for _ in range(6)]
    old, first, second, third, new, fresh = (str(each.to_public()) for each in ids)
    root = api.Caller(frozenset({saves.KEEP}), 0, Role.ROOT)
    pair = {"computer": new, "recovery": fresh}
    async with _control(tmp_path) as (page, more):
        assert more.saves is not None
        phone = Soft()
        await page.enrol(phone)
        page.clock[0] = NOW - 7200
        await more.saves.keep((old, first, second, third))
        page.clock[0] = NOW
        drawn = (await page.get("/control")).text
        full = await page.api.dispatch(api.Request(saves.KEEP, pair), root)
        fp = saves.fingerprint
        bridged = []
        seats = admission.table(page.api.operations)
        desk = api.Caller(seats[Role.BRIDGE, admission.Kind.COMPUTER], 1000, Role.BRIDGE, "desk1")
        agent = api.Caller(seats[Role.BRIDGE, admission.Kind.AGENT], 1000, Role.BRIDGE, "agent1", agent=True)
        for caller in (agent, desk):
            asked = api.Request(saves.UNKEEP, {"fingerprint": fp(third), "request_id": "b1"})
            bridged.append((await page.api.dispatch(asked, caller))["error"]["data"]["code"])
        own = await _acted(page, more, phone, saves.UNKEEP, {"fingerprint": fp(old)}, "k1")
        unknown = await _acted(page, more, phone, saves.UNKEEP, {"fingerprint": "0" * 16}, "k2")
        form = next(fields for fields in _forms(drawn, saves.UNKEEP) if fp(third) in fields.values())
        removed = await _acted(page, more, phone, saves.UNKEEP, form, "k3")
        trail = (await page.get("/control")).text
        made = await page.api.dispatch(api.Request(saves.KEEP, pair), root)
        listed = (await page.post(f"/call/{saves.KEPT}", {})).json()["result"]["recoveries"]
        kept = await more.saves.recipients()
        for request, gone in (("k4", fresh), ("k5", first)):
            await _acted(page, more, phone, saves.UNKEEP, {"fingerprint": fp(gone)}, request)
        last = await _acted(page, more, phone, saves.UNKEEP, {"fingerprint": fp(second)}, "k6")
        rows = await page.rows("SELECT outcome, subject FROM audit WHERE operation = ? ORDER BY seq", saves.UNKEEP)
    sealed = age.encrypt(b"a save", [age.x25519.Recipient.from_str(each) for each in str(kept).split()])
    assert age.decrypt(sealed, [ids[1]]) == b"a save"
    with pytest.raises(age.DecryptError):
        age.decrypt(sealed, [ids[3]])
    shown = [fp(each) for each in (first, second, third)]
    assert all(f'value="{each}"' in drawn for each in shown) and drawn.count('data-method="saves.unkeep"') == 3
    assert control.RECOVERY_NOTE.replace("'", "&#39;") in drawn and drawn.count("<span>Kept ") == 3
    assert control._recovery({"kept_at": NOW - 7200}, NOW).words == "Kept 2 h ago"
    assert full["error"]["data"]["code"] == saves.FULL and bridged == [api.NOT_ADMITTED] * 2
    codes = [one["error"]["data"]["code"] for one in (own, unknown, last)]
    assert codes == [f"{saves.UNKEEP}.computer", f"{saves.UNKEEP}.unknown", f"{saves.UNKEEP}.last"]
    assert "Recovery key removed" in trail and f"recovery key {fp(third)}" in trail
    answered = {key: value for key, value in removed["result"].items() if key != approvals.APPROVAL}
    assert answered == {"fingerprint": shown[2], "removed": True}
    assert made["result"] == {"recipients": [new, fresh, first, second], "changed": True, "recoveries": 3}
    assert [(one["fingerprint"], one["kept_at"]) for one in listed] == [
        (fp(fresh), NOW),
        (shown[0], NOW - 7200),
        (shown[1], NOW - 7200),
    ]
    assert kept == " ".join([new, fresh, first, second])
    subjects = [f"recovery:{fp(each)}" for each in (third, fresh, first)]
    assert [subject for outcome, subject in rows if outcome == ADMITTED] == subjects
    assert not [row for row in rows if any(key in str(row) for key in (old, first, second, third, new, fresh))]


class _Forms(html.parser.HTMLParser):
    """Each form of data-method method in a drawn page: its inputs' names and values."""

    def __init__(self, method: str) -> None:
        super().__init__()
        self.method, self.found, self.open = method, list[dict[str, str]](), False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        given = dict(attrs)
        if tag == "form":
            self.open = given.get("data-method") == self.method
            if self.open:
                self.found.append({})
        elif tag == "input" and self.open and given.get("name"):
            self.found[-1][str(given["name"])] = given.get("value") or ""

    def handle_endtag(self, tag: str) -> None:
        self.open = self.open and tag != "form"


def _forms(drawn: str, method: str) -> list[dict[str, str]]:
    parsed = _Forms(method)
    parsed.feed(drawn)
    return parsed.found


class _Drawn(html.parser.HTMLParser):
    """A drawn page as a person reads it: its links, each bold name with the words beside it (and their class) under the
    section whose summary names it, each table row's bold name and cells by column under its section, each summary's
    words, its spans by class, its notes and warnings, its forms by id or data-method with the sections they sit in
    (each one's summary and whether it is drawn open), and its inputs' names."""

    def __init__(self) -> None:
        super().__init__()
        self.links, self.spans = list[tuple[str, str]](), list[tuple[str, str]]()
        self.summaries = list[tuple[str, str]]()
        self.rows, self.notes, self.warnings = list[tuple[str, str, str, str]](), list[str](), list[str]()
        self.table, self.heads = list[tuple[str, str, dict[str, str]]](), list[str]()
        self.forms, self.inputs = dict[str, dict[str, str]](), set[str]()
        self.within, self.folds = dict[str, tuple[tuple[str, bool], ...]](), list[list[Any]]()
        self.part, self.bold, self.open = "", None, list[tuple[str, dict[str, str], list[str]]]()
        self.cells, self.named = list[str](), ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        given = {key: value or "" for key, value in attrs}
        self.bold = self.bold if tag == "span" else None
        if tag == "details":
            self.folds.append(["", "open" in given])
        elif tag == "tr":
            self.cells, self.named = [], ""
        elif tag == "form":
            key = given.get("id") or given.get("data-method", "")
            self.forms[key] = given
            self.within[key] = tuple((name, opened) for name, opened in self.folds)
        elif tag == "input" and given.get("name"):
            self.inputs.add(given["name"])
        elif tag in ("a", "b", "span", "p", "summary", "th", "td"):
            self.open.append((tag, given, []))

    def handle_data(self, data: str) -> None:
        for _, _, text in self.open:
            text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "details" and self.folds:
            self.folds.pop()
        elif tag == "tr" and self.cells:
            self.table.append((self.part, self.named, dict(zip(self.heads, self.cells, strict=True))))
        if not self.open or self.open[-1][0] != tag:
            return
        _, given, parts = self.open.pop()
        text, kind = " ".join("".join(parts).split()), given.get("class", "")
        summary = any(each == "summary" for each, _, _ in self.open)
        if tag == "th":
            self.heads.append(text)
        elif tag == "td":
            self.cells.append(text)
        elif tag == "a":
            self.links.append((given.get("href", ""), text))
        elif tag == "b" and summary:
            self.part = text
            for fold in self.folds[-1:]:
                fold[0] = text
        elif tag == "b":
            self.bold, self.named = text, self.named or text
        elif tag == "span" and summary:
            self.summaries.append((self.part, text))
        elif tag == "span" and self.bold is not None:
            self.rows.append((self.part, self.bold, text, kind))
            self.bold = None
        elif tag == "span":
            self.spans.append((kind, text))
        elif tag == "p" and "note" in kind.split():
            self.notes.append(text)
        elif tag == "p" and "warnline" in kind.split():
            self.warnings.append(text)


def _drawn(page: str) -> _Drawn:
    parsed = _Drawn()
    parsed.feed(page)
    return parsed


@pytest.mark.anyio
async def test_two_recovery_key_removals_approved_at_once_leave_one_and_a_key_keeps_its_time(tmp_path: Path) -> None:
    """Review 603's M2: two removals of the last two recovery keys, approved together, remove one and refuse the other
    saves.unkeep.last, the check and the removal one transaction; the key left keeps the time it was kept, and a key
    kept with no time keeps none (L3)."""
    age = sealing.age()
    computer, first, second = (str(age.x25519.Identity.generate().to_public()) for _ in range(3))
    async with _control(tmp_path) as (page, more):
        assert more.saves is not None
        phone, laptop = Soft(), Soft(OTHER_SCALAR, COPY)
        await page.enrol(phone)
        registration, options = await page.passkeys.approvals.enrol("laptop1")
        await page.passkeys.approvals.enrolled(registration, laptop.registered(options))
        page.clock[0] = NOW - 3600
        await more.saves.keep((computer, first, second))
        page.clock[0] = NOW
        signed = []
        for each, signer, request in ((first, phone, "u1"), (second, laptop, "u2")):
            given = {"fingerprint": saves.fingerprint(each), "request_id": request}
            asked = await page.post(f"/call/{saves.UNKEEP}", given)
            signed.append(await _signed(page, signer, asked.json()["error"]["data"]["approval"]))
        approved = await asyncio.gather(*(page.post(f"/call/{approvals.APPROVE}", one) for one in signed))
        kept = str(await more.saves.recipients()).split()
        listed = (await page.post(f"/call/{saves.KEPT}", {})).json()["result"]["recoveries"]
        third = str(age.x25519.Identity.generate().to_public())
        await page.store.write(
            lambda connection: connection.execute(
                "UPDATE settings SET value = ? WHERE name = ?", (" ".join([*kept, third]), saves.RECIPIENTS)
            )
        )
        page.clock[0] = NOW + 600
        given = {"fingerprint": saves.fingerprint(kept[1]), "request_id": "u3"}
        asked = await page.post(f"/call/{saves.UNKEEP}", given)
        signing = await _signed(page, phone, asked.json()["error"]["data"]["approval"])
        await page.post(f"/call/{approvals.APPROVE}", signing)
        after = (await page.post(f"/call/{saves.KEPT}", {})).json()["result"]["recoveries"]
    answers = [one.json() for one in approved]
    codes = sorted(str(one.get("error", {}).get("data", {}).get("code")) for one in answers)
    assert codes == ["None", f"{saves.UNKEEP}.last"] and len(kept) == 2 and kept[0] == computer
    assert [one["kept_at"] for one in listed] == [NOW - 3600]
    assert after == [{"fingerprint": saves.fingerprint(third), "kept_at": None}]


@pytest.mark.anyio
async def test_each_act_runs_through_call_only_behind_its_approval(tmp_path: Path) -> None:
    async with _control(tmp_path) as (page, more):
        phone = Soft()
        await page.enrol(phone)
        rebooted = await _acted(page, more, phone, controller.REBOOT, {}, "r1")
        last = await _acted(page, more, phone, controls.REMOVE, {"passkey": CREDENTIAL.hex()}, "p1")
        registration, options = await page.passkeys.approvals.enrol("laptop1")
        await page.passkeys.approvals.enrolled(registration, Soft(OTHER_SCALAR, COPY).registered(options))
        removed = await _acted(page, more, phone, controls.REMOVE, {"passkey": COPY.hex()}, "p2")
        again = await _acted(page, more, phone, controls.REMOVE, {"passkey": COPY.hex()}, "p3")
        keys = await page.rows("SELECT id, revoked_at FROM passkeys ORDER BY added_at, id")
        listed = (await page.post(f"/call/{controls.DEVICES}", {})).json()["result"]["passkeys"]
        own = await _acted(page, more, phone, controller.ADD, {"kind": "passkey"}, "a1")
        added = await _acted(page, more, phone, controller.ADD, {"kind": "agent"}, "a2")
        token = added["result"]["token"]
        commented = (await page.post(f"/call/{controller.ENROL}", {"token": token, "key": f"{NEW_KEY} me@new"})).json()
        enrolled = (await page.post(f"/call/{controller.ENROL}", {"token": token, "key": NEW_KEY})).json()
        written = page.sent[-1][BRIDGE]
        new = await page.rows("SELECT kind, public_key, node FROM devices WHERE name = ?", added["result"]["device"])
        laptop = await session.opened(page.store, "laptop1", "nLAPTOP1", clock=lambda: page.clock[0])
        revoked = await _acted(page, more, phone, passkeys.REVOKE, {"device": "laptop1"}, "v1")
        gone = await page.admission.page(session.digest(laptop or "") or b"", "nLAPTOP1")
    assert rebooted["result"]["said"] == "the controller restarts"
    assert more.asked == [{"request": "reboot", "wait": True}]
    assert _code(last) == "passkey.last" and removed["result"]["removed"] is True
    assert _code(again) == "passkey.unknown"
    assert keys == [(CREDENTIAL, None), (COPY, NOW)] and listed[0]["used_at"] == NOW
    assert own["result"]["kind"] == "passkey" and own["result"]["device"] == "phone1"
    assert added["result"]["kind"] == "agent" and str(added["result"]["link"]).startswith(f"https://{RP}/enrol#")
    assert _code(commented) == controller.BAD_KEY and enrolled["result"]["kind"] == "agent"
    assert new == [("agent", NEW_KEY, None)]
    assert any(line.endswith(f'bridge {added["result"]["device"]}" {NEW_KEY}') for line in written)
    assert revoked["result"]["revoked"] is True and gone is None
    assert not any("laptop1" in line for line in page.sent[-1][BRIDGE])


@pytest.mark.anyio
async def test_a_name_the_agents_cap_counts_is_shown_and_freed_by_a_person_s_approved_act_audited(
    tmp_path: Path,
) -> None:
    """Card L30c: the page shows the agents' cap's count beside agents_vm_cap and each name it counts, a Free button
    beside one only ended creates count; agents.free frees it behind a passkey's approval, audited, and is refused for
    a name an open create counts and for one the cap does not count."""
    async with _control(tmp_path) as (page, more):
        phone = Soft()
        await page.enrol(phone)
        await page.store.write(_agent)
        await page.store.write(_creates)
        shown = (await page.get("/control")).text
        freed = await _acted(page, more, phone, controls.FREE, {"name": "gamma"}, "f1")
        running = await _acted(page, more, phone, controls.FREE, {"name": "delta"}, "f2")
        uncounted = await _acted(page, more, phone, controls.FREE, {"name": "gamma"}, "f3")
        after = (await page.post(f"/call/{controls.DEVICES}", {})).json()["result"]["agents"]
        rows = await page.rows("SELECT id, freed FROM jobs ORDER BY id")
        query = "SELECT outcome, subject FROM audit WHERE operation = ? AND subject IS NOT NULL"
        acts = await page.rows(query, controls.FREE)
        trail = (await page.get("/control")).text
    assert "Agents' VMs" in shown and control.AGENTS_SAID.format(count=2, most=3) in shown
    assert shown.count('data-method="agents.free"') == 1 and 'name="name" value="gamma"' in shown
    assert {**freed["result"], "approval": None} == {"name": "gamma", "freed": True, "approval": None}
    assert _code(running) == jobs.RUNNING and _code(uncounted) == jobs.UNCOUNTED
    assert after == {"most": 3, "counted": ["delta"], "ended": []}
    assert rows == [("1" * 16, '["gamma"]'), ("2" * 16, None), ("3" * 16, '["eps", "gamma"]')]
    assert acts == [("admitted", "name:gamma")]
    assert "Name freed from the agents&#39; cap" in trail and "name gamma" in trail


@pytest.mark.anyio
async def test_two_removals_approved_at_once_leave_one_passkey_that_approves(tmp_path: Path) -> None:
    async with _control(tmp_path) as (page, _):
        phone, laptop = Soft(), Soft(OTHER_SCALAR, COPY)
        await page.enrol(phone)
        registration, options = await page.passkeys.approvals.enrol("laptop1")
        await page.passkeys.approvals.enrolled(registration, laptop.registered(options))
        signed = []
        for passkey, signer, request in ((COPY, phone, "p1"), (CREDENTIAL, laptop, "p2")):
            asked = await page.post(f"/call/{controls.REMOVE}", {"passkey": passkey.hex(), "request_id": request})
            signed.append(await _signed(page, signer, asked.json()["error"]["data"]["approval"]))
        answers = await asyncio.gather(*(page.post(f"/call/{approvals.APPROVE}", one) for one in signed))
        left = await page.rows("SELECT count(*) FROM passkeys WHERE revoked_at IS NULL")
    assert sorted("result" in answer.json() for answer in answers) == [False, True] and left == [(1,)]


@pytest.mark.anyio
async def test_an_editor_given_a_machine_gets_its_jump_line_and_none_without_one(tmp_path: Path) -> None:
    async with _control(tmp_path) as (page, more):
        phone = Soft()
        await page.enrol(phone)
        before = keyfiles.files(await page.store.read(keyfiles.kept), ADDRESSES.get).files[JUMP]
        machines = {"device": "editor1", "machines": "beta,alpha,ghost"}
        given = await _acted(page, more, phone, controls.MACHINES, machines, "m1")
        held = page.sent[-1][JUMP]
        listed = (await page.post(f"/call/{controls.DEVICES}", {})).json()["result"]
        shown = " ".join((await page.get("/control")).text.split())
        taken = await _acted(page, more, phone, controls.MACHINES, {"device": "editor1", "machines": ""}, "m2")
        none = page.sent[-1][JUMP]
        laptop = {"device": "laptop1", "machines": "alpha"}
        computer = await _acted(page, more, phone, controls.MACHINES, laptop, "m3")
        unformed = {"device": "editor1", "machines": "a,-b", "request_id": "m4"}
        bad = (await page.post(f"/call/{controls.MACHINES}", unformed)).json()
    opens = 'permitopen="192.0.2.3:22",permitopen="192.0.2.20:22"'
    assert before == ()
    assert given["result"]["device"] == "editor1" and given["result"]["machines"] == ["alpha", "beta", "ghost"]
    assert held == (f'restrict,port-forwarding,{opens},command="/usr/sbin/nologin" {EDITOR_KEY}',)
    assert more.left == [Left("editor1", ADDRESS, "ghost")]
    editor = next(one for one in listed["devices"] if one["name"] == "editor1")
    listed_laptop = next(one for one in listed["devices"] if one["name"] == "laptop1")
    assert editor["machines"] == ["alpha", "beta", "ghost"] and "machines" not in listed_laptop
    [said] = [words for part, name, words, _ in _drawn(shown).rows if (part, name) == ("Devices", "editor1")]
    assert said.startswith("may open alpha, beta, ghost") and 'name="machines" value="alpha,beta,ghost"' in shown
    assert "Parts left out of the key files now: 1;" in shown
    assert taken["result"]["machines"] == [] and none == ()
    assert _code(computer) == "machines.device"
    assert _code(bad) == "device.machines.machines:value"


@pytest.mark.anyio
async def test_the_guard_s_refusals_are_audited_once_a_minute_for_each_reason_and_node_and_so_many_kept(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    said: list[tuple[str, str | None]] = []
    clock = [0.0]
    monkeypatch.setattr(guard, "KEPT_MOST", 3)

    async def app(scope: MutableMapping[str, Any], receive: Any, send: Any) -> None:
        raise AssertionError(scope)

    async def whois(address: str) -> str | None:
        return {"100.64.0.10": "nSTRANGER", "100.64.0.11": "nOTHER"}.get(address)

    async def device(node: str) -> str | None:
        return None

    async def refused(why: str, node: str | None) -> None:
        said.append((why, node))

    guarded = guard.Guard(app, RP, whois, device, refused, lambda: clock[0])
    transport = httpx2.ASGITransport(app=guarded)
    asks = (("100.64.0.10", "other.test"), ("100.64.0.99", RP), ("100.64.0.10", RP), ("100.64.0.10", RP))
    async with httpx2.AsyncClient(transport=transport, base_url="http://localhost") as client:
        for address, host in (*asks, ("100.64.0.11", RP)):
            await client.get("/", headers={"x-forwarded-for": address, "x-forwarded-host": host})
        clock[0] = guard.SAID_EVERY + 1
        await client.get("/", headers={"x-forwarded-for": "100.64.0.11", "x-forwarded-host": RP})
    stranger, other = (guard.STRANGER, "nSTRANGER"), (guard.STRANGER, "nOTHER")
    assert said == [(guard.HOST, None), (guard.UNNAMED, None), stranger, other]


def test_the_trail_says_each_act_in_words_and_counts_the_day_s_refusals_and_a_part_unanswered() -> None:
    rows = [
        ({"operation": "signin", "outcome": "admitted", "device": "phone1"}, "Signed in", "by phone1", False),
        ({"operation": "signin", "outcome": "counter.not_rising"}, "A sign-in refused", "counter.not_rising", True),
        (
            {"operation": "device.revoke", "outcome": approvals.REQUIRED, "device": "phone1"},
            "A revoke asked, waiting for a passkey",
            "by phone1",
            False,
        ),
        (
            {"operation": "approval.approve", "outcome": "approved", "subject": "passkey:" + "ab" * 32},
            "Approved",
            "passkey abababab",
            False,
        ),
        ({"operation": "device.machines", "outcome": "admitted"}, "Editor's machines set", "", False),
        (
            {"operation": approvals.REFUSE, "outcome": approvals.REFUSED, "device": "phone1"},
            "Approval refused",
            "by phone1",
            False,
        ),
        (
            {"operation": "device.revoke", "outcome": approvals.REFUSED, "device": "agent1"},
            "A revoke refused",
            approvals.REFUSED,
            True,
        ),
    ]
    said = [control.entry({**row, "at": NOW - 60}, NOW) for row, _, _, _ in rows]
    assert [(one.title, one.failed) for one in said] == [(title, failed) for _, title, _, failed in rows]
    assert [words in one.words for one, (_, _, words, _) in zip(said, rows, strict=True)] == [True] * len(rows)
    counts = {"refused": 7, "guarded": 0, "guarded_at": None, "left": 2, "unadmitted": [{"device": None, "count": 3}]}
    trail = {"result": {"entries": [{**row, "at": NOW - 60} for row, _, _, _ in rows], **counts}}
    sealed = {**RECORD, "sealed": True, "restart_pending": False, "restart": ["aw-service"], "disk_free": 1 << 30}
    drawn = control.control(
        "control",
        {health.HEALTH: {"result": sealed}, controls.TRAIL: trail, controls.DEVICES: {"error": {"message": "gone"}}},
        NOW,
    )
    unadmitted = control.UNADMITTED_SAID.format(counts="no device 3")
    assert drawn.failed == 7 and len(drawn.trail) == len(rows)
    assert drawn.summary == (unadmitted, control.LEFT_SAID.format(count=2))
    assert drawn.health.warnings == (control.LOCKED, control.WAITING.format(units="aw-service"), control.DISK)
    assert drawn.health.sealed and drawn.health.pill == "warn"
    unsaid = {**sealed, "sealed": None, "restart_pending": None, "restart": []}
    unread = ({"error": {"message": "gone"}}, {"result": unsaid})
    said = [control.control("control", {health.HEALTH: answer}, NOW).health for answer in unread]
    assert [(one.sealed, one.restart) for one in said] == [(None, None)] * 2
    unanswered = (("devices", "gone"), ("jobs", "no answer"), ("recovery keys", "no answer"))
    assert drawn.notices == tuple(control.UNANSWERED.format(what=what, said=why) for what, why in unanswered)
    assert control.span(59) == "under a minute" and control.span(7300) == "2 hours" and control.span(86400) == "1 day"
    assert controls.names("beta,alpha,beta,") == ("alpha", "beta") and controls.names("") == ()
    assert controls.names("a,-b") is None and controls.names(",".join(f"m{n}" for n in range(65))) is None
