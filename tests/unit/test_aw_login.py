"""The sign-in queue, lib/claude_vm/engine/login.py, with Claude in it, lib/claude_vm/engine/signin_claude.py (card G12;
docs/architecture/engine/4-engine.md §16.4).

It carries test_sign_in_plays.py's cases about the queue and Claude, which stays as it is: one machine after another,
each sign-in in today's order; a failed sign-in in the middle said in its turn, the machines after it still signed in,
and raised once every machine had its own, never inside deploy; the work after a sign-in run once the last prompt is
answered, for every machine signed in, its failure raised inside deploy too; a skip kept for that machine alone, a later
sign-in deciding from it; nobody to answer, nothing attended; a report with no names reading every machine at once and
starting nothing; and, against the fake and F30's stand-in machines, a machine whose ssh exits 255 among them said and
failed at the end. And test_login_live.py's: each failure under the sign-in it happened in (its step), the machines'
outcomes at the end. The queue's own rules are held with providers of the test's own; Claude's state, its sign-in and
the work after it on stand-in machines, whose claude is F38's (tests/unit/aw_signins.py); `aw login alpha beta --only
claude` at a terminal walks two stand-in VMs through the stand-in Claude sign-in each. Invariant with a test of its
own: no two attend calls of one run overlap in time.
"""

from __future__ import annotations

import ast
import asyncio
import dataclasses
import os
import re
import signal
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
from aw_kit import aw_at_a_terminal, run_aw
from aw_machine import SSH_FOLDER, Machine, filed, left, machine, ssh_stand_in, target
from harness import REPO, _lines
from pki import proxmox_pki
from test_aw_configure import _provisioned
from test_aw_create import Made, _making, _ok
from test_aw_destroy import CSI, WINDOW
from test_aw_mcp_tools import _refusal
from test_aw_routes import _set
from test_processes import _until

from claude_vm import route
from claude_vm.engine import claims, configure, fleet, login, routes, signin_claude
from claude_vm.fleet import paths
from claude_vm.guest.layer2 import claude_settings, step
from claude_vm.runs import attached
from claude_vm.runs import job as jobs
from claude_vm.schema import printer, words
from claude_vm.secret import Secret
from claude_vm.ssh import connections, runner

LATE = "the work after it failed"


@pytest.fixture
def job(home: Path):
    made = jobs.create(paths.jobs_dir(paths.home(REPO)), "login", "login a b c", None, [], {"kind": "terminal"}, True)
    yield made
    jobs.drop(made)


@pytest.fixture
def heard(job) -> list[jobs.Event]:
    found: list[jobs.Event] = []
    job.listen(found.append)
    return found


class Stood:
    """A provider of the test's own: its read raising for a machine of unread; each attend ending as ends says, raising
    for a machine of broke, stopping the run at stop's (its task cancelled too where cancels); its work after failing
    for each of late (raising for all where late is "all", a Ctrl-C where "abandon"); every call kept in calls, timed.
    wanted, or wants from the machine's facts, is its wanted."""

    def __init__(
        self,
        name,
        calls,
        *,
        wanted=True,
        ends=None,
        broke=(),
        late=(),
        wants=None,
        hold=0.0,
        stop=None,
        cancels=False,
        unread=(),
    ):
        self.name, self.calls, self.is_wanted, self.unread = name, calls, wanted, unread
        self.ends, self.broke, self.late, self.wants, self.hold, self.stop = ends or {}, broke, late, wants, hold, stop
        self.cancels = cancels

    async def state(self, target: login.Target) -> login.State:
        began = time.monotonic()
        await asyncio.sleep(self.hold)
        if target.name in self.unread:
            raise OSError("its read broke")
        self.calls.append((self.name, "state", target.name, began, time.monotonic()))
        return login.State(self.is_wanted, f"{target.name}: {self.name} read", f"aw login {target.name} --only claude")

    def wanted(self, target: login.Target, facts: login.Facts) -> bool:
        return self.wants(facts) if self.wants else facts.states[self.name].wanted

    async def attend(self, target: login.Target) -> login.Ended:
        began = time.monotonic()
        if target.name == self.stop:
            target.run.cancelled.set()
            task = asyncio.current_task()
            if self.cancels and task is not None:
                task.cancel()
                await asyncio.sleep(0)
            raise asyncio.CancelledError
        await asyncio.sleep(self.hold)
        self.calls.append((self.name, "attend", target.name, began, time.monotonic()))
        if target.name in self.broke:
            raise RuntimeError("it broke")
        end = self.ends.get(target.name, login.SIGNED_IN)
        return login.Ended(end, f"{target.name}: refused" if end == login.FAILED else "")

    async def after(self, targets) -> dict[str, str]:
        self.calls.append((self.name, "after", tuple(each.name for each in targets), 0.0, 0.0))
        if self.late == "all":
            raise RuntimeError("its work after broke")
        if self.late == "abandon":
            raise attached.Abandoned(signal.SIGINT)
        return {each.key: f"{each.name}: {LATE}" for each in targets if each.name in self.late}


def _queued(job, providers, names=("a", "b", "c"), *, answers=True, in_deploy=False, report=False) -> login.Queue:
    run = SimpleNamespace(job=job, cancelled=threading.Event(), emit=job.emit)

    async def ready():
        return None

    queue = login.Queue(run, SimpleNamespace(ready=ready), tuple(providers), not report, answers, in_deploy)
    made = [login.Target(name, f"id-{name}", SimpleNamespace(), run, "", SimpleNamespace(name=name)) for name in names]
    asyncio.run(queue.report(made) if report else queue.sign_in(made))
    return queue


def _calls(calls, what=None) -> list[tuple]:
    return [call[:3] for call in calls if what is None or call[1] == what]


def _steps(heard, machine) -> list[tuple[str, str]]:
    return [
        (event.text, str(event.data["outcome"]))
        for event in heard
        if event.kind == "step" and event.machine == machine and "outcome" in event.data
    ]


def test_a_login_declares_only_the_sign_ins_it_asks() -> None:
    # Card C60: login --only <provider> declares that sign-in alone, so the two it never asks are never drawn to come.
    assert login.declared(None) is login.DECLARED
    signing_in, finish = login.DECLARED.stages
    for only in login.ORDER:
        asked, then = login.declared(only).stages
        assert [each.key for each in asked.steps] == [only] and then == finish
        assert (asked.key, asked.label, asked.each_machine) == (
            signing_in.key,
            signing_in.label,
            signing_in.each_machine,
        )
    assert [each.key for each in signing_in.steps] == list(login.ORDER)


def test_each_machine_in_turn_each_sign_in_in_order_then_the_work_after_once_the_last_prompt_is_answered(job) -> None:
    calls: list[tuple] = []
    _queued(job, [Stood("claude", calls), Stood("github", calls)])
    turns = [(name, what, vm) for vm in "abc" for name in ("claude", "github") for what in ("state", "attend")]
    assert _calls(calls) == [*turns, ("claude", "after", ("a", "b", "c")), ("github", "after", ("a", "b", "c"))]


def test_no_two_attend_calls_of_one_run_overlap_in_time(job) -> None:
    calls: list[tuple] = []
    _queued(job, [Stood("claude", calls, hold=0.05), Stood("github", calls, hold=0.05)], names=("a", "b", "c", "d"))
    attends = sorted(call[3:] for call in calls if call[1] == "attend")
    assert len(attends) == 8
    assert all(ended <= began for (_, ended), (began, _) in zip(attends, attends[1:], strict=False)), attends


def test_a_failed_sign_in_in_the_middle_is_raised_once_every_machine_had_its_own_and_never_inside_deploy(
    job, heard
) -> None:
    calls: list[tuple] = []
    ran = _queued(job, [Stood("claude", calls, ends={"b": login.FAILED})])
    assert _calls(calls, "attend") == [("claude", "attend", vm) for vm in "abc"]
    assert _calls(calls, "after") == [("claude", "after", ("a", "c"))]
    assert ran.raised() == {"id-b": ["b: refused"]}
    assert _steps(heard, "id-b") == [("claude", "failed")] and _steps(heard, "id-c") == [("claude", "done")]
    assert _queued(job, [Stood("claude", [], ends={"b": login.FAILED})], in_deploy=True).raised() == {}


def test_a_sign_in_that_breaks_is_said_with_the_line_that_signs_it_in_later_and_the_queue_goes_on(job, heard) -> None:
    calls: list[tuple] = []
    ran = _queued(job, [Stood("claude", calls, broke=("b",))])
    said = "b: the claude sign-in failed: it broke. aw login b --only claude signs it in later."
    assert ran.raised() == {"id-b": [said]}
    assert [event.text for event in heard if event.kind == "report" and event.machine == "id-b"][-1] == said
    nexts = [event.text for event in heard if event.kind == "next" and event.machine == "id-b"]
    assert nexts[-1] == "aw login b --only claude"
    assert _calls(calls, "after") == [("claude", "after", ("a", "c"))]


def test_the_work_after_a_sign_in_runs_after_the_last_prompt_and_its_failure_is_raised_inside_deploy_too(
    job, heard
) -> None:
    calls: list[tuple] = []
    ran = _queued(job, [Stood("claude", calls, late=("a",), ends={"b": login.FAILED})], in_deploy=True)
    assert [call[1] for call in calls][-1] == "after"
    assert ran.raised() == {"id-a": [f"a: {LATE}"]}
    assert _queued(job, [Stood("claude", [], late=("a",), ends={"b": login.FAILED})]).raised() == {
        "id-a": [f"a: {LATE}"],
        "id-b": ["b: refused"],
    }
    both = [Stood("claude", [], ends={"a": login.FAILED}), Stood("github", [], late=("a",))]
    assert _queued(job, both, names=("a",), in_deploy=True).raised() == {"id-a": [f"a: {LATE}"]}
    raising = _queued(job, [Stood("claude", [], late="all")], names=("a", "b"), in_deploy=True).raised()
    broke = "the work after the claude sign-in failed: its work after broke."
    assert raising == {f"id-{n}": [f"{n}: {broke} aw deploy {n} --only configure does it again."] for n in "ab"}
    assert [event.text for event in heard if event.kind == "next" and event.machine == "id-b"][-1] == (
        "aw deploy b --only configure"
    )


def test_the_work_after_s_catches_take_exception_alone_so_a_ctrl_c_raised_from_one_leaves_the_queue(
    job, monkeypatch
) -> None:
    with pytest.raises(attached.Abandoned):
        _queued(job, [Stood("claude", [], late="abandon")], names=("a",))

    async def abandoned(ctx, steps):
        raise attached.Abandoned(signal.SIGINT)

    monkeypatch.setattr(step, "run_steps", abandoned)
    run = SimpleNamespace(job=job, cancelled=threading.Event(), emit=job.emit)
    a = login.Target("a", "id-a", SimpleNamespace(job=job), run, "", SimpleNamespace(name="a"))
    with pytest.raises(attached.Abandoned):
        asyncio.run(signin_claude.Claude(None, None).after([a]))


def test_a_skip_is_kept_for_that_machine_alone_and_a_later_sign_in_decides_from_it(job) -> None:
    calls: list[tuple] = []
    after_claude = Stood("github", calls, wants=lambda facts: facts.ended.get("claude") == login.SIGNED_IN)
    ran = _queued(job, [Stood("claude", calls, ends={"a": login.SKIPPED}), after_claude], names=("a", "b"))
    assert _calls(calls, "attend") == [("claude", "attend", "a"), ("claude", "attend", "b"), ("github", "attend", "b")]
    assert ran.facts["id-a"].ended == {"claude": login.SKIPPED, "github": login.NOT_WANTED}
    assert ran.facts["id-b"].ended == {"claude": login.SIGNED_IN, "github": login.SIGNED_IN}
    assert ran.raised() == {}


def test_with_nobody_to_answer_nothing_is_attended_and_each_state_s_line_is_kept(job, heard) -> None:
    calls: list[tuple] = []
    ran = _queued(job, [Stood("claude", calls)], answers=False)
    assert _calls(calls, "attend") == [] and _calls(calls, "after") == [] and ran.raised() == {}
    assert _steps(heard, "id-a") == [("claude", "skipped")]
    assert [event.text for event in heard if event.kind == "next" and event.machine == "id-a"] == [
        "aw login a --only claude"
    ]


def test_a_stop_at_a_prompt_ends_the_queue_and_runs_no_work_after_it(job, heard) -> None:
    calls: list[tuple] = []
    ran = _queued(job, [Stood("claude", calls, stop="b"), Stood("github", calls)])
    assert _calls(calls) == [
        ("claude", "state", "a"),
        ("claude", "attend", "a"),
        ("github", "state", "a"),
        ("github", "attend", "a"),
        ("claude", "state", "b"),
    ]
    assert ran.facts["id-b"].ended == {"claude": login.STOPPED} and "id-c" not in ran.facts
    found = [SimpleNamespace(identity=f"id-{name}") for name in "abc"]
    assert login._ends(ran.run, found, ran.raised(), True, ran.facts) == 130
    ends = {event.machine: (event.data["outcome"], event.text) for event in heard if event.kind == "end"}
    assert ends == {
        "id-a": ("succeeded", ""),
        "id-b": ("cancelled", login.STOPPED_AT),
        "id-c": ("cancelled", login.NOT_BEGUN),
    }


def test_a_report_reads_every_machine_at_once_and_attends_none(job) -> None:
    calls: list[tuple] = []
    ran = _queued(job, [Stood("claude", calls, hold=0.2)], names=("a", "b", "c", "d"), report=True)
    reads = [call[3:] for call in calls if call[1] == "state"]
    assert len(reads) == 4 and max(began for began, _ in reads) < min(ended for _, ended in reads)
    assert _calls(calls, "attend") == [] and _calls(calls, "after") == [] and ran.raised() == {}
    unread = _queued(job, [Stood("claude", [], unread=("b",))], names=("a", "b"), report=True).raised()
    said = "b: aw could not read how it is signed in to claude: its read broke. aw login --only claude reads it again."
    assert unread == {"id-b": [said]}


def test_reach_fails_a_running_machine_with_no_address_alone_and_stops_on_a_route_that_cannot_be_used(
    job, heard
) -> None:
    run = SimpleNamespace(job=job, cancelled=threading.Event(), emit=job.emit)
    host = SimpleNamespace(host_flag="", environ={})
    asked: list[list[str]] = []

    async def ready():
        return None

    async def unusable(found):
        asked.append([each.name for each in found])
        raise routes.Unusable("the route cannot be used")

    route = SimpleNamespace(ready=ready, targets=unusable)
    a = fleet.Target("vm", "a", "id-a", "pve", "pve", 9001, "dev", "", None, True)
    b = dataclasses.replace(a, name="b", identity="id-b", vmid=9002, address="203.0.113.20")
    with pytest.raises(routes.Unusable):
        asyncio.run(login.reach(run, host, route, [a, b], "claude", "claude"))
    assert asked == [["b"]]
    reached, failed = asyncio.run(login.reach(run, host, route, [a], "claude", "claude"))
    said = (
        "a is running and reported no address, so there is nothing to connect to: aw status shows the fleet; wait for"
        " its guest agent, then aw login a --only claude signs it in."
    )
    assert (reached, failed) == ([], {"id-a": said})
    assert [event.text for event in heard if event.kind == "next" and event.machine == "id-a"][-1] == (
        "aw login a --only claude"
    )
    assert asyncio.run(login._report(run, host, route, [a], "claude")) == {"id-a": [said]}


def test_a_bare_login_says_a_member_with_no_name_or_whose_state_was_not_read_as_it_is_and_passes_it(
    job, heard, monkeypatch
) -> None:
    """Review 244, 2 and 3: a member with no name said by its target.said and passed, the printer never asked for a
    line with no name; one whose state or configuration was not read said by that sentence, never "stopped", passed in
    the report and failed, with the line that tries it again, where it was named; a stopped one named, with `aw deploy
    <name> --start`, a line rule deploy.10 takes (G10's finding)."""
    run = SimpleNamespace(job=job, cancelled=threading.Event(), emit=job.emit)
    host = SimpleNamespace(host_flag="", environ={})
    route = SimpleNamespace(ready=_ready)
    dark = "whether dark runs could not be read (Proxmox answered 500: refused)"
    hidden = "the token may not read the configuration of hidden (VMID 9015), a member of the pool: it is never changed"
    nameless = fleet.Target("vm", "", "", "pve", "pve", 9016, "dev", "", None, True, digest="d")
    found = [
        nameless,
        dataclasses.replace(nameless, vmid=9018, running=False),
        dataclasses.replace(nameless, name="dark", identity="id-dark", running=False, state_unread=dark),
        dataclasses.replace(nameless, name="hidden", identity="id-hidden", running=False, unread=hidden, digest=""),
        dataclasses.replace(nameless, name="off", identity="id-off", running=False),
    ]

    async def settle(run, host, *, vms=True):
        return route

    monkeypatch.setattr(fleet, "requested", lambda host, names, change: SimpleNamespace(said=(), targets=found))
    monkeypatch.setattr(routes, "settle", settle)
    monkeypatch.setattr(login, "providers", lambda only, host, route: (Stood("claude", []),))
    assert asyncio.run(login.signed_in(run, host, login.Asked((), None, False, (), True, False))) == 0
    assert [event.text for event in heard if event.kind == "report"] == [
        "the VM with no name (VMID 9018) is stopped, so its sign-ins were not read.",
        f"The sign-ins of dark were not read: {dark}.",
        f"The sign-ins of hidden were not read: {hidden}.",
        "off is stopped, so its sign-ins were not read.",
        "the VM with no name (VMID 9016) was not reached, since a machine is reached by its name.",
    ]
    reached, failed = asyncio.run(login.reach(run, host, route, [found[2], found[4]], "claude", "claude"))
    said = f"dark was not signed in: {dark}; aw login dark --only claude tries it again."
    stopped = (
        "off is stopped, so it was not signed in: aw deploy off --start starts it and configures it, then aw login off"
        " --only claude signs it in."
    )
    assert (reached, failed) == ([], {"id-dark": said, "id-off": stopped})


async def _ready():
    return None


def test_a_login_the_machine_answered_and_let_no_key_in_is_said_in_the_product_s_words(job, heard) -> None:
    """Card B19's E: a refused key and an agent that never signed are each said in the reach's own sentence, never
    OpenSSH's words."""
    run = SimpleNamespace(job=job, cancelled=threading.Event(), emit=job.emit)
    host = SimpleNamespace(host_flag="", environ={})
    a = fleet.Target("vm", "a", "id-a", "pve", "pve", 9001, "dev", "203.0.113.20", None, True)
    for why in ("dev@203.0.113.20: Permission denied (publickey).", route.UNSIGNED.format(seconds=45)):

        async def targets(found):
            return [SimpleNamespace()]

        async def ensure(reached, why=why):
            return connections.Master(False, False, why)

        reaching = SimpleNamespace(ready=_ready, targets=targets, ensure=ensure)
        reached, failed = asyncio.run(login.reach(run, host, reaching, [a], "claude", "claude"))
        told = runner.ended_at_once("a", "203.0.113.20", why)
        assert told and failed == {"id-a": f"a was not signed in: {told}. aw login a --only claude signs it in later."}
        assert reached == [] and "Permission denied" not in failed["id-a"], failed


def test_a_machine_opted_in_to_aw_auto_is_reached_as_it_too_and_its_acts_as_root_go_as_it(job, monkeypatch) -> None:
    """Card L55 (the coordinator's Note from L20d): on a machine machines.yml opts in, login reaches aw-auto beside the
    person's account, and its acts as root (Tailscale's sign-in among them, layer 2's root) go as aw-auto, never
    through the person's sudo; a machine that does not opt in keeps its own; aw-auto letting in no key fails the
    machine, said as aw-auto's with the deploy that makes it (review 682's M2)."""
    run = SimpleNamespace(job=job, cancelled=threading.Event(), emit=job.emit)
    host = SimpleNamespace(host_flag="", environ={}, password=None)
    a = fleet.Target("vm", "a", "id-a", "pve", "pve", 9001, "dev", "203.0.113.20", None, True)
    opted = dataclasses.replace(a, name="b", identity="id-b", automation="aw-auto")
    asked: list[str] = []

    async def targets(found):
        at = {"control_dir": Path("/x"), "known_hosts": Path("/k")}
        made = [dict(address=each.address, account=each.user, **at) for each in found]
        return [
            runner.Target(identity=runner.listed_identity(each.name), **one)
            for each, one in zip(found, made, strict=True)
        ]

    async def ensure(reached):
        asked.append(reached.account)
        shut = reached.account == "aw-auto" and reached.identity == runner.listed_identity("c")
        return connections.Master(False, False, "Permission denied (publickey).") if shut else None

    async def answered(*_):
        return runner.Done(0, (), "")

    monkeypatch.setattr(runner, "run", answered)
    monkeypatch.setattr(login, "settings_of", lambda *_: {})
    reaching = SimpleNamespace(ready=_ready, targets=targets, ensure=ensure)
    reached, failed = asyncio.run(login.reach(run, host, reaching, [a, opted], "tailscale", "tailscale"))
    assert failed == {} and [(each[1].account, getattr(each[2], "account", None)) for each in reached] == [
        ("dev", None),
        ("dev", "aw-auto"),
    ]
    made = login.targets(run, host, reached, False)  # type: ignore[arg-type]
    assert [each.ctx.root for each in made] == [None, reached[1][2]]
    shut = dataclasses.replace(opted, name="c", identity="id-c")
    reached, failed = asyncio.run(login.reach(run, host, reaching, [shut], "tailscale", "tailscale"))
    assert reached == [] and list(failed) == ["id-c"] and asked[-2:] == ["dev", "aw-auto"]
    told = failed["id-c"]
    assert told.startswith("c was not signed in: aw-auto, the account machines.yml opts it into, answered and let")
    assert "though dev did: aw deploy c makes aw-auto with the keys" in told and "add your key" not in told


def _reaching(monkeypatch, provider) -> None:
    """login's queue with provider alone, every machine reached."""

    async def reach(run, host, route, found, only, matter):
        return [(each, None) for each in found], {}

    monkeypatch.setattr(login, "reach", reach)
    monkeypatch.setattr(login, "providers", lambda only, host, route: (provider,))

    def targets(run, host, reached, attended, agent):
        run.agent = agent
        return [login.Target(each.name, each.identity, SimpleNamespace(), run, "", each) for each, _ in reached]

    monkeypatch.setattr(login, "targets", targets)


def _signing_in(monkeypatch, job, provider, names, *, refused=(), agent=False):
    """login.signed_in's run of names with provider (_reaching), each of refused stood back from: the run and the
    coroutine; claims.this's thread kept in the run's this."""
    run = SimpleNamespace(job=job, cancelled=threading.Event(), emit=job.emit, this=[])
    found = [SimpleNamespace(name=name, identity=f"id-{name}", record=None, kind="vm") for name in names]
    host = SimpleNamespace(host_flag="", values={"machine_claims": SimpleNamespace(value="refuse")})

    async def settle(run, host, *, vms=True):
        return SimpleNamespace(ready=_ready)

    def stand_back(name, now, mine, rule, take_over, line):
        if name in refused:
            raise claims.Claimed(SimpleNamespace(said=lambda: "another computer's run is on it"))
        return f"{name}: another computer's run was on it"

    monkeypatch.setattr(fleet, "requested", lambda host, names, change: SimpleNamespace(said=(), targets=found))
    monkeypatch.setattr(routes, "settle", settle)
    monkeypatch.setattr(claims, "this", lambda job: run.this.append(threading.get_ident()))
    monkeypatch.setattr(claims, "stand_back", stand_back)
    _reaching(monkeypatch, provider)
    asked = login.Asked(tuple(names), None, False, (), True, False, agent=agent)
    return run, login.signed_in(run, host, asked)


def _ends_heard(heard) -> dict[str, tuple[str, str]]:
    return {event.machine: (event.data["outcome"], event.text) for event in heard if event.kind == "end"}


def test_a_machine_whose_turn_ended_before_a_stop_ends_as_it_did_whether_the_body_returns_or_is_cancelled(
    job, heard, monkeypatch
) -> None:
    ended = {
        "id-a": ("succeeded", ""),
        "id-b": ("failed", "b: refused"),
        "id-c": ("cancelled", login.STOPPED_AT),
        "id-d": ("cancelled", login.NOT_BEGUN),
    }
    returns = Stood("claude", [], ends={"b": login.FAILED}, stop="c")
    run, returning = _signing_in(monkeypatch, job, returns, "abcd", agent=True)
    assert asyncio.run(returning) == 130
    # test: card L13, a login an agent asked reads each machine's settings as its run's (configure.withheld)
    assert run.agent is True
    assert _ends_heard(heard) == ended
    heard.clear()
    cancelled = Stood("claude", [], ends={"b": login.FAILED}, stop="c", cancels=True)
    _, cancelling = _signing_in(monkeypatch, job, cancelled, "abcd")
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(cancelling)
    assert _ends_heard(heard) == ended


def test_the_stand_back_is_said_on_the_loop_s_thread_and_this_computer_s_line_read_off_it(
    job, heard, monkeypatch
) -> None:
    threads: list[int] = []
    job.listen(lambda event: threads.append(threading.get_ident()))
    run, signing = _signing_in(monkeypatch, job, Stood("claude", []), "ab", refused=("b",))
    assert asyncio.run(signing) == 2
    loop = threading.get_ident()
    assert len(run.this) == 1 and run.this[0] != loop
    vm = [event.text for event in heard if event.kind == "report" and "another computer's run" in event.text]
    assert vm[0] == "a: another computer's run was on it" and len(vm) == 2, vm
    assert set(threads) == {loop}
    assert _ends_heard(heard)["id-b"][0] == "failed"


def test_deploy_s_queue_reaches_and_signs_in_as_login_s_and_raises_no_failed_sign_in(job, monkeypatch) -> None:
    _reaching(monkeypatch, Stood("claude", [], ends={"b": login.FAILED}))
    run = SimpleNamespace(job=job, cancelled=threading.Event(), emit=job.emit)
    route = SimpleNamespace(ready=_ready)
    found = [SimpleNamespace(name=name, identity=f"id-{name}") for name in "ab"]
    ran = asyncio.run(login.queue(run, SimpleNamespace(), route, found, None, answers=True, in_deploy=True))
    assert {key: facts.ended for key, facts in ran.facts.items()} == {
        "id-a": {"claude": login.SIGNED_IN},
        "id-b": {"claude": login.FAILED},
    }
    assert ran.raised() == {} and ran.failed == {"id-b": ["b: refused"]}


def test_the_providers_are_today_s_order_of_those_built_or_only_s_one_given_the_run_s_host_and_route() -> None:
    host, route = SimpleNamespace(name="pve"), SimpleNamespace(name="direct")
    built = login.providers(None, host=host, route=route)
    assert [each.name for each in built] == ["claude", "github", "tailscale"]
    assert all((each.host, each.route) == (host, route) for each in built)
    for only in ("claude", "github", "tailscale"):
        assert [each.name for each in login.providers(only, host=None, route=None)] == [only]
    assert list(login.ORDER) == ["claude", "github", "tailscale"]


def test_the_agents_tool_refuses_take_over_which_is_the_person_s_at_a_terminal() -> None:
    assert _refusal("login", {"take_over": True}).endswith(printer.said(words.TAKE_OVER_PAST_REFUSED))


def test_deploy_s_configure_never_prompts_since_it_reaches_no_sign_in() -> None:
    tree = ast.parse(Path(configure.__file__).read_text())
    imported = {node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    named = {alias.name for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) for alias in node.names}
    assert not {"login", "signin_claude", "signin"} & named and not any("signin" in each for each in imported)


def _native(made: Machine) -> None:
    """made's Claude Code where the native install puts it, its own claude."""
    folder = made.home / ".local" / "bin"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "claude").symlink_to(made.bin / "claude")


def _signed_in(made: Machine) -> None:
    (made.home / ".claude" / ".credentials.json").write_text('{"claudeAiOauth": {"accessToken": "never-read"}}')


@pytest.fixture
def stood(tmp_path: Path, engine_guard) -> dict[str, Machine]:
    """Four stand-in machines, keys filed, reached through the stand-in ssh first on the test's PATH: one without
    Claude Code, one signed out, one signed in, and one signed out whose settings give an API key."""
    root = tmp_path / "machines"
    made = {name: machine(root, name) for name in ("bare", "out", "in", "keyed")}
    for name, each in made.items():
        filed(each)
        if name != "bare":
            _native(each)
    _signed_in(made["in"])
    engine_guard.first_on_path(ssh_stand_in(root, made.values()))
    return made


def _target(job, made: Machine, **settings: object) -> login.Target:
    run = SimpleNamespace(job=job, cancelled=threading.Event(), emit=job.emit)
    given = {"claude_code_remote_control": True, "vm_name": made.name, "host_flag": "", **settings}
    ctx = step.Context(job, target(made), made.identity, given, dict(os.environ), run.cancelled)
    return login.Target(made.name, made.identity, ctx, run, "", SimpleNamespace(name=made.name))


def test_claude_s_state_is_read_on_the_machine_and_a_sign_in_wanted_only_where_it_is_signed_out(job, stood) -> None:
    claude = signin_claude.Claude()

    def read(name: str, **settings: object) -> login.State:
        return asyncio.run(claude.state(_target(job, stood[name], **settings)))

    bare, out, signed = read("bare"), read("out"), read("in")
    keyed = read("keyed", **{claude_settings.SECRET: Secret("sk-ant-never-sent")})
    assert bare == login.State(
        False,
        "bare: Claude Code is not installed: aw deploy bare --tags claude_code installs it, and aw login bare --only"
        " claude then signs it in.",
        "aw deploy bare --tags claude_code",
    )
    assert out == login.State(True, "out: Claude Code is not signed in.", "aw login out --only claude")
    assert signed == login.State(False, "in: Claude Code is signed in as dev@example.com (claude.ai, max plan).")
    assert keyed == login.State(False, signin_claude.BY_KEY.format(name="keyed"))
    off = read("in", claude_code_remote_control=False)
    assert off.said.endswith("Remote Control is off there on purpose.") and not off.wanted
    assert _logins(stood["out"]) == []


def test_claude_s_work_after_is_remote_control_s_step_on_each_machine_signed_in_and_a_failure_said(
    job, heard, stood, monkeypatch
) -> None:
    ran: list[str] = []

    class Step:
        name, part = "remote-control", "claude_code"

        async def probe(self, ctx: step.Context) -> object:
            if ctx.target.identity == stood["in"].identity:
                raise step.Failed("its unit did not start")
            if ctx.target.identity == stood["keyed"].identity:
                raise RuntimeError("its step broke")
            await asyncio.sleep(0.2)
            ran.append(ctx.machine)
            return None

        async def apply(self, ctx: step.Context, state: object) -> bool:
            return False

        def difference(self, state: object) -> None:
            return None

    monkeypatch.setattr(signin_claude, "steps", lambda: (Step(),))
    targets = [_target(job, stood[name]) for name in ("out", "in", "keyed")]
    failed = asyncio.run(signin_claude.Claude().after(targets))
    sentence = (
        "in is signed in to Claude, but starting Remote Control failed: its unit did not start. aw deploy in --tags"
        " claude_code starts it."
    )
    broke = (
        "keyed is signed in to Claude, but starting Remote Control failed: its step broke. aw deploy keyed --tags"
        " claude_code starts it."
    )
    assert ran == [stood["out"].identity]
    assert failed == {stood["in"].identity: sentence, stood["keyed"].identity: broke}
    assert [(e.text, e.data) for e in heard if e.kind == "next" and e.machine == stood["in"].identity] == [
        ("aw deploy in --tags claude_code", {"matter": "remote_control"})
    ]


@pytest.fixture
def made(home, tmp_path) -> Iterator[Made]:
    """A whole fleet against the fake, as test_aw_configure.py's."""
    # aw init per test, no worker_fleet (card A49): four tests make a fleet here; a worker's template is an init too
    yield from _making(home, tmp_path, proxmox_pki(tmp_path / "pki", key_usage=True), True, None)


OFF = ("--set", "login_desktop=false", "--set", "claude_code_remote_control=false")


def _typing(codes: int):
    """An act that types a code at each of the first codes prompts the run shows."""
    typed = {"count": 0, "at": 0}

    def act(chunk: bytes, output: bytes, master: int, process) -> None:
        if typed["count"] < codes and b"Code:" in output[typed["at"] :]:
            typed["count"], typed["at"] = typed["count"] + 1, len(output)
            os.write(master, b"g12-code#state\n")

    return act, typed


def _said(output: bytes) -> str:
    return " ".join(CSI.sub("", output.decode(errors="replace")).split())


def _logins(made: Machine) -> list[str]:
    """The stand-in claude's calls on made that began a sign-in."""
    log = made.home / ".claude" / "fake" / "calls.log"
    return [line for line in _lines(log) if line.startswith("auth login")]


def test_aw_login_two_names_only_claude_walks_two_stand_in_machines_through_the_sign_in_each(made) -> None:
    """The card's done line, `aw login alpha beta --only claude`, under the names the fake leaves free: its alpha is a
    VM outside the pool."""
    vms = _provisioned(made, "delta", "echo")
    for _, each in vms.values():
        _native(each)
    folder = made.root / SSH_FOLDER
    reported = run_aw("login", *OFF, home=made.home, first_on_path=(folder,), timeout=180)
    _ok(reported)
    said = " ".join((reported.stdout + reported.stderr).split())
    assert "DELTA Claude Code is not signed in." in said and "ECHO Claude Code is not signed in." in said, said
    assert all(_logins(each) == [] for _, each in vms.values())
    act, typed = _typing(2)
    asked = ("login", "delta", "echo", "--only", "claude", *OFF)
    rc, output = aw_at_a_terminal(*asked, home=made.home, first_on_path=(folder,), act=act, size=WINDOW, timeout=240)
    shown = _said(output)
    assert rc == 0 and typed["count"] == 2, shown
    assert shown.index("delta Claude Code is signed in.") < shown.index("echo Claude Code is signed in."), shown
    assert "g12-code" not in shown
    stored = [each.home / ".claude" / ".credentials.json" for _, each in (vms["delta"], vms["echo"])]
    assert stored[0].stat().st_mtime_ns <= stored[1].stat().st_mtime_ns
    assert all(len(_logins(each)) == 1 for _, each in vms.values())


def test_a_machine_whose_ssh_exits_255_among_them_is_said_and_failed_at_the_end_the_other_signed_in(made) -> None:
    vms = _provisioned(made, "delta", "echo")
    (_, near), (_, far) = vms["delta"], vms["echo"]
    _native(near)
    ssh_stand_in(made.root, [near])
    act, typed = _typing(1)
    asked, folder = ("login", "echo", "delta", "--only", "claude", *OFF), made.root / SSH_FOLDER
    rc, output = aw_at_a_terminal(*asked, home=made.home, first_on_path=(folder,), act=act, size=WINDOW, timeout=240)
    shown = _said(output)
    assert rc == 2 and typed["count"] == 1, shown
    unreached = r"echo could not be reached, so it was not signed in: .* aw login echo --only claude"
    assert re.search(unreached, shown), shown
    assert "delta Claude Code is signed in." in shown and _logins(far) == [], shown


def test_a_machine_the_route_refuses_is_failed_alone_and_the_other_read_and_signed_in(made) -> None:
    """Review 234, finding 1: echo's own vm_ssh_options name an option only the product sets, so the route refuses
    echo alone; the report reads delta and the queue signs it in, each run failing echo (exit 2)."""
    vms = _provisioned(made, "delta", "echo")
    _native(vms["delta"][1])
    _set("vm_ssh_options", {"UserKnownHostsFile": "/dev/null"}, machine_name="echo")
    folder = made.root / SSH_FOLDER
    reported = run_aw("login", *OFF, home=made.home, first_on_path=(folder,), timeout=180)
    said = " ".join((reported.stdout + reported.stderr).split())
    assert reported.returncode == 2 and "DELTA Claude Code is not signed in." in said, said
    assert "echo could not be reached" in said and "UserKnownHostsFile" in said, said
    act, typed = _typing(1)
    asked = ("login", "delta", "echo", "--only", "claude", *OFF)
    rc, output = aw_at_a_terminal(*asked, home=made.home, first_on_path=(folder,), act=act, size=WINDOW, timeout=240)
    shown = _said(output)
    assert rc == 2 and typed["count"] == 1 and "delta Claude Code is signed in." in shown, shown
    assert "echo could not be reached, so it was not signed in" in shown and _logins(vms["echo"][1]) == [], shown


def test_a_ctrl_c_at_the_first_machine_s_prompt_ends_the_run_130_and_the_next_sign_in_never_starts(made) -> None:
    """Review 234, finding 2: one Ctrl-C at delta's Code: prompt ends the run (130), echo's sign-in never started and
    delta's claude ended."""
    vms = _provisioned(made, "delta", "echo")
    for _, each in vms.values():
        _native(each)
    typed = {"count": 0}

    def act(chunk: bytes, output: bytes, master: int, process) -> None:
        if not typed["count"] and b"Code:" in output:
            typed["count"] = 1
            os.write(master, b"\x03")

    asked, folder = ("login", "delta", "echo", "--only", "claude", *OFF), made.root / SSH_FOLDER
    rc, output = aw_at_a_terminal(*asked, home=made.home, first_on_path=(folder,), act=act, size=WINDOW, timeout=240)
    shown = _said(output)
    assert rc == 130 and typed["count"] == 1, shown
    assert len(_logins(vms["delta"][1])) == 1 and _logins(vms["echo"][1]) == [], shown
    _until(lambda: left(vms["delta"][1]) == [], "delta's claude ended", timeout=20)
