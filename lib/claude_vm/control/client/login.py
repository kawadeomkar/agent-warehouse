"""aw login at a controller's client (card L21e; §16.11): Claude's sign-in of each VM named, one after another, by the
controller's attempts (started, read, completed and cancelled through its operations), the code pasted here and sent
only as the complete's argument; GitHub's and Tailscale's sign-ins said not built at a client, which is no failure.
A failed sign-in never ends the run: the next VM is signed in, and the exit is the one a computer's run gives."""

from __future__ import annotations

import secrets
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import IO, Final

from claude_vm.control import names as methods
from claude_vm.control.client import follow, remote, state, transport
from claude_vm.guest.signin import claude, pasted
from claude_vm.schema import printer
from claude_vm.schema.words import EXITS, Line
from claude_vm.secret import Secret
from claude_vm.text import one_line, plain_text

LOGIN: Final = "login"
ONLY: Final = "sign_in"
NAMES: Final = "names"
ATTEMPT: Final = "attempt"
MACHINE: Final = "machine"
CODE: Final = "code"
JOB: Final = "job_id"
NOT_WAITING: Final = "signin.not_waiting"
READ: Final = "signin.read"
TAKEN: Final = frozenset({NAMES, ONLY, "verbosity"})
LATER_CARDS: Final = {"github": ("GitHub", "L21l"), "tailscale": ("Tailscale", "L21m")}
NOT_BUILT: Final = (
    "{provider}'s sign-in is not built yet at a client of the controller {controller} (card {card}), so it was not"
    " asked: {line} at the controller's page or a later release signs it in."
)
ONLY_NOT_BUILT: Final = (
    "error: {command}: {provider}'s sign-in is not built yet at a client of the controller {controller} (card {card}):"
    " nothing was asked of it"
)
UNNAMED: Final = (
    "error: {command} names no VM: at a client of the controller {controller} a login signs in the VMs it names, and"
    " {status} reads how every VM is signed in: nothing was asked of it"
)
OPTION: Final = (
    "error: {command}: {option} is not built yet for a login at a client of the controller {controller}: nothing was"
    " asked of it"
)
LOST: Final = (
    "{name}: the connection to the controller ended during its Claude sign-in ({why}). {line} signs it in later."
)
ENDED: Final = "{name}: the Claude sign-in ended {state} before a code was given. {line} signs it in later."
AGENT: Final = (
    "{name}: Claude Code's sign-in waits at {page}: a person completes it on the controller {controller}'s page, which"
    " an agent cannot. {line} starts another once it has ended."
)
STOPPED: Final = "Stopped: the Claude sign-in of {name} was cancelled on the controller."
UNCANCELLED: Final = (
    "Stopped: the Claude sign-in of {name} could not be cancelled ({why}), and it ends by itself at its deadline."
)
LEFT: Final = (
    "Stopped at {name}: what was asked of the controller for it goes on there, and an attempt left waiting ends by"
    " itself at its deadline."
)
CODE_PROMPT: Final = f"{claude.CODE} "

Connect = Callable[[state.Controller, Path], transport.Session]
Read = Callable[[str], str | None]


class _Stopped(Exception):
    """A Ctrl-C at the code's question: the run stops after this VM's attempt is cancelled."""


def asked(
    controller: state.Controller,
    control_dir: Path,
    values: Mapping[str, object],
    *,
    connect: Connect | None = None,
    out: IO[str] | None = None,
    err: IO[str] | None = None,
    read: Read | None = None,
    agent: bool = False,
) -> int:
    """aw login with values at a client of controller: its exit status, each line said on out or err; read gives the
    code typed hidden after its prompt, None with no terminal; an agent's device starts each attempt and says its
    link, never asking a code."""
    from claude_vm.control.client import control

    out, err = out or sys.stdout, err or sys.stderr
    named = {"controller": controller.controller}
    given = values.get(NAMES)
    names = [str(name) for name in given] if isinstance(given, (list, tuple)) else []
    only = values.get(ONLY)
    command = Line(LOGIN, {NAMES: names, **({"only": only} if isinstance(only, str) else {})}, host_flag="")
    extra = sorted(key for key, value in values.items() if key not in TAKEN and value not in (None, False, "", ()))
    if extra:
        option = f"--{extra[0].replace('_', '-')}"
        print(printer.said(OPTION, {**named, "command": command, "option": option}), file=err)
        return EXITS["refused"]
    if isinstance(only, str) and only in LATER_CARDS:
        provider, card = LATER_CARDS[only]
        print(printer.said(ONLY_NOT_BUILT, {**named, "command": command, "provider": provider, "card": card}), file=err)
        return EXITS["refused"]
    if not names:
        status = Line("status", {"only": "sign-ins"}, host_flag="")
        print(printer.said(UNNAMED, {**named, "command": command, "status": status}), file=err)
        return EXITS["refused"]
    if only is None:
        for provider, card in LATER_CARDS.values():
            line = Line(LOGIN, {NAMES: names}, host_flag="")
            print(printer.said(NOT_BUILT, {**named, "provider": provider, "card": card, "line": line}), file=out)
    queue = _Queue(controller, control_dir, connect or transport.connect, out, err, read or control._hidden, agent)
    return queue.signed(names)


class _Queue:
    """Each VM's attempt asked of the controller in turn, what it ended said, and NEXT STEPS' lines kept."""

    def __init__(
        self,
        controller: state.Controller,
        control_dir: Path,
        connect: Connect,
        out: IO[str],
        err: IO[str],
        read: Read,
        agent: bool,
    ) -> None:
        self.controller, self.control_dir, self.connect = controller, control_dir, connect
        self.out, self.err, self.read, self.agent = out, err, read, agent
        self.left: list[str] = []
        self.made: list[transport.Session] = []

    def signed(self, names: Sequence[str]) -> int:
        """Each of names signed in to Claude, one after another: the exit a computer's run gives, failed where any
        failed, cancelled where a Ctrl-C stopped it."""
        from claude_vm.runs import live
        from claude_vm.text import banner

        failed, stopped = False, False
        for name in names:
            try:
                failed = not self._one(name) or failed
            except _Stopped:
                stopped = True
            except KeyboardInterrupt:
                print(printer.said(LEFT, {"name": name}), file=self.err)
                stopped = True
            if stopped:
                break
        if self.left:
            print(banner(self.left, live.NEXT_STEPS), file=self.out, end="")
        if stopped:
            return EXITS["cancelled"]
        return EXITS["failed"] if failed else EXITS["done"]

    def _one(self, name: str) -> bool:
        """name's sign-in: whether it ended without a failure (signed in, skipped, or left waiting for a person)."""
        line = printer.line(LOGIN, {NAMES: [name], "only": claude.MATTER}, refused=False, host_flag="")
        command = Line(LOGIN, {NAMES: [name]}, host_flag="")
        try:
            begun = self._call(methods.START_SIGNIN, {MACHINE: name, **self._id()})
            attempt = str(begun.get(ATTEMPT, "")) if isinstance(begun, Mapping) else ""
            self._followed(begun)
            found = self._read(attempt)
            return self._attended(name, attempt, found, line)
        except transport.Answered as answered:
            message = one_line(answered.message, 400)
            print(printer.said(remote.REFUSED, {"command": command, "message": message}), file=self.err)
        except (transport.Lost, transport.Skewed) as lost:
            why = one_line(lost.why if isinstance(lost, transport.Lost) else str(lost), 400)
            print(printer.said(LOST, {"name": name, "why": why, "line": line}), file=self.err)
        self.left.append(line)
        return False

    def _attended(self, name: str, attempt: str, found: Mapping[str, object], line: str) -> bool:
        while True:
            state_, page = str(found.get("state", "")), str(found.get("page", ""))
            if state_ == "signed_in":
                print(claude.SIGNED.format(name=name), file=self.out)
                return True
            if state_ != "waiting":
                return self._ended(name, found, line)
            if self.agent:
                said = {"name": name, "page": plain_text(page), "controller": self.controller.controller, "line": line}
                print(printer.said(AGENT, said), file=self.out)
                self.left.append(line)
                return True
            if not found.get("again"):
                print(claude.PASTE.format(name=name, page=plain_text(page), opens=""), file=self.out)
            code = self._code(name, attempt)
            if code is None:
                self._cancelled(attempt)
                print(printer.said(claude.SKIPPED, {"name": name, "login": line}), file=self.out)
                self.left.append(line)
                return True
            sent = self._call(methods.COMPLETE_SIGNIN, {ATTEMPT: attempt, CODE: code.reveal(), **self._id()})
            self._followed(sent)
            found = self._read(attempt)
            if found.get("state") == "waiting" and found.get("again"):
                said = one_line(found.get("said"), 400)
                print(claude.AGAIN.format(name=name, said=said), file=self.out)

    def _ended(self, name: str, found: Mapping[str, object], line: str) -> bool:
        said = one_line(found.get("said"), 400)
        if said:
            sentence = said if said.endswith((".", "!", "?")) else f"{said}."
            print(printer.said(claude.LATER, {"said": f"{name}: {sentence}", "login": line}), file=self.err)
        else:
            state_ = one_line(found.get("state"), 32) or "unread"
            print(printer.said(ENDED, {"name": name, "state": state_, "line": line}), file=self.err)
        self.left.append(line)
        return False

    def _code(self, name: str, attempt: str) -> Secret | None:
        try:
            typed = self.read(CODE_PROMPT)
        except UnicodeDecodeError:
            typed = None
        except KeyboardInterrupt:
            why = self._cancelled(attempt)
            sentence = UNCANCELLED if why else STOPPED
            print(printer.said(sentence, {"name": name, "why": why}), file=self.err)
            raise _Stopped from None
        return None if typed is None else pasted(Secret(typed))

    def _cancelled(self, attempt: str) -> str:
        """The attempt cancelled on the controller and its job followed to its end: "" or why it was not."""
        try:
            self._followed(self._call(methods.CANCEL_SIGNIN, {ATTEMPT: attempt, **self._id()}))
        except transport.Answered as answered:
            return "" if answered.code == NOT_WAITING else one_line(answered.message, 400)
        except (transport.Lost, transport.Skewed) as lost:
            return one_line(lost.why if isinstance(lost, transport.Lost) else str(lost), 400)
        return ""

    def _followed(self, answer: object) -> None:
        job = answer.get(JOB) if isinstance(answer, Mapping) else None
        if not isinstance(job, str):
            raise transport.Lost("the controller answered with no job's ID")
        try:
            ended = follow.follow(job, lambda _: None, self._opened, say=lambda line: print(line, file=self.err))
        finally:
            while self.made:
                self.made.pop().close()
        if ended.stopped:
            raise KeyboardInterrupt
        if ended.lost or ended.skewed:
            raise transport.Lost(ended.lost or ended.skewed)

    def _read(self, attempt: str) -> Mapping[str, object]:
        found = self._call(READ, {ATTEMPT: attempt})
        if not isinstance(found, Mapping):
            raise transport.Lost("the controller answered the attempt's read with no attempt")
        return found

    def _call(self, method: str, params: Mapping[str, object]) -> object:
        session = self._session()
        try:
            return session.call(method, params)
        finally:
            session.close()

    def _session(self) -> transport.Session:
        return self.connect(self.controller, self.control_dir)

    def _opened(self) -> transport.Session:
        self.made.append(self._session())
        return self.made[-1]

    @staticmethod
    def _id() -> dict[str, str]:
        return {remote.REQUEST_ID: secrets.token_hex(16)}
