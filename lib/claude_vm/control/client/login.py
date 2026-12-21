"""aw login at a controller's client (card L21e; §16.11): Claude's sign-in of each VM named, one after another, by the
controller's attempts (started, read, completed and cancelled through its operations), the code pasted here and sent
only as the complete's argument; GitHub's and Tailscale's sign-ins said not built at a client, which is no failure.
A failed sign-in never ends the run: the next VM is signed in, and the exit is the one a computer's run gives."""

from __future__ import annotations

import re
import secrets
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import IO, Final, NoReturn

from claude_vm.control import names as methods
from claude_vm.control.client import follow, remote, state, transport
from claude_vm.guest.signin import claude, pasted
from claude_vm.schema import patterns, printer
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
JOB_ID: Final = re.compile(patterns.PATTERNS[JOB].text)
NOT_WAITING: Final = methods.NOT_WAITING_SIGNIN
READ: Final = methods.READ_SIGNIN
FORM: Final = f"{methods.COMPLETE_SIGNIN}.{CODE}:value"
MOVING: Final = frozenset({"starting", "completing"})
READS: Final = 20
PAUSE: Final = 0.25
TAKEN: Final = frozenset({NAMES, ONLY, "verbosity"})
LATER_CARDS: Final = {"github": ("GitHub", "L21l"), "tailscale": ("Tailscale", "L21m")}
NOT_BUILT: Final = (
    "{provider}'s sign-in is not built yet at a client of the controller {controller} (card {card}), so it was not"
    " asked, and each VM's stays as it is."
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
NOBODY: Final = "{name}: Claude Code's sign-in was skipped: nobody to ask: run it at a terminal."
UNFORMED: Final = "{name}: that is not the whole code the page shows, <code>#<state>: paste it whole."
JOB_ENDED: Final = "{name}: {ended}."
JOB_SAID: Final = "its job {id} on the controller ended {state}{why}; {logs} shows its log"
MISSED: Final = (
    "its Claude sign-in could not be cancelled on the controller ({why}), so claude waits there until its deadline"
)
UNCANCELLED: Final = f"{{name}}: {MISSED}."
STOPPED: Final = "Stopped: the Claude sign-in of {name} was cancelled on the controller."
STOPPED_UNCANCELLED: Final = f"Stopped at {{name}}: {MISSED}."
LEFT: Final = (
    "Stopped at {name}: what was asked of the controller for it goes on there, and an attempt left waiting ends by"
    " itself at its deadline."
)
NOT_BEGUN: Final = "{names}: not begun: the run is stopping."
CODE_PROMPT: Final = f"{claude.CODE} "

Connect = Callable[[state.Controller, Path], transport.Session]
Read = Callable[[str], str | None]


class _Stopped(Exception):
    """The run stops after this VM: a Ctrl-C at its code or during a job of its, said and its line kept."""


class _Interrupted(Exception):
    """A first Ctrl-C during a followed job, which has ended since."""


class _Unreached(Exception):
    """No connection to the controller opened: said once, and the run stops."""

    def __init__(self, lost: transport.Lost) -> None:
        super().__init__(lost.why)
        self.lost = lost


def asked(
    controller: state.Controller,
    control_dir: Path,
    values: Mapping[str, object],
    *,
    connect: Connect | None = None,
    out: IO[str] | None = None,
    err: IO[str] | None = None,
    read: Read | None = None,
    answers: bool | None = None,
    agent: bool = False,
    detach: bool = False,
) -> int:
    """aw login with values at a client of controller: its exit status, each line said on out or err; read gives the
    code typed hidden after its prompt, and answers whether anyone is there to ask (a terminal the run holds where
    None); an agent's device starts each attempt and says its link, never asking a code; --detach is refused."""
    from claude_vm.control.client import control
    from claude_vm.runs import ask

    out, err = out or sys.stdout, err or sys.stderr
    named = {"controller": controller.controller}
    given = values.get(NAMES)
    names = [str(name) for name in given] if isinstance(given, (list, tuple)) else []
    only = values.get(ONLY)
    command = Line(LOGIN, {NAMES: names, **({"only": only} if isinstance(only, str) else {})}, host_flag="")
    extra = sorted(key for key, value in values.items() if key not in TAKEN and value not in (None, False, "", ()))
    if detach or extra:
        option = "--detach" if detach else f"--{extra[0].replace('_', '-')}"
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
            print(printer.said(NOT_BUILT, {**named, "provider": provider, "card": card}), file=out)
    there = ask.terminal() is not None if answers is None else answers
    queue = _Queue(controller, control_dir, connect or transport.connect, out, err, read or control._hidden)
    queue.agent, queue.answers = agent, there
    return queue.signed(names)


def _again(name: str) -> str:
    """name's NEXT STEPS line: its Claude sign-in asked again."""
    return printer.line(LOGIN, {NAMES: [name], "only": claude.MATTER}, refused=False, host_flag="")


class _Drawn:
    """What a followed job's events said of its failure: the last failed step's words, else its end's."""

    def __init__(self) -> None:
        self.step, self.end = "", ""

    def draw(self, event: Mapping[str, object]) -> None:
        kind, text, data = event.get("kind"), event.get("text"), event.get("data")
        outcome = data.get("outcome") if isinstance(data, Mapping) else None
        if not isinstance(text, str) or not text.strip():
            return
        if kind == "end" and event.get("machine") is None:
            self.end = one_line(text, 300)
        elif outcome == "failed":
            self.step = one_line(text, 300)

    @property
    def why(self) -> str:
        return self.step or self.end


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
    ) -> None:
        self.controller, self.control_dir, self.connect = controller, control_dir, connect
        self.out, self.err, self.read = out, err, read
        self.agent, self.answers, self.interrupted = False, True, False
        self.left: list[str] = []
        self.made: list[transport.Session] = []

    def signed(self, names: Sequence[str]) -> int:
        """Each of names signed in to Claude, one after another: the exit a computer's run gives, failed where any
        failed, cancelled where a Ctrl-C stopped it, refused where the controller could not be reached; the VMs not
        begun named."""
        from claude_vm.runs import live
        from claude_vm.text import banner

        failed, stopped, unreached = False, False, False
        for index, name in enumerate(names):
            try:
                failed = not self._one(name) or failed
            except _Stopped:
                stopped = True
            except KeyboardInterrupt:
                print(printer.said(LEFT, {"name": name}), file=self.err)
                self.left.append(_again(name))
                stopped = True
            except _Unreached as gone:
                print(remote._unreached(self.controller, gone.lost), file=self.err)
                self.left.append(_again(name))
                unreached = True
            if (stopped or unreached) and names[index + 1 :]:
                print(NOT_BEGUN.format(names=", ".join(names[index + 1 :])), file=self.err)
            if stopped or unreached:
                break
        if self.left:
            print(banner(self.left, live.NEXT_STEPS), file=self.out, end="")
        if unreached:
            return EXITS["refused"]
        if stopped:
            return EXITS["cancelled"]
        return EXITS["failed"] if failed else EXITS["done"]

    def _one(self, name: str) -> bool:
        """name's sign-in: whether it ended without a failure (signed in, skipped, or left waiting for a person); any
        failure after its start cancels its attempt."""
        line = _again(name)
        if not (self.agent or self.answers):
            print(printer.said(NOBODY, {"name": name}), file=self.out)
            self.left.append(line)
            return True
        try:
            begun = self._call(methods.START_SIGNIN, {MACHINE: name, **self._id()})
        except (transport.Answered, transport.Lost, transport.Skewed) as error:
            return self._failed(name, "", line, error)
        attempt = str(begun.get(ATTEMPT, "")) if isinstance(begun, Mapping) else ""
        try:
            self._after(name, begun)
            found = self._read(attempt)
            return self._attended(name, attempt, found, line)
        except _Interrupted:
            self._stop(name, attempt, line)
        except (transport.Answered, transport.Lost, transport.Skewed) as error:
            return self._failed(name, attempt, line, error)

    def _failed(self, name: str, attempt: str, line: str, error: Exception) -> bool:
        """A refusal or a lost connection at name said, and its attempt, where one began, cancelled: False."""
        if isinstance(error, transport.Answered):
            command = Line(LOGIN, {NAMES: [name]}, host_flag="")
            message = one_line(error.message, 400)
            print(printer.said(remote.REFUSED, {"command": command, "message": message}), file=self.err)
        else:
            why = one_line(error.why if isinstance(error, transport.Lost) else str(error), 400)
            print(printer.said(LOST, {"name": name, "why": why, "line": line}), file=self.err)
        missed = self._cancelled(attempt) if attempt else ""
        if missed:
            print(printer.said(UNCANCELLED, {"name": name, "why": missed}), file=self.err)
        self.left.append(line)
        if self.interrupted:
            raise _Stopped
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
            code = self._code(name, attempt, line)
            if code is None:
                return self._skipped(name, attempt, line)
            try:
                sent = self._call(methods.COMPLETE_SIGNIN, {ATTEMPT: attempt, CODE: code.reveal(), **self._id()})
            except transport.Answered as answered:
                if answered.code != FORM:
                    raise
                print(printer.said(UNFORMED, {"name": name}), file=self.out)
                found = {**found, "again": True}
                continue
            self._after(name, sent)
            found = self._read(attempt)
            if found.get("state") == "waiting" and found.get("again"):
                said = one_line(found.get("said"), 400)
                print(claude.AGAIN.format(name=name, said=said), file=self.out)

    def _skipped(self, name: str, attempt: str, line: str) -> bool:
        """No code given: the attempt cancelled, a miss said; whether it was."""
        missed = self._cancelled(attempt)
        if missed:
            print(printer.said(UNCANCELLED, {"name": name, "why": missed}), file=self.err)
        print(printer.said(claude.SKIPPED, {"name": name, "login": line}), file=self.out)
        self.left.append(line)
        if self.interrupted:
            raise _Stopped
        return not missed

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

    def _code(self, name: str, attempt: str, line: str) -> Secret | None:
        try:
            typed = self.read(CODE_PROMPT)
        except UnicodeDecodeError:
            typed = None
        except KeyboardInterrupt:
            self._stop(name, attempt, line)
        return None if typed is None else pasted(Secret(typed))

    def _stop(self, name: str, attempt: str, line: str) -> NoReturn:
        """A Ctrl-C at name: its attempt cancelled, what that came to said, its line kept, and the run stopped."""
        missed = self._cancelled(attempt) if attempt else ""
        sentence = STOPPED_UNCANCELLED if missed else STOPPED if attempt else LEFT
        print(printer.said(sentence, {"name": name, "why": missed}), file=self.err)
        self.left.append(line)
        raise _Stopped from None

    def _cancelled(self, attempt: str) -> str:
        """The attempt cancelled on the controller and its job followed to its end: "" where it ended so (or waited no
        more), else why not."""
        try:
            job, ended, why = self._followed(self._call(methods.CANCEL_SIGNIN, {ATTEMPT: attempt, **self._id()}), True)
        except transport.Answered as answered:
            return "" if answered.code == NOT_WAITING else one_line(answered.message, 400)
        except (transport.Lost, transport.Skewed) as lost:
            return one_line(lost.why if isinstance(lost, transport.Lost) else str(lost), 400)
        except _Unreached as gone:
            return one_line(gone.lost.why, 400)
        return "" if ended == "succeeded" else _job_said(job, ended, why)

    def _after(self, name: str, answer: object) -> None:
        """A start's or complete's job followed to its end: a failed one said, with its why and its log's line."""
        job, ended, why = self._followed(answer)
        if ended != "succeeded":
            print(printer.said(JOB_ENDED, {"name": name, "ended": _job_said(job, ended, why)}), file=self.err)

    def _followed(self, answer: object, cancelling: bool = False) -> tuple[str, str, str]:
        """The job answer names followed to its end: its ID, how it ended and what its events said of a failure. A
        second Ctrl-C stops following (KeyboardInterrupt); a first, once the job has ended, stops the run but where
        the job was a cancel's."""
        job = answer.get(JOB) if isinstance(answer, Mapping) else None
        if not isinstance(job, str) or not JOB_ID.fullmatch(job):
            raise transport.Lost("the controller answered with no job's ID")
        drawn = _Drawn()
        try:
            ended = follow.follow(job, drawn.draw, self._opened, say=lambda line: print(line, file=self.err))
        finally:
            while self.made:
                self.made.pop().close()
        if ended.stopped:
            raise KeyboardInterrupt
        if ended.lost or ended.skewed:
            raise transport.Lost(ended.lost or ended.skewed)
        if ended.interrupted:
            self.interrupted = True
            if not cancelling:
                raise _Interrupted
        return job, str(ended.state or ""), drawn.why

    def _read(self, attempt: str) -> Mapping[str, object]:
        """The attempt as the controller shows it, read again a while where its job's end has not reached it yet."""
        found: object = None
        for _ in range(READS):
            found = self._call(READ, {ATTEMPT: attempt})
            if not isinstance(found, Mapping):
                raise transport.Lost("the controller answered the attempt's read with no attempt")
            if found.get("state") not in MOVING:
                return found
            time.sleep(PAUSE)
        assert isinstance(found, Mapping)
        return found

    def _call(self, method: str, params: Mapping[str, object]) -> object:
        try:
            session = self._session()
        except transport.Lost as lost:
            raise _Unreached(lost) from None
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


def _job_said(job: str, ended: str, why: str) -> str:
    """A job's end other than succeeded, for a sentence: its ID, state, why and the line that shows its log."""
    logs = Line("logs", {remote.JOB: job}, host_flag="")
    said = {"id": job, "state": ended or "unread", "why": f": {why}" if why else "", "logs": logs}
    return printer.said(JOB_SAID, said)
