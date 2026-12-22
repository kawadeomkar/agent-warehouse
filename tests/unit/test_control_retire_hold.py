"""The retire's hold (card L25a, X76's B1 to B3 and C3; docs/architecture/engine/11-control.md §16.11): at the
controller, lib/claude_vm/control/service/retiring.py's retire.hold and retire.drained, and jobs.py's admission refusing
every job but an export's and the holder's own key job while held; at the computer, lib/claude_vm/control/client/hold.py
asking until the jobs open have ended, or naming them at its deadline."""

from __future__ import annotations

import asyncio
import dataclasses
import sqlite3
from collections.abc import Mapping

import pytest
from test_control_jobs import DEPLOY, _code, _service

from claude_vm.control import names, retire
from claude_vm.control.client import hold, transport
from claude_vm.control.names import Role
from claude_vm.control.service import admission, api, jobs, retiring
from claude_vm.control.service.admission import Kind
from claude_vm.control.service.audit import ADMITTED
from claude_vm.schema.words import EXITS

DIGEST = "ab" * 32
CHANGED = "cd" * 32
METHODS = frozenset({"deploy", names.EXPORT_BACKUP, jobs.KEYED, retiring.HOLD, retiring.DRAINED})
LAPTOP = api.Caller(METHODS, 1000, Role.BRIDGE, "laptop1")
OTHER = dataclasses.replace(LAPTOP, device="laptop2")
EXPORT = jobs.Plan(lambda given: {}, lambda given: ["export"])
KEYED = jobs.Plan(lambda given: {}, lambda given: ["keyed"])


@dataclasses.dataclass
class Holder:
    """The key holder's digest, stood in: the digest it says, or a failure where failing is set."""

    said: str = DIGEST
    failing: bool = False

    async def digest(self) -> str:
        if self.failing:
            raise OSError("the key holder did not answer")
        return self.said


def _served(service, holder: Holder, acts: list[tuple[str, str, str | None]]) -> api.Api:
    async def act(caller: api.Caller, operation: str, outcome: str, subject: str | None) -> None:
        acts.append((operation, outcome, subject))

    started = (
        service.jobs.operation("deploy", "deploy", DEPLOY),
        service.jobs.operation(names.EXPORT_BACKUP, None, EXPORT),
        service.jobs.operation(jobs.KEYED, None, KEYED),
    )
    return api.Api("3.1.0", (*started, *retiring.operations(service.store, act, holder.digest, clock=lambda: 500)))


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
    assert held == {"result": {"holder": "laptop1", "held_at": 500, "jobs": [opened], "digest": DIGEST}}
    error = refused["error"]
    assert isinstance(error, dict) and (_code(refused), error["message"]) == (api.HELD, api.ERRORS[api.HELD].message)
    assert audited == [("deploy", None, api.HELD)] and sorted(kind for (kind,) in made) == ["backup.export", "deploy"]
    exporting = {"id": export, "kind": names.EXPORT_BACKUP, "state": "running", "holds": []}
    result = drained["result"]
    assert isinstance(result, dict) and result["digest"] == CHANGED
    assert sorted(str(one["id"]) for one in result["jobs"]) == sorted([job, export])
    assert exporting in result["jobs"]
    assert ended == {"result": {"holder": "laptop1", "held_at": 500, "jobs": [], "digest": CHANGED}}
    assert again == ended and acts == [(retiring.HOLD, ADMITTED, "controller")] * 2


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
        holder.failing = False
        answered = await _ask(served, retiring.HOLD)
        kept = await service.store.read(jobs.holder)
    assert [_code(unheld), _code(undigested), _code(refused)] == [retiring.UNHELD, retiring.UNDIGESTED, api.HELD]
    error = elsewhere["error"]
    assert isinstance(error, dict) and (_code(elsewhere), error["data"]["holder"]) == (retiring.ELSEWHERE, "laptop1")
    assert answered == {"result": {"holder": "laptop1", "held_at": 500, "jobs": [], "digest": DIGEST}}
    assert kept == "laptop1" and acts == [(retiring.HOLD, ADMITTED, "controller")] * 2


def _second(connection: sqlite3.Connection) -> None:
    """A second computer, laptop2, among the devices: one whose jobs are admitted but for the hold."""
    query = "INSERT INTO devices (name, kind, public_key, fingerprint, added_at) VALUES (?, 'computer', ?, ?, 0)"
    connection.execute(query, ("laptop2", "ssh-ed25519 laptop2", "SHA256:laptop2"))


@pytest.mark.anyio
async def test_the_hold_admits_the_retire_s_own_key_job_from_the_holding_computer_alone(tmp_path) -> None:
    """Review 665's H1: a VM a drained job made is keyed by the held controller as the retire's own job, so the hold
    admits that job (jobs.KEYED) where the computer holding it asks over its bridge (review 673's L1: the page or root
    under its name, or a holder no longer a computer, is refused); the same job asked by another computer, and every
    other job, stay refused controller.held, each refusal audited and no row made; with no hold, any device's is
    admitted as before."""
    acts: list[tuple[str, str, str | None]] = []
    async with _service(tmp_path) as service:
        served = _served(service, Holder(), acts)
        await service.store.write(_second)
        before = await _ask(served, jobs.KEYED, OTHER, request_id="k0")
        await _ask(served, retiring.HOLD)
        keyed = await _ask(served, jobs.KEYED, request_id="k1")
        elsewhere = await _ask(served, jobs.KEYED, OTHER, request_id="k2")
        paged = await _ask(served, jobs.KEYED, dataclasses.replace(LAPTOP, role=Role.SERVICE), request_id="k3")
        rooted = await _ask(served, jobs.KEYED, dataclasses.replace(LAPTOP, role=Role.ROOT), request_id="k4")
        editing = (
            "UPDATE devices SET kind = 'editor', enrolled_by = (SELECT id FROM devices WHERE name = 'laptop2')"
            " WHERE name = 'laptop1'"
        )
        await service.store.write(lambda connection: connection.execute(editing))
        editor = await _ask(served, jobs.KEYED, request_id="k5")
        deploy = await _ask(served, "deploy", request_id="r1", names=["delta"])
        made = await service.rows("SELECT kind, device FROM jobs ORDER BY created_at, id")
        audited = await service.rows("SELECT operation FROM audit WHERE outcome = 'controller.held' ORDER BY seq")
    assert "result" in before and "result" in keyed
    assert [_code(elsewhere), _code(paged), _code(rooted), _code(editor), _code(deploy)] == [api.HELD] * 5
    assert [kind for kind, _ in made] == [jobs.KEYED, jobs.KEYED] and len({device for _, device in made}) == 2
    assert audited == [(jobs.KEYED,)] * 4 + [("deploy",)]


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


def test_the_computer_asks_until_the_jobs_end_and_takes_the_last_answer_s_digest() -> None:
    """B3 at the computer: held with two jobs open, each named once with the machines it locks while the computer waits,
    then again when one ends; drained, the last answer's digest is the hold's (C3), never the first's."""
    session = Session(_answer(ALPHA, BETA), _answer(ALPHA, BETA), _answer(ALPHA), _answer(digest=CHANGED))
    found, said, slept = _held(session)
    assert found == retire.Hold(hold.HELD.format(controller="ctl"), CHANGED)
    assert session.asked == [retiring.HOLD] + [retiring.DRAINED] * 3 and slept == [10.0] * 3
    assert said == [
        hold.WAITING.format(
            controller="ctl", count=2, jobs="deploy j1 on alpha, every VM of pve, deploy j2 on agent-warehouse-beta"
        ),
        hold.WAITING.format(controller="ctl", count=1, jobs="deploy j1 on alpha, every VM of pve"),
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
    going = Session(*([_answer(ALPHA)] * 4), _answer())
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


@pytest.mark.parametrize(
    ("answers", "again", "words"),
    [
        ((LOST,), None, hold.MAYBE),
        ((LOST,), (_answer(),), hold.STANDS),
        ((LOST,), (UNHELD,), hold.UNHELD),
        ((LOST,), (LOST,), hold.MAYBE),
        (({"jobs": [], "digest": "short"},), (_answer(),), hold.STANDS),
        ((UNDIGESTED,), None, hold.STANDS),
        ((_answer(ALPHA), LOST), (_answer(ALPHA),), hold.STANDS),
        ((_answer(ALPHA), UNREAD), None, hold.STANDS),
        ((LOST,), (UNREAD,), hold.STANDS),
        ((_answer(ALPHA), {"jobs": "none"}), (LOST,), hold.MAYBE),
        ((_answer(ALPHA), transport.Answered("internal", "the controller failed", {})), None, hold.MAYBE),
    ],
    ids=[
        "lost",
        "lost-held",
        "lost-unheld",
        "lost-twice",
        "unread-held",
        "undigested",
        "drained-lost",
        "drained-unread-digest",
        "lost-unread-digest",
        "drained-unread",
        "drained-refused",
    ],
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


def test_a_hold_asked_through_asyncio_answers_the_same() -> None:
    """held is synchronous, as transport's sessions are: the retire's Held runs it in a thread."""
    found = asyncio.run(asyncio.to_thread(hold.held, Session(_answer()), "ctl", say=print))
    assert found == retire.Hold(hold.HELD.format(controller="ctl"), DIGEST)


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
