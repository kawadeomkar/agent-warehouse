"""The controller's own acts, lib/claude_vm/control/service/controller.py
(docs/architecture/engine/11-control.md §16.11).

An update, a reboot and a device added each wait for a person's approval (Approvals.act): the request's repeat by its
request_id answers the same approval while it waits and, once a passkey approved it, runs the act once. The updater
is a stand-in on a socket of its own; a device's link is single-use, and its enrolment writes its key line through
L8's writer, here the real one with its send recorded.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import shutil
import sqlite3
import tempfile
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from test_control_approvals import COPY, NOW, OTHER_SCALAR, RP, Soft, _put

from claude_vm.control import names
from claude_vm.control.names import Role
from claude_vm.control.service import admission, api, approvals, audit, controller, jobs, keyfiles, passkeys, store
from claude_vm.control.updater import updater


def _key(fill: int) -> str:
    blob = b"".join(len(part).to_bytes(4) + part for part in (b"ssh-ed25519", bytes([fill]) * 32))
    return "ssh-ed25519 " + base64.b64encode(blob).decode()


KEY, OTHER = _key(1), _key(2)
ACTS = frozenset({controller.UPDATE, controller.REBOOT, controller.ADD, controller.ENROL, controller.SET})
LAPTOP = api.Caller(ACTS, 1000, Role.BRIDGE, "laptop1")
PHONE = api.Caller(ACTS, 1000, Role.BRIDGE, "phone1")
PHONE2 = api.Caller(ACTS, 1000, Role.BRIDGE, "phone2")
PAGE = api.Caller(frozenset({approvals.GET, approvals.APPROVE}), None, Role.SERVICE, "laptop1")
REVOKE = "device.revoke"
REVOKER = api.Caller(ACTS | {REVOKE}, 1000, Role.BRIDGE, "laptop1")
READER = api.Caller(ACTS | {approvals.READ}, 1000, Role.BRIDGE, "laptop1")


class Unit:
    async def start(
        self, job: str, folder: Path, method: str, arguments: Mapping[str, object], hosts: tuple[str, ...] = ()
    ) -> None:
        return None

    async def alive(self, job: str) -> bool:
        return True


@dataclass
class Acts:
    store: store.Store
    api: api.Api
    approving: approvals.Approvals
    clock: list[int]
    asked: list[dict[str, object]]
    answers: list[object]
    sent: list[Mapping[str, list[str]]]
    pushed: list[int]
    faults: list[BaseException]
    revoked: list[str]
    counter: list[int] = field(default_factory=lambda: [0])

    async def ask(self, method: str, caller: api.Caller = LAPTOP, **params: object) -> dict[str, object]:
        return await self.api.dispatch(api.Request(method, params), caller)

    async def rows(self, query: str, *values: object) -> list[tuple[object, ...]]:
        return await self.store.read(lambda connection: connection.execute(query, values).fetchall())

    async def approve(self, approval: str) -> dict[str, object]:
        got = await self.ask(approvals.GET, PAGE, approval=approval)
        result = got["result"]
        assert isinstance(result, dict), got
        self.counter[0] += 1
        response = Soft().asserted(str(result["publicKey"]["challenge"]), self.counter[0])
        return await self.ask(approvals.APPROVE, PAGE, approval=approval, response=response)


async def _machines(verb: str, arguments: Mapping[str, object]) -> list[approvals.Machine]:
    return []


@contextlib.asynccontextmanager
async def _acts(tmp_path: Path, fails: str = "", signed: bool = True) -> AsyncIterator[Acts]:
    folder = tmp_path / "state"
    (folder / "jobs").mkdir(parents=True)
    clock = [NOW]
    asked: list[dict[str, object]] = []
    answers: list[object] = []
    sent: list[Mapping[str, list[str]]] = []
    pushed: list[int] = []
    faults: list[BaseException] = []
    revoked: list[str] = []

    async def revoking(given: Mapping[str, object], caller: api.Caller) -> Mapping[str, object]:
        revoked.append(str(given["device"]))
        return {"device": given["device"], "revoked": True}

    async def answer(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        asked.append(json.loads(await reader.readline()))
        said = answers.pop(0) if answers else {"ok": True, "said": "Done."}
        if said == "close":
            writer.close()
            return
        writer.write(b"no json\n" if said is None else json.dumps(said).encode() + b"\n")
        await writer.drain()
        writer.close()

    async def send(files: Mapping[str, list[str]]) -> None:
        if fails == "write":
            raise keyfiles.Unwritten("The key file's folder is not root's alone.")
        sent.append(files)

    async def left(part: keyfiles.Left) -> None:
        return None

    async def push() -> None:
        if fails == "push":
            raise ConnectionRefusedError("the key holder is down")
        pushed.append(len(sent))

    short = Path(tempfile.mkdtemp(prefix="up", dir="/tmp"))
    server = await asyncio.start_unix_server(answer, str(short / "u.sock"))
    try:
        async with await store.Store.open(folder / "store.sqlite") as opened:
            await opened.write(_put)
            trail = await audit.Trail.open(opened, str(folder / "journal"), lambda: clock[0], lambda error: None)
            made = approvals.Approvals(opened, trail.job, _machines, RP, lambda: clock[0])
            work = jobs.Jobs(opened, Unit(), trail.job, folder / "jobs", 0.01, lambda: clock[0], gate=made.gate)
            writer = keyfiles.Keyfiles(opened, send, lambda machine: None, left)
            to = str(short / "u.sock")

            async def updater_(request: Mapping[str, object]) -> str:
                if answers and isinstance(answers[0], Exception):
                    raise answers.pop(0)
                return await controller.asked(request, to, 5.0)

            acting = controller.Controller(
                opened, made, trail.job, writer, push, RP, updater_, lambda: clock[0], faults.append
            )
            stand_in = made.act(REVOKE, approvals.Act(_free, revoking), {"device": api.Own("value", None, True)}, {})
            served = api.Api("3.1.0", (*made.operations(work), *acting.operations(), stand_in))
            if signed:
                registration, options = await made.enrol("laptop1")
                await made.enrolled(registration, Soft().registered(options))
            try:
                yield Acts(opened, served, made, clock, asked, answers, sent, pushed, faults, revoked)
            finally:
                await work.aclose()
                await trail.aclose()
    finally:
        server.close()
        await server.wait_closed()
        shutil.rmtree(short)


def _code(reply: Mapping[str, object]) -> object:
    error = reply.get("error")
    return error["data"]["code"] if isinstance(error, dict) else None


def _approval(reply: Mapping[str, object]) -> str:
    assert _code(reply) == approvals.REQUIRED, reply
    error = reply["error"]
    assert isinstance(error, dict)
    return str(error["data"]["approval"])


@pytest.mark.anyio
async def test_an_update_and_a_reboot_wait_for_a_person_then_the_repeat_sends_the_updater_s_one_request_once(
    tmp_path: Path,
) -> None:
    async with _acts(tmp_path) as acts:
        update = {"version": "v3.2.0", "request_id": "u1"}
        first = _approval(await acts.ask(controller.UPDATE, **update))
        again = _approval(await acts.ask(controller.UPDATE, **update))
        unasked = list(acts.asked)
        approved = await acts.approve(first)
        others = [
            await acts.ask(controller.UPDATE, version="v9.9.9", request_id="u1"),
            await acts.ask(controller.REBOOT, request_id="u1"),
            await acts.ask(controller.UPDATE, PHONE, **update),
        ]
        acts.answers.append({"ok": True, "said": "The controller is on v3.2.0."})
        ran = await acts.ask(controller.UPDATE, **update)
        spent = await acts.ask(controller.UPDATE, **update)
        reboot = _approval(await acts.ask(controller.REBOOT, request_id="b1"))
        await acts.approve(reboot)
        try:
            await acts.approving._ask(controller.ADD, approvals.ACTS, {}, "b1", LAPTOP, approvals.Reason.ENROL)
            elsewhere = "spent"
        except api.Refused as refusal:
            elsewhere = refusal.code
        acts.answers.extend([{"ok": False, "said": "A job runs: 0123456789abcdef."}, None])
        refused = await acts.ask(controller.REBOOT, request_id="b1")
        late = _approval(await acts.ask(controller.REBOOT, request_id="b2"))
        await acts.approve(late)
        acts.clock[0] += approvals.TTL
        expired = await acts.ask(controller.REBOOT, request_id="b2")
        other = _approval(await acts.ask(controller.REBOOT, request_id="b3"))
        await acts.approve(other)
        out_of_form = await acts.ask(controller.REBOOT, request_id="b3")
        down = _approval(await acts.ask(controller.REBOOT, request_id="b4"))
        await acts.approve(down)
        acts.answers.append(controller.Unreached("refused"))
        unreached = await acts.ask(controller.REBOOT, request_id="b4")
        lost = _approval(await acts.ask(controller.REBOOT, request_id="b5"))
        await acts.approve(lost)
        acts.answers.append("close")
        unanswered = await acts.ask(controller.REBOOT, request_id="b5")
        bad = await acts.ask(controller.UPDATE, version="main", request_id="u2")
        audited = await acts.rows(
            "SELECT operation, outcome, approval FROM audit WHERE operation = ? AND outcome = 'admitted'",
            controller.UPDATE,
        )
    assert again == first and unasked == []
    assert [_code(each) for each in others] == ["request.reused", "request.reused", approvals.REQUIRED]
    assert _approval(others[2]) != first and elsewhere == "request.reused"
    assert approved["result"] == {"approval": first, "state": approvals.APPROVED}
    assert ran["result"] == {"approval": first, "said": "The controller is on v3.2.0."}
    assert _code(spent) == "request.reused" and audited == [(controller.UPDATE, "admitted", first)]
    assert acts.asked == [
        {"request": "update", "version": "v3.2.0", "wait": True},
        {"request": "reboot", "wait": True},
        {"request": "reboot", "wait": True},
        {"request": "reboot", "wait": True},
    ]
    error = refused["error"]
    said = "A job runs: 0123456789abcdef."
    assert isinstance(error, dict) and error["data"] == {"code": controller.REFUSED, "said": said}
    assert _code(expired) == approvals.REQUIRED and _approval(expired) != late
    assert _code(out_of_form) == controller.REFUSED and _code(unreached) == controller.UNREACHED
    assert _code(unanswered) == controller.UNANSWERED
    assert _code(bad) == f"{controller.UPDATE}.version:value"


@pytest.mark.anyio
async def test_an_updater_never_reached_is_unreached_one_silent_after_the_request_is_unanswered(tmp_path: Path) -> None:
    async def silent(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.readline()
        await reader.read()

    short = Path(tempfile.mkdtemp(prefix="up", dir="/tmp"))
    server = await asyncio.start_unix_server(silent, str(short / "u.sock"))
    try:
        with pytest.raises(controller.Unreached):
            await controller.asked({"request": "reboot"}, str(short / "none.sock"), 1.0)
        with pytest.raises(controller.Unanswered):
            await controller.asked({"request": "reboot"}, str(short / "u.sock"), 0.2)
    finally:
        server.close()
        shutil.rmtree(short)
    assert controller.RELEASE.pattern == updater.RELEASE.pattern


def _noop(*given: object) -> None:
    return None


def _free(given: Mapping[str, object], connection: object) -> str | None:
    return None


async def _none() -> None:
    return None


@pytest.mark.anyio
async def test_a_device_s_link_is_minted_once_approved_and_single_use_and_its_enrolment_writes_its_key_line(
    tmp_path: Path,
) -> None:
    async with _acts(tmp_path) as acts:
        approval = _approval(await acts.ask(controller.ADD, kind="agent", request_id="a1"))
        await acts.approve(approval)
        minted = (await acts.ask(controller.ADD, kind="agent", request_id="a1"))["result"]
        assert isinstance(minted, dict)
        token, device = str(minted["token"]), str(minted["device"])
        kept = (tmp_path / "state" / "store.sqlite").read_bytes()
        stored = await acts.rows("SELECT kind, name, attempts, made_at, expires_at, length(code) FROM enrolments")
        held = controller._digest(token)
        page = await acts.store.write(lambda c: (passkeys._link_of(held, NOW, c), passkeys._attempted(held, c)))
        untried = await acts.rows("SELECT attempts FROM enrolments")
        other = await acts.ask(controller.ENROL, PHONE, token=token, key=KEY)
        wrong = [await acts.ask(controller.ENROL, token=token, key=key) for key in (f"{KEY} me@here", "ssh-rsa AAAA")]
        enrolled = await acts.ask(controller.ENROL, token=token, key=KEY)
        again = await acts.ask(controller.ENROL, token=token, key=OTHER)
        row = await acts.rows(
            "SELECT kind, public_key, fingerprint, (SELECT name FROM devices AS d WHERE d.id = devices.enrolled_by) "
            "FROM devices WHERE name = ?",
            device,
        )
        nodeless = await acts.ask(controller.ADD, kind="passkey", request_id="p0")
        await acts.store.write(lambda connection: connection.execute("UPDATE devices SET node = 'n1' WHERE id = 1"))
        live = _approval(await acts.ask(controller.ADD, kind="agent", request_id="a2"))
        await acts.approve(live)
        agent = (await acts.ask(controller.ADD, kind="agent", request_id="a2"))["result"]
        assert isinstance(agent, dict)
        passkey = _approval(await acts.ask(controller.ADD, kind="passkey", request_id="p1"))
        await acts.approve(passkey)
        phone = (await acts.ask(controller.ADD, kind="passkey", request_id="p1"))["result"]
        second = _approval(await acts.ask(controller.ADD, kind="passkey", request_id="p2"))
        await acts.approve(second)
        newer = (await acts.ask(controller.ADD, kind="passkey", request_id="p2"))["result"]
        assert isinstance(phone, dict) and isinstance(newer, dict)
        links = await acts.rows("SELECT kind, name, device FROM enrolments WHERE kind = 'passkey'")
        beside = await acts.rows("SELECT kind FROM enrolments ORDER BY kind")
        agent_held = controller._digest(str(agent["token"]))
        differs = await acts.store.write(lambda c: passkeys._ended(agent_held, "n1", NOW, c))
        kept_beside = await acts.rows("SELECT kind FROM enrolments ORDER BY kind")
        replaced = await acts.ask(controller.ENROL, token=str(phone["token"]), key=OTHER)
        by_page = await acts.ask(controller.ENROL, token=str(newer["token"]), key=OTHER)
        page_tries = await acts.rows("SELECT attempts FROM enrolments WHERE kind = 'passkey'")
        computer = _approval(await acts.ask(controller.ADD, kind="computer", name="desk2", request_id="c1"))
        await acts.approve(computer)
        machine = (await acts.ask(controller.ADD, kind="computer", name="desk2", request_id="c1"))["result"]
        assert isinstance(machine, dict)
        taken = await acts.ask(controller.ENROL, token=str(machine["token"]), key=OTHER)
        machines = await acts.rows("SELECT name FROM devices WHERE name = ?", machine["device"])
        late = _approval(await acts.ask(controller.ADD, kind="editor", request_id="e1"))
        await acts.approve(late)
        editor = (await acts.ask(controller.ADD, kind="editor", request_id="e1"))["result"]
        assert isinstance(editor, dict)
        tries = [await acts.ask(controller.ENROL, token=str(editor["token"]), key=key) for key in [KEY] + ["x"] * 5]
        phoned = "INSERT INTO devices (name, kind, node, added_at) VALUES ('phone2', 'computer', 'nPHONE2', 0)"
        await acts.store.write(lambda connection: connection.execute(phoned))
        keyless = _approval(await acts.ask(controller.ADD, PHONE2, kind="editor", request_id="e3"))
        await acts.approve(keyless)
        at_phone = (await acts.ask(controller.ADD, PHONE2, kind="editor", request_id="e3"))["result"]
        assert isinstance(at_phone, dict)
        unkeyed = await acts.ask(controller.ENROL, PHONE2, token=str(at_phone["token"]), key=_key(4))
        last = _approval(await acts.ask(controller.ADD, kind="editor", request_id="e2"))
        await acts.approve(last)
        expiring = (await acts.ask(controller.ADD, kind="editor", request_id="e2"))["result"]
        assert isinstance(expiring, dict)
        acts.clock[0] += 600
        expired = await acts.ask(controller.ENROL, token=str(expiring["token"]), key=OTHER)
        audit_rows = await acts.rows(
            "SELECT operation, outcome, subject FROM audit WHERE operation = ?", controller.ENROL
        )
    assert minted["link"] == f"https://{RP}/enrol#{token}" and minted["kind"] == "agent"
    assert device.startswith("agent") and keyfiles.DEVICE.fullmatch(device)
    assert token.encode() not in kept
    assert stored == [("agent", device, 0, NOW, NOW + 600, 7)]
    assert page == (None, None) and untried == [(0,)]
    assert _code(other) == controller.OTHER
    assert [_code(each) for each in wrong] == [controller.BAD_KEY] * 2
    fingerprint = keyfiles.fingerprint(KEY)
    assert enrolled["result"] == {"device": device, "kind": "agent", "fingerprint": fingerprint, "pushed": True}
    assert _code(again) == controller.UNKNOWN
    assert row == [("agent", KEY, keyfiles.fingerprint(KEY), "laptop1")]
    assert keyfiles.bridge_line(device, KEY) in [line for lines in acts.sent[-1].values() for line in lines]
    assert acts.pushed == [1]
    assert _code(nodeless) == controller.NODELESS
    assert phone["device"] == "laptop1" and links == [("passkey", None, 1)] and _code(replaced) == controller.UNKNOWN
    assert _code(by_page) == controller.BY_PAGE and page_tries == [(0,)]
    assert beside == kept_beside == [("agent",), ("passkey",)] and differs is False
    assert machine["kind"] == "computer" and _code(taken) == controller.BY_PAGE and machines == []
    assert [_code(each) for each in tries] == [controller.BAD_KEY] * passkeys.ATTEMPTS + [controller.UNKNOWN]
    assert _code(expired) == controller.UNKNOWN
    assert ("device.enrol", "admitted", f"device:{device}") in audit_rows
    assert _code(unkeyed) == controller.KEYLESS and controller.ENROLMENT[controller.KEYLESS].message.endswith("there")


@pytest.mark.anyio
@pytest.mark.parametrize("fails", ["write", "push"])
async def test_a_device_enrolled_whose_key_file_is_not_written_or_key_holder_not_told_says_so_and_stays_enrolled(
    tmp_path: Path, fails: str
) -> None:
    async with _acts(tmp_path, fails) as acts:
        approval = _approval(await acts.ask(controller.ADD, kind="editor", request_id="e1"))
        await acts.approve(approval)
        minted = (await acts.ask(controller.ADD, kind="editor", request_id="e1"))["result"]
        assert isinstance(minted, dict)
        unwritten = await acts.ask(controller.ENROL, token=str(minted["token"]), key=KEY)
        row = await acts.rows(
            "SELECT kind, (SELECT name FROM devices AS d WHERE d.id = devices.enrolled_by) FROM devices WHERE name = ?",
            minted["device"],
        )
    assert row == [("editor", "laptop1")] and acts.pushed == []
    if fails == "push":
        result = unwritten["result"]
        assert isinstance(result, dict) and result["device"] == minted["device"] and result["pushed"] is False
        assert len(acts.sent) == 1 and len(acts.faults) == 1
        return
    error = unwritten["error"]
    assert isinstance(error, dict) and error["data"]["code"] == controller.UNWRITTEN
    assert error["data"]["device"] == minted["device"] and acts.faults == []


@pytest.mark.anyio
async def test_an_act_s_reason_says_its_road_and_each_road_refuses_the_other_s(tmp_path: Path) -> None:
    async with _acts(tmp_path) as acts:
        revoke = _approval(await acts.ask(REVOKE, REVOKER, device="phone1", request_id="r1"))
        ran = await acts.approve(revoke)
        repeat = await acts.ask(REVOKE, REVOKER, device="phone1", request_id="r1")
        update = _approval(await acts.ask(controller.UPDATE, version="v3.2.0", request_id="u1"))
        marked = await acts.approve(update)
        unasked = list(acts.asked)
        again = await acts.ask(approvals.GET, PAGE, approval=update)
        spent = await acts.ask(controller.UPDATE, version="v3.2.0", request_id="u1")
        polled = _approval(await acts.ask(controller.UPDATE, version="v3.2.1", request_id="u2"))
        reads = [await acts.ask(approvals.READ, READER, approval=polled) for _ in range(3)]
        acts.clock[0] += approvals.TTL - 10
        await acts.approve(polled)
        acts.clock[0] += 20
        signed = await acts.ask(approvals.READ, READER, approval=polled)
        fresh = await acts.ask(controller.UPDATE, version="v3.2.1", request_id="u2")
        required = await acts.rows("SELECT approval FROM audit WHERE outcome = ?", approvals.REQUIRED)
    states = [read["result"]["state"] for read in (*reads, signed)]  # type: ignore[index]
    assert states == [approvals.PENDING] * 3 + [approvals.APPROVED] and required.count((polled,)) == 1
    assert fresh["result"] == {"approval": polled, "said": "Done."}
    assert ran["result"] == {"approval": revoke, "device": "phone1", "revoked": True} and acts.revoked == ["phone1"]
    assert _code(repeat) == "request.reused"
    assert marked["result"] == {"approval": update, "state": approvals.APPROVED} and unasked == []
    assert _code(again) == "approval.unknown" and spent["result"] == {"approval": update, "said": "Done."}
    asker, approval = approvals.Runs.ASKER, approvals.Runs.APPROVAL
    reason = approvals.Reason
    asked = {reason.CONTROLLER: asker, reason.ENROL: asker, reason.SETTING: asker, reason.CHANGE: asker}
    assert approvals.RUNS == {reason.DEVICE: approval, reason.SECRET: asker, **asked}


@pytest.mark.anyio
async def test_an_agent_s_device_is_given_every_change_at_its_enrolment_behind_a_passkey_and_changed_by_an_act_alone(
    tmp_path: Path,
) -> None:
    """X30's case 4 (card L30b): approve is an agent's device's alone, given when the device is added, so the passkey
    that approves the device signs it, destructive_only where none is given; device.set changes it only once a passkey
    approved it, and only for an agent's device not revoked; no agent's device asks either act."""
    async with _acts(tmp_path) as acts:
        unagent = await acts.ask(controller.ADD, kind="computer", approve=approvals.EVERY, request_id="c1")
        unknown = await acts.ask(controller.ADD, kind="agent", approve="always", request_id="a0")
        approval = _approval(await acts.ask(controller.ADD, kind="agent", approve=approvals.EVERY, request_id="a1"))
        shown = (await acts.ask(approvals.GET, PAGE, approval=approval))["result"]
        await acts.approve(approval)
        minted = (await acts.ask(controller.ADD, kind="agent", approve=approvals.EVERY, request_id="a1"))["result"]
        plain = _approval(await acts.ask(controller.ADD, kind="agent", request_id="a2"))
        await acts.approve(plain)
        other = (await acts.ask(controller.ADD, kind="agent", request_id="a2"))["result"]
        assert isinstance(shown, dict) and isinstance(minted, dict) and isinstance(other, dict)
        await acts.ask(controller.ENROL, token=str(minted["token"]), key=KEY)
        await acts.ask(controller.ENROL, token=str(other["token"]), key=OTHER)
        enrolled = await acts.rows("SELECT name, approve FROM devices WHERE kind = 'agent' ORDER BY id")
        setting = _approval(
            await acts.ask(controller.SET, device=str(other["device"]), approve=approvals.EVERY, request_id="s1")
        )
        before = await acts.rows("SELECT approve FROM devices WHERE name = ?", other["device"])
        changed = await acts.approve(setting)
        after = await acts.rows("SELECT approve FROM devices WHERE name = ?", other["device"])
        computer = _approval(await acts.ask(controller.SET, device="laptop1", approve=approvals.EVERY, request_id="s2"))
        refused = await acts.approve(computer)
        kept = await acts.rows("SELECT approve FROM devices WHERE name = 'laptop1'")
        revoke = "UPDATE devices SET revoked_at = 1 WHERE name = ?"
        await acts.store.write(lambda connection: connection.execute(revoke, (str(minted["device"]),)))
        gone = _approval(
            await acts.ask(controller.SET, device=str(minted["device"]), approve=approvals.DESTRUCTIVE, request_id="s3")
        )
        unset = await acts.approve(gone)
        still = await acts.rows("SELECT approve FROM devices WHERE name = ?", minted["device"])
    assert _code(unagent) == controller.UNAGENT and _code(unknown) == f"{controller.ADD}.approve:value"
    assert shown["operation"]["arguments"]["approve"] == approvals.EVERY
    assert enrolled == [
        ("agent1", approvals.DESTRUCTIVE),
        (minted["device"], approvals.EVERY),
        (other["device"], approvals.DESTRUCTIVE),
    ]
    assert before == [(approvals.DESTRUCTIVE,)] and after == [(approvals.EVERY,)]
    assert changed["result"] == {"approval": setting, "device": other["device"], "approve": approvals.EVERY}
    assert _code(refused) == controller.NO_AGENT and kept == [(approvals.DESTRUCTIVE,)]
    assert _code(unset) == controller.NO_AGENT and still == [(approvals.EVERY,)]


ROOT = api.Caller(frozenset({controller.FIRST}), 0, Role.ROOT)


ASKER_GONE = "UPDATE devices SET revoked_at = 1 WHERE name = 'phone1'"
SIGNER_GONE = "UPDATE devices SET revoked_at = 1 WHERE name = 'laptop1'"
PASSKEY_GONE = "UPDATE passkeys SET revoked_at = 1 WHERE id IN (SELECT passkey FROM approvals)"
ASKER = api.Caller(ACTS | {approvals.READ}, 1000, Role.BRIDGE, "phone1")


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("gone", "method", "given", "left"),
    [
        (ASKER_GONE, controller.SET, {"device": "agent1", "approve": approvals.EVERY}, approvals.PENDING),
        (PASSKEY_GONE, controller.UPDATE, {"version": "v3.2.0"}, approvals.APPROVED),
        (SIGNER_GONE, controller.UPDATE, {"version": "v3.2.0"}, approvals.APPROVED),
    ],
)
async def test_a_request_is_never_run_once_its_asker_or_the_passkey_that_approved_it_is_revoked(
    tmp_path: Path, gone: str, method: str, given: dict[str, object], left: str
) -> None:
    """phone1's request, its challenge taken by the page: phone1 revoked before the passkey signs (device.set, run at
    its approval), or the passkey that approved it removed, laptop1's second passkey kept, or its computer revoked
    before phone1's repeat runs it (controller.update, run at its asker's repeat), and it is refused approval.unknown,
    unknown to phone1's read too, nothing run, the passkeys' counters kept and the approval left as it was
    (§16.11)."""
    async with _acts(tmp_path) as acts:
        registration, options = await acts.approving.enrol("laptop1")
        await acts.approving.enrolled(registration, Soft(OTHER_SCALAR, COPY).registered(options))
        approval = _approval(await acts.ask(method, ASKER, request_id="s1", **given))
        shown = (await acts.ask(approvals.GET, PAGE, approval=approval))["result"]
        assert isinstance(shown, dict)
        response = Soft().asserted(str(shown["publicKey"]["challenge"]), 1)
        approving = approvals.RUNS[acts.approving.acts[method].reason] is approvals.Runs.APPROVAL
        if not approving:
            await acts.ask(approvals.APPROVE, PAGE, approval=approval, response=response)
        before = await acts.rows("SELECT counter FROM passkeys")
        await acts.store.write(lambda connection: connection.execute(gone))
        if approving:
            refused = await acts.ask(approvals.APPROVE, PAGE, approval=approval, response=response)
        else:
            refused = await acts.ask(method, ASKER, request_id="s1", **given)
        read = await acts.ask(approvals.READ, ASKER, approval=approval)
        after = await acts.rows("SELECT counter FROM passkeys")
        kept = await acts.rows("SELECT approve FROM devices WHERE name = 'agent1'")
        state = await acts.rows("SELECT state FROM approvals WHERE id = ?", approval)
    assert _code(refused) == _code(read) == "approval.unknown"
    assert kept == [(approvals.DESTRUCTIVE,)] and acts.asked == []
    assert after == before and state == [(left,)]


@pytest.mark.anyio
@pytest.mark.parametrize("fails", ["", "write", "push"])
async def test_root_writes_the_first_computer_s_row_with_its_key_and_node_once_and_none_once_a_passkey_signs(
    tmp_path: Path, fails: str
) -> None:
    """Review 553's M1 (card L18f), 588's: device.first writes the first computer's row - its key, fingerprint and
    tailnet node - and its key line, the key holder told; the same again changes nothing, a passkey signing or not;
    before one, the row's new key or node replaces it; another computer, a key another device holds, refused; a key
    line not written is said with the row kept; once a passkey signs, nothing else is written."""
    third = _key(3)
    async with _acts(tmp_path, fails, signed=False) as acts:

        def put(connection: sqlite3.Connection) -> None:
            connection.execute("UPDATE devices SET enrolled_by = id WHERE enrolled_by IS NOT NULL")
            connection.execute("DELETE FROM devices WHERE kind = 'computer'")
            connection.execute(
                "INSERT INTO devices (name, kind, public_key, fingerprint, added_at, enrolled_by)"
                " VALUES (?, 'agent', ?, ?, 0, (SELECT min(id) FROM devices))",
                ("agent2", third, keyfiles.fingerprint(third)),
            )

        await acts.store.write(put)
        first = await acts.ask(controller.FIRST, ROOT, name="laptop", node="nLAPTOP", key=KEY)
        again = await acts.ask(controller.FIRST, ROOT, name="laptop", node="nLAPTOP", key=KEY)
        refused = [
            _code(await acts.ask(controller.FIRST, ROOT, name=name, node=node, key=key))
            for name, node, key in (
                ("desk", "nDESK", OTHER),
                ("laptop", "nLAPTOP", third),
                ("laptop", "nLAPTOP", "ssh-ed25519 AAAA"),
                ("agent1", "nAGENT", OTHER),
            )
        ]
        moved = await acts.ask(controller.FIRST, ROOT, name="laptop", node="nOTHER", key=OTHER)
        rows = await acts.rows("SELECT name, kind, public_key, fingerprint, node FROM devices WHERE node IS NOT NULL")
        registration, options = await acts.approving.enrol("laptop")
        await acts.approving.enrolled(registration, Soft().registered(options))
        signed = await acts.ask(controller.FIRST, ROOT, name="laptop", node="nOTHER", key=OTHER)
        late = [
            _code(await acts.ask(controller.FIRST, ROOT, name=name, node=node, key=OTHER))
            for name, node in (("laptop", "nLAPTOP"), ("desk", "nDESK"))
        ]
        audited = await acts.rows("SELECT operation, outcome, detail FROM audit WHERE operation = ?", controller.FIRST)
    assert rows == [("laptop", "computer", OTHER, keyfiles.fingerprint(OTHER), "nOTHER")]
    taken, key = controller.FIRST_TAKEN, controller.FIRST_KEY
    assert refused == [taken, key, key, taken] and late == [controller.SIGNED] * 2
    assert audited == [(controller.FIRST, "admitted", node) for node in ("nLAPTOP", "nOTHER")]
    if fails == "write":
        assert {_code(each) for each in (first, again, moved, signed)} == {controller.FIRST_UNWRITTEN}
        assert acts.sent == [] and acts.pushed == []
        return
    shown = {"device": "laptop", "kind": "computer", "node": "nLAPTOP", "fingerprint": keyfiles.fingerprint(KEY)}
    told = {**shown, "node": "nOTHER", "fingerprint": keyfiles.fingerprint(OTHER), "pushed": fails != "push"}
    assert first["result"] == again["result"] == {**shown, "pushed": fails != "push"}
    assert moved["result"] == signed["result"] == told
    assert (acts.pushed, len(acts.faults)) == (([], 4) if fails else ([1, 2, 3, 4], 0))
    assert [line for line in acts.sent[-1][names.AUTHORIZED_KEYS] if line.endswith((KEY, OTHER))] == [
        keyfiles.bridge_line("laptop", OTHER)
    ]


@pytest.mark.anyio
async def test_under_typed_a_device_added_or_revoked_waits_for_a_passkey_and_a_reboot_runs_at_once(
    tmp_path: Path,
) -> None:
    """approvals_cli typed:laptop1: laptop1's device added and device revoked each wait for a passkey, nothing minted
    or revoked; its reboot, an act run at its asker, runs at once, audited approvals_cli:typed."""
    cli = "INSERT INTO settings (name, value, changed_at) VALUES (?, '\"typed:laptop1\"', 0)"
    async with _acts(tmp_path) as acts:
        await acts.store.write(lambda connection: connection.execute(cli, (approvals.CLI,)))
        added = await acts.ask(controller.ADD, kind="agent", request_id="a1")
        revoke = await acts.ask(REVOKE, REVOKER, device="phone1", request_id="r1")
        reboot = await acts.ask(controller.REBOOT, request_id="b1")
        minted = await acts.rows("SELECT count(*) FROM enrolments")
        typed = await acts.rows("SELECT operation FROM audit WHERE subject = ?", approvals.BY_TYPED)
    assert (_code(added), _code(revoke), acts.revoked, minted) == (approvals.REQUIRED, approvals.REQUIRED, [], [(0,)])
    assert reboot["result"]["said"] == "Done." and len(acts.asked) == 1 and typed == [(controller.REBOOT,)]


def test_the_acts_are_a_computer_s_through_the_bridge_the_page_s_but_the_update_and_no_agent_s_or_editor_s() -> None:
    operations = {operation.method: operation for operation in _operations()}
    seats = admission.table(operations)
    assert ACTS <= seats[Role.BRIDGE, admission.Kind.COMPUTER]
    assert ACTS & seats[Role.SERVICE, None] == ACTS - {controller.UPDATE, controller.SET}
    for seat in ((Role.BRIDGE, admission.Kind.AGENT), (Role.BRIDGE, admission.Kind.EDITOR)):
        assert not ACTS & seats[seat], seat


def _operations() -> tuple[api.Operation, ...]:
    approving = approvals.Approvals(None, _noop, _machines, RP)  # type: ignore[arg-type]
    acting = controller.Controller(None, approving, _noop, _none, _none, RP)  # type: ignore[arg-type]
    return acting.operations()
