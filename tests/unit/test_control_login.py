"""aw login at a controller's client, lib/claude_vm/control/client/login.py (docs/architecture/engine/11-control.md
§16.11, card L21e).

Each VM named is signed in to Claude in turn through the controller's attempts: started, its job followed, read, the
code typed hidden here sent only as the complete's argument, and read again; a refusal or a refused code fails that VM
alone and the next goes on; Enter alone cancels its attempt and skips it; a Ctrl-C at the code cancels the attempt and
stops the run; an agent's device says the link and asks no code. GitHub's and Tailscale's sign-ins are said not built at
a client, which is no failure; --only either of them, no name, or an option a client does not take is refused unasked.
Review 652's round: a cancel that misses said, a Ctrl-C during a job stopping the run, a code of another form asked
again and any other failure cancelling the attempt, NEXT STEPS and the VMs not begun, nothing started with nobody to
ask, a failed job's why and log, an unreachable controller said once, --detach refused, a read before the job's end.
"""

from __future__ import annotations

import hashlib
import io
from collections.abc import Callable, Mapping
from pathlib import Path

import pytest

from claude_vm.control import names
from claude_vm.control.client import follow, login, remote, state, transport
from claude_vm.guest.signin import claude
from claude_vm.runs import ask
from claude_vm.schema import printer
from claude_vm.schema.words import EXITS, VERBS

CONTROLLER = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
PAGE = "https://claude.ai/oauth/authorize?code=true&client_id=x&state=s"
CODE = "the-code#the-state"
START, COMPLETE, CANCEL = names.START_SIGNIN, names.COMPLETE_SIGNIN, names.CANCEL_SIGNIN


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
    ) -> None:
        self.hello = transport.Hello("3.1.0", 1, frozenset({follow.CANCEL}))
        self.answers = {method: list(each) for method, each in answers.items()}
        self.jobs = dict(jobs or {})
        self.interrupts = dict(interrupts or {})
        self.events = {job: list(each) for job, each in (events or {}).items()}
        self.seq = 0
        self.calls: list[tuple[str, dict[str, object]]] = []
        self.following = ""
        self.opened = self.closed = 0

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
        return self

    def methods(self) -> list[str]:
        return [method for method, _ in self.calls if method != follow.FOLLOW]


def _job(method: str, machine: str, n: int = 1) -> dict[str, object]:
    ident = hashlib.sha256(f"{method} {machine} {n}".encode()).hexdigest()[:16]
    return {"attempt": machine[0] * 32, "job_id": ident, "state": "x"}


def _login(
    tmp_path: Path,
    values: Mapping[str, object],
    controller: Controller,
    typed: list[str | None | BaseException] | None = None,
    agent: bool = False,
    answers: bool | None = True,
    detach: bool = False,
) -> tuple[int, str, str, list[str]]:
    out, err, prompts, given = io.StringIO(), io.StringIO(), [], list(typed or [])

    def read(prompt: str) -> str | None:
        prompts.append(prompt)
        each = given.pop(0)
        if isinstance(each, BaseException):
            raise each
        return each

    where = state.Controller(CONTROLLER, "ctl.example", "laptop1", tmp_path)
    asked = {"connect": controller.connect, "out": out, "err": err, "read": read, "agent": agent, "detach": detach}
    status = login.asked(where, tmp_path, values, answers=answers, **asked)
    assert controller.closed >= controller.opened
    return status, out.getvalue(), err.getvalue(), prompts


def test_each_vm_is_signed_in_in_turn_its_code_sent_only_to_the_complete_and_a_refusal_fails_that_vm_alone(
    tmp_path: Path,
) -> None:
    taken = transport.Answered("signin.taken", "an attempt to sign this machine in is under way", {})
    again = _attempt("alpha", "waiting", again=True, said="paste the whole code")
    reads = [_attempt("alpha", "waiting"), again, _attempt("alpha", "signed_in")]
    controller = Controller(
        {START: [_job(START, "alpha"), taken], COMPLETE: [_job(COMPLETE, "alpha"), _job(COMPLETE, "alpha", 2)]}
        | {"signin.read": reads}
    )
    got, out, err, prompts = _login(tmp_path, {"names": ["alpha", "beta"]}, controller, ["  part  ", CODE])
    assert got == EXITS["failed"] and prompts == [login.CODE_PROMPT] * 2
    assert controller.methods() == [START, "signin.read", COMPLETE, "signin.read", COMPLETE, "signin.read", START]
    sent = [params for method, params in controller.calls if method == COMPLETE]
    assert [params["code"] for params in sent] == ["part", CODE]
    assert all(CODE not in str(params) for method, params in controller.calls if method != COMPLETE)
    assert CODE not in out + err
    lines = out.splitlines()
    assert lines[0].startswith("GitHub's sign-in is not built yet") and "(card L21l)" in lines[0]
    assert lines[1].startswith("Tailscale's sign-in is not built yet") and "(card L21m)" in lines[1]
    assert lines[2] == claude.PASTE.format(name="alpha", page=PAGE, opens="")
    assert claude.AGAIN.format(name="alpha", said="paste the whole code") in lines
    assert claude.SIGNED.format(name="alpha") in lines and lines.count(lines[2]) == 1
    assert err == "error: the controller refused aw login beta: an attempt to sign this machine in is under way\n"
    assert out.rstrip().endswith("aw login beta --only claude")


def test_enter_alone_cancels_the_attempt_and_skips_the_vm_and_a_refused_code_fails_it_in_claude_s_words(
    tmp_path: Path,
) -> None:
    refused = _attempt("beta", "failed", said="Couldn't log in: That code wasn't accepted")
    reads = [_attempt("beta", "waiting"), refused, _attempt("alpha", "waiting")]
    controller = Controller(
        {START: [_job(START, "beta"), _job(START, "alpha")], CANCEL: [_job(CANCEL, "alpha")]}
        | {COMPLETE: [_job(COMPLETE, "beta")], "signin.read": reads}
    )
    got, out, err, _ = _login(tmp_path, {"names": ["beta", "alpha"], "sign_in": "claude"}, controller, [CODE, None])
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
    assert got == EXITS["cancelled"] and controller.methods() == [START, "signin.read", CANCEL]
    assert err == login.STOPPED.format(name="alpha") + "\n" + login.NOT_BEGUN.format(names="beta") + "\n"
    assert out.rstrip().endswith("aw login alpha --only claude")
    agent = Controller({START: [_job(START, "alpha")], "signin.read": [_attempt("alpha", "waiting")]})
    got, out, _, prompts = _login(tmp_path, {"names": ["alpha"]}, agent, agent=True)
    assert (got, prompts, agent.methods()) == (EXITS["done"], [], [START, "signin.read"])
    assert f"alpha: Claude Code's sign-in waits at {PAGE}: a person completes it" in out


@pytest.mark.parametrize(
    ("values", "said"),
    [
        ({"names": ["alpha"], "sign_in": "github"}, "GitHub's sign-in is not built yet"),
        ({"names": ["alpha"], "sign_in": "tailscale"}, "Tailscale's sign-in is not built yet"),
        ({}, "aw login names no VM"),
        ({"names": ["alpha"], "take_over_past": "1h"}, "--take-over-past is not built yet"),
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
    answers = {START: [_job(START, "alpha")], "signin.read": [_attempt("alpha", "waiting")], CANCEL: [job]}
    given = answers if cancel == "failed" else answers | {CANCEL: [cancel]}
    controller = Controller(given, jobs={str(job["job_id"]): "failed"}, events=_failed(str(job["job_id"])))
    got, out, err, _ = _login(tmp_path, {"names": ["alpha"], "sign_in": "claude"}, controller, [typed])
    why = HELD.message if cancel is HELD else login._job_said(str(job["job_id"]), "failed", FAILED_WHY)
    assert got == exit_ and printer.said(sentence, {"name": "alpha", "why": why}) in err, err
    assert ("aw logs" in why) == (cancel == "failed") and out.rstrip().endswith("aw login alpha --only claude")


@pytest.mark.parametrize(
    ("method", "times", "said"), [(START, 1, login.STOPPED), (COMPLETE, 1, login.STOPPED), (START, 2, login.LEFT)]
)
def test_a_ctrl_c_during_a_job_stops_the_run_once_the_job_ends_and_next_steps_keep_the_vm(
    tmp_path: Path, method: str, times: int, said: str
) -> None:
    """Review 652's H2, M1 and L1: one Ctrl-C during the start's or the complete's job cancels that job and, once it
    has ended, the attempt, stopping the run (130); a second stops following; no next VM is begun, and each is
    named."""
    started, completed = _job(START, "alpha"), _job(COMPLETE, "alpha")
    job = str((started if method == START else completed)["job_id"])
    answers = {START: [started], COMPLETE: [completed], CANCEL: [_job(CANCEL, "alpha")]}
    reads = {"signin.read": [_attempt("alpha", "waiting")]}
    controller = Controller(answers | reads, jobs={job: "cancelled"}, interrupts={job: times})
    got, out, err, _ = _login(tmp_path, {"names": ["alpha", "beta", "gamma"], "sign_in": "claude"}, controller, [CODE])
    methods = controller.methods()
    assert got == EXITS["cancelled"] and methods.count(START) == 1 and follow.CANCEL in methods
    assert (CANCEL in controller.methods()) == (times == 1)
    assert printer.said(said, {"name": "alpha", "why": ""}) in err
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
    got, out, err, prompts = _login(tmp_path, {"names": ["alpha"], "sign_in": "claude"}, again, ["no-hash", CODE])
    assert (got, err, prompts) == (EXITS["done"], "", [login.CODE_PROMPT] * 2)
    assert printer.said(login.UNFORMED, {"name": "alpha"}) in out and claude.SIGNED.format(name="alpha") in out
    for complete, read in ((HELD, []), (_job(COMPLETE, "alpha"), [transport.Lost("the connection was reset")])):
        answers = {START: [_job(START, "alpha")], COMPLETE: [complete], CANCEL: [_job(CANCEL, "alpha")]}
        failing = Controller(answers | {"signin.read": [_attempt("alpha", "waiting"), *read]})
        got, out, err, _ = _login(tmp_path, {"names": ["alpha"], "sign_in": "claude"}, failing, [CODE])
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
    got, out, err, _ = _login(tmp_path, {"names": ["alpha", "beta"], "sign_in": "claude"}, nobody, answers=None)
    assert (got, nobody.calls, err) == (EXITS["done"], [], "")
    assert printer.said(login.NOBODY, {"name": "beta"}) in out and out.rstrip().endswith("aw login beta --only claude")
    started = _job(START, "alpha")
    gone = _attempt("alpha", "failed", said="its job ended failed before claude answered")
    jobs = {str(started["job_id"]): "failed"}
    failing = Controller({START: [started], "signin.read": [gone]}, jobs=jobs, events=_failed(str(started["job_id"])))
    got, _, err, _ = _login(tmp_path, {"names": ["alpha"], "sign_in": "claude"}, failing)
    assert got == EXITS["failed"] and login._job_said(str(started["job_id"]), "failed", FAILED_WHY) in err

    class Unreachable(Controller):
        def connect(self, controller: state.Controller, folder: Path) -> Controller:
            raise transport.Lost("connection refused")

    down = Unreachable({})
    got, out, err, _ = _login(tmp_path, {"names": ["alpha", "beta"], "sign_in": "claude"}, down)
    assert got == EXITS["refused"] and err.count(CONTROLLER) == 1 and login.NOT_BEGUN.format(names="beta") in err
    monkeypatch.setattr(login, "PAUSE", 0)
    reads = [_attempt("alpha", state_) for state_ in ("starting", "waiting", "completing", "signed_in")]
    moving = Controller({START: [_job(START, "alpha")], COMPLETE: [_job(COMPLETE, "alpha")], "signin.read": reads})
    got, out, _, prompts = _login(tmp_path, {"names": ["alpha"], "sign_in": "claude"}, moving, [CODE])
    assert (got, prompts, moving.methods().count("signin.read")) == (EXITS["done"], [login.CODE_PROMPT], 4)


def _unused(*_: object) -> Callable[[], None]:
    raise AssertionError("nothing is connected before the login's own module")
