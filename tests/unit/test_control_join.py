"""A second device's way in: a phone's or a computer's one-time link, lib/claude_vm/control/service/controller.py's
device.add and its use at /join/<handle>/ (page/ceremony.py), admitted by the page's guard (page/guard.py), and a
computer's client folder made by aw control --join (control/client/control.py), docs/architecture/engine/11-control.md
§16.11.

An enrolled device asks device.add of a phone, or of a computer it names, and a passkey approves it; the link is minted
then, live ten minutes. The page's guard admits a node that no device holds to that link's own path alone, and only
while the link is live and unused; the link's one use writes the device with its node (a computer's with the key aw
made there), spends it, and mints a passkey's link the new device's browser opens. Every other path stays refused to a
node no device holds, and the approval, the link's making, its use and its expiry are audited, never its token. A device
whose passkey was never made (L35e) is held to its enrolment and a live link's paths, and a fresh link opened from its
node ends it, audited, and joins the new one. Driven in this process through httpx's transport and the software passkey
of test_control_approvals.py, as L35a's tests are.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import io
import json
import os
import stat
from collections.abc import AsyncIterator, Mapping
from pathlib import Path
from typing import Any

import httpx2
import pytest
from test_control_approvals import COPY, OTHER_SCALAR, RP, Soft, Unit
from test_control_controller_page import DESK, _desk
from test_control_keyfiles import _key
from test_control_passkeys import PHONE, Holder, Page, _code, _none, _put
from test_control_words import _public

from claude_vm.cli import parse
from claude_vm.control.client import control as client
from claude_vm.control.client import remote, state
from claude_vm.control.names import Role
from claude_vm.control.service import (
    admission,
    api,
    approvals,
    audit,
    controller,
    controls,
    jobs,
    keyfiles,
    passkeys,
    store,
)
from claude_vm.control.service.page import app as page_app
from claude_vm.control.service.page import ceremony, guard
from claude_vm.schema.words import EXITS

NOW = 1_800_000_000
PHONE2, DESK2, TAGGED = "100.64.0.11", "100.64.0.12", "100.64.0.13"
NODES = {PHONE: "nPHONE1", PHONE2: "nPHONE2", DESK2: "nDESK2", "100.64.0.8": "nLAPTOP1"}
HOST_LINE = _key(21)
CONTROLLER = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
BRIDGE = "/etc/agent-warehouse/authorized_keys"


@contextlib.asynccontextmanager
async def _joining(
    tmp_path: Path, host_key: str | None = HOST_LINE
) -> AsyncIterator[tuple[Page, list[str], controller.Controller]]:
    folder = tmp_path / "state"
    (folder / "jobs").mkdir(parents=True)
    clock, sent, holder, faults = [NOW], [], Holder(), []

    async def whois(address: str) -> str | None:
        return NODES.get(address)

    async def send(files: keyfiles.Files) -> None:
        sent.append(dict(files))

    async def nothing(*given: object) -> None:
        return None

    async def revoke(device: str) -> bool:
        return await admitted.revoke(device, marked=True)

    async with await store.Store.open(folder / "store.sqlite") as opened:
        await opened.write(_put)
        trail = await audit.Trail.open(opened, str(folder / "journal"), lambda: clock[0])
        approving = approvals.Approvals(opened, trail.job, _none, RP, lambda: clock[0])
        work = jobs.Jobs(opened, Unit(), trail.job, folder / "jobs", 0.01, lambda: clock[0], gate=approving.gate)
        held = passkeys.Passkeys(
            opened, approving, trail.job, trail.act, revoke, holder.unlock, holder.sealed, lambda: clock[0]
        )
        writer = keyfiles.Keyfiles(opened, send, {}.get, nothing)
        acting = controller.Controller(
            opened,
            approving,
            trail.job,
            writer,
            nothing,
            RP,
            clock=lambda: clock[0],
            fault=lambda error: faults.append(repr(error)),
            host_key=lambda: host_key,
        )
        calls = controls.Controls(opened, approving, trail.act, writer, {}.get, lambda: clock[0])
        operations = (*approving.operations(work), *held.operations(), *acting.operations(), *calls.operations())
        served = api.Api("3.1.0", operations, audit=trail.refused)
        admitted = admission.Admission(served, opened, {}, writer, clock=lambda: clock[0], revoked=nothing)
        made = page_app.Page(RP, served, admitted, work, holder, trail.act, whois, passkeys=held, joins=acting)
        app = page_app.application(made)
        try:
            async with httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app=app), base_url="http://localhost", headers={"x-forwarded-host": RP}
            ) as http:
                made = Page(http, app, opened, held, served, admitted, holder, clock, sent, [], folder, [False])
                yield made, faults, acting
        finally:
            await work.aclose()
            await trail.aclose()


async def _approved(page: Page, phone: Soft, given: Mapping[str, object], request: str) -> dict[str, Any]:
    """device.add asked on the page as phone1, which changes nothing but its approval, then approved by its passkey
    and asked again, as the page's module does."""
    before = await page.rows("SELECT count(*) FROM enrolments")
    asked = (await page.post(f"/call/{controller.ADD}", {**given, "request_id": request})).json()
    assert _code(asked) == approvals.REQUIRED and await page.rows("SELECT count(*) FROM enrolments") == before
    approval = asked["error"]["data"]["approval"]
    shown = (await page.post(f"/call/{approvals.GET}", {"approval": approval})).json()["result"]
    assert shown["operation"]["arguments"] == dict(given)
    signed = {"approval": approval, "response": phone.asserted(shown["publicKey"]["challenge"], 0)}
    assert (await page.post(f"/call/{approvals.APPROVE}", signed)).json()["result"]["state"] == approvals.APPROVED
    return (await page.post(f"/call/{controller.ADD}", {**given, "request_id": request})).json()


def _parts(link: str) -> tuple[str, str]:
    handle, _, token = link.removeprefix(f"https://{RP}/join/").partition("/#")
    return handle, token


async def _enrolled(page: Page, soft: Soft, link: str, at: str) -> dict[str, Any]:
    token = link.removeprefix(f"https://{RP}/enrol#")
    opened = (await page.post("/enrol/begin", {"link": token}, at)).json()["result"]
    made = {"link": token, "registration": opened["registration"], "response": soft.registered(opened["publicKey"])}
    return (await page.post("/enrol/done", made, at)).json() | {"code": opened["code"]}


async def _secret_free(page: Page, *tokens: str) -> bool:
    rows = " ".join(str(value) for row in await page.rows("SELECT * FROM audit") for value in row)
    journal = (page.folder / "journal").read_bytes() if (page.folder / "journal").exists() else b""
    held = [controller._digest(token) for token in tokens]
    said = [*tokens, *(digest.hex() for digest in held), *(repr(digest)[2:-1] for digest in held)]
    return not any(each in rows or each.encode() in journal for each in said)


@pytest.mark.anyio
async def test_a_spent_or_unknown_link_s_answer_says_one_load_spends_it_and_how_a_fresh_one_is_made(
    tmp_path: Path,
) -> None:
    """L43's fourth round (L35, L35c, found live): a reloaded enrolment or join page meets its link spent, and the
    page's answer to a link it does not know, an enrolment's or a join's, says that one load spends a link, so it is
    never reloaded, and the line that makes a fresh one, never the bare "no one-time link of that token"."""
    async with _joining(tmp_path) as (page, _, _):
        phone = Soft()
        await page.enrol(phone)
        minted = (await _approved(page, phone, {"kind": "phone"}, "j1"))["result"]
        handle, _ = _parts(str(minted["link"]))
        joined = (await page.post(f"/join/{handle}/open", {"link": "A" * 22}, PHONE2)).json()
        enrolled = (await page.post("/enrol/begin", {"link": "A" * 22})).json()
    said = {
        _code(reply): str(reply["error"]["message"])
        for reply in (joined, enrolled)
        if isinstance(reply.get("error"), dict)
    }
    assert set(said) == {controller.JOIN_UNKNOWN, passkeys.UNKNOWN}, (joined, enrolled)
    assert all("One load of the page spends its link, so it is never reloaded" in each for each in said.values())
    fresh = "aw control --add-device phone (or aw control --add-device computer, for a computer) at a computer"
    assert fresh in said[controller.JOIN_UNKNOWN]
    assert "aw control --add-device passkey at the computer" in said[passkeys.UNKNOWN]


@pytest.mark.anyio
async def test_a_phone_adds_a_second_phone_by_a_link_its_node_opens_once_behind_the_approval(tmp_path: Path) -> None:
    async with _joining(tmp_path) as (page, _, _):
        phone = Soft()
        await page.enrol(phone)
        minted = (await _approved(page, phone, {"kind": "phone"}, "j1"))["result"]
        handle, token = _parts(str(minted["link"]))
        joined = f"/join/{handle}/"
        shown = await page.get(joined, PHONE2)
        files = [(await page.get(f"{joined}{name}", PHONE2)).status_code for name in ("page.css", "ceremony.js")]
        others = [
            (await page.get(path, PHONE2)).status_code
            for path in (
                "/control",
                "/static/page.css",
                "/enrol",
                "/",
                f"/join/{'0' * 32}/",
                f"/join/{handle}",
                f"/join/{handle}/x",
                f"/join/{handle}/open/",
            )
        ]
        keyed = (await page.post(f"{joined}open", {"link": token, "key": _key(22)}, PHONE2)).json()
        wrong = (await page.post(f"{joined}open", {"link": "A" * 22, "key": _key(22)}, PHONE2)).json()
        counted = await page.rows("SELECT attempts FROM enrolments WHERE handle = ?", handle)
        used = (await page.post(f"{joined}open", {"link": token}, PHONE2)).json()["result"]
        device = await page.rows("SELECT kind, public_key, node FROM devices WHERE name = ?", minted["device"])
        spent = [(await page.get(joined, at)).status_code for at in (PHONE2, "100.64.0.8", TAGGED)]
        again = (await page.post(f"{joined}open", {"link": token}, DESK2)).status_code
        enrolled = await _enrolled(page, Soft(OTHER_SCALAR, COPY), str(used["link"]), PHONE2)
        drawn = (await page.get("/control", PHONE2)).status_code
        signed = await page.signed("/signin", Soft(OTHER_SCALAR, COPY), 1, PHONE2)
        trail = await page.rows(
            "SELECT operation, outcome, subject FROM audit WHERE operation LIKE 'join%' ORDER BY seq"
        )
        unsaid = await _secret_free(page, token, str(used["link"]).rpartition("#")[2])
    name = str(minted["device"])
    assert minted["kind"] == "phone" and name.startswith("phone") and controller.HANDLE.fullmatch(handle)
    assert {len(row) for row in minted["qr"]} == {len(minted["qr"])} and set("".join(minted["qr"])) == {"0", "1"}
    assert shown.status_code == 200 and 'data-ceremony="join"' in shown.text and files == [200, 200]
    assert others == [403] * 8 and counted == [(1,)]
    assert _code(keyed) == controller.JOIN_KIND and _code(wrong) == controller.JOIN_UNKNOWN
    assert used["device"] == name and used["code"] == minted["code"] and "host_key" not in used
    assert str(used["link"]).startswith(f"https://{RP}/enrol#") and device == [("computer", None, "nPHONE2")]
    assert spent == [403, 200, 403] and again == 403
    assert "result" in enrolled and enrolled["code"] == minted["code"] and drawn == 200 and "result" in signed
    assert trail == [
        (controller.JOIN_LINK, "admitted", f"device:{name}"),
        (controller.JOIN, controller.JOIN_KIND, f"device:{name}"),
        (controller.JOIN, controller.JOIN_UNKNOWN, f"device:{name}"),
        (controller.JOIN, "admitted", f"device:{name}"),
    ]
    assert unsaid


@pytest.mark.anyio
async def test_a_phone_adds_a_named_computer_that_joins_by_aw_with_its_own_key_folder_and_passkey(
    tmp_path: Path,
) -> None:
    out, err = io.StringIO(), io.StringIO()
    folder = tmp_path / "home" / "controller"
    async with _joining(tmp_path) as (page, faults, _):
        phone = Soft()
        await page.enrol(phone)
        await page.store.write(_desk)
        nodeless = await page.api.dispatch(
            api.Request(controller.ADD, {"kind": "computer", "name": "desk9", "request_id": "d1"}), DESK
        )
        own = await page.api.dispatch(api.Request(controller.ADD, {"kind": "passkey", "request_id": "d2"}), DESK)
        minted = (await _approved(page, phone, {"kind": "computer", "name": "laptop2"}, "j2"))["result"]
        handle, _ = _parts(str(minted["link"]))
        browser = (await page.post(f"/join/{handle}/open", {"link": _parts(str(minted["link"]))[1]}, DESK2)).json()
        loop = asyncio.get_running_loop()

        def post(host: str, path: str, body: Mapping[str, object]) -> tuple[int, object]:
            assert host == RP
            answer = asyncio.run_coroutine_threadsafe(page.post(path, body, DESK2), loop).result()
            return answer.status_code, answer.json()

        status = await asyncio.to_thread(
            client.joined, folder, CONTROLLER, read=lambda: str(minted["link"]), post=post, out=out, err=err
        )
        row = await page.rows("SELECT kind, public_key, node FROM devices WHERE name = 'laptop2'")
        link = out.getvalue().rpartition(": ")[2].strip()
        enrolled = await _enrolled(page, Soft(OTHER_SCALAR, COPY), link, DESK2)
        held = await page.rows(
            "SELECT count(*) FROM passkeys JOIN devices ON devices.id = passkeys.device WHERE devices.name = 'laptop2'"
        )
    reached = state.read(folder, CONTROLLER)
    public = row[0][1]
    assert _code(nodeless) == approvals.REQUIRED and _code(own) == controller.NODELESS
    assert minted["device"] == "laptop2" and _code(browser) == controller.JOIN_KIND
    assert status == EXITS["done"] and err.getvalue() == "" and faults == []
    assert reached == state.Controller(CONTROLLER, RP, "laptop2", folder)
    assert stat.S_IMODE(os.stat(folder).st_mode) == 0o700
    assert all(stat.S_IMODE(os.stat(folder / name).st_mode) == 0o600 for name in (state.KEY, state.KNOWN_HOSTS))
    assert (folder / state.KNOWN_HOSTS).read_text() == f"{CONTROLLER} {HOST_LINE}\n"
    assert row == [("computer", _public(folder / state.KEY), "nDESK2")] and str(public).startswith("ssh-ed25519 ")
    assert keyfiles.bridge_line("laptop2", str(public)) in page.sent[-1][BRIDGE]
    assert "the device laptop2" in out.getvalue() and link.startswith(f"https://{RP}/enrol#")
    assert "result" in enrolled and enrolled["code"] == minted["code"] and held == [(1,)]


@pytest.mark.anyio
async def test_a_device_whose_passkey_prompt_was_refused_joins_by_a_fresh_link_that_ends_it_audited(
    tmp_path: Path,
) -> None:
    """X74a's iPhone: the passkey prompt refused at /enrol and the token dropped, the device is held to its enrolment
    and told why; a fresh link from a signed-in device, opened from its node, ends it in the same transaction, audited
    on the asker's row and drawn on the control screen, and joins and enrols the new one, whose ID is never the ended
    device's (review 608)."""
    async with _joining(tmp_path) as (page, _, _):
        phone = Soft()
        await page.enrol(phone)
        first = (await _approved(page, phone, {"kind": "phone"}, "r1"))["result"]
        handle, token = _parts(str(first["link"]))
        used = (await page.post(f"/join/{handle}/open", {"link": token}, PHONE2)).json()["result"]
        stale = str(used["link"]).rpartition("#")[2]
        begun = (await page.post("/enrol/begin", {"link": stale}, PHONE2)).json()
        held = [await page.get(path, PHONE2) for path in ("/", "/control", f"/join/{handle}/")]
        second = (await _approved(page, phone, {"kind": "phone"}, "r2"))["result"]
        ended = await page.rows("SELECT id FROM devices WHERE name = ?", first["device"])
        handle2, token2 = _parts(str(second["link"]))
        shown = (await page.get(f"/join/{handle2}/", PHONE2)).status_code
        joined = (await page.post(f"/join/{handle2}/open", {"link": token2}, PHONE2)).json()["result"]
        gone = await page.rows("SELECT count(*) FROM devices WHERE name = ?", first["device"])
        old = (await page.post("/enrol/begin", {"link": stale}, PHONE2)).json()
        enrolled = await _enrolled(page, Soft(OTHER_SCALAR, COPY), str(joined["link"]), PHONE2)
        drawn = (await page.get("/control", PHONE2)).status_code
        devices = await page.rows("SELECT id, name FROM devices WHERE node = 'nPHONE2'")
        trail = await page.rows("SELECT operation, subject FROM audit WHERE operation LIKE 'join%' ORDER BY seq")
        replaced = await page.rows(
            "SELECT devices.name, audit.detail FROM audit JOIN devices ON devices.id = audit.device "
            "WHERE audit.operation = ?",
            controller.JOIN_REPLACED,
        )
        shown_on = (await page.get("/control")).text
        unsaid = await _secret_free(page, token, token2, stale)
    a, b = f"device:{first['device']}", f"device:{second['device']}"
    assert "result" in begun and [each.status_code for each in held] == [403] * 3
    assert {each.text for each in held} == {ceremony.PENDING.decode()}
    assert shown == 200 and joined["device"] == second["device"] != first["device"]
    assert gone == [(0,)] and _code(old) == passkeys.UNKNOWN
    assert "result" in enrolled and drawn == 200 and [name for _, name in devices] == [second["device"]]
    assert devices[0][0] > ended[0][0]
    assert trail == [
        (controller.JOIN_LINK, a),
        (controller.JOIN, a),
        (controller.JOIN_LINK, b),
        (controller.JOIN_REPLACED, a),
        (controller.JOIN, b),
    ]
    assert replaced == [("phone1", f"by {b} from node:nPHONE2")] and unsaid
    assert f"<b>Replaced by a fresh link opened on it</b><span>{a.replace(':', ' ')}, by phone1</span>" in shown_on


@pytest.mark.anyio
async def test_a_fresh_link_ends_only_its_own_node_s_pending_device_and_only_with_its_right_token(
    tmp_path: Path,
) -> None:
    """Two devices pending, each on its node: a wrong token, an enrolled device's node and the transaction asked to
    end a device with a passkey or another node's are each refused with nothing ended; the right token from one
    node ends that node's device alone, and the other's link still opens."""
    async with _joining(tmp_path) as (page, _, acting):
        phone = Soft()
        await page.enrol(phone)
        pending: dict[str, tuple[str, str]] = {}
        for at, request in ((PHONE2, "o1"), (DESK2, "o2")):
            minted = (await _approved(page, phone, {"kind": "phone"}, request))["result"]
            handle, token = _parts(str(minted["link"]))
            used = (await page.post(f"/join/{handle}/open", {"link": token}, at)).json()["result"]
            pending[at] = (str(minted["device"]), str(used["link"]).rpartition("#")[2])
        fresh = (await _approved(page, phone, {"kind": "phone"}, "o3"))["result"]
        handle, token = _parts(str(fresh["link"]))
        wrong = (await page.post(f"/join/{handle}/open", {"link": "C" * 22}, DESK2)).json()
        enrolled = (await page.post(f"/join/{handle}/open", {"link": token}, PHONE)).json()
        refused: list[str] = []
        for node, device in (("nPHONE1", "phone1"), ("nDESK2", pending[PHONE2][0])):
            with pytest.raises(api.Refused) as raised:
                await acting.joined(handle, token, node, None, device)
            refused.append(raised.value.code)
        kept = await page.rows("SELECT name FROM devices WHERE node IN ('nPHONE2', 'nDESK2') ORDER BY node")
        used = (await page.post(f"/join/{handle}/open", {"link": token}, DESK2)).json()["result"]
        after = await page.rows("SELECT name, node FROM devices WHERE node IN ('nPHONE2', 'nDESK2') ORDER BY node")
        other = (await page.post("/enrol/begin", {"link": pending[PHONE2][1]}, PHONE2)).json()
        replaced = await page.rows("SELECT subject, detail FROM audit WHERE operation = ?", controller.JOIN_REPLACED)
    assert _code(wrong) == controller.JOIN_UNKNOWN and _code(enrolled) == controller.JOIN_DEVICE
    assert refused == [controller.JOIN_DEVICE] * 2
    assert kept == [(pending[DESK2][0],), (pending[PHONE2][0],)]
    assert used["device"] == fresh["device"]
    assert after == [(fresh["device"], "nDESK2"), (pending[PHONE2][0], "nPHONE2")] and "result" in other
    assert replaced == [(f"device:{pending[DESK2][0]}", f"by device:{fresh['device']} from node:nDESK2")]


@pytest.mark.anyio
async def test_a_stranger_without_a_live_approved_link_is_refused_and_each_end_is_audited(tmp_path: Path) -> None:
    async with _joining(tmp_path) as (page, _, _):
        phone = Soft()
        await page.enrol(phone)
        named = [
            _code((await page.post(f"/call/{controller.ADD}", {**given, "request_id": f"n{at}"})).json())
            for at, given in enumerate(
                ({"kind": "computer"}, {"kind": "phone", "name": "phone7"}, {"kind": "computer", "name": "laptop1"})
            )
        ]
        unasked = await page.rows("SELECT count(*) FROM approvals")
        stranger = (await page.get(f"/join/{'a' * 32}/", PHONE2)).status_code
        first = (await _approved(page, phone, {"kind": "phone"}, "e1"))["result"]
        handle, token = _parts(str(first["link"]))
        device = (await page.post(f"/join/{handle}/open", {"link": token}, PHONE)).json()
        devices = await page.rows("SELECT count(*) FROM devices")
        at, opened = f"/join/{handle}/", f"/join/{handle}/open"
        body = json.dumps({"link": token}).encode()
        unaddressed = {key: value for key, value in page.headers(PHONE2).items() if key != "x-forwarded-for"}
        elsewhere = {"x-forwarded-host": "other.example"}
        outside = [
            (await page.get(at, TAGGED)).status_code,
            (await page.post(opened, {"link": token}, TAGGED)).status_code,
            (await page.client.get(at)).status_code,
            (await page.client.post(opened, content=body, headers=unaddressed)).status_code,
            (await page.client.get(at, headers={"x-forwarded-for": PHONE2, **elsewhere})).status_code,
            (await page.post(opened, {"link": token}, PHONE2, **elsewhere)).status_code,
        ]
        kept = await page.rows("SELECT count(*) FROM devices")
        live = (await page.get(at, PHONE2)).status_code
        page.clock[0] += passkeys.LINK_LIFE
        expired = [(await page.get(f"/join/{handle}/", PHONE2)).status_code for _ in range(2)]
        page.clock[0] = NOW
        tried = (await _approved(page, phone, {"kind": "phone"}, "e2"))["result"]
        handle2, token2 = _parts(str(tried["link"]))
        for _ in range(passkeys.ATTEMPTS):
            await page.post(f"/join/{handle2}/open", {"link": "B" * 22}, PHONE2)
        over = (await page.post(f"/join/{handle2}/open", {"link": token2}, PHONE2)).status_code
        ends = await page.rows("SELECT subject FROM audit WHERE operation = ? ORDER BY seq", controller.JOIN_EXPIRED)
        approvals_audited = await page.rows("SELECT count(*) FROM audit WHERE operation = ?", approvals.APPROVE)
        unsaid = await _secret_free(page, token, token2)
    assert named == [controller.NAMED, controller.NAMED, controller.TAKEN] and unasked == [(0,)]
    assert stranger == 403 and _code(device) == controller.JOIN_DEVICE and live == 200
    assert outside == [403] * 6 and kept == devices
    assert expired == [403, 403] and over == 403
    assert ends == [(f"device:{first['device']}",), (f"device:{tried['device']}",)]
    assert approvals_audited[0][0] >= 2 and unsaid


@pytest.mark.anyio
async def test_a_computer_s_link_is_not_spent_where_the_controller_s_host_key_cannot_be_read(tmp_path: Path) -> None:
    async with _joining(tmp_path, host_key=None) as (page, _, _):
        phone = Soft()
        await page.enrol(phone)
        minted = (await _approved(page, phone, {"kind": "computer", "name": "laptop3"}, "h1"))["result"]
        handle, token = _parts(str(minted["link"]))
        unread = (await page.post(f"/join/{handle}/open", {"link": token, "key": _key(23)}, DESK2)).json()
        left = await page.rows("SELECT count(*) FROM enrolments WHERE handle = ?", handle)
        devices = await page.rows("SELECT count(*) FROM devices WHERE name = 'laptop3'")
    assert _code(unread) == controller.JOIN_HOST and left == [(1,)] and devices == [(0,)]


def test_join_at_the_terminal_writes_nothing_but_a_whole_folder_from_an_answer_in_form(tmp_path: Path) -> None:
    link = f"https://{RP}/join/{'c' * 32}/#{'T' * 22}"
    answer = {"device": "laptop2", "kind": "computer", "host_key": HOST_LINE, "link": f"https://{RP}/enrol#{'P' * 22}"}
    sent: list[tuple[str, str, Mapping[str, object]]] = []

    def joined(given: object, reply: object = None, folder: Path | None = None) -> tuple[int, str, list[str]]:
        out, err = io.StringIO(), io.StringIO()
        at = folder or tmp_path / "fresh" / "controller"

        def post(host: str, path: str, body: Mapping[str, object]) -> tuple[int, object]:
            sent.append((host, path, body))
            if isinstance(reply, BaseException):
                raise reply
            if isinstance(reply, tuple):
                return reply
            return 200, {"result": {**answer, "code": "ACD EFG", **(reply or {})}}

        status = client.joined(at, CONTROLLER, read=lambda: given, post=post, out=out, err=err)  # type: ignore[arg-type]
        made = sorted(path.name for path in at.parent.rglob("*")) if at.parent.exists() else []
        return status, out.getvalue() + err.getvalue(), made

    held = tmp_path / "held" / "controller"
    held.mkdir(parents=True)
    cases = {
        "held": joined(link, folder=held),
        "untyped": joined(None),
        "not a link": joined(link.replace("/join/", "/enrol/")),
        "guard": joined(link, (403, None)),
        "refused": joined(link, (200, {"error": {"message": "no one-time link of that token"}})),
        "host key": joined(link, {"host_key": "ssh-rsa AAAA"}),
        "lost": joined(link, client._Unanswered("cut")),
        "unsent": joined(link, client._Unsent("refused")),
    }
    blocked = tmp_path / "blocked"
    blocked.write_text("a file where the folder's parent goes")
    unwritable = joined(link, folder=blocked / "controller")
    written = joined(link, {"written": False})
    assert [status for status, _, _ in cases.values()] == [
        EXITS["refused"],
        EXITS["refused"],
        EXITS["refused"],
        EXITS["refused"],
        EXITS["refused"],
        EXITS["failed"],
        EXITS["failed"],
        EXITS["failed"],
    ]
    assert all(made == [] for name, (_, _, made) in cases.items() if name != "held")
    assert len(sent) == 7 and all(body["link"] == "T" * 22 for _, _, body in sent)
    assert "client folder" in cases["held"][1] and "not admit" in cases["guard"][1]
    assert "whether this computer joined is not known" in cases["lost"][1] and "Nothing was spent" in cases["unsent"][1]
    assert unwritable[0] == EXITS["failed"] and "revoke it" in unwritable[1]
    assert written[0] == EXITS["done"] and written[2] == ["controller", "controller.json", "key", "known_hosts"]
    assert "its next rewrite" in written[1] and json.loads(
        (tmp_path / "fresh" / "controller" / state.FILE).read_text()
    ) == {"format": state.FORMAT, "controller": CONTROLLER, "address": RP, "device": "laptop2"}


def test_control_join_at_a_client_is_handed_to_join_before_any_folder_is_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    given: list[tuple[Path, str]] = []
    real = client.joined
    monkeypatch.setattr(client, "joined", lambda where, named, values: given.append((where, named)) or EXITS["done"])
    record = type("Record", (), {"controller": CONTROLLER})()
    row = type("Row", (), {"name": "control"})()
    home = type("Home", (), {"state": tmp_path / "state"})()
    alone = parse.read(["control", "--join"]).values
    status = remote.client(home, record, row, None, alone, environ={})  # type: ignore[arg-type]
    assert status == EXITS["done"] and given == [(tmp_path / "state" / "controller", CONTROLLER)]
    for more in (["--reboot"], ["--add-device", "phone"], ["--update", "3.1.0"], ["unlock"]):
        err = io.StringIO()
        values = parse.read(["control", "--join", *more]).values
        read = lambda: pytest.fail("read")  # noqa: E731
        refused = real(tmp_path / "other" / "controller", CONTROLLER, values=values, read=read, err=err)
        assert refused == EXITS["refused"] and err.getvalue() == client.JOIN_ALONE + "\n", more
        assert not (tmp_path / "other").exists()


def test_the_guard_s_path_pattern_holds_a_link_s_four_paths_alone() -> None:
    handle = "0123456789abcdef" * 2
    admitted = [f"/join/{handle}/", f"/join/{handle}/open", f"/join/{handle}/page.css", f"/join/{handle}/ceremony.js"]
    refused = [
        f"/join/{handle}",
        f"/join/{handle}/x",
        f"/join/{handle}/open/",
        f"/join/{handle.upper()}/",
        f"/join/{handle}0/",
        f"/static/../join/{handle}/",
        f"/join/{handle}//open",
    ]
    assert all(guard.JOIN_PATH.fullmatch(path) for path in admitted)
    assert not any(guard.JOIN_PATH.fullmatch(path) for path in refused)


@pytest.mark.anyio
async def test_a_link_ends_with_the_revoke_of_the_device_that_asked_for_it(tmp_path: Path) -> None:
    async with _joining(tmp_path) as (page, _, acting):
        phone = Soft()
        await page.enrol(phone)
        links = [
            _parts(str((await _approved(page, phone, given, f"r{at}"))["result"]["link"]))
            for at, given in enumerate(({"kind": "phone"}, {"kind": "computer", "name": "laptop7"}))
        ]
        held = await page.rows("SELECT count(*) FROM enrolments WHERE handle IS NOT NULL")
        await page.store.write(lambda c: c.execute("UPDATE devices SET revoked_at = ? WHERE name = 'phone1'", (NOW,)))
        unread = [
            (await page.get(f"/join/{handle}/", at)).status_code
            for (handle, _), at in zip(links, (PHONE, DESK2), strict=True)
        ]
        answers = []
        for (handle, token), node, key in zip(links, ("nPHONE2", "nDESK2"), (None, _key(25)), strict=True):
            try:
                answers.append(await acting.joined(handle, token, node, key))
            except api.Refused as refused:
                answers.append(refused.code)
        left = await page.rows("SELECT count(*) FROM enrolments WHERE handle IS NOT NULL")
        unwritten = await page.rows("SELECT count(*) FROM devices WHERE node IN ('nPHONE2', 'nDESK2')")
        await page.store.write(lambda c: c.execute("UPDATE devices SET revoked_at = NULL WHERE name = 'phone1'"))
        assert await page.admission.revoke("phone1")
        gone = await page.rows("SELECT count(*) FROM enrolments WHERE handle IS NOT NULL")
        own = (await page.get(f"/join/{links[0][0]}/", PHONE)).status_code
        opened = (await page.post(f"/join/{links[0][0]}/open", {"link": links[0][1]}, PHONE)).status_code
        computer = {"link": links[1][1], "key": _key(24)}
        fresh = (await page.post(f"/join/{links[1][0]}/open", computer, DESK2)).status_code
        written = await page.rows("SELECT name FROM devices WHERE revoked_at IS NULL ORDER BY name")
    assert held == left == [(2,)] and unread == [403, 403]
    assert answers == [controller.JOIN_UNKNOWN] * 2 and unwritten == [(0,)]
    assert gone == [(0,)] and own == opened == fresh == 403 and written == [("editor1",), ("laptop1",)]


@pytest.mark.anyio
async def test_the_mint_and_the_open_hold_a_name_and_a_node_their_transaction_finds_taken(tmp_path: Path) -> None:
    async with _joining(tmp_path) as (page, _, acting):
        phone = Soft()
        await page.enrol(phone)
        first = (await _approved(page, phone, {"kind": "computer", "name": "laptop8"}, "t1"))["result"]
        held = (controller._digest("T" * 22), "phone1", "ACDEFG", NOW, NOW + 600)
        row = (*held, "computer", "laptop8", approvals.DESTRUCTIVE, "f" * 32)
        minted = await page.store.write(functools.partial(controller._minted, row, DESK, lambda c, act: None))
        made = await page.rows("SELECT count(*) FROM enrolments WHERE name = 'laptop8'")
        links = [
            _parts(str((await _approved(page, phone, {"kind": "phone"}, f"t{at}"))["result"]["link"])) for at in (2, 3)
        ]
        answers = []
        for handle, token in links:
            try:
                answers.append(await acting.joined(handle, token, "nDESK2", None))
            except api.Refused as refused:
                answers.append(refused.code)
        on_node = await page.rows("SELECT count(*) FROM devices WHERE node = 'nDESK2'")
    assert first["device"] == "laptop8" and minted == controller.TAKEN and made == [(1,)]
    assert isinstance(answers[0], Mapping) and answers[1] == controller.JOIN_NODE and on_node == [(1,)]


@pytest.mark.anyio
async def test_a_revoke_on_the_page_ends_that_device_s_links_alone(tmp_path: Path) -> None:
    async with _joining(tmp_path) as (page, _, _):
        phone = Soft()
        await page.enrol(phone)
        laptop = api.Caller(frozenset({controller.ADD}), 1000, Role.BRIDGE, "laptop1")
        asked = api.Request(controller.ADD, {"kind": "phone", "request_id": "l1"})
        approval = (await page.api.dispatch(asked, laptop))["error"]["data"]["approval"]
        shown = (await page.post(f"/call/{approvals.GET}", {"approval": approval})).json()["result"]
        signed = {"approval": approval, "response": phone.asserted(shown["publicKey"]["challenge"], 0)}
        assert (await page.post(f"/call/{approvals.APPROVE}", signed)).json()["result"]["state"] == approvals.APPROVED
        theirs = _parts(str((await page.api.dispatch(asked, laptop))["result"]["link"]))
        ours = _parts(str((await _approved(page, phone, {"kind": "phone"}, "p1"))["result"]["link"]))
        revoking = (await page.post(f"/call/{passkeys.REVOKE}", {"device": "laptop1", "request_id": "v1"})).json()
        approval = revoking["error"]["data"]["approval"]
        shown = (await page.post(f"/call/{approvals.GET}", {"approval": approval})).json()["result"]
        signed = {"approval": approval, "response": phone.asserted(shown["publicKey"]["challenge"], 0)}
        await page.post(f"/call/{approvals.APPROVE}", signed)
        revoked = await page.rows("SELECT count(*) FROM devices WHERE name = 'laptop1' AND revoked_at IS NOT NULL")
        kept = await page.rows("SELECT handle FROM enrolments WHERE handle IS NOT NULL")
        drawn = (await page.get(f"/join/{ours[0]}/", PHONE2)).status_code
        opened = (await page.post(f"/join/{ours[0]}/open", {"link": ours[1]}, PHONE2)).json()
    assert revoked == [(1,)] and kept == [(ours[0],)] and theirs[0] != ours[0]
    assert drawn == 200 and "result" in opened
