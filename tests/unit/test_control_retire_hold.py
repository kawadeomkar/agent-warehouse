"""The retire's hold (card L25a, X76's B1 to B3 and C3; docs/architecture/engine/11-control.md §16.11): at the
controller, lib/claude_vm/control/service/retiring.py's retire.hold and retire.drained, and jobs.py's admission refusing
every job but an export's and the holder's own key job while held; at the computer, lib/claude_vm/control/client/hold.py
asking until the jobs open have ended, or naming them at its deadline."""

from __future__ import annotations

import asyncio
import dataclasses
import functools
import sqlite3
from collections.abc import Mapping

import pytest
from hypothesis import example, given
from hypothesis import strategies as st
from test_control_jobs import DEPLOY, _audit, _code, _service

from claude_vm.control import names, restore, retire
from claude_vm.control.client import hold, transport
from claude_vm.control.job.keyed import PLAN as KEYED
from claude_vm.control.names import Role
from claude_vm.control.service import admission, api, approvals, jobs, retiring
from claude_vm.control.service.admission import Kind
from claude_vm.control.service.audit import ADMITTED
from claude_vm.schema import printer
from claude_vm.schema.words import EXITS

DIGEST = "ab" * 32
CHANGED = "cd" * 32
METHODS = frozenset(
    {"deploy", names.EXPORT_BACKUP, jobs.KEYED, names.RETIRE_HANDED, retiring.HOLD, retiring.DRAINED, retiring.TOLD}
)
LAPTOP = api.Caller(METHODS, 1000, Role.BRIDGE, "laptop1")
OTHER = dataclasses.replace(LAPTOP, device="laptop2")
EXPORT = jobs.Plan(lambda given: {}, lambda given: ["export"])


@dataclasses.dataclass
class Holder:
    """The key holder's digest, stood in: the digest it says, or a failure where failing is set."""

    said: str = DIGEST
    failing: bool = False

    async def digest(self) -> str:
        if self.failing:
            raise OSError("the key holder did not answer")
        return self.said


def _served(service, holder: Holder, acts: list[tuple[str, str, str | None]], *more: api.Operation) -> api.Api:
    async def act(caller: api.Caller, operation: str, outcome: str, subject: str | None) -> None:
        acts.append((operation, outcome, subject))

    started = (
        service.jobs.operation("deploy", "deploy", DEPLOY),
        service.jobs.operation(names.EXPORT_BACKUP, None, EXPORT),
        service.jobs.operation(jobs.KEYED, None, KEYED),
        service.jobs.operation(names.RETIRE_HANDED, None, EXPORT),
    )
    held = retiring.operations(service.store, act, holder.digest, clock=lambda: 500, audit=_audit)
    return api.Api("3.1.0", (*started, *held, *more))


async def _ask(served: api.Api, method: str, caller: api.Caller = LAPTOP, **params: object) -> dict[str, object]:
    return await served.dispatch(api.Request(method, params), caller)


@pytest.mark.anyio
async def test_the_hold_answers_at_once_with_the_jobs_open_and_admits_no_job_but_the_export(tmp_path) -> None:
    """B3: the hold answers while a deploy runs, naming it with what it locks, and the store's digest; from then a
    deploy is refused controller.held, its refusal audited and no row made, and only an export is admitted (C3's export
    again inside the window); retire.drained answers the same, writing nothing, until the jobs have ended."""
    acts: list[tuple[str, str, str | None]] = []
    holder = Holder()
    async with _service(tmp_path) as service:
        served = _served(service, holder, acts)
        running = (await _ask(served, "deploy", request_id="r1", names=["alpha"]))["result"]
        assert isinstance(running, dict)
        job = str(running["id"])
        held = await _ask(served, retiring.HOLD)
        refused = await _ask(served, "deploy", request_id="r2", names=["beta"])
        exported = (await _ask(served, names.EXPORT_BACKUP, request_id="r3"))["result"]
        assert isinstance(exported, dict)
        export = str(exported["id"])
        holder.said = CHANGED
        drained = await _ask(served, retiring.DRAINED)
        for each in (job, export):
            service.unit.end(each, "succeeded")
            await service.until(each, "succeeded")
        ended = await _ask(served, retiring.DRAINED)
        again = await _ask(served, retiring.HOLD)
        made = await service.rows("SELECT kind FROM jobs ORDER BY created_at, id")
        audited = await service.rows("SELECT operation, job, outcome FROM audit WHERE outcome = 'controller.held'")
    opened = {"id": job, "kind": "deploy", "state": "running", "holds": ["machine:alpha", "template:pve"]}
    answered = {"holder": "laptop1", "held_at": 500, "jobs": [opened], "digest": DIGEST, "cancelled": []}
    assert held == {"result": answered}
    error = refused["error"]
    assert isinstance(error, dict) and (_code(refused), error["message"]) == (api.HELD, api.ERRORS[api.HELD].message)
    assert audited == [("deploy", None, api.HELD)] and sorted(kind for (kind,) in made) == ["backup.export", "deploy"]
    exporting = {"id": export, "kind": names.EXPORT_BACKUP, "state": "running", "holds": []}
    result = drained["result"]
    assert isinstance(result, dict) and result["digest"] == CHANGED
    assert sorted(str(one["id"]) for one in result["jobs"]) == sorted([job, export])
    assert exporting in result["jobs"]
    assert ended == {"result": {"holder": "laptop1", "held_at": 500, "jobs": [], "digest": CHANGED}}
    assert again == {"result": {**ended["result"], "cancelled": []}}  # type: ignore[dict-item]
    assert acts == [(retiring.HOLD, ADMITTED, "controller")] * 2


@pytest.mark.anyio
async def test_one_computer_holds_and_a_hold_whose_digest_is_not_read_stands_and_answers_when_asked_again(
    tmp_path,
) -> None:
    """retire.drained before any hold is refused retire.unheld; another computer's hold is refused, naming the holder;
    where the key holder gives no digest the hold is kept all the same (no job is admitted) and refused
    retire.undigested, and asked again once it answers, it answers."""
    acts: list[tuple[str, str, str | None]] = []
    holder = Holder(failing=True)
    async with _service(tmp_path) as service:
        served = _served(service, holder, acts)
        unheld = await _ask(served, retiring.DRAINED)
        undigested = await _ask(served, retiring.HOLD)
        refused = await _ask(served, "deploy", request_id="r1", names=["alpha"])
        elsewhere = await _ask(served, retiring.HOLD, OTHER)
        watched = await _ask(served, retiring.DRAINED, OTHER)
        holder.failing = False
        answered = await _ask(served, retiring.HOLD)
        kept = await service.store.read(jobs.holder)
    assert [_code(unheld), _code(undigested), _code(refused)] == [retiring.UNHELD, retiring.UNDIGESTED, api.HELD]
    error = elsewhere["error"]
    assert isinstance(error, dict) and (_code(elsewhere), error["data"]["holder"]) == (retiring.ELSEWHERE, "laptop1")
    assert _code(watched) == retiring.ELSEWHERE
    unheld_jobs = {"holder": "laptop1", "held_at": 500, "jobs": [], "digest": DIGEST, "cancelled": []}
    assert answered == {"result": unheld_jobs}
    assert kept == "laptop1" and acts == [(retiring.HOLD, ADMITTED, "controller")] * 2


def _second(connection: sqlite3.Connection) -> None:
    """A second computer, laptop2, among the devices: one whose jobs are admitted but for the hold."""
    query = "INSERT INTO devices (name, kind, public_key, fingerprint, added_at) VALUES (?, 'computer', ?, ?, 0)"
    connection.execute(query, ("laptop2", "ssh-ed25519 laptop2", "SHA256:laptop2"))


def _unheld(connection: sqlite3.Connection) -> None:
    connection.execute("DELETE FROM settings WHERE name IN (?, ?)", (jobs.HOLD, jobs.RELEASED))


@pytest.mark.anyio
@pytest.mark.parametrize("kind", [jobs.KEYED, names.RETIRE_HANDED])
async def test_the_hold_admits_the_retire_s_own_key_job_from_the_holding_computer_alone(tmp_path, kind: str) -> None:
    """Review 665's H1: a VM a drained job made is keyed by the held controller as the retire's own job, so the hold
    admits that job (jobs.KEYED) where the computer holding it asks over its bridge (review 673's L1: the page or root
    under its name, or a holder no longer a computer, is refused); the same job asked by another computer, and every
    other job, stay refused controller.held, each refusal audited and no row made; with no hold, any device's is
    admitted as before. The retire's hand-back again inside the window (names.RETIRE_HANDED, card L68) alike, one
    asked with no hold holding the controller (review 704's H1), taken out here as a giving up owing nothing would."""
    acts: list[tuple[str, str, str | None]] = []
    async with _service(tmp_path) as service:
        served = _served(service, Holder(), acts)
        await service.store.write(_second)
        before = await _ask(served, kind, OTHER, request_id="k0")
        await service.store.write(_unheld)
        await _ask(served, retiring.HOLD)
        keyed = await _ask(served, kind, request_id="k1")
        elsewhere = await _ask(served, kind, OTHER, request_id="k2")
        paged = await _ask(served, kind, dataclasses.replace(LAPTOP, role=Role.SERVICE), request_id="k3")
        rooted = await _ask(served, kind, dataclasses.replace(LAPTOP, role=Role.ROOT), request_id="k4")
        editing = (
            "UPDATE devices SET kind = 'editor', enrolled_by = (SELECT id FROM devices WHERE name = 'laptop2')"
            " WHERE name = 'laptop1'"
        )
        await service.store.write(lambda connection: connection.execute(editing))
        editor = await _ask(served, kind, request_id="k5")
        deploy = await _ask(served, "deploy", request_id="r1", names=["delta"])
        made = await service.rows("SELECT kind, device FROM jobs ORDER BY created_at, id")
        audited = await service.rows("SELECT operation FROM audit WHERE outcome = 'controller.held' ORDER BY seq")
    assert "result" in before and "result" in keyed
    assert [_code(elsewhere), _code(paged), _code(rooted), _code(editor), _code(deploy)] == [api.HELD] * 5
    assert [each for each, _ in made] == [kind, kind] and len({device for _, device in made}) == 2
    assert audited == [(kind,)] * 4 + [("deploy",)]


@pytest.mark.anyio
async def test_the_holder_tells_the_controller_it_is_retired_and_from_then_no_job_is_admitted_nor_its_hold_lifted(
    tmp_path,
) -> None:
    """Card L68b: retire.told, the holding computer's alone (retire.unheld with no hold, retire.elsewhere naming the
    holder for another), keeps the controller retired, once however often asked, audited each time; from then even the
    holder's key job and an export are refused controller.held, a lift or the holder's revoke lifts nothing, and
    retire.drained still answers the holder (Held.still)."""
    acts: list[tuple[str, str, str | None]] = []
    async with _service(tmp_path) as service:
        await service.store.write(_second)
        served = _served(service, Holder(), acts)
        unheld = await _ask(served, retiring.TOLD)
        await _ask(served, retiring.HOLD)
        elsewhere = await _ask(served, retiring.TOLD, OTHER)
        before = await service.store.read(jobs.retired)
        told = [await _ask(served, retiring.TOLD) for _ in range(2)]
        keyed = await _ask(served, jobs.KEYED, request_id="k1")
        exported = await _ask(served, names.EXPORT_BACKUP, request_id="e1")
        lifted = await service.store.write(functools.partial(retiring.lifted_hold, device="laptop1"))
        await service.store.write(functools.partial(admission._revoke, "laptop1", 600, False, None))
        drained = await _ask(served, retiring.DRAINED)
        kept = await service.store.read(lambda connection: (jobs.holder(connection), jobs.retired(connection)))
        rows = await service.rows(f"SELECT value FROM settings WHERE name = '{jobs.RETIRED}'")
    assert [_code(unheld), _code(elsewhere)] == [retiring.UNHELD, retiring.ELSEWHERE] and before is False
    assert elsewhere["error"]["data"]["holder"] == "laptop1"  # type: ignore[index]
    assert told == [{"result": {"retired": True}}] * 2 and [_code(keyed), _code(exported)] == [api.HELD] * 2
    assert lifted is None and kept == ("laptop1", True) and rows == [("laptop1",)] and "result" in drained
    assert acts == [(retiring.HOLD, ADMITTED, "controller")] + [(retiring.TOLD, ADMITTED, "controller")] * 2


async def _machines(verb: str, given: Mapping[str, object]) -> list[approvals.Machine]:
    return []


@pytest.mark.anyio
async def test_a_hold_is_lifted_without_its_holder_by_a_passkey_s_act_by_its_revoke_and_by_a_rebuild(tmp_path) -> None:
    """Review 673's M4: retire.lift, asked at the page or by another computer, waits for an approval and then lifts the
    hold of the holder it names (review 681's L3: one naming another lifts nothing), so jobs are admitted again;
    revoking the holding computer lifts it too (another device's revoke leaves it), and a controller rebuilt from an
    export taken while held comes back unheld, each of the two with a row of the trail (review 681's L6)."""
    acts: list[tuple[str, str, str | None]] = []
    page = api.Caller(frozenset({retiring.LIFT}), None, Role.SERVICE, "laptop2")
    async with _service(tmp_path) as service:
        await service.store.write(_second)
        listing = approvals.Approvals(service.store, _audit, _machines, "https://ctl.example", lambda: 500)
        served = _served(service, Holder(), acts, retiring.lift(listing, service.store))
        await _ask(served, retiring.HOLD)
        approving = "UPDATE approvals SET state = 'approved' WHERE id = ?"
        other = await _ask(served, retiring.LIFT, page, request_id="l0", holder="laptop2")
        named = other["error"]["data"]["approval"]  # type: ignore[index]
        await service.store.write(lambda connection: connection.execute(approving, (named,)))
        other = await _ask(served, retiring.LIFT, page, request_id="l0", holder="laptop2")
        asked = await _ask(served, retiring.LIFT, page, request_id="l1", holder="laptop1")
        held = await _ask(served, "deploy", request_id="r1", names=["alpha"])
        approval = asked["error"]["data"]["approval"]  # type: ignore[index]
        await service.store.write(lambda connection: connection.execute(approving, (approval,)))
        lifted = await _ask(served, retiring.LIFT, page, request_id="l1", holder="laptop1")
        admitted = await _ask(served, "deploy", request_id="r2", names=["alpha"])
        await _ask(served, retiring.HOLD)
        lifts: list[jobs.Act] = []

        def audited(connection: sqlite3.Connection, act: jobs.Act) -> None:
            lifts.append(act)

        async def rewrite(devices: object) -> None:
            return None

        admitting = admission.Admission(served, service.store, {}, rewrite, lambda: 600, audit=audited)
        await admitting.revoke("agent1")
        kept = await service.store.read(jobs.holder)
        await admitting.revoke("laptop1")
        revoked = await service.store.read(jobs.holder)
        holding = "INSERT INTO settings (name, value, changed_at) VALUES (?, 'laptop2', 0)"
        await service.store.write(lambda connection: connection.execute(holding, (jobs.HOLD,)))
        whole = await service.store.read(lambda connection: connection.serialize())
    rebuilt = sqlite3.connect(":memory:")
    rebuilt.deserialize(restore.cleared(whole, "ab" * 32, 700, "laptop2"))
    assert [_code(asked), _code(held)] == [approvals.REQUIRED, api.HELD]
    assert other["result"]["holder"] is None  # type: ignore[index]
    assert lifted["result"] == {"approval": approval, "holder": "laptop1"} and "result" in admitted
    assert (kept, revoked, jobs.holder(rebuilt)) == ("laptop1", None, None)
    revoking = jobs.Act(None, None, retiring.LIFT, None, ADMITTED, subject="laptop1", detail=admission.REVOKE_LIFTS)
    assert lifts == [revoking], lifts
    query = "SELECT operation, subject, detail FROM audit WHERE operation = ? ORDER BY seq DESC LIMIT 1"
    assert rebuilt.execute(query, (retiring.LIFT,)).fetchone() == (retiring.LIFT, "laptop2", restore.REBUILT)


@pytest.mark.anyio
async def test_the_hold_cancels_each_sign_in_waiting_for_a_code_and_names_its_machine(tmp_path) -> None:
    """L25's step 2 (review 673's L6): the hold cancels each sign-in waiting for a code, which the hold would refuse to
    complete, naming its machine in its answer and a row of the trail each (review 681's L6); one expired, one under an
    open job (a cancel's) and one ended are left as they are, and asked again the hold cancels nothing more."""
    acts: list[tuple[str, str, str | None]] = []
    async with _service(tmp_path) as service:
        served = _served(service, Holder(), acts)
        running = (await _ask(served, "deploy", request_id="r1", names=["alpha"]))["result"]
        ended = (await _ask(served, "deploy", request_id="r2", names=["beta"]))["result"]
        assert isinstance(running, dict) and isinstance(ended, dict)
        service.unit.end(str(ended["id"]), "succeeded")
        await service.until(str(ended["id"]), "succeeded")
        rows = [
            ("s1", "gamma", "waiting", ended["id"], 900),
            ("s2", "delta", "waiting", ended["id"], 400),
            ("s3", "alpha", "waiting", running["id"], 900),
            ("s4", "epsilon", "signed_in", ended["id"], None),
            ("s5", "zeta", "waiting", ended["id"], None),
        ]
        query = (
            "INSERT INTO signins (id, machine, identity, state, job, held, said, created_at, expires_at)"
            " VALUES (?, ?, 'agent-warehouse-' || ?, ?, ?, '{}', '', 0, ?)"
        )
        given = [(attempt, machine, machine, state, job, ends) for attempt, machine, state, job, ends in rows]
        await service.store.write(lambda connection: connection.executemany(query, given))
        first = (await _ask(served, retiring.HOLD))["result"]
        again = (await _ask(served, retiring.HOLD))["result"]
        states = await service.rows("SELECT id, state, ended_at FROM signins ORDER BY id")
        cancels = "SELECT operation, outcome FROM audit WHERE operation = 'signin.cancel' ORDER BY seq"
        trail = await service.rows(cancels)
    assert first["cancelled"] == ["gamma", "zeta"] and again["cancelled"] == []  # type: ignore[index]
    assert trail == [(names.CANCEL_SIGNIN, retiring.CANCELLED)] * 2, trail
    assert states == [
        ("s1", "cancelled", 500),
        ("s2", "waiting", None),
        ("s3", "waiting", None),
        ("s4", "signed_in", None),
        ("s5", "cancelled", 500),
    ]


def test_the_hold_is_a_computer_s_alone() -> None:
    """Admitted to a computer's bridge alone: never an agent's, an editor's, the page, root or a job."""
    operations = retiring.operations(None, None, None)  # type: ignore[arg-type]
    seats = admission.table({operation.method: operation for operation in operations})
    for method in (retiring.HOLD, retiring.DRAINED):
        assert [seat for seat, methods in seats.items() if method in methods] == [(Role.BRIDGE, Kind.COMPUTER)]


class Session:
    """The controller's answers to retire.hold and retire.drained, in order: each a result, or an exception raised."""

    def __init__(self, *answers: object) -> None:
        self.answers = list(answers)
        self.asked: list[str] = []

    def call(self, method: str, params: Mapping[str, object]) -> object:
        self.asked.append(method)
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer


def _answer(*running: tuple[str, list[str]], digest: str = DIGEST) -> dict[str, object]:
    listed = [{"id": job, "kind": "deploy", "state": "running", "holds": holds} for job, holds in running]
    return {"holder": "laptop1", "held_at": 500, "jobs": listed, "digest": digest}


def _held(
    session: Session, most: float = 60.0, again: Session | None = None
) -> tuple[retire.Hold | retire.Refused, list[str], list[float]]:
    said: list[str] = []
    slept: list[float] = []
    now = [0.0]

    def sleep(seconds: float) -> None:
        slept.append(seconds)
        now[0] += seconds

    try:
        found: retire.Hold | retire.Refused = hold.held(
            session,
            "ctl",
            say=said.append,
            step=10.0,
            most=most,
            clock=lambda: now[0],
            sleep=sleep,
            again=None if again is None else lambda: again,
        )
    except retire.Refused as refused:
        found = refused
    return found, said, slept


ALPHA = ("j1", ["template:pve", "vm:pve/alpha", "vms:pve"])
BETA = ("j2", ["machine:agent-warehouse-beta"])


@pytest.mark.anyio
async def test_the_hold_answers_the_digest_of_the_controller_s_machines_yml_beside_the_hand_back_s(tmp_path) -> None:
    """Review 746's L5: given listed, the hold and the drained read answer the digest of the fleet's machines.yml
    beside the store's; a failing read of it refuses as the store's does."""
    listing = ["a" * 64]

    async def listed() -> str:
        if not listing:
            raise OSError("machines.yml was not read")
        return listing[0]

    async def act(*_: object) -> None:
        pass

    async with _service(tmp_path) as service:
        operations = retiring.operations(service.store, act, Holder().digest, clock=lambda: 500, listed=listed)
        served = api.Api("3.1.0", operations)
        held = await _ask(served, retiring.HOLD)
        listing.clear()
        refused = await _ask(served, retiring.DRAINED)
    result = held["result"]
    assert isinstance(result, dict) and (result["digest"], result["listed"]) == (DIGEST, "a" * 64), held
    assert _code(refused) == retiring.UNREAD


def test_the_computer_takes_the_hold_s_digest_of_the_controller_s_machines_yml() -> None:
    """Review 746's L5 at the computer: the last answer's listed digest is the Hold's, None where it gives none."""
    found, _, _ = _held(Session({**_answer(), "listed": "b" * 64}))
    assert found == retire.Hold(hold.HELD.format(controller="ctl"), DIGEST, "b" * 64)
    found, _, _ = _held(Session(_answer()))
    assert found == retire.Hold(hold.HELD.format(controller="ctl"), DIGEST, None)


def test_the_computer_asks_until_the_jobs_end_and_takes_the_last_answer_s_digest() -> None:
    """B3 at the computer: held with two jobs open, each named once with the machines it locks while the computer waits,
    then again when one ends; drained, the hold is asked once more, cancelling the sign-ins left waiting (said), and
    its digest, the last answer's, is the hold's (C3), never the first's."""
    cancelled = {**_answer(digest=CHANGED), "cancelled": ["alpha", "beta"]}
    session = Session(_answer(ALPHA, BETA), _answer(ALPHA, BETA), _answer(ALPHA), _answer(digest=DIGEST), cancelled)
    found, said, slept = _held(session)
    assert found == retire.Hold(hold.HELD.format(controller="ctl"), CHANGED)
    assert session.asked == [retiring.HOLD] + [retiring.DRAINED] * 3 + [retiring.HOLD] and slept == [10.0] * 3
    assert said == [
        hold.WAITING.format(
            controller="ctl", count=2, jobs="deploy j1 on alpha, every VM of pve, deploy j2 on agent-warehouse-beta"
        ),
        hold.WAITING.format(controller="ctl", count=1, jobs="deploy j1 on alpha, every VM of pve"),
        hold.CANCELLED.format(controller="ctl", count=2, machines="alpha, beta"),
    ]


def test_at_its_deadline_the_computer_reads_again_and_names_the_jobs_still_open() -> None:
    """B2: the wait is the computer's, never inside the hold's answer; at the deadline the computer asks once more
    before deciding, goes on where that answer has drained, and else stops, exit 2, naming the jobs and machines left
    with the hold standing; nothing else asked."""
    stopping = Session(*([_answer(ALPHA)] * 8))
    found, _, slept = _held(stopping, most=30.0)
    assert isinstance(found, retire.Refused) and found.status == EXITS["failed"]
    assert "1 job(s) it had started still run after 30 s: deploy j1 on alpha, every VM of pve" in found.sentence
    assert "aw control --retire run again goes on from the hold" in found.sentence and slept == [10.0] * 3
    assert stopping.asked == [retiring.HOLD] + [retiring.DRAINED] * 4 and len(stopping.answers) == 3
    going = Session(*([_answer(ALPHA)] * 4), _answer(), _answer())
    found, _, slept = _held(going, most=30.0)
    assert found == retire.Hold(hold.HELD.format(controller="ctl"), DIGEST) and going.answers == []


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        (
            transport.Answered(retiring.ELSEWHERE, "another computer's retire holds the controller", {}),
            "retire.elsewhere",
        ),
    ],
    ids=["refused"],
)
def test_a_hold_refused_stops_the_retire_with_nothing_changed(answer: object, why: str) -> None:
    """A hold refused stops the retire, exit 2, saying why, that the controller did not hold and that the retire run
    again asks again."""
    found, said, _ = _held(Session(answer))
    assert isinstance(found, retire.Refused) and found.status == EXITS["failed"] and said == []
    assert found.sentence.startswith("error: the controller ctl did not hold") and why in found.sentence


LOST = transport.Lost("ssh: connection closed")
UNDIGESTED = transport.Answered(retiring.UNDIGESTED, "the key holder gave no digest of its store", {})
UNHELD = transport.Answered(retiring.UNHELD, "no computer holds the controller", {})
UNREAD = transport.Answered(retiring.UNREAD, "the key holder gave no digest of its store", {})
INTERNAL = transport.Answered("internal", "the service failed to answer", {})
UNADMITTED = transport.Answered(api.NOT_ADMITTED, "the method is not admitted", {})
REKEYING = transport.Answered(api.REKEYING, "the controller's store was released to a computer", {})


@pytest.mark.parametrize(
    ("answers", "again", "words"),
    [
        ((LOST,), (_answer(),), hold.STANDS),
        ((_answer(ALPHA), _answer(), INTERNAL), (_answer(),), hold.STANDS),
        # test: Formal #3's finding 3, a retire run again while a re-key is owed is told to run control rekey first
        ((REKEYING,), None, retire.REKEY_OWED),
    ],
    ids=["lost-held", "rehold-internal", "hold-rekeying"],
)
def test_a_lost_or_unread_answer_is_read_again_once_and_the_hold_said_as_it_is(
    answers: tuple[object, ...], again: tuple[object, ...] | None, words: str
) -> None:
    """Review 673's M3: a hold whose answer is lost may have landed, so retire.drained, which writes nothing, is asked
    once on a new session, and the retire stops saying what it found: the hold standing (the run again goes on from
    it), none, or that the controller may be held; never that it did not hold where the hold stands."""
    found, _, _ = _held(Session(*answers), again=None if again is None else Session(*again))
    assert isinstance(found, retire.Refused) and found.status == EXITS["failed"], found
    head = words.split("({why})")[0].format(controller="ctl")
    assert found.sentence.startswith(head), found.sentence
    assert words is not retire.REKEY_OWED or printer.said("{c}", {"c": retire.REKEY_LINE}) in found.sentence


@pytest.mark.parametrize(("answer", "words"), [(_answer(), None), (UNADMITTED, hold.LIFTED)], ids=["held", "revoked"])
def test_still_reads_the_hold_again_and_stops_where_this_computer_no_longer_holds_it(
    answer: object, words: str | None
) -> None:
    """Review 681's M2: still asks retire.drained, which writes nothing: nothing where this computer holds the
    controller (its digest unread too), LIFTED where none or another holds it or this computer is revoked, MAYBE where
    the answer cannot be read; each a stop, exit 2."""
    session = Session(answer)
    try:
        hold.still(session, "ctl")
        found: str | None = None
    except retire.Refused as refused:
        assert refused.status == EXITS["failed"]
        found = refused.sentence
    assert session.asked == [retiring.DRAINED]
    head = None if words is None else words.split("({why})")[0].format(controller="ctl")
    assert found is None if head is None else (found or "").startswith(head), found


# The codes an answer may be refused with: the hold standing, none this computer's, and any other.
STANDING = st.sampled_from([retiring.UNDIGESTED, retiring.UNREAD])
NOT_HOLDING = st.sampled_from([retiring.ELSEWHERE, retiring.UNHELD, api.NOT_ADMITTED, api.REVIEW])
OTHER_CODE = st.sampled_from(["internal", "lock.held"]) | st.text(min_size=1, max_size=12)
FORMED = st.lists(st.sampled_from([ALPHA, BETA]), max_size=2).map(lambda running: _answer(*running))
UNFORMED = st.sampled_from(
    [{"jobs": "none"}, {"digest": DIGEST}, {"jobs": [{"id": 1}], "digest": DIGEST}, "held", None]
) | st.integers(0, 80).filter(lambda size: size != 64).map(lambda size: {"jobs": [], "digest": "a" * size})
UNREAD_ANSWER = st.one_of(
    st.text(max_size=12).map(transport.Lost),
    OTHER_CODE.map(lambda code: transport.Answered(code, "a sentence", {})),
    UNFORMED,
)
ANY_ANSWER = st.one_of(
    FORMED,
    UNREAD_ANSWER,
    (STANDING | NOT_HOLDING).map(lambda code: transport.Answered(code, "a sentence", {})),
)


def _read(answer: object) -> bool | None:
    """What an answer says of this computer's hold: True it stands (a result of its form, _answer's, or a refusal that
    says the hold stands), False it holds none, None it cannot be read."""
    if isinstance(answer, transport.Answered):
        codes = {retiring.UNDIGESTED: True, retiring.UNREAD: True, retiring.ELSEWHERE: False, retiring.UNHELD: False}
        return {**codes, api.NOT_ADMITTED: False, api.REVIEW: False}.get(answer.code)
    return True if isinstance(answer, dict) and "held_at" in answer else None


@st.composite
def _hold_answers(draw: st.DrawFn) -> tuple[list[object], object, object]:
    """The controller's answers to a hold: jobs open while it drains (retire.hold asked again once none are), then one
    the hold cannot go on from; and what retire.drained over a new session answers, or None for no such session."""
    answers: list[object] = []
    drained = False
    for answer in draw(st.lists(FORMED, max_size=4)):
        answers.append(answer if drained or answer["jobs"] else _answer(ALPHA))
        drained = bool(answers[-1]["jobs"])
    last = draw(UNREAD_ANSWER | (STANDING | NOT_HOLDING).map(lambda code: transport.Answered(code, "a sentence", {})))
    return [*answers, last], last, draw(st.none() | ANY_ANSWER)


def _drawn(*answers: object, again: object = None) -> tuple[list[object], object, object]:
    """A row of _hold_answers': the controller's answers, the last, and what retire.drained answers again."""
    return [*answers], answers[-1], again


def _words(stands: bool | None, lifted: str = hold.UNHELD) -> str:
    return {True: hold.STANDS, False: lifted, None: hold.MAYBE}[stands]


@given(drawn=_hold_answers())
@example(drawn=_drawn(LOST))
@example(drawn=_drawn(LOST, again=UNHELD))
@example(drawn=_drawn(LOST, again=LOST))
@example(drawn=_drawn({"jobs": [], "digest": "short"}, again=_answer()))
@example(drawn=_drawn(UNDIGESTED))
@example(drawn=_drawn(_answer(ALPHA), LOST, again=_answer(ALPHA)))
@example(drawn=_drawn(_answer(ALPHA), UNREAD))
@example(drawn=_drawn(LOST, again=UNREAD))
@example(drawn=_drawn(_answer(ALPHA), {"jobs": "none"}, again=LOST))
@example(drawn=_drawn(_answer(ALPHA), transport.Answered("internal", "the controller failed", {})))
@example(drawn=_drawn(INTERNAL, again=_answer()))
@example(drawn=_drawn(UNADMITTED))
def test_an_answer_the_hold_cannot_go_on_from_is_read_again_once_and_the_hold_said_as_it_is(
    drawn: tuple[list[object], object, object],
) -> None:
    """P10, review 673's M3: an answer lost, unread or refused by a code that says nothing of the hold is read again
    once, by retire.drained on a new session; the retire stops saying what was read: the hold standing, none, or that
    it may be held, never that it did not hold where the hold stands."""
    answers, last, again = drawn
    session, second = Session(*answers), Session(*([] if again is None else [again]))
    found, _, _ = _held(session, most=1e9, again=None if again is None else second)
    stands = _read(last)
    if stands is None:
        stands = None if again is None else _read(again)
        assert second.asked == ([] if again is None else [retiring.DRAINED])
    else:
        assert second.asked == []
    assert isinstance(found, retire.Refused) and found.status == EXITS["failed"], found
    assert found.sentence.startswith(_words(stands).split("({why})")[0].format(controller="ctl")), found.sentence
    assert session.answers == []


@given(answer=ANY_ANSWER)
@example(answer=UNREAD)
@example(answer=UNHELD)
@example(answer=transport.Answered(retiring.ELSEWHERE, "another computer's retire holds the controller", {}))
@example(answer=LOST)
@example(answer=INTERNAL)
@example(answer={"jobs": "none"})
def test_still_stops_exactly_where_retire_drained_reads_no_hold_of_this_computer_s(answer: object) -> None:
    """P10, review 681's M2: still asks retire.drained alone and goes on where the hold stands (its digest unread
    too), LIFTED where none or another holds it or this computer is revoked, MAYBE where the answer cannot be read."""
    session = Session(answer)
    stands = _read(answer)
    if stands:
        hold.still(session, "ctl")
    else:
        with pytest.raises(retire.Refused) as refused:
            hold.still(session, "ctl")
        words = _words(stands, hold.LIFTED)
        assert refused.value.status == EXITS["failed"]
        assert refused.value.sentence.startswith(words.split("({why})")[0].format(controller="ctl"))
    assert session.asked == [retiring.DRAINED]


@pytest.mark.parametrize("exported", [DIGEST, None, "AB" * 32, "ab" * 31], ids=["digest", "none", "upper", "short"])
def test_the_service_reads_the_store_s_digest_from_the_key_holder_s_status_alone(monkeypatch, exported) -> None:
    """The digest is the key holder's status's `exported`, a hash of what an export would carry and never a value; any
    answer but 64 hex digits is no digest (ValueError), which the hold refuses retire.undigested."""
    from claude_vm.control.keys.service import STATUS
    from claude_vm.control.service import holder

    asked: list[str] = []

    async def ask(self, method: str, params: Mapping[str, object]) -> Mapping[str, object]:
        asked.append(method)
        return {"made": True, "sealed": False, "exported": exported}

    monkeypatch.setattr(holder.Holder, "_ask", ask)
    reading = holder.Holder(None)  # type: ignore[arg-type]
    if exported == DIGEST:
        assert asyncio.run(reading.digest()) == DIGEST
    else:
        with pytest.raises(ValueError, match="no digest"):
            asyncio.run(reading.digest())
    assert asked == [STATUS]
