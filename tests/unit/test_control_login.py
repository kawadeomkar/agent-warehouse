"""aw login at a controller's client, lib/claude_vm/control/client/login.py (docs/architecture/engine/11-control.md
§16.11, card L21e).

Each VM named is signed in to Claude in turn through the controller's attempts: started, its job followed, read, the
code typed hidden here sent only as the complete's argument, and read again; a refusal or a refused code fails that VM
alone and the next goes on; Enter alone cancels its attempt and skips it; a Ctrl-C at the code cancels the attempt and
stops the run; an agent's device says the link and asks no code. Tailscale's web login follows each VM's (card L21m) and
GitHub's token is given to them all last (card L21l), --only taking any one of the three; no name but with --only
github, which signs the controller itself in (card L8), or an option a client does not take, is refused unasked.
Review 652's round: a cancel that misses said, a Ctrl-C during a job stopping the run, a code of another form asked
again and any other failure cancelling the attempt, NEXT STEPS and the VMs not begun, nothing started with nobody to
ask, a failed job's why and log, an unreachable controller said once, --detach refused, a read before the job's end.
Review 657's round (card L21o): a Ctrl-C anywhere after the start cancels the attempt, a start's or complete's job let
end first and a cancel's never asked to stop; the attempt read after a cancel and its state said; one connection that
fails later is that VM's; a Ctrl-C then a lost follow stops the run; a job's line only where the attempt says nothing.
"""

from __future__ import annotations

import hashlib
import io
import os
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest

from claude_vm.control import names
from claude_vm.control.client import follow, login, remote, state, transport
from claude_vm.control.job import github, github_check
from claude_vm.guest.signin import claude
from claude_vm.runs import ask
from claude_vm.schema import printer
from claude_vm.schema.words import EXITS, VERBS

CONTROLLER = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
PAGE = "https://claude.ai/oauth/authorize?code=true&client_id=x&state=s"
CODE = "the-code#the-state"
START, COMPLETE, CANCEL = names.START_SIGNIN, names.COMPLETE_SIGNIN, names.CANCEL_SIGNIN
JOIN, CHECK, RENEW = names.START_TAILSCALE, names.CHECK_TAILSCALE, names.RENEW_GITHUB
TOOK = "gh there holds the controller's GitHub token"
OFF = "{name}: Tailscale is off (vpn is not tailscale), so there is nothing to sign in."
USED = {"settings": {}, "stale": {}, "fleet": {"vpn": "tailscale"}}
SETTINGS = login.SETTINGS


def _attempt(machine: str, state_: str, **more: object) -> dict[str, object]:
    shown = {"attempt": machine[0] * 32, "machine": machine, "state": state_, "page": PAGE, "said": "", "again": False}
    return shown | more


class Controller:
    """The controller stood in for every session: each method's answers in turn (an exception raised), each job
    followed ended as jobs gives it (succeeded where unnamed), and every call recorded."""

    def __init__(
        self,
        answers: Mapping[str, list[object]],
        jobs: Mapping[str, str] | None = None,
        interrupts: Mapping[str, int] | None = None,
        events: Mapping[str, list[dict[str, object]]] | None = None,
        losses: Mapping[str, int] | None = None,
        unopened: tuple[int, ...] = (),
    ) -> None:
        self.hello = transport.Hello("3.1.0", 1, frozenset({follow.CANCEL}))
        self.answers = {method: list(each) for method, each in answers.items()}
        self.jobs = dict(jobs or {})
        self.interrupts = dict(interrupts or {})
        self.losses = dict(losses or {})
        self.unopened = unopened
        self.events = {job: list(each) for job, each in (events or {}).items()}
        self.seq = 0
        self.calls: list[tuple[str, dict[str, object]]] = []
        self.following = ""
        self.opened = self.closed = 0
        self.opened_pages: list[str] = []
        self.opens = True

    def send(self, method: str, params: Mapping[str, object]) -> int:
        self.calls.append((method, dict(params)))
        if method == follow.FOLLOW:
            self.following = str(params["id"])
        return len(self.calls)

    def answer(self, ident: int) -> object:
        method = self.calls[ident - 1][0]
        if method == follow.FOLLOW:
            return {}
        if method == follow.CANCEL:
            return {"sent": True}
        if method == SETTINGS and not self.answers.get(method):
            return dict(USED)
        answer = self.answers[method].pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    def call(self, method: str, params: Mapping[str, object]) -> object:
        return self.answer(self.send(method, params))

    def notice(self) -> dict[str, object]:
        if self.interrupts.get(self.following, 0) > 0:
            self.interrupts[self.following] -= 1
            raise KeyboardInterrupt
        if self.losses.get(self.following, 0) > 0:
            self.losses[self.following] -= 1
            raise transport.Lost("the stand-in ended")
        if self.events.get(self.following):
            self.seq += 1
            event = self.events[self.following].pop(0)
            return {"method": follow.EVENT, "params": {"id": self.following, "seq": self.seq, "event": event}}
        ended = self.jobs.get(self.following, "succeeded")
        return {"jsonrpc": "2.0", "method": follow.ENDED, "params": {"id": self.following, "state": ended}}

    def close(self) -> None:
        self.closed += 1

    def end(self) -> None:
        self.closed += 1

    def connect(self, controller: state.Controller, folder: Path) -> Controller:
        self.opened += 1
        if self.opened in self.unopened:
            self.closed += 1
            raise transport.Lost("connection refused")
        return self

    def methods(self) -> list[str]:
        return [method for method, _ in self.calls if method != follow.FOLLOW]


def _joining(
    machine: str, *found: tuple[str, str, Mapping[str, object]], ended: str = "succeeded"
) -> tuple[dict[str, list[object]], dict[str, list[dict[str, object]]], dict[str, str]]:
    """Tailscale's jobs for machine stood in, a start then each check: each one's tailscale event (its state, its words
    and its fields) as answers, events and the jobs' ends, the last ended as ended."""
    answers: dict[str, list[object]] = {JOIN: [], CHECK: []}
    events: dict[str, list[dict[str, object]]] = {}
    for n, (state_, text, data) in enumerate(found, 1):
        kind = JOIN if n == 1 else CHECK
        job = _job(kind, machine, n)
        answers[kind].append(job)
        events[_ident(job)] = [{"kind": "tailscale", "text": text, "data": {"state": state_, **data}}]
    return answers, events, {_ident(job): ended}


def _given(
    n: int, *said: tuple[str, str, Mapping[str, object]]
) -> tuple[dict[str, object], dict[str, list[dict[str, object]]]]:
    """The n-th renewal's job stood in, with its events, each (kind, text, data)."""
    job = _job(RENEW, "github", n)
    return job, {_ident(job): [{"kind": kind, "text": text, "data": dict(data)} for kind, text, data in said]}


def _job(method: str, machine: str, n: int = 1) -> dict[str, object]:
    """The answer to method: a sign-in's names its attempt and its job_id (service/signins.py), any other job's its id
    alone (service/jobs.py's launch)."""
    ident = hashlib.sha256(f"{method} {machine} {n}".encode()).hexdigest()[:16]
    if method in (JOIN, CHECK, RENEW):
        return {"id": ident, "state": "running"}
    return {"attempt": machine[0] * 32, "job_id": ident, "state": "x"}


def _ident(job: Mapping[str, object]) -> str:
    return str(job.get("job_id", job.get("id")))


def _login(
    tmp_path: Path,
    values: Mapping[str, object],
    controller: Controller,
    typed: list[str | None | BaseException] | None = None,
    agent: bool = False,
    answers: bool | None = True,
    detach: bool = False,
    folder: Path | None = None,
) -> tuple[int, str, str, list[str]]:
    out, err, prompts, given = io.StringIO(), io.StringIO(), [], list(typed or [])
    opened = controller.opened_pages

    def read(prompt: str) -> str | None:
        prompts.append(prompt)
        each = given.pop(0)
        if isinstance(each, BaseException):
            raise each
        return each

    where = state.Controller(CONTROLLER, "ctl.example", "laptop1", folder or tmp_path)
    asked = {"connect": controller.connect, "out": out, "err": err, "read": read, "agent": agent, "detach": detach}
    asked["browse"] = lambda page: bool(opened.append(page)) or controller.opens
    status = login.asked(where, tmp_path, values, answers=answers, **asked)
    assert controller.closed >= controller.opened
    return status, out.getvalue(), err.getvalue(), prompts


def test_each_vm_is_signed_in_in_turn_its_code_sent_only_to_the_complete_and_a_refusal_fails_that_vm_alone(
    tmp_path: Path,
) -> None:
    taken = transport.Answered("signin.taken", "an attempt to sign this machine in is under way", {})
    again = _attempt("alpha", "waiting", again=True, said="paste the whole code")
    alpha, alpha_said, _ = _joining("alpha", ("none", OFF.format(name="alpha"), {}))
    beta, beta_said, _ = _joining("beta", ("none", OFF.format(name="beta"), {}))
    renewal, renewal_said = _given(1, *(("github.delivered", TOOK, {"outcome": "took", "name": n}) for n in "ab"))
    reads = [_attempt("alpha", "waiting"), again, _attempt("alpha", "signed_in")]
    refused = _job(COMPLETE, "alpha")
    controller = Controller(
        {START: [_job(START, "alpha"), taken], COMPLETE: [refused, _job(COMPLETE, "alpha", 2)]}
        | {"signin.read": reads, JOIN: [alpha[JOIN][0], beta[JOIN][0]], RENEW: [renewal]},
        jobs={_ident(refused): "failed"},
        events={**alpha_said, **beta_said, **renewal_said},
    )
    got, out, err, prompts = _login(tmp_path, {"names": ["alpha", "beta"]}, controller, ["  part  ", CODE])
    assert got == EXITS["failed"] and prompts == [login.CODE_PROMPT] * 2
    after = [SETTINGS, START, "signin.read", COMPLETE, "signin.read", COMPLETE, "signin.read", JOIN, START, JOIN, RENEW]
    assert controller.methods() == after and controller.opened_pages == []
    assert [params for method, params in controller.calls if method == RENEW][0]["names"] == "alpha,beta"
    assert f"a: {TOOK}" in out and f"b: {TOOK}" in out
    assert OFF.format(name="alpha") in out and OFF.format(name="beta") in out
    sent = [params for method, params in controller.calls if method == COMPLETE]
    assert [params["code"] for params in sent] == ["part", CODE]
    assert all(CODE not in str(params) for method, params in controller.calls if method != COMPLETE)
    assert CODE not in out + err
    lines = out.splitlines()
    assert "not built" not in out
    assert lines[0] == claude.PASTE.format(name="alpha", page=PAGE, opens="")
    assert claude.AGAIN.format(name="alpha", said="paste the whole code") in lines
    assert claude.SIGNED.format(name="alpha") in lines and lines.count(lines[0]) == 1
    assert err == "error: the controller refused aw login beta: an attempt to sign this machine in is under way\n"
    assert out.rstrip().endswith("aw login beta --only claude")


def test_enter_alone_cancels_the_attempt_and_skips_the_vm_and_a_refused_code_fails_it_in_claude_s_words(
    tmp_path: Path,
) -> None:
    refused = _attempt("beta", "failed", said="Couldn't log in: That code wasn't accepted")
    reads = [_attempt("beta", "waiting"), refused, _attempt("alpha", "waiting")]
    controller = Controller(
        {START: [_job(START, "beta"), _job(START, "alpha")], CANCEL: [_job(CANCEL, "alpha")]}
        | {COMPLETE: [_job(COMPLETE, "beta")], "signin.read": reads},
        jobs={_ident(_job(COMPLETE, "beta")): "failed"},
    )
    got, out, err, _ = _login(tmp_path, {"names": ["beta", "alpha"], "only": "claude"}, controller, [CODE, None])
    assert got == EXITS["failed"] and "not built yet" not in out
    assert controller.methods() == [START, "signin.read", COMPLETE, "signin.read", START, "signin.read", CANCEL]
    assert "alpha: no code was entered" in out
    assert err == "beta: Couldn't log in: That code wasn't accepted. aw login beta --only claude signs it in later.\n"
    assert "aw login alpha --only claude" in out and "aw login beta --only claude" in out


def test_a_ctrl_c_at_the_code_cancels_the_attempt_and_stops_the_run_and_an_agent_is_asked_no_code(
    tmp_path: Path,
) -> None:
    controller = Controller(
        {START: [_job(START, "alpha")], CANCEL: [_job(CANCEL, "alpha")], "signin.read": [_attempt("alpha", "waiting")]}
    )
    got, out, err, _ = _login(tmp_path, {"names": ["alpha", "beta"]}, controller, [KeyboardInterrupt()])
    assert got == EXITS["cancelled"] and controller.methods() == [SETTINGS, START, "signin.read", CANCEL]
    assert err == login.STOPPED.format(name="alpha") + "\n" + login.NOT_BEGUN.format(names="beta") + "\n"
    assert out.rstrip().endswith("aw login alpha --only claude")
    agent = Controller({START: [_job(START, "alpha")], "signin.read": [_attempt("alpha", "waiting")]})
    got, out, _, prompts = _login(tmp_path, {"names": ["alpha"]}, agent, agent=True)
    assert (got, prompts, agent.methods()) == (EXITS["done"], [], [SETTINGS, START, "signin.read"])
    assert f"alpha: Claude Code's sign-in waits at {PAGE}: a person completes it" in out


@pytest.mark.parametrize(
    ("values", "said"),
    [
        ({}, "aw login names no VM"),
        ({}, "aw login --only github signs the controller itself in to GitHub"),
        ({"only": "claude"}, "aw login --only claude names no VM"),
        ({"only": "github", "host": "lab"}, "--host is not built yet"),
        ({"names": ["alpha"], "take_over_past": "1h"}, "--take-over-past is not built yet"),
        ({"names": ["alpha"], "host": "lab", "only": "tailscale"}, "--host is not built yet"),
        ({"names": ["alpha"]}, "--detach is not built yet"),
    ],
)
def test_what_a_client_cannot_sign_in_is_refused_with_nothing_asked(
    tmp_path: Path, values: Mapping[str, object], said: str
) -> None:
    controller = Controller({})
    got, out, err, _ = _login(tmp_path, values, controller, detach="--detach" in said)
    assert (got, out, controller.calls) == (EXITS["refused"], "", []) and said in err and err.count("\n") == 1


def test_the_client_routes_login_to_its_own_queue_and_no_more_asks_it_as_a_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[tuple[Mapping[str, object], bool, object]] = []

    def asked(*_: object, **given: object) -> int:
        seen.append((dict(_[2]) if isinstance(_[2], Mapping) else {}, given.get("agent") is True, given.get("detach")))
        return 7

    monkeypatch.setattr(login, "asked", asked)
    where = state.Controller(CONTROLLER, "ctl.example", "laptop1", tmp_path)
    for detach in (False, True):
        run = type("Run", (), {"detach": detach, "detached_run": False, "set": (), "verbosity": 0})()
        got = remote.asked(where, tmp_path, VERBS["login"], run, {"names": ["alpha"]}, connect=_unused)
        assert got == 7 and seen[-1] == ({"names": ["alpha"]}, False, detach) and "login" not in remote.JOBS


FAILED_WHY = "The machine reached is not the one the attempt names."
HELD = transport.Answered("lock.held", "the machine's lock is held", {})


def _failed(job: str, text: str = FAILED_WHY) -> dict[str, list[dict[str, object]]]:
    """A job's events: a step that failed with text, then the job's own end."""
    step = {"kind": "step", "machine": "alpha", "text": text, "data": {"outcome": "failed"}}
    return {job: [step, {"kind": "end", "machine": None, "text": "Its work ended: failed.", "data": {}}]}


@pytest.mark.parametrize(
    ("typed", "cancel", "sentence", "exit_"),
    [
        (None, "failed", login.UNCANCELLED, EXITS["failed"]),
        (KeyboardInterrupt(), "failed", login.STOPPED_UNCANCELLED, EXITS["cancelled"]),
        (None, HELD, login.UNCANCELLED, EXITS["failed"]),
    ],
)
def test_a_cancel_that_misses_is_said_at_enter_and_at_a_ctrl_c_alike(
    tmp_path: Path, typed: object, cancel: object, sentence: str, exit_: int
) -> None:
    """Review 652's H1: a cancel whose job ends failed, or which the controller refuses, is said in UNCANCELLED's
    words, with the job's why and its log's line, at Enter alone and at a Ctrl-C; the VM keeps its NEXT STEPS line."""
    job = _job(CANCEL, "alpha")
    answers = {START: [_job(START, "alpha")], "signin.read": [_attempt("alpha", "waiting")] * 2, CANCEL: [job]}
    given = answers if cancel == "failed" else answers | {CANCEL: [cancel]}
    controller = Controller(given, jobs={_ident(job): "failed"}, events=_failed(_ident(job)))
    got, out, err, _ = _login(tmp_path, {"names": ["alpha"], "only": "claude"}, controller, [typed])
    why = HELD.message if cancel is HELD else login._job_said(_ident(job), "failed", FAILED_WHY)
    assert got == exit_ and printer.said(sentence, {"name": "alpha", "why": why}) in err, err
    assert ("aw logs" in why) == (cancel == "failed") and out.rstrip().endswith("aw login alpha --only claude")


@pytest.mark.parametrize(("method", "times"), [(START, 1), (COMPLETE, 1), (START, 2)])
def test_a_ctrl_c_during_a_job_stops_the_run_once_the_job_ends_and_next_steps_keep_the_vm(
    tmp_path: Path, method: str, times: int
) -> None:
    """Review 652's H2, M1 and L1, and 657's L4: one Ctrl-C during the start's or the complete's job asks no job.cancel
    of it but waits for its end, then cancels the attempt and stops the run (130); a second stops following and
    cancels the attempt all the same; no next VM is begun, and each is named."""
    started, completed = _job(START, "alpha"), _job(COMPLETE, "alpha")
    job = _ident(started if method == START else completed)
    answers = {START: [started], COMPLETE: [completed], CANCEL: [_job(CANCEL, "alpha")]}
    reads = {"signin.read": [_attempt("alpha", "waiting")]}
    controller = Controller(answers | reads, interrupts={job: times})
    got, out, err, _ = _login(tmp_path, {"names": ["alpha", "beta", "gamma"], "only": "claude"}, controller, [CODE])
    methods = controller.methods()
    assert got == EXITS["cancelled"] and methods.count(START) == 1 and follow.CANCEL not in methods
    assert methods[-1] == CANCEL and follow.WAITING.format(job=job) in err
    assert printer.said(login.STOPPED, {"name": "alpha", "why": ""}) in err
    assert login.NOT_BEGUN.format(names="beta, gamma") in err
    assert out.rstrip().endswith("aw login alpha --only claude")


def test_a_code_of_another_form_is_asked_again_and_any_other_failure_after_the_start_cancels_the_attempt(
    tmp_path: Path,
) -> None:
    """Review 652's H3: a code the controller refuses for its form is said and asked again, the attempt still waiting;
    a complete refused otherwise, or a connection lost at the read after it, cancels the attempt before the VM fails."""
    form = transport.Answered(login.FORM, "code is not a value signin.complete takes", {})
    reads = [_attempt("alpha", "waiting"), _attempt("alpha", "signed_in")]
    again = Controller({START: [_job(START, "alpha")], COMPLETE: [form, _job(COMPLETE, "alpha")], "signin.read": reads})
    got, out, err, prompts = _login(tmp_path, {"names": ["alpha"], "only": "claude"}, again, ["no-hash", CODE])
    assert (got, err, prompts) == (EXITS["done"], "", [login.CODE_PROMPT] * 2)
    assert printer.said(login.UNFORMED, {"name": "alpha"}) in out and claude.SIGNED.format(name="alpha") in out
    for complete, read in ((HELD, []), (_job(COMPLETE, "alpha"), [transport.Lost("the connection was reset")])):
        answers = {START: [_job(START, "alpha")], COMPLETE: [complete], CANCEL: [_job(CANCEL, "alpha")]}
        failing = Controller(answers | {"signin.read": [_attempt("alpha", "waiting"), *read]})
        got, out, err, _ = _login(tmp_path, {"names": ["alpha"], "only": "claude"}, failing, [CODE])
        assert got == EXITS["failed"] and failing.methods()[-1] == CANCEL
        assert out.rstrip().endswith("aw login alpha --only claude") and "could not be cancelled" not in err


def test_nobody_to_ask_starts_nothing_a_failed_job_says_why_an_unreachable_controller_is_said_once_and_a_read_waits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 652's M2, M3, L6 and L9: with no terminal no attempt is started, each VM said skipped in the base's words;
    a job that failed is said with its step's why and its log's line; an unreachable controller is said once (1), the
    VMs not begun named; an attempt read before its job's end has reached it is read again."""
    monkeypatch.setattr(ask, "terminal", lambda: None)
    nobody = Controller({})
    got, out, err, _ = _login(tmp_path, {"names": ["alpha", "beta"], "only": "claude"}, nobody, answers=None)
    assert (got, nobody.calls, err) == (EXITS["done"], [], "")
    assert printer.said(login.NOBODY, {"name": "beta"}) in out and out.rstrip().endswith("aw login beta --only claude")
    renewal, renewal_said = _given(1, ("github.delivered", TOOK, {"outcome": "took", "name": "alpha"}))
    alone = Controller({RENEW: [renewal]}, events=renewal_said)
    got, out, err, _ = _login(tmp_path, {"names": ["alpha"]}, alone, answers=False)
    assert (got, alone.methods(), err) == (EXITS["done"], [SETTINGS, RENEW], "")
    tailscale = "aw login alpha --only tailscale"
    assert printer.said(login.JOIN_NOBODY, {"name": "alpha", "line": tailscale}) in out
    assert tailscale in out.split("NEXT STEPS")[-1]
    started = _job(START, "alpha")
    gone = _attempt("alpha", "failed")
    jobs = {_ident(started): "failed"}
    failing = Controller({START: [started], "signin.read": [gone]}, jobs=jobs, events=_failed(_ident(started)))
    got, _, err, _ = _login(tmp_path, {"names": ["alpha"], "only": "claude"}, failing)
    assert got == EXITS["failed"] and login._job_said(_ident(started), "failed", FAILED_WHY) in err

    class Unreachable(Controller):
        def connect(self, controller: state.Controller, folder: Path) -> Controller:
            raise transport.Lost("connection refused")

    down = Unreachable({})
    got, out, err, _ = _login(tmp_path, {"names": ["alpha", "beta"], "only": "claude"}, down)
    assert got == EXITS["refused"] and err.count(CONTROLLER) == 1 and login.NOT_BEGUN.format(names="beta") in err
    assert out.rstrip().endswith("aw login alpha --only claude")
    monkeypatch.setattr(login, "PAUSE", 0)
    reads = [_attempt("alpha", state_) for state_ in ("starting", "waiting", "completing", "signed_in")]
    moving = Controller({START: [_job(START, "alpha")], COMPLETE: [_job(COMPLETE, "alpha")], "signin.read": reads})
    got, out, _, prompts = _login(tmp_path, {"names": ["alpha"], "only": "claude"}, moving, [CODE])
    assert (got, prompts, moving.methods().count("signin.read")) == (EXITS["done"], [login.CODE_PROMPT], 4)


NOT_WAITING = transport.Answered(names.NOT_WAITING_SIGNIN, "the attempt is not waiting", {})


@pytest.mark.parametrize("where", ["the read after the start", "the complete's call", "the read after the complete"])
def test_a_ctrl_c_anywhere_after_the_start_cancels_the_attempt_and_stops_the_run(tmp_path: Path, where: str) -> None:
    """Review 657's M1 (its probes P3 and P4): once a start has answered an attempt, a Ctrl-C at a read or at the
    complete's call cancels it and stops the run, as one at the code does; no next VM is begun."""
    waiting: list[object] = [_attempt("alpha", "waiting")]
    reads: list[object] = [KeyboardInterrupt()] if where == "the read after the start" else waiting
    reads += [KeyboardInterrupt()] if where == "the read after the complete" else []
    complete: list[object] = [KeyboardInterrupt()] if where == "the complete's call" else [_job(COMPLETE, "alpha")]
    answers = {START: [_job(START, "alpha")], COMPLETE: complete, CANCEL: [_job(CANCEL, "alpha")]}
    controller = Controller(answers | {"signin.read": reads})
    got, out, err, _ = _login(tmp_path, {"names": ["alpha", "beta"], "only": "claude"}, controller, [CODE])
    assert (got, controller.methods()[-1]) == (EXITS["cancelled"], CANCEL)
    assert err == login.STOPPED.format(name="alpha") + "\n" + login.NOT_BEGUN.format(names="beta") + "\n"
    assert out.rstrip().endswith("aw login alpha --only claude")


@pytest.mark.parametrize("first", ["a Ctrl-C at the code", "Enter alone", "a refused complete"])
def test_a_ctrl_c_during_a_cancel_stops_following_it_and_the_run_the_cancel_going_on(
    tmp_path: Path, first: str
) -> None:
    """Review 657's M1 (probe P5) and L3's F4 and F5: a Ctrl-C while an attempt is cancelled, at the cancel's call or
    during its job, asks no job.cancel of the cancel's own job: it stops following, says the cancel goes on there, and
    stops the run (130), whatever began the cancel."""
    cancel = _job(CANCEL, "alpha")
    typed = {"a Ctrl-C at the code": KeyboardInterrupt(), "Enter alone": None, "a refused complete": CODE}[first]
    asked: list[object] = [KeyboardInterrupt()] if first == "Enter alone" else [cancel]
    answers = {START: [_job(START, "alpha")], COMPLETE: [HELD], CANCEL: asked}
    reads = {"signin.read": [_attempt("alpha", "waiting")]}
    controller = Controller(answers | reads, interrupts={_ident(cancel): 1})
    got, out, err, _ = _login(tmp_path, {"names": ["alpha", "beta"], "only": "claude"}, controller, [typed])
    assert got == EXITS["cancelled"] and follow.CANCEL not in controller.methods()
    assert printer.said(login.LEFT, {"name": "alpha"}) in err and login.NOT_BEGUN.format(names="beta") in err
    assert login.STOPPED.format(name="alpha") not in err and out.rstrip().endswith("aw login alpha --only claude")


@pytest.mark.parametrize(
    ("case", "reads", "cancels", "said", "exit_"),
    [
        # P1: a Ctrl-C during the complete, whose job signed the VM in all the same.
        ("ctrl-c", ["signed_in"], [NOT_WAITING], login.STOPPED_SIGNED, EXITS["cancelled"]),
        # P2: a Ctrl-C during the start, its attempt still starting: read until it waits, then cancelled again.
        ("ctrl-c at the start", ["starting", "waiting"], [NOT_WAITING, "succeeded"], login.STOPPED, EXITS["cancelled"]),
        # The keeper's end found claude signed in: the cancel's job failed, the attempt signed in.
        ("enter", ["signed_in"], ["failed"], claude.SIGNED, EXITS["done"]),
        # The attempt ended before the cancel reached it.
        ("enter", ["cancelled"], [NOT_WAITING], claude.SKIPPED, EXITS["done"]),
        # The cancel's job failed and the attempt still waits: a miss.
        ("enter", ["waiting"], ["failed"], login.UNCANCELLED, EXITS["failed"]),
        # An attempt whose job's end never reaches it is cancelled, not said ended.
        ("moving", ["starting"] * login.READS, ["succeeded"], login.MOVED, EXITS["failed"]),
        # Review 674's L2: one whose cancel finds it signed in is signed in, no failure.
        ("moving", ["signed_in"], ["failed"], login.MOVED, EXITS["done"]),
    ],
)
def test_after_a_cancel_the_attempt_is_read_and_what_it_came_to_said(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
    reads: list[str],
    cancels: list[object],
    said: str,
    exit_: int,
) -> None:
    """Review 657's M2: a cancel whose job did not end the attempt, or that the controller refused not_waiting, is
    followed by a read of the attempt: signed in is said so with no NEXT STEPS line, ended is the cancel made, still
    waiting after a refusal is cancelled again, and anything else is a miss; an attempt still moving is cancelled."""
    monkeypatch.setattr(login, "PAUSE", 0)
    started, completed = _job(START, "alpha"), _job(COMPLETE, "alpha")
    jobs: dict[str, str] = {}
    asked: list[object] = []
    interrupts: dict[str, int] = {}
    for n, each in enumerate(cancels, 1):
        job = _job(CANCEL, "alpha", n)
        asked.append(each if isinstance(each, BaseException) else job)
        jobs[_ident(job)] = each if isinstance(each, str) else "succeeded"
    if case == "ctrl-c":
        interrupts = {_ident(completed): 1}
    elif case == "ctrl-c at the start":
        interrupts = {_ident(started): 1}
    first = [] if case == "ctrl-c at the start" else [_attempt("alpha", "waiting")]
    if case == "moving":
        first = [_attempt("alpha", "starting")] * login.READS
    later = [_attempt("alpha", each) for each in reads]
    answers = {START: [started], COMPLETE: [completed], CANCEL: asked, "signin.read": first + later}
    controller = Controller(answers, jobs=jobs, interrupts=interrupts)
    typed = [CODE] if case == "ctrl-c" else [None]
    got, out, err, _ = _login(tmp_path, {"names": ["alpha"], "only": "claude"}, controller, typed)
    named = {"name": "alpha", "login": "aw login alpha --only claude", "line": "aw login alpha --only claude"}
    named |= {"state": "starting", "why": login._job_said(_ident(_job(CANCEL, "alpha")), "failed", "")}
    assert got == exit_ and printer.said(said, named) in out + err, out + err
    assert controller.methods().count(CANCEL) == len(cancels) and follow.CANCEL not in controller.methods()
    signed = said in (login.STOPPED_SIGNED, claude.SIGNED) or (case, exit_) == ("moving", EXITS["done"])
    assert ("aw login alpha --only claude" in out) != signed and (claude.SIGNED.format(name="alpha") in out) == signed


def test_one_connection_that_fails_after_the_first_is_that_vm_s_and_a_ctrl_c_then_a_lost_follow_stops_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 657's M3 (probes P6a and P6b), L1 (P7) and L3's F3: a connection that fails to open once the run has
    reached the controller fails that VM alone in LOST's words, its attempt cancelled, the next going on; a job's ID
    off its pattern is no job's; a Ctrl-C during a follow then lost past its tries stops the run."""
    monkeypatch.setattr(follow, "BACKOFF", 0)
    reads = [_attempt("alpha", "waiting"), _attempt("alpha", "signed_in"), _attempt("gamma", "waiting")]
    answers = {START: [_job(START, "alpha"), _job(START, "gamma")], COMPLETE: [_job(COMPLETE, "alpha")]}
    # Opened in turn: alpha's start, its follow, read, complete, follow, read; beta's start (refused); gamma's start,
    # its follow, read (refused), then the cancel and its follow.
    controller = Controller(answers | {"signin.read": reads, CANCEL: [_job(CANCEL, "gamma")]}, unopened=(7, 10))
    got, out, err, _ = _login(tmp_path, {"names": ["alpha", "beta", "gamma"], "only": "claude"}, controller, [CODE])
    assert got == EXITS["failed"] and claude.SIGNED.format(name="alpha") in out and CONTROLLER not in err
    assert err.count("the connection to the controller ended during its Claude sign-in (connection refused)") == 2
    assert controller.methods() == [START, "signin.read", COMPLETE, "signin.read", START, CANCEL]
    assert "aw login beta --only claude" in out and "aw login gamma --only claude" in out
    unnamed = Controller({START: [{"attempt": "a" * 32, "job_id": "../job"}], CANCEL: [_job(CANCEL, "alpha")]})
    got, _, err, _ = _login(tmp_path, {"names": ["alpha"], "only": "claude"}, unnamed)
    assert (got, unnamed.methods()) == (EXITS["failed"], [START, CANCEL]) and "no job's ID" in err
    started = _ident(_job(START, "alpha"))
    lost = Controller(
        {START: [_job(START, "alpha")], CANCEL: [_job(CANCEL, "alpha")]},
        interrupts={started: 1},
        losses={started: follow.TRIES + 1},
    )
    got, _, err, _ = _login(tmp_path, {"names": ["alpha", "beta"], "only": "claude"}, lost)
    assert (got, lost.methods()) == (EXITS["cancelled"], [START, CANCEL])
    assert login.NOT_BEGUN.format(names="beta") in err


def test_an_agent_s_start_held_for_approval_says_the_approval_and_the_parser_s_values_sign_in_at_a_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 657's L5 and its probe P8: an agent device's start a person must approve says the approval's ID and
    link, never the bare refusal; and `aw login alpha` as the parser reads it signs alpha in through remote.asked."""
    from claude_vm.cli import parse
    from claude_vm.control.client import control

    approval = "b" * 32
    link = f"https://ctl.example/approvals/{approval}"
    facts = {control.APPROVAL: approval, "link": link}
    held = Controller({START: [transport.Answered(control.REQUIRED, "ask approval.read with its ID", facts)]})
    agents = tmp_path / state.AGENTS / "agent1"
    got, _, err, _ = _login(tmp_path, {"names": ["alpha"], "only": "claude"}, held, agent=True, folder=agents)
    assert got == EXITS["failed"] and approval in err and link in err and "approval_read" in err
    reads = [_attempt("alpha", "waiting"), _attempt("alpha", "signed_in")]
    joined, said, _ = _joining("alpha", ("none", OFF.format(name="alpha"), {}))
    renewal, renewal_said = _given(1, ("github.delivered", TOOK, {"outcome": "took", "name": "alpha"}))
    answers = {START: [_job(START, "alpha")], COMPLETE: [_job(COMPLETE, "alpha")], "signin.read": reads, **joined}
    whole = Controller({**answers, RENEW: [renewal]}, events={**said, **renewal_said})
    typing, typed = os.pipe()
    os.write(typed, f"{CODE}\n".encode())
    monkeypatch.setattr(ask, "terminal", lambda: typing)
    monkeypatch.setattr(control, "browse", whole.opened_pages.append)
    reading = parse.read(["login", "alpha"])
    run = type("Run", (), {"detach": False, "detached_run": False, "set": (), "verbosity": 0})()
    where = state.Controller(CONTROLLER, "ctl.example", "laptop1", tmp_path)
    out, err_ = io.StringIO(), io.StringIO()
    try:
        got = remote.asked(
            where, tmp_path, VERBS["login"], run, reading.values, connect=whole.connect, out=out, err=err_
        )
    finally:
        os.close(typing)
        os.close(typed)
    sent = [params["code"] for method, params in whole.calls if method == COMPLETE]
    assert (got, err_.getvalue(), sent) == (EXITS["done"], f"{login.CODE_PROMPT}\n", [CODE])
    assert claude.SIGNED.format(name="alpha") in out.getvalue()
    assert whole.methods()[-2:] == [JOIN, RENEW] and whole.opened_pages == []
    assert OFF.format(name="alpha") in out.getvalue() and f"alpha: {TOOK}" in out.getvalue()


def _free() -> int:
    import socket

    with socket.socket() as held:
        held.bind(("127.0.0.1", 0))
        return int(held.getsockname()[1])


def _whole(port: int, state_: str = "waiting") -> dict[str, object]:
    full = f"{PAGE}&redirect_uri=http%3A%2F%2Flocalhost%3A{port}%2Fcallback".replace("&state=s", "") + "&state=s"
    return _attempt("alpha", state_, full_page=full, port=port)


def _browser(port: int, seen: list[tuple[str, int, str]]) -> None:
    """A browser stood in: a stray request first, then the return to the attempt's own callback, each tried until the
    client listens."""
    import urllib.error
    import urllib.request

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for path in ("/favicon.ico", "/callback?code=c1&state=s"):
        for _ in range(250):
            try:
                with opener.open(f"http://127.0.0.1:{port}{path}", timeout=5) as answered:
                    seen.append((path, answered.status, answered.read().decode()))
                break
            except urllib.error.HTTPError as refused:
                seen.append((path, refused.code, ""))
                break
            except OSError:
                time.sleep(0.02)


@pytest.mark.parametrize("case", ["the browser comes back", "the port is held here", "nothing comes back"])
def test_a_computer_s_own_attempt_completes_by_the_browser_s_return_here_else_by_the_paste(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """Card L21k: where the controller shows the attempt's full page, the client listens on this computer's loopback
    alone (review 674's H2) at its port, answers a stray request 404, and posts the browser's return to the attempt's
    own callback as the complete's value, asking no code; a port held here, or no return within RETURN_SECONDS, falls
    back to the paste."""
    import socket
    import threading

    port = _free()
    reads = [_whole(port), _attempt("alpha", "signed_in")]
    controller = Controller({START: [_job(START, "alpha")], COMPLETE: [_job(COMPLETE, "alpha")], "signin.read": reads})
    seen: list[tuple[str, int, str]] = []
    held = socket.socket()
    if case == "the port is held here":
        held.bind(("127.0.0.1", port))
        held.listen()
    elif case == "nothing comes back":
        monkeypatch.setattr(login, "RETURN_SECONDS", 0)
    browser = threading.Thread(target=_browser, args=(port, seen), daemon=True)
    if case == "the browser comes back":
        browser.start()
    made: list[Any] = []
    listened = login._listened

    def kept(port: int, ours: Callable[[str], object]) -> list[Any]:
        made.extend(listened(port, ours))
        return made

    monkeypatch.setattr(login, "_listened", kept)
    try:
        got, out, err, prompts = _login(tmp_path, {"names": ["alpha"], "only": "claude"}, controller, [CODE])
    finally:
        held.close()
        if browser.is_alive():
            browser.join(10)
    assert all(server.server_address[0] in ("127.0.0.1", "::1") for server in made)
    assert bool(made) == (case != "the port is held here")
    sent = [params["code"] for method, params in controller.calls if method == COMPLETE]
    assert (got, err, controller.methods()) == (EXITS["done"], "", [START, "signin.read", COMPLETE, "signin.read"])
    assert claude.SIGNED.format(name="alpha") in out
    if case == "the browser comes back":
        assert sent == [f"http://localhost:{port}/callback?code=c1&state=s"] and prompts == []
        assert seen == [("/favicon.ico", 404, ""), ("/callback?code=c1&state=s", 200, login.BACK)]
        assert "this run carries on by itself once your browser comes back" in out and "paste the code" not in out
        return
    assert sent == [CODE] and prompts == [login.CODE_PROMPT]
    fell = login.HELD_HERE if case == "the port is held here" else login.NOT_BACK
    assert printer.said(fell, {"name": "alpha", "port": port, "wait": login._wait()}) in out
    assert claude.PASTE.format(name="alpha", page=PAGE, opens="") in out


@pytest.mark.parametrize("case", ["over ssh", "enter while it waits", "a code pasted while it waits"])
def test_over_ssh_the_client_listens_for_no_browser_and_while_it_listens_a_line_typed_ends_the_wait(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """Review 674's M1: a run over SSH, whose browser is another computer's, goes straight to the paste, listening for
    nothing; while the client listens, the terminal is read too: Enter alone goes on to the paste's prompt, and a code
    pasted is sent as the paste's would be. Card L92: each line is read where it waits at the terminal, one at a time,
    never through the hidden prompt's change of mode, which would discard it."""
    from claude_vm.runs import ask

    def unlistened(port: int, ours: object) -> list[Any]:
        raise AssertionError("nothing is listened for over SSH")

    port = _free()
    reads = [_whole(port), _attempt("alpha", "signed_in")]
    controller = Controller({START: [_job(START, "alpha")], COMPLETE: [_job(COMPLETE, "alpha")], "signin.read": reads})
    typing, typed = os.pipe()
    os.write(typed, (b"\n" if case == "enter while it waits" else b"") + f"{CODE}\n".encode())
    monkeypatch.setattr(ask, "terminal", lambda: typing)
    monkeypatch.setattr(login, "RETURN_SECONDS", 5)
    if case == "over ssh":
        monkeypatch.setenv("SSH_CONNECTION", "10.0.0.1 50000 10.0.0.2 22")
        monkeypatch.setattr(login, "_listened", unlistened)
    else:
        monkeypatch.delenv("SSH_CONNECTION", raising=False)
    try:
        got, out, err, prompts = _login(tmp_path, {"names": ["alpha"], "only": "claude"}, controller, [])
    finally:
        os.close(typing)
        os.close(typed)
    sent = [params["code"] for method, params in controller.calls if method == COMPLETE]
    assert (got, sent, prompts) == (EXITS["done"], [CODE], [])
    pasting = claude.PASTE.format(name="alpha", page=PAGE, opens="")
    if case == "over ssh":
        assert "comes back" not in out and pasting in out and err == f"{login.CODE_PROMPT}\n"
    elif case == "enter while it waits":
        assert login.INSTEAD.format(name="alpha") in out and pasting in out and err == f"{login.CODE_PROMPT}\n"
    else:
        assert pasting not in out and err == ""


def test_claude_s_refusal_brought_back_ends_the_wait_and_goes_on_to_the_paste(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 674's L5: the browser come back with an OAuth error and the attempt's own state ends the wait at once,
    sends nothing, says the refusal and goes on to the paste."""
    import threading
    import urllib.error
    import urllib.request

    port = _free()
    reads = [_whole(port), _attempt("alpha", "signed_in")]
    controller = Controller({START: [_job(START, "alpha")], COMPLETE: [_job(COMPLETE, "alpha")], "signin.read": reads})
    monkeypatch.setattr(login, "RETURN_SECONDS", 30)
    monkeypatch.delenv("SSH_CONNECTION", raising=False)
    path = "/callback?error=access_denied&error_description=the+person+said+no&state=s"
    answered: list[int] = []

    def refusal() -> None:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for _ in range(250):
            try:
                with opener.open(f"http://127.0.0.1:{port}{path}", timeout=5) as back:
                    answered.append(back.status)
                return
            except urllib.error.URLError:
                time.sleep(0.02)

    browser = threading.Thread(target=refusal, daemon=True)
    browser.start()
    started = time.monotonic()
    try:
        got, out, _, prompts = _login(tmp_path, {"names": ["alpha"], "only": "claude"}, controller, [CODE])
    finally:
        browser.join(10)
    sent = [params["code"] for method, params in controller.calls if method == COMPLETE]
    assert (got, sent, prompts, answered) == (EXITS["done"], [CODE], [login.CODE_PROMPT], [200])
    assert time.monotonic() - started < 20
    said = printer.said(login.ERRED, {"name": "alpha", "said": "access_denied: the person said no"})
    assert said in out and claude.PASTE.format(name="alpha", page=PAGE, opens="") in out


def test_a_ctrl_c_while_the_browser_is_awaited_cancels_the_attempt_and_frees_the_port(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Card L21k with L21o's M1: a Ctrl-C while the client listens for the browser's return cancels the attempt and
    stops the run (130), and the port listened on is free again."""
    import socket

    def interrupted(servers: object, seconds: float, typing: object = None) -> str:
        raise KeyboardInterrupt

    made: list[list[Any]] = []
    listened = login._listened

    def kept(port: int, ours: Callable[[str], object]) -> list[Any]:
        made.append(listened(port, ours))
        return made[-1]

    monkeypatch.setattr(login, "_came", interrupted)
    monkeypatch.setattr(login, "_listened", kept)
    port = _free()
    answers = {START: [_job(START, "alpha")], CANCEL: [_job(CANCEL, "alpha")], "signin.read": [_whole(port)]}
    controller = Controller(answers)
    got, _, err, _ = _login(tmp_path, {"names": ["alpha"], "only": "claude"}, controller, [CODE])
    assert (got, controller.methods()) == (EXITS["cancelled"], [START, "signin.read", CANCEL])
    assert printer.said(login.STOPPED, {"name": "alpha"}) in err
    assert made and made[0] and all(server.socket.fileno() == -1 for server in made[0])
    with socket.socket() as again:
        again.bind(("127.0.0.1", port))


TS_PAGE = "https://login.tailscale.com/a/0123abcd"
FOREIGN = "alpha: Tailscale is installed (Running) outside this project, so it is left as it is."


@pytest.mark.parametrize("case", ["signed in at the second check", "not seen in time", "a ctrl-c at the prompt"])
def test_tailscale_s_web_login_at_a_client_opens_its_page_here_and_checks_once_at_each_enter(
    tmp_path: Path, case: str
) -> None:
    """Card L21m: --only tailscale starts a job that ends with the page, opened in this computer's browser, then asks
    a check job once at each Enter: signed in ends it; tailscale_login_timeout passed leaves it in NEXT STEPS, no
    failure; a Ctrl-C stops the run, the page still valid. No job waits on the person."""
    waiting = ("waiting", f"alpha: sign in to Tailscale at {TS_PAGE}", {"page": TS_PAGE, "timeout": 600})
    found = [waiting, ("waiting", "alpha: Tailscale is not signed in yet (NeedsLogin)", {})]
    found += [("signed_in", "alpha: Tailscale signed in as alpha.", {})]
    if case == "not seen in time":
        found[0] = ("waiting", waiting[1], {"page": TS_PAGE, "timeout": 0})
    answers, events, _ = _joining("alpha", *found)
    controller = Controller(answers, events=events)
    typed = [KeyboardInterrupt()] if case == "a ctrl-c at the prompt" else ["", ""]
    got, out, err, prompts = _login(tmp_path, {"names": ["alpha"], "only": "tailscale"}, controller, typed)
    assert controller.opened_pages == [TS_PAGE] and login.JOINS.format(name="alpha") in out
    assert printer.said(login.JOIN_OPENED, {"name": "alpha"}) in out and f"sign in to Tailscale at {TS_PAGE}" in out
    line = "aw login alpha --only tailscale"
    if case == "signed in at the second check":
        assert (got, controller.methods(), prompts) == (EXITS["done"], [JOIN, CHECK, CHECK], [login.JOIN_PROMPT] * 2)
        assert "alpha: Tailscale signed in as alpha." in out and line not in out and err == ""
    elif case == "not seen in time":
        assert (got, controller.methods(), prompts) == (EXITS["done"], [JOIN, CHECK], [login.JOIN_PROMPT])
        said = {"name": "alpha", "wait": "0 seconds", "line": line}
        assert printer.said(login.JOIN_UNFINISHED, said) in out and out.rstrip().endswith(line)
    else:
        assert (got, controller.methods()) == (EXITS["cancelled"], [JOIN])
        assert printer.said(login.JOIN_STOPPED, {"name": "alpha", "line": line}) in err


@pytest.mark.parametrize("case", ["one not to sign in", "a page not tailscale's", "the start refused"])
def test_tailscale_s_start_that_finds_nothing_to_sign_in_ends_it_and_one_that_fails_fails_that_vm_alone(
    tmp_path: Path, case: str
) -> None:
    """Card L21m: a start job that finds Tailscale off, or a node it may not sign in, says so and asks nothing more,
    the line its event leaves kept for NEXT STEPS (review 680's L5); one that ends failed (a page held to neither
    Tailscale's nor the control server's) or a refused start fails that VM in its words, the next VM going on, and
    nothing is opened here."""
    untrusted = "tailscale on alpha gave a page that is not Tailscale's sign-in page, so it is not shown"
    if case == "one not to sign in":
        answers, events, ended = _joining("alpha", ("none", FOREIGN, {"left": FOREIGN}))
    elif case == "a page not tailscale's":
        answers, events, ended = _joining("alpha", ("none", untrusted, {}), ended="failed")
    else:
        nothing = transport.Answered("signin.no_machine", "no machine of that name", {})
        answers, events, ended = {JOIN: [nothing]}, {}, {}
    beta, beta_said, _ = _joining("beta", ("none", OFF.format(name="beta"), {}))
    answers[JOIN] += beta[JOIN]
    controller = Controller(answers, jobs=ended, events={**events, **beta_said})
    got, out, err, prompts = _login(tmp_path, {"names": ["alpha", "beta"], "only": "tailscale"}, controller, [])
    assert (controller.methods(), prompts, controller.opened_pages) == ([JOIN, JOIN], [], [])
    assert OFF.format(name="beta") in out
    if case == "one not to sign in":
        assert (got, err, out.count(FOREIGN)) == (EXITS["done"], "", 2) and out.rstrip().endswith(FOREIGN)
        return
    why = untrusted if case == "a page not tailscale's" else "no machine of that name"
    assert got == EXITS["failed"] and err.startswith(f"alpha: Tailscale's sign-in failed: {why}")
    assert out.rstrip().endswith("aw login alpha --only tailscale")


GH_PAGE = "https://github.com/login/device"


@pytest.mark.parametrize(
    "case",
    [
        "kept",
        "first sign-in",
        "nothing kept, nobody",
        "a ctrl-c at the first sign-in",
        "a ctrl-c as it is asked",
        "one not delivered",
        "the App's",
    ],
)
def test_only_github_at_a_client_gives_the_controller_s_token_to_the_vms_named_by_one_renewal(
    tmp_path: Path, case: str
) -> None:
    """Card L21l: --only github is one renewal with deliver narrowed to the VMs named, each VM's delivery said by its
    name; where no login is kept on the controller, at a terminal, the renewal's first sign-in, which waits, its code
    and GitHub's page said and the page opened here; with nobody to ask it is left under NEXT STEPS; a Ctrl-C cancels
    the renewal and stops the run; a VM not given the token fails the run."""
    took = ("github.delivered", TOOK, {"outcome": "took", "name": "alpha"})
    wanted = ("signin", "no GitHub login is kept on the controller", {"provider": "github", "state": "wanted"})
    code = ("signin", f"enter ABCD-1234 at {GH_PAGE}", {"provider": "github", "state": "waiting", "page": GH_PAGE})
    missed = ("github.delivered", github.NOT_RUNNING.format(name="beta"), {"outcome": "failed", "name": "beta"})
    mints = {name: github.MINTS.format(name=name, mint=names.MINT_GITHUB) for name in ("alpha", "beta")}
    minted = [("github.delivered", text, {"outcome": "failed", "name": name}) for name, text in mints.items()]
    said = {"kept": [took], "one not delivered": [took, missed], "the App's": minted}
    first, first_said = _given(1, *said.get(case, [wanted]))
    stray = {"provider": "github", "state": "waiting", "page": "https://x.example/login/device"}
    elsewhere = ("signin", "enter ABCD-1234 there", stray)
    second, second_said = _given(2, elsewhere, code, took)
    ends = {} if case in ("kept",) else {_ident(first): "failed"}
    interrupts = {_ident(second): 1} if case == "a ctrl-c at the first sign-in" else {}
    if interrupts:
        ends[_ident(second)] = "cancelled"
    asked_second: object = KeyboardInterrupt() if case == "a ctrl-c as it is asked" else second
    controller = Controller(
        {RENEW: [first, asked_second]}, jobs=ends, events={**first_said, **second_said}, interrupts=interrupts
    )
    values = {"names": ["alpha", "beta"], "only": "github"}
    got, out, err, _ = _login(tmp_path, values, controller, [], answers=case != "nothing kept, nobody")
    asked = [params for method, params in controller.calls if method == RENEW]
    assert all(params["deliver"] is True and params["names"] == "alpha,beta" for params in asked)
    assert login.GIVES.format(names="alpha, beta") in out
    line = "aw login alpha beta --only github"
    if case == "kept":
        assert (got, len(asked), err) == (EXITS["done"], 1, "") and f"alpha: {TOOK}" in out and line not in out
    elif case == "first sign-in":
        assert (got, [params.get("signin") for params in asked]) == (EXITS["done"], [None, True])
        assert login.GIVE_FIRST in out and f"GitHub: enter ABCD-1234 at {GH_PAGE}" in out
        assert controller.opened_pages == [GH_PAGE] and f"alpha: {TOOK}" in out
    elif case == "nothing kept, nobody":
        assert (got, len(asked), controller.opened_pages) == (EXITS["done"], 1, [])
        assert out.rstrip().endswith(line) and "GitHub: no GitHub login is kept on the controller." in out
    elif case.startswith("a ctrl-c"):
        cancelled = follow.CANCEL in [method for method, _ in controller.calls]
        assert (got, cancelled) == (EXITS["cancelled"], case == "a ctrl-c at the first sign-in")
        assert printer.said(login.GIVE_STOPPED, {"line": line}) in err
    elif case == "one not delivered":
        assert (got, len(asked)) == (EXITS["failed"], 1) and f"{github.NOT_RUNNING.format(name='beta')}\n" in out
        assert err.startswith("GitHub's token was not given to every VM named") and out.rstrip().endswith(line)
        assert "beta: beta:" not in out
    else:
        assert (got, len(asked), TOOK in out) == (EXITS["failed"], 1, False) and out.rstrip().endswith(line)
        assert all(f"{text}\n" in out for _, text, _ in minted) and names.MINT_GITHUB in out


OWN = "aw login --only github"


@pytest.mark.parametrize(
    "case",
    [
        "signed in",
        "none kept",
        "refused",
        "nobody",
        "an agent",
        "github_auth off",
        "GitHub down",
        "its code waits elsewhere",
        "not completed",
        "a ctrl-c",
        "unreachable",
    ],
)
def test_only_github_with_no_vm_signs_the_controller_itself_in(tmp_path: Path, case: str) -> None:
    """Card L8: aw login --only github with no VM, which a client refused, asks GitHub first whether it takes the
    controller's login, and only where none is kept or GitHub refuses it starts the controller's sign-in, its code and
    page shown here; no VM is named, and the last line says when the VMs are given the token. An agent starts nothing,
    nobody to ask leaves the line, and a failure or a Ctrl-C leaves it too. Where another run holds the lock, as a
    sign-in whose terminal was closed does, its line is said (review L8-2's L1)."""
    works = ("signin", github_check.WORKS, {"provider": "github", "state": "works"})
    why = github.REFUSED if case == "refused" else github.UNKEPT
    wanted = ("signin", why, {"provider": "github", "state": "wanted"})
    code = ("signin", f"enter ABCD-1234 at {GH_PAGE}", {"provider": "github", "state": "waiting", "page": GH_PAGE})
    ended = github.SIGNED.format(next=github.GIVEN.format(minutes=5))
    signed = ("signin", ended, {"provider": "github", "state": "signed_in"})
    late = ("signin", "the sign-in to GitHub was not completed", {"provider": "github", "state": "wanted"})
    first, said = _given(1, *{"signed in": [works], "GitHub down": []}.get(case, [wanted]))
    second, then = _given(2, code, late if case == "not completed" else signed)
    ends = {} if case == "signed in" else {_ident(first): "failed"}
    ends |= {"not completed": {_ident(second): "failed"}, "a ctrl-c": {_ident(second): "cancelled"}}.get(case, {})
    fleet = {"github_auth": case != "github_auth off"}
    holder = "a" * 16
    holds = {"holder": holder, "resource": github.LOCK, "kind": RENEW}
    held = transport.Answered("lock.held", "a lock the request takes is held by another run", holds)
    controller = Controller(
        {
            SETTINGS: [{"settings": {}, "stale": {}, "fleet": fleet}],
            RENEW: [held if case == "its code waits elsewhere" else first, second],
        },
        jobs=ends,
        events={**said, **then},
        interrupts={_ident(second): 1} if case == "a ctrl-c" else {},
        unopened=(1,) if case == "unreachable" else (),
    )
    values = {"names": [], "only": "github"}
    got, out, err, _ = _login(tmp_path, values, controller, [], answers=case != "nobody", agent=case == "an agent")
    asked = [{key for key in given if key != "request_id"} for kind, given in controller.calls if kind == RENEW]
    left = out.rstrip().endswith(OWN)
    if case == "signed in":
        assert (got, asked, err, left) == (EXITS["done"], [{"check"}], "", False)
        assert f"GitHub: {github_check.WORKS}\n" in out and controller.opened_pages == []
    elif case in ("none kept", "refused"):
        assert (got, asked, err, left) == (EXITS["done"], [{"check"}, {"signin"}], "", False)
        assert login.OWN_FIRST in out and f"GitHub: enter ABCD-1234 at {GH_PAGE}" in out
        assert controller.opened_pages == [GH_PAGE] and out.rstrip().endswith(f"GitHub: {ended}")
    elif case == "nobody":
        assert (got, asked, err, left) == (EXITS["done"], [{"check"}], "", True) and github.UNKEPT in out
    elif case == "an agent":
        assert (got, controller.calls, err, left) == (EXITS["done"], [], "", True) and "never by an agent" in out
    elif case == "github_auth off":
        assert (got, asked, out) == (EXITS["refused"], [], "") and "aw settings github_auth" in err
    elif case == "GitHub down":
        assert (got, asked, left) == (EXITS["failed"], [{"check"}], True) and f"{OWN} tries again" in err
    elif case == "its code waits elsewhere":
        assert (got, asked, left) == (EXITS["failed"], [{"check"}], True)
        assert f"; aw logs {holder} --follow shows it" in err
    elif case == "not completed":
        assert (got, asked, left) == (EXITS["failed"], [{"check"}, {"signin"}], True) and late[1] in err
    elif case == "a ctrl-c":
        assert (got, len(asked), left) == (EXITS["cancelled"], 2, True) and "Stopped before" in err
        assert follow.CANCEL in [method for method, _ in controller.calls]
    else:
        assert (got, asked, left) == (EXITS["refused"], [], True) and err


@pytest.mark.parametrize("case", ["the fleet's off", "each VM's off", "one VM's off"])
def test_only_github_where_github_auth_is_off_is_refused_naming_the_setting_and_starts_no_sign_in(
    tmp_path: Path, case: str
) -> None:
    """Card L21l, found live at L43's sitting: --only github with the fleet's github_auth off signed the controller in
    to GitHub and gave the token to nothing, and the run exited 0. Where the fleet's is off it is refused before any
    renewal, so no device flow starts, naming the setting; where the renewal finds it off on every VM named the run
    fails in those words; where on some alone, those take it and the rest are named."""
    off = {name: ("github.delivered", github.OFFERED["off"], {"outcome": "off", "name": name}) for name in ("a", "b")}
    took = ("github.delivered", TOOK, {"outcome": "took", "name": "b"})
    renewal, renewed = _given(1, off["a"], off["b"] if case == "each VM's off" else took)
    fleet = {"github_auth": case != "the fleet's off"}
    controller = Controller(
        {SETTINGS: [{"settings": {}, "stale": {}, "fleet": fleet}], RENEW: [renewal]}, events=renewed
    )
    got, out, err, _ = _login(tmp_path, {"names": ["a", "b"], "only": "github"}, controller, [])
    refused = printer.said(
        login.GIVE_OFF, {"names": "a, b", "line": printer.Line("settings", {"name": "github_auth", "value": "true"})}
    )
    assert refused.endswith("aw settings github_auth --value <value> with true as its value turns it on"), refused
    if case == "the fleet's off":
        assert (got, controller.methods(), out) == (EXITS["refused"], [SETTINGS], ""), (out, err)
        assert err == f"{refused}\n"
        return
    assert controller.methods() == [SETTINGS, RENEW] and f"a: {github.OFFERED['off']}" in out
    if case == "each VM's off":
        assert (got, err) == (EXITS["failed"], f"{refused}\n"), (out, err)
        return
    assert (got, err) == (EXITS["done"], "") and f"b: {TOOK}" in out


@pytest.mark.parametrize("only", ["claude", "github", "tailscale", "claude --host lab", "--host lab"])
def test_a_login_s_only_as_the_parser_reads_it_asks_that_one_sign_in_alone_at_a_client(
    tmp_path: Path, only: str
) -> None:
    """Card L92, found live at L43's sitting: `aw login alpha --only <one>` as the parser reads it is that one sign-in
    alone at a client, never refused "--only is not built yet": login.ONLY is the schema's field (only), not its
    pattern's name (sign_in). Card B6: --host is Claude's sign-in alone, its host given to signin.start, which then
    finds a name two hosts hold on that host's VM (test_control_signins.py); with none, the controller refuses it.
    With no --only, the two it leaves unasked are said and left under NEXT STEPS."""
    import shlex

    from claude_vm.cli import parse

    reads = [_attempt("alpha", "waiting"), _attempt("alpha", "signed_in")]
    joining, joined, _ = _joining("alpha", ("none", "alpha: Tailscale is signed in already.", {}))
    renewal, renewed = _given(1, ("github.delivered", TOOK, {"outcome": "took", "name": "alpha"}))
    answers = {START: [_job(START, "alpha")], COMPLETE: [_job(COMPLETE, "alpha")], "signin.read": reads}
    controller = Controller({**answers, JOIN: joining[JOIN], RENEW: [renewal]}, events={**joined, **renewed})
    words = only.split() if only.startswith("--") else ["--only", *only.split()]
    values = parse.read(["login", "alpha", *words]).values
    got, out, err, _ = _login(tmp_path, values, controller, [CODE] if "claude" in only or "--host" in only else [])
    claude_alone = [START, "signin.read", COMPLETE, "signin.read"]
    asked = {"github": [SETTINGS, RENEW], "tailscale": [JOIN]}.get(only, claude_alone)
    assert (got, err, controller.methods()) == (EXITS["done"], "", asked), (out, err)
    started = [params for method, params in controller.calls if method == START]
    assert [params.get("host") for params in started] == (["lab"] if "--host" in only else [None] * len(started))
    unasked = [line for line in out.splitlines() if line.split()[1:2] == ["login"]]
    left = [parse.read(shlex.split(line)[1:]).values for line in unasked]
    wanted = [("tailscale", None), ("github", None)] if only == "--host lab" else []
    assert [(values.get(login.ONLY), values.get("host")) for values in left] == wanted, out


def test_every_login_line_status_and_next_steps_say_with_only_is_one_a_client_s_login_takes() -> None:
    """Card L92: each `aw login <vm> --only <one>` line a client is told to run (status's sign-in lines, NEXT STEPS'
    login._again, the guide's), for each sign-in the schema's pattern names, parses to values a client's login takes,
    --only read as that one."""
    import shlex

    from claude_vm.cli import parse
    from claude_vm.schema import patterns

    kinds = [word for word in ("claude", "github", "tailscale") if patterns.full("sign_in", word)]
    lines = [printer.line(login.LOGIN, {"names": ["alpha"], "only": one}, refused=False, host_flag="") for one in kinds]
    lines += [login._again("alpha", one, flag) for one in kinds for flag in ("", "lab")]
    taken = []
    for line in lines:
        values = parse.read(shlex.split(line)[1:]).values
        given = {key for key, value in values.items() if value not in (None, False, "", ())}
        taken.append((given <= login.TAKEN, values.get(login.ONLY)))
    assert len(kinds) == 3 and taken == [(True, one) for one in kinds + [one for one in kinds for _ in "ab"]], taken


@pytest.mark.parametrize("case", ["neither", "both", "unread"])
def test_a_login_with_no_only_asks_tailscale_and_github_only_where_the_fleet_uses_them(
    tmp_path: Path, case: str
) -> None:
    """Card L92 (X5's 4): with no --only, the fleet's settings as the controller's jobs read them are asked first: with
    vpn none and github_auth false Claude's sign-in alone is asked and no NEXT STEPS line is left; where the fleet uses
    both, Tailscale's start and GitHub's renewal are each followed by the ID a job's answer gives (id), never said to
    have none; a controller that gives no fleet (an earlier release's) is asked all three."""
    fleet = {"neither": {"vpn": "none", "github_auth": False}, "both": {"vpn": "tailscale"}}
    shown = {"settings": {}, "stale": {}} | ({"fleet": fleet[case]} if case in fleet else {})
    joining, joined, _ = _joining("alpha", ("none", "alpha: Tailscale is signed in already.", {}))
    renewal, renewed = _given(1, ("github.delivered", TOOK, {"outcome": "took", "name": "alpha"}))
    reads = [_attempt("alpha", "waiting"), _attempt("alpha", "signed_in")]
    answers = {SETTINGS: [shown], START: [_job(START, "alpha")], COMPLETE: [_job(COMPLETE, "alpha")]}
    answers |= {"signin.read": reads, JOIN: joining[JOIN], RENEW: [renewal]}
    controller = Controller(answers, events={**joined, **renewed})
    got, out, err, _ = _login(tmp_path, {"names": ["alpha"]}, controller, [CODE])
    signed = [START, "signin.read", COMPLETE, "signin.read"]
    assert controller.calls[0] == (SETTINGS, {login.FLEET: True}) and (got, err) == (EXITS["done"], "")
    assert claude.SIGNED.format(name="alpha") in out and "aw login" not in out
    if case == "neither":
        assert controller.methods() == [SETTINGS, *signed]
        return
    assert controller.methods() == [SETTINGS, *signed, JOIN, RENEW]
    assert "alpha: Tailscale is signed in already." in out and f"alpha: {TOOK}" in out


@pytest.mark.parametrize("case", ["it expires", "it is cancelled elsewhere", "a ctrl-c after it expired"])
def test_the_paste_s_prompt_ends_with_its_attempt_and_a_ctrl_c_after_its_expiry_says_it_expired(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """Card L92 (X5's 3): at a terminal the paste's prompt waits only while the attempt does, read each POLL (and just
    after its expires_at: _step's test): one that expired is said expired, one ended otherwise in its state, and
    nothing is cancelled; a Ctrl-C at the prompt once it expired, the cancel refused as not waiting, says it expired,
    never that it was cancelled on the controller."""
    later = int(time.time()) + 3600
    waiting = _attempt("alpha", "waiting", expires_at=later)
    ended = _attempt("alpha", "cancelled" if case == "it is cancelled elsewhere" else "expired", expires_at=later)
    ctrl_c = case == "a ctrl-c after it expired"
    reads = [waiting, ended] if ctrl_c else [waiting, waiting, ended]
    controller = Controller({START: [_job(START, "alpha")], "signin.read": reads, CANCEL: [NOT_WAITING]})
    typing, typed = os.pipe()
    if not ctrl_c:
        monkeypatch.setattr(ask, "terminal", lambda: typing)
    monkeypatch.setattr(login, "POLL", 0.01)
    try:
        values = {"names": ["alpha"], "only": "claude"}
        got, out, err, prompts = _login(tmp_path, values, controller, [KeyboardInterrupt()])
    finally:
        os.close(typing)
        os.close(typed)
    line = "aw login alpha --only claude"
    assert "cancelled on the controller" not in err and out.rstrip().endswith(line)
    if ctrl_c:
        assert (got, controller.methods()) == (EXITS["cancelled"], [START, "signin.read", CANCEL, "signin.read"])
        assert err == login.STOPPED_EXPIRED.format(name="alpha") + "\n"
        return
    assert (got, prompts, controller.methods()) == (EXITS["failed"], [], [START] + ["signin.read"] * 3)
    if case == "it expires":
        assert err == f"{login.CODE_PROMPT}\n" + printer.said(login.EXPIRED, {"name": "alpha", "line": line}) + "\n"
    else:
        said = {"name": "alpha", "state": "cancelled", "line": line}
        assert err == f"{login.CODE_PROMPT}\n" + printer.said(login.ENDED, said) + "\n"


def test_the_paste_waits_a_poll_at_a_time_and_reads_its_attempt_just_after_its_expiry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Card L92: how long the paste's prompt waits before the attempt is read again: POLL, or to GRACE past the
    attempt's expires_at where that comes first; an expiry passed, unread or not a whole number waits POLL."""
    now = 1_700_000_000
    monkeypatch.setattr(login.time, "time", lambda: float(now))
    rows = {None: login.POLL, "soon": login.POLL, now + 3600: login.POLL, now - 5: login.POLL}
    rows[now + 10] = 10 + login.GRACE
    assert {expires: login._step(expires) for expires in rows} == rows


class _Typing(Controller):
    """The controller stood in, the code typed at the terminal (typed, a pipe's end) once the at-th read of the attempt
    is answered."""

    def __init__(self, answers: Mapping[str, list[object]], typed: int, at: int) -> None:
        super().__init__(answers)
        self.typed, self.at = typed, at

    def answer(self, ident: int) -> object:
        got = super().answer(ident)
        if self.calls[ident - 1][0] == names.READ_SIGNIN and self.methods().count(names.READ_SIGNIN) == self.at:
            os.write(self.typed, f"{CODE}\n".encode())
        return got


@pytest.mark.parametrize("case", ["lost reads among the polls", "a lost read past its expiry", "a completing read"])
def test_a_poll_that_fails_or_reads_completing_is_waited_past_and_only_its_expiry_ends_the_unread_prompt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """Review 736's M1 and L1: a read of the attempt that fails while its code is waited for (a lost connection, a
    skew) is said once and waited past, nothing cancelled, the code then taken; once its expires_at and GRACE have
    passed, one that fails ends the prompt said expired, nothing cancelled; a read of completing (its code given on the
    controller's page, refused there) is waited past, never said moved or cancelled."""
    now = int(time.time())
    waiting = _attempt("alpha", "waiting", expires_at=now - 5 if case == "a lost read past its expiry" else now + 3600)
    lost = transport.Lost("a moment's loss")
    polls: list[object] = {
        "lost reads among the polls": [lost, transport.Skewed("another schema"), waiting],
        "a lost read past its expiry": [lost],
        "a completing read": [_attempt("alpha", "completing"), _attempt("alpha", "waiting", again=True)],
    }[case]
    typing, typed = os.pipe()
    reads = [waiting, *polls, _attempt("alpha", "signed_in")]
    answers = {START: [_job(START, "alpha")], COMPLETE: [_job(COMPLETE, "alpha")], names.READ_SIGNIN: reads}
    controller = _Typing(answers, typed, len(polls) + 1)
    monkeypatch.setattr(ask, "terminal", lambda: typing)
    monkeypatch.setattr(login, "POLL", 0.01)
    try:
        got, out, err, prompts = _login(tmp_path, {"names": ["alpha"], "only": "claude"}, controller, [])
    finally:
        os.close(typing)
        os.close(typed)
    line = "aw login alpha --only claude"
    assert CANCEL not in controller.methods() and prompts == [] and "moment" not in out
    if case == "a lost read past its expiry":
        assert (got, controller.methods()) == (EXITS["failed"], [START, names.READ_SIGNIN, names.READ_SIGNIN])
        assert err == f"{login.CODE_PROMPT}\n" + printer.said(login.EXPIRED, {"name": "alpha", "line": line}) + "\n"
        return
    signed = [START, *[names.READ_SIGNIN] * (len(polls) + 1), COMPLETE, names.READ_SIGNIN]
    assert (got, controller.methods()) == (EXITS["done"], signed) and claude.SIGNED.format(name="alpha") in out
    unread = printer.said(login.UNREAD, {"name": "alpha", "why": "a moment's loss"})
    said = f"\n{unread}\n{login.CODE_PROMPT}" if case == "lost reads among the polls" else ""
    assert err == f"{login.CODE_PROMPT}{said}\n"


class _Said(io.StringIO):
    """What the run says, given typed at a terminal's master once words are said: by then its mode is set."""

    def __init__(self, master: int, words: str, given: bytes) -> None:
        super().__init__()
        self.master, self.words, self.given = master, words, given

    def write(self, text: str) -> int:
        if self.given and self.words in text:
            given, self.given = self.given, b""
            os.write(self.master, given)
        return super().write(text)


@pytest.mark.parametrize("case", ["the paste's prompt", "the browser's wait"])
def test_an_enter_typed_before_a_hidden_wait_answers_nothing_and_a_second_line_pasted_in_it_is_gone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """Review 736's M2: the paste's prompt, as the browser's wait, sets its mode and puts it back by TCSAFLUSH's
    changes (8-runs.md's rule for a hidden answer): an Enter typed before it, at a pseudo-terminal of the test's own,
    is flushed, never a blank code that skips the VM or ends the wait; the line after the code pasted is discarded,
    never left for the shell. The pseudo-terminal echoes nothing, so its master holds no output at a change."""
    import pty
    import select
    import termios

    master, slave = pty.openpty()
    found = termios.tcgetattr(slave)
    termios.tcsetattr(slave, termios.TCSANOW, [*found[:3], found[3] & ~termios.ECHO, *found[4:]])
    os.write(master, b"\n")
    browser = case == "the browser's wait"
    first = _whole(_free()) if browser else _attempt("alpha", "waiting")
    reads = [first, _attempt("alpha", "signed_in")]
    controller = Controller({START: [_job(START, "alpha")], COMPLETE: [_job(COMPLETE, "alpha")], "signin.read": reads})
    given = f"{CODE}\nsecond line\n".encode()
    out = _Said(master, login.INSTEAD.format(name="alpha"), given if browser else b"")
    err = _Said(master, login.CODE_PROMPT, b"" if browser else given)
    monkeypatch.setattr(ask, "terminal", lambda: slave)
    monkeypatch.delenv("SSH_CONNECTION", raising=False)
    monkeypatch.setattr(login, "RETURN_SECONDS", 5)
    where = state.Controller(CONTROLLER, "ctl.example", "laptop1", tmp_path)
    left: list[int] = [slave]
    try:
        assert select.select([slave], [], [], 5)[0]
        asked = {"connect": controller.connect, "out": out, "err": err, "answers": True, "browse": lambda page: False}
        got = login.asked(where, tmp_path, {"names": ["alpha"], "only": "claude"}, **asked)
        left = select.select([slave], [], [], 0)[0]
    finally:
        os.close(master)
        os.close(slave)
    sent = [params["code"] for method, params in controller.calls if method == COMPLETE]
    signed = [START, "signin.read", COMPLETE, "signin.read"]
    assert (got, sent, left, controller.methods()) == (EXITS["done"], [CODE], [], signed)
    pasting = claude.PASTE.format(name="alpha", page=PAGE, opens="") in out.getvalue()
    assert (pasting, err.getvalue()) == ((False, "") if browser else (True, f"{login.CODE_PROMPT}\n"))


def test_a_login_with_no_only_at_an_unreachable_controller_connects_once_and_says_so_once(tmp_path: Path) -> None:
    """Review 736's L2: with no --only, a controller that cannot be reached when the fleet's settings are asked is said
    once, after one connection, the run refused and its whole line left; no start is tried."""
    down = Controller({}, unopened=(1, 2, 3))
    got, out, err, _ = _login(tmp_path, {"names": ["alpha", "beta"]}, down)
    assert (got, down.opened, down.calls, err.count(CONTROLLER)) == (EXITS["refused"], 1, [], 1)
    assert out.rstrip().endswith("aw login alpha beta")


def _unused(*_: object) -> Callable[[], None]:
    raise AssertionError("nothing is connected before the login's own module")
