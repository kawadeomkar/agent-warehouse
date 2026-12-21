"""aw login at a controller's client, lib/claude_vm/control/client/login.py (docs/architecture/engine/11-control.md
§16.11, card L21e).

Each VM named is signed in to Claude in turn through the controller's attempts: started, its job followed, read, the
code typed hidden here sent only as the complete's argument, and read again; a refusal or a refused code fails that VM
alone and the next goes on; Enter alone cancels its attempt and skips it; a Ctrl-C at the code cancels the attempt and
stops the run; an agent's device says the link and asks no code. GitHub's and Tailscale's sign-ins are said not built at
a client, which is no failure; --only either of them, no name, or an option a client does not take is refused unasked.
"""

from __future__ import annotations

import io
from collections.abc import Callable, Mapping
from pathlib import Path

import pytest

from claude_vm.control import names
from claude_vm.control.client import follow, login, remote, state, transport
from claude_vm.guest.signin import claude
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

    def __init__(self, answers: Mapping[str, list[object]], jobs: Mapping[str, str] | None = None) -> None:
        self.hello = transport.Hello("3.1.0", 1, frozenset({follow.CANCEL}))
        self.answers = {method: list(each) for method, each in answers.items()}
        self.jobs = dict(jobs or {})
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
        answer = self.answers[method].pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    def call(self, method: str, params: Mapping[str, object]) -> object:
        return self.answer(self.send(method, params))

    def notice(self) -> dict[str, object]:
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
    return {"attempt": machine[0] * 32, "job_id": f"{method[7:]}{machine}{n}".ljust(16, "0")[:16], "state": "x"}


def _login(
    tmp_path: Path,
    values: Mapping[str, object],
    controller: Controller,
    typed: list[str | None | BaseException] | None = None,
    agent: bool = False,
) -> tuple[int, str, str, list[str]]:
    out, err, prompts, given = io.StringIO(), io.StringIO(), [], list(typed or [])

    def read(prompt: str) -> str | None:
        prompts.append(prompt)
        each = given.pop(0)
        if isinstance(each, BaseException):
            raise each
        return each

    where = state.Controller(CONTROLLER, "ctl.example", "laptop1", tmp_path)
    status = login.asked(where, tmp_path, values, connect=controller.connect, out=out, err=err, read=read, agent=agent)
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
    assert err == login.STOPPED.format(name="alpha") + "\n"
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
    ],
)
def test_what_a_client_cannot_sign_in_is_refused_with_nothing_asked(
    tmp_path: Path, values: Mapping[str, object], said: str
) -> None:
    controller = Controller({})
    got, out, err, _ = _login(tmp_path, values, controller)
    assert (got, out, controller.calls) == (EXITS["refused"], "", []) and said in err and err.count("\n") == 1


def test_the_client_routes_login_to_its_own_queue_and_no_more_asks_it_as_a_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[tuple[Mapping[str, object], bool]] = []

    def asked(*_: object, **given: object) -> int:
        seen.append((dict(_[2]) if isinstance(_[2], Mapping) else {}, given.get("agent") is True))
        return 7

    monkeypatch.setattr(login, "asked", asked)
    run = type("Run", (), {"detach": False, "detached_run": False, "set": (), "verbosity": 0})()
    where = state.Controller(CONTROLLER, "ctl.example", "laptop1", tmp_path)
    got = remote.asked(where, tmp_path, VERBS["login"], run, {"names": ["alpha"]}, connect=_unused)
    assert got == 7 and seen == [({"names": ["alpha"]}, False)] and "login" not in remote.JOBS


def _unused(*_: object) -> Callable[[], None]:
    raise AssertionError("nothing is connected before the login's own module")
