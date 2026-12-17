"""The controller's page, /control: lib/claude_vm/control/service/page/control.py over
lib/claude_vm/control/service/controls.py (docs/architecture/engine/11-control.md §16.11).

The page draws the controller's health, its devices with the machines each editor holds, its passkeys, the audit
trail's sign-ins and changes, and the jobs open now, each read through the API's one dispatch as the session's caller.
Every act it offers is a method of admission's PAGE posted to /call and run only behind a passkey's approval, as the
page's module drives it: the restart and a device's link at the asker's repeat once approved, a revoke, a passkey's
removal and an editor's machines at the approval. An editor device gets a jump line only for a machine it holds whose
address is known; the guard's refusals are audited. Both weaker points of the five-program design are said where they
bear. Driven in this process through httpx's transport, the software passkey of test_control_approvals.py and a
stand-in updater; L41's browser job drives the page's module itself.
"""

from __future__ import annotations

import contextlib
from collections.abc import AsyncIterator, Mapping, MutableMapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx2
import pytest
from test_control_approvals import COPY, OTHER_SCALAR, RP, Soft, Unit
from test_control_keyfiles import _key
from test_control_passkeys import NODES, PHONE, STRANGER, Holder, Page, _code, _none, _put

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
    store,
)
from claude_vm.control.service.keyfiles import ADDRESS, Left
from claude_vm.control.service.page import app as page_app
from claude_vm.control.service.page import control, guard, session

NOW = 1_800_000_000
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


@dataclass
class More:
    asked: list[dict[str, object]] = field(default_factory=list[dict[str, object]])
    left: list[Left] = field(default_factory=list[Left])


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
        trail = await audit.Trail.open(opened, str(folder / "journal"), lambda: clock[0])
        approving = approvals.Approvals(opened, trail.job, _none, RP, lambda: clock[0])
        work = jobs.Jobs(opened, Unit(), trail.job, folder / "jobs", 0.01, lambda: clock[0], gate=approving.gate)
        held = passkeys.Passkeys(
            opened, approving, trail.job, trail.act, revoke, holder.unlock, holder.sealed, lambda: clock[0]
        )
        writer = keyfiles.Keyfiles(opened, send, ADDRESSES.get, left)
        acting = controller.Controller(opened, approving, trail.job, writer, nothing, RP, updater, lambda: clock[0])
        calls = controls.Controls(opened, approving, trail.job, trail.act, writer, lambda: clock[0])
        operations = (
            work.follower(),
            api.Operation(health.HEALTH, None, record),
            *approving.operations(work),
            *held.operations(),
            *acting.operations(),
            *calls.operations(),
        )
        served = api.Api("3.1.0", operations, audit=trail.refused)
        admitted = admission.Admission(served, opened, {}, writer, clock=lambda: clock[0], revoked=nothing)
        app = page_app.application(page_app.Page(RP, served, admitted, work, holder, trail.act, whois, passkeys=held))
        transport = httpx2.ASGITransport(app=app)
        try:
            async with httpx2.AsyncClient(
                transport=transport, base_url="http://localhost", headers={"x-forwarded-host": RP}
            ) as client:
                yield Page(client, app, opened, held, served, admitted, holder, clock, sent, [], folder, [False]), more
        finally:
            await work.aclose()
            await trail.aclose()


async def _acted(page: Page, soft: Soft, method: str, given: Mapping[str, object], request: str) -> dict[str, Any]:
    """What the page's module does for an act: ask it, approve the approval it names with the passkey, then ask again
    where the approval marked it approved."""
    asked = (await page.post(f"/call/{method}", {**given, "request_id": request})).json()
    if _code(asked) != approvals.REQUIRED:
        return asked
    approval = asked["error"]["data"]["approval"]
    shown = (await page.post(f"/call/{approvals.GET}", {"approval": approval})).json()["result"]
    signed = {"approval": approval, "response": soft.asserted(shown["publicKey"]["challenge"], 0)}
    approved = (await page.post(f"/call/{approvals.APPROVE}", signed)).json()
    if "error" in approved or approved["result"].get("state") != approvals.APPROVED:
        return approved
    return (await page.post(f"/call/{method}", {**given, "request_id": request})).json()


@pytest.mark.anyio
async def test_the_page_draws_health_devices_passkeys_trail_and_jobs_and_says_both_weaker_points(
    tmp_path: Path,
) -> None:
    async with _control(tmp_path) as (page, _):
        await page.enrol(Soft())
        refused = (await page.get("/control", STRANGER)).status_code
        await page.store.write(
            lambda connection: connection.execute(
                "INSERT INTO jobs (id, kind, state, device, request_id, arguments, created_at) VALUES "
                "('j1', 'deploy', 'running', (SELECT id FROM devices WHERE name = 'phone1'), 'r9', '{}', ?)",
                (NOW,),
            )
        )
        shown = await page.get("/control")
        unsigned = await page.client.get("/control", headers={"x-forwarded-for": PHONE})
    text = " ".join(shown.text.split())
    assert refused == 403 and unsigned.status_code == 303 and unsigned.headers["location"] == "/signin"
    assert shown.status_code == 200 and 'data-ceremony="control"' in text
    for said in (
        '<b>control</b><span class="pill warn">Needs attention</span>',
        "Up 6 days · release 3.1.0",
        control.RESTART,
        "<b>laptop1</b><span>Computer · key SHA256:laptop1 · uses the page</span>",
        "<b>editor1</b><span>Editor · opens no machine · key SHA256:editor1</span>",
        "<b>phone1</b><span>Computer · uses the page · this device</span>",
        "<b>Passkey enrolled</b><span>passkey 00010203, by phone1</span>",
        "<b>Refused: a node that is no device of the fleet</b><span>node nSTRANGER</span>",
        "1 refused in the last day",
        "<b>deploy</b><span>started by phone1",
        control.REVOKE_NOTE.replace("'", "&#39;"),
        control.APPROVE_NOTE,
    ):
        assert said in text, said
    acts = {"controller.reboot", "device.revoke", "device.machines", "passkey.remove", "device.add"}
    assert {method for method in acts if f'data-method="{method}"' in text} == acts
    assert acts <= admission.PAGE.own


@pytest.mark.anyio
async def test_each_act_runs_through_call_only_behind_its_approval(tmp_path: Path) -> None:
    async with _control(tmp_path) as (page, more):
        phone = Soft()
        await page.enrol(phone)
        first = (await page.post(f"/call/{controller.REBOOT}", {"request_id": "r1"})).json()
        unasked = list(more.asked)
        rebooted = await _acted(page, phone, controller.REBOOT, {}, "r1")
        last = await _acted(page, phone, controls.REMOVE, {"passkey": bytes(range(32)).hex()}, "p1")
        registration, options = await page.passkeys.approvals.enrol("laptop1")
        await page.passkeys.approvals.enrolled(registration, Soft(OTHER_SCALAR, COPY).registered(options))
        removed = await _acted(page, phone, controls.REMOVE, {"passkey": COPY.hex()}, "p2")
        again = await _acted(page, phone, controls.REMOVE, {"passkey": COPY.hex()}, "p3")
        keys = await page.rows("SELECT id, revoked_at FROM passkeys ORDER BY added_at, id")
        own = await _acted(page, phone, controller.ADD, {"kind": "passkey"}, "a1")
        added = await _acted(page, phone, controller.ADD, {"kind": "computer"}, "a2")
        token = added["result"]["token"]
        commented = (await page.post(f"/call/{controller.ENROL}", {"token": token, "key": f"{NEW_KEY} me@new"})).json()
        enrolled = (await page.post(f"/call/{controller.ENROL}", {"token": token, "key": NEW_KEY})).json()
        new = await page.rows("SELECT kind, public_key, node FROM devices WHERE name = ?", added["result"]["device"])
        laptop = await session.opened(page.store, "laptop1", "nLAPTOP1", clock=lambda: page.clock[0])
        revoked = await _acted(page, phone, passkeys.REVOKE, {"device": "laptop1"}, "v1")
        gone = await page.admission.page(session.digest(laptop or "") or b"", "nLAPTOP1")
    assert _code(first) == approvals.REQUIRED and unasked == []
    assert rebooted["result"]["said"] == "the controller restarts"
    assert more.asked == [{"request": "reboot", "wait": True}]
    assert _code(last) == "passkey.last" and removed["result"]["removed"] is True
    assert _code(again) == "passkey.unknown"
    assert keys == [(bytes(range(32)), None), (COPY, NOW)]
    assert own["result"]["kind"] == "passkey" and own["result"]["device"] == "phone1"
    assert added["result"]["kind"] == "computer" and str(added["result"]["link"]).startswith(f"https://{RP}/enrol#")
    assert _code(commented) == controller.BAD_KEY and enrolled["result"]["kind"] == "computer"
    assert new == [("computer", NEW_KEY, None)]
    name = added["result"]["device"]
    assert any(line.endswith(f'bridge {name}" {NEW_KEY}') for line in page.sent[-2][BRIDGE])
    assert revoked["result"]["revoked"] is True and gone is None
    assert not any("laptop1" in line for line in page.sent[-1][BRIDGE])


@pytest.mark.anyio
async def test_an_editor_given_a_machine_gets_its_jump_line_and_none_without_one(tmp_path: Path) -> None:
    async with _control(tmp_path) as (page, more):
        phone = Soft()
        await page.enrol(phone)
        before = keyfiles.files(await page.store.read(keyfiles.kept), ADDRESSES.get).files[JUMP]
        machines = {"device": "editor1", "machines": "beta,alpha,ghost"}
        given = await _acted(page, phone, controls.MACHINES, machines, "m1")
        held = page.sent[-1][JUMP]
        listed = (await page.post(f"/call/{controls.DEVICES}", {})).json()["result"]
        shown = " ".join((await page.get("/control")).text.split())
        taken = await _acted(page, phone, controls.MACHINES, {"device": "editor1", "machines": ""}, "m2")
        none = page.sent[-1][JUMP]
        computer = await _acted(page, phone, controls.MACHINES, {"device": "laptop1", "machines": "alpha"}, "m3")
        unformed = {"device": "editor1", "machines": "a,-b", "request_id": "m4"}
        bad = (await page.post(f"/call/{controls.MACHINES}", unformed)).json()
    opens = 'permitopen="192.0.2.3:22",permitopen="192.0.2.20:22"'
    assert before == ()
    assert given["result"]["device"] == "editor1" and given["result"]["machines"] == ["alpha", "beta", "ghost"]
    assert held == (f'restrict,port-forwarding,{opens},command="/usr/sbin/nologin" {EDITOR_KEY}',)
    assert more.left == [Left("editor1", ADDRESS, "ghost")]
    editor = next(one for one in listed["devices"] if one["name"] == "editor1")
    laptop = next(one for one in listed["devices"] if one["name"] == "laptop1")
    assert editor["machines"] == ["alpha", "beta", "ghost"] and "machines" not in laptop
    assert "Editor · may open alpha, beta, ghost" in shown and 'name="machines" value="alpha,beta,ghost"' in shown
    assert taken["result"]["machines"] == [] and none == ()
    assert _code(computer) == "machines.device"
    assert _code(bad) == "device.machines.machines:value"


@pytest.mark.anyio
async def test_the_guard_s_refusals_are_audited_once_a_minute_for_each_reason_and_node() -> None:
    said: list[tuple[str, str | None]] = []
    clock = [0.0]

    async def app(scope: MutableMapping[str, Any], receive: Any, send: Any) -> None:
        raise AssertionError(scope)

    async def whois(address: str) -> str | None:
        return {"100.64.0.10": "nSTRANGER"}.get(address)

    async def device(node: str) -> str | None:
        return None

    async def refused(why: str, node: str | None) -> None:
        said.append((why, node))

    guarded = guard.Guard(app, RP, whois, device, refused, lambda: clock[0])
    transport = httpx2.ASGITransport(app=guarded)
    asks = (("100.64.0.10", "other.test"), ("100.64.0.99", RP), ("100.64.0.10", RP), ("100.64.0.10", RP))
    async with httpx2.AsyncClient(transport=transport, base_url="http://localhost") as client:
        for address, host in asks:
            await client.get("/", headers={"x-forwarded-for": address, "x-forwarded-host": host})
        clock[0] = guard.SAID_EVERY + 1
        await client.get("/", headers={"x-forwarded-for": "100.64.0.10", "x-forwarded-host": RP})
    stranger = (guard.STRANGER, "nSTRANGER")
    assert said == [(guard.HOST, None), (guard.UNNAMED, None), stranger, stranger]


def test_the_trail_says_each_act_in_words_and_counts_the_day_s_refusals_and_a_part_unanswered() -> None:
    rows = [
        ({"operation": "signin", "outcome": "admitted", "device": "phone1"}, "Signed in", "by phone1", False),
        ({"operation": "signin", "outcome": "counter.not_rising"}, "A sign-in refused", "counter.not_rising", True),
        ({"operation": "page", "outcome": guard.HOST}, "Refused: not forwarded for this controller", "", True),
        ({"operation": "page", "outcome": guard.UNNAMED}, "Refused: no person's node of the tailnet", "", True),
        (
            {"operation": "device.revoke", "outcome": approvals.REQUIRED, "device": "phone1"},
            "A revoke asked, waiting for a passkey",
            "by phone1",
            False,
        ),
        (
            {"operation": "keyfiles", "outcome": "left", "subject": "editor1"},
            "Left out of the key files",
            "editor1",
            True,
        ),
        (
            {"operation": "approval.approve", "outcome": "approved", "subject": "passkey:" + "ab" * 32},
            "Approved",
            "passkey abababab",
            False,
        ),
        ({"operation": "device.machines", "outcome": "admitted"}, "Editor's machines set", "", False),
    ]
    said = [control.entry({**row, "at": NOW - 60}, NOW) for row, _, _, _ in rows]
    assert [(one.title, one.words, one.failed) for one in said] == [row[1:] for row in rows]
    old = {"operation": "signin", "outcome": "signin.none", "at": NOW - 2 * control.DAY}
    trail = {"result": {"entries": [*({**row, "at": NOW - 60} for row, _, _, _ in rows), old]}}
    sealed = {**RECORD, "sealed": True, "restart_pending": False, "restart": ["aw-service"], "disk_free": 1 << 30}
    drawn = control.control(
        "control",
        {health.HEALTH: {"result": sealed}, controls.TRAIL: trail, controls.DEVICES: {"error": {"message": "gone"}}},
        NOW,
    )
    assert drawn.failed == 4 and len(drawn.trail) == 9
    assert drawn.health.warnings == (control.LOCKED, "Waiting for a restart: aw-service.", control.DISK)
    assert drawn.health.sealed and drawn.health.pill == "warn"
    assert drawn.notices == (
        "The controller did not answer its devices: gone",
        "The controller did not answer its jobs: no answer",
    )
    assert control.span(59) == "under a minute" and control.span(7300) == "2 hours" and control.span(86400) == "1 day"
    assert controls.names("beta,alpha,beta,") == ("alpha", "beta") and controls.names("") == ()
    assert controls.names("a,-b") is None and controls.names(",".join(f"m{n}" for n in range(65))) is None
