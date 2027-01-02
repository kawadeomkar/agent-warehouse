"""aw login at a controller's client (cards L21e, L21o, L21k, L21m, L21l, L92; §16.11): each VM named in turn, Claude's
sign-in by the controller's attempts, completed by the browser's return here or a pasted code, sent only as the
complete's argument, then Tailscale's web login by a start job and a check job, then the controller's GitHub token
given to them all (L21l), each where the fleet uses it. A failed sign-in never ends the run; a Ctrl-C does, and so does
a controller never reached. The exit is the one a computer's run gives."""

from __future__ import annotations

import contextlib
import os
import re
import secrets
import sys
import time
from collections.abc import Callable, Generator, Mapping, Sequence
from pathlib import Path
from typing import IO, Any, Final, NoReturn, override

from claude_vm.control import names as methods
from claude_vm.control.client import follow, remote, state, transport
from claude_vm.guest.signin import claude, pasted
from claude_vm.schema import patterns, printer
from claude_vm.schema.words import EXITS, VERBS, Line
from claude_vm.secret import Secret
from claude_vm.text import one_line, plain_text

LOGIN: Final = "login"
ONLY: Final = next(str(option.field) for option in VERBS[LOGIN].options if option.long == "only")
NAMES: Final = "names"
ATTEMPT: Final = "attempt"
MACHINE: Final = "machine"
CODE: Final = "code"
JOB: Final = "job_id"
ID: Final = "id"
JOB_ID: Final = re.compile(patterns.PATTERNS[JOB].text)
NOT_WAITING: Final = methods.NOT_WAITING_SIGNIN
UNKNOWN: Final = "signin.unknown"
READ: Final = methods.READ_SIGNIN
FORM: Final = f"{methods.COMPLETE_SIGNIN}.{CODE}:value"
MOVING: Final = frozenset({"starting", "completing"})
ENDS: Final = frozenset({"cancelled", "failed", "expired"})
READS: Final = 20
PAUSE: Final = 0.25
RETURN_SECONDS: Final = 300
STEP: Final = 0.25
POLL: Final = 30.0
GRACE: Final = 1.0
SETTINGS: Final = "settings"
FLEET: Final = "fleet"
VPN: Final = "vpn"
GITHUB_AUTH: Final = "github_auth"
QUIET: Final = 2.0
BACK: Final = "Claude Code's sign-in goes on in the terminal that asked for it. This page can be closed."
NOT_OURS: Final = "Not this sign-in's address."
TAKEN: Final = frozenset({NAMES, ONLY, printer.HOST, "verbosity"})
GITHUB: Final = "github"
GIVES: Final = "Giving the controller's GitHub token to {names}."
GIVE_FIRST: Final = (
    "No GitHub login is kept on the controller, so it signs in to GitHub first: enter the code it shows at GitHub's"
    " page. The controller waits up to 15 minutes, and a Ctrl-C ends that wait."
)
GIVE_UNKEPT: Final = "GitHub: {said}. {line} signs it in at this terminal and gives the token."
GIVE_FAILED: Final = "GitHub's token was not given to every VM named: {why}. {line} tries again."
GIVE_AGENT: Final = "GitHub's token is given at a person's terminal, never by an agent: {line} there."
GIVE_STOPPED: Final = "Stopped while GitHub's token was given: {line} gives it again."
GIVE_OFF: Final = "github_auth is off for {names}: nothing is given; {line} with true as its value turns it on"
OWN: Final = "every VM"
OWN_FIRST: Final = (
    "The controller signs in to GitHub: enter the code it shows at GitHub's page. The controller waits up to 15"
    " minutes, and a Ctrl-C ends that wait."
)
OWN_UNASKED: Final = "GitHub: {said}. {line} signs it in at a terminal."
OWN_AGENT: Final = "The controller is signed in to GitHub at a person's terminal, never by an agent: {line} there."
OWN_FAILED: Final = "The controller's sign-in to GitHub: {why}. {line} tries again."
OWN_STOPPED: Final = "Stopped before the controller was signed in to GitHub: {line} starts again."
TAILSCALE: Final = "tailscale"
JOINS: Final = "{name}: signing in to Tailscale."
JOIN_PROMPT: Final = "Press Enter once you have signed in to Tailscale at that page: "
JOIN_OPENED: Final = "{name}: the page was opened in your browser here."
JOIN_FAILED: Final = "{name}: Tailscale's sign-in failed: {why}. {line} tries again."
JOIN_UNFINISHED: Final = (
    "{name}: Tailscale's sign-in was not seen within {wait}; its page stays valid for 7 days, and {line} gives a fresh"
    " one."
)
JOIN_NOBODY: Final = "{name}: Tailscale's sign-in was skipped: nobody to ask: run it at a terminal."
JOIN_AGENT: Final = "{name}: Tailscale's sign-in is asked at a person's terminal, never by an agent: {line} there."
JOIN_STOPPED: Final = "Stopped at {name}: its Tailscale page stays valid for 7 days, and {line} gives a fresh one."
UNNAMED: Final = (
    "error: {command} names no VM: at a client of the controller {controller} a login signs in the VMs it names, and"
    " {status} reads how every VM is signed in, and {github} signs the controller itself in to GitHub: nothing was"
    " asked of it"
)
OPTION: Final = (
    "error: {command}: {option} is not built yet for a login at a client of the controller {controller}: nothing was"
    " asked of it"
)
LOST: Final = (
    "{name}: the connection to the controller ended during its Claude sign-in ({why}). {line} signs it in later."
)
ENDED: Final = "{name}: the Claude sign-in ended {state} before a code was given. {line} signs it in later."
EXPIRED: Final = "{name}: the Claude sign-in expired before a code was given. {line} signs it in later."
UNREAD: Final = (
    "{name}: its Claude sign-in could not be read on the controller ({why}), so its code is still waited for here until"
    " the attempt is read ended or its deadline has passed."
)
MOVED: Final = (
    "{name}: the controller still shows its Claude sign-in {state}, so it is cancelled. {line} signs it in later."
)
READS_AS: Final = "the attempt reads {state} there"
AGENT: Final = (
    "{name}: Claude Code's sign-in waits at {page}: a person completes it on the controller {controller}'s page, which"
    " an agent cannot. {line} starts another once it has ended."
)
NOBODY: Final = "{name}: Claude Code's sign-in was skipped: nobody to ask: run it at a terminal."
UNFORMED: Final = "{name}: that is not the whole code the page shows, <code>#<state>: paste it whole."
JOB_ENDED: Final = "{name}: {ended}."
HELD_BY: Final = "{why}; {logs} shows it"
JOB_SAID: Final = "its job {id} on the controller ended {state}{why}; {logs} shows its log"
MISSED: Final = (
    "its Claude sign-in could not be cancelled on the controller ({why}), so claude waits there until its deadline"
)
UNCANCELLED: Final = f"{{name}}: {MISSED}."
STOPPED: Final = "Stopped: the Claude sign-in of {name} was cancelled on the controller."
STOPPED_EXPIRED: Final = "Stopped: the Claude sign-in of {name} had expired on the controller."
STOPPED_UNCANCELLED: Final = f"Stopped at {{name}}: {MISSED}."
STOPPED_SIGNED: Final = "Stopped after {name}: its Claude sign-in completed before the cancel reached it."
LEFT: Final = (
    "Stopped at {name}: what was asked of the controller for it goes on there, and an attempt left waiting ends by"
    " itself at its deadline."
)
NOT_BEGUN: Final = "{names}: not begun: the run is stopping."
UNHOSTED: Final = (
    "Tailscale's web login and GitHub's token were not asked: at a controller their jobs take no host, so --host asks"
    " Claude's sign-in alone. {tailscale} and {github} ask them."
)
HELD_HERE: Final = (
    "{name}: port {port} is held on this computer, so the browser cannot come back here: paste the code below instead."
)
NOT_BACK: Final = "{name}: the browser did not come back within {wait}: paste the code below instead."
INSTEAD: Final = "{name}: or paste the code the page shows here, or press Enter for the paste's prompt."
ERRED: Final = (
    "{name}: the browser came back with Claude's refusal ({said}), so nothing was sent: open the page again and paste"
    " the code it shows below."
)
TYPED: Final = "\n"
CODE_PROMPT: Final = f"{claude.CODE} "

Connect = Callable[[state.Controller, Path], transport.Session]
Read = Callable[[str], str | None]


class _Stopped(Exception):
    """The run stops after this VM: a Ctrl-C at its code or during a job of its, said and its line kept."""


class _Left(Exception):
    """A Ctrl-C while an attempt was being cancelled: the cancel goes on on the controller, and the run stops."""


class _Interrupted(Exception):
    """A first Ctrl-C during a followed job, which has ended since."""


class _Refused(Exception):
    """A Tailscale job that ended other than succeeded, or said nothing: why."""


class _Over(Exception):
    """The attempt, read while its code was waited for, no longer waits: found, as read."""

    def __init__(self, found: Mapping[str, object]) -> None:
        super().__init__(str(found.get("state", "")))
        self.found = found


class _Unreached(Exception):
    """No connection to the controller opened before any did: said once, and the run stops."""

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
    browse: Callable[[str], bool] | None = None,
) -> int:
    """aw login with values at a client of controller, its lines said on out or err: its exit status. read gives the
    code typed hidden after its prompt, answers whether anyone is there to ask (a terminal the run holds where None);
    an agent's device says each attempt's link and is asked no code. Each VM's Claude sign-in, then Tailscale's, then
    GitHub's token for them all, each where the fleet uses it or --only names it; --host, Claude's alone; no VM and
    --only github, the controller's own sign-in (_Queue.own); --detach is refused."""
    from claude_vm.control.client import control
    from claude_vm.runs import ask

    out, err = out or sys.stdout, err or sys.stderr
    named = {"controller": controller.controller}
    given = values.get(NAMES)
    names = [str(name) for name in given] if isinstance(given, (list, tuple)) else []
    only = values.get(ONLY)
    host = values.get(printer.HOST)
    flag = host if isinstance(host, str) else ""
    command = Line(LOGIN, {NAMES: names, **({"only": only} if isinstance(only, str) else {})}, host_flag=flag)
    extra = sorted(key for key, value in values.items() if key not in TAKEN and value not in (None, False, "", ()))
    extra += [printer.HOST] if flag and isinstance(only, str) and only != claude.MATTER else []
    if detach or extra:
        option = "--detach" if detach else f"--{extra[0].replace('_', '-')}"
        print(printer.said(OPTION, {**named, "command": command, "option": option}), file=err)
        return EXITS["refused"]
    if not names and only != GITHUB:
        lines = {"status": Line("status", {"only": "sign-ins"}, host_flag="")}
        lines["github"] = Line(LOGIN, {"only": GITHUB}, host_flag="")
        print(printer.said(UNNAMED, {**named, "command": command, **lines}), file=err)
        return EXITS["refused"]
    there = ask.terminal() is not None if answers is None else answers
    queue = _Queue(controller, control_dir, connect or transport.connect, out, err, read or control._hidden)
    queue.agent, queue.answers, queue.browse = agent, there, browse or control.browse
    queue.desk, queue.typing = not os.environ.get("SSH_CONNECTION"), ask.terminal()
    queue.wants = (only,) if isinstance(only, str) else (claude.MATTER,) if flag else (claude.MATTER, TAILSCALE, GITHUB)
    queue.narrowed, queue.flag = not isinstance(only, str) and not flag, flag
    queue.unhosted = bool(flag) and not isinstance(only, str)
    return queue.signed(names) if names else queue.own()


def _again(name: str, only: str, flag: str) -> str:
    """name's NEXT STEPS line: its sign-in of only (Claude's, else Tailscale's) asked again, on the host flag names."""
    return printer.line(LOGIN, {NAMES: [name], "only": only}, refused=False, host_flag=flag)


class _Drawn:
    """What a followed job's events said of its failure: the last failed step's words, else its end's."""

    def __init__(self, shown: Callable[[str, str], None] | None = None) -> None:
        self.step, self.end, self.said, self.wanted, self.signed = "", "", "", "", ""
        self.joined: Mapping[str, object] | None = None
        self.given: list[tuple[str, str]] = []
        self.off: list[str] = []
        self.shown = shown

    def draw(self, event: Mapping[str, object]) -> None:
        kind, text, data = event.get("kind"), event.get("text"), event.get("data")
        held = data if isinstance(data, Mapping) else {}
        outcome = held.get("outcome")
        if not isinstance(text, str) or not text.strip():
            return
        if kind == TAILSCALE:
            self.joined, self.said = held, plain_text(text)
        elif kind == "github.delivered":
            self.given.append((plain_text(str(held.get("name") or event.get("machine"))), one_line(text, 300)))
            self.off += [self.given[-1][0]] if outcome == "off" else []
        elif kind == "signin" and held.get("provider") == GITHUB and held.get("state") == "wanted":
            self.wanted = one_line(text, 300)
        elif kind == "signin" and held.get("provider") == GITHUB and held.get("state") in ("works", "signed_in"):
            self.signed = one_line(text, 400)
        elif kind == "signin" and held.get("provider") == GITHUB and held.get("state") == "waiting" and self.shown:
            self.shown(plain_text(text), str(held.get("page", "")))
        if kind == "end" and event.get("machine") is None:
            self.end = one_line(text, 300)
        elif outcome == "failed":
            self.step = one_line(text, 300)

    @property
    def why(self) -> str:
        return self.step or self.end


class _Queue:
    """Each VM's sign-ins asked of the controller in turn, Claude's and Tailscale's (wants), then GitHub's for every VM
    at once, what each ended said, and NEXT STEPS' lines kept."""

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
        self.agent, self.answers, self.interrupted, self.reached = False, True, False, False
        self.desk, self.narrowed, self.flag, self.unhosted = True, False, "", False
        self.typing: int | None = None
        self.left: list[str] = []
        self.made: list[transport.Session] = []
        self.wants: tuple[str, ...] = (claude.MATTER,)
        self.at, self.drawn = claude.MATTER, _Drawn()
        self.browse: Callable[[str], bool] = lambda page: False

    def signed(self, names: Sequence[str]) -> int:
        """Each of names signed in to what wants holds, one after another, GitHub last for them all: the exit a
        computer's run gives, failed where any failed, cancelled where a Ctrl-C stopped it, refused where the
        controller could not be reached; the VMs not begun named."""
        from claude_vm.runs import live
        from claude_vm.text import banner

        failed, stopped, unreached = False, False, False
        try:
            self.wants = self._used() if self.narrowed else self.wants
            if self.wants == (GITHUB,) and not self.narrowed and self._github_off():
                print(_off(names), file=self.err)
                return EXITS["refused"]
        except KeyboardInterrupt:
            print(NOT_BEGUN.format(names=", ".join(names)), file=self.err)
            return EXITS["cancelled"]
        except _Unreached as gone:
            print(remote._unreached(self.controller, gone.lost), file=self.err)
            line = printer.line(LOGIN, {NAMES: list(names)}, refused=False, host_flag=self.flag)
            print(banner([line], live.NEXT_STEPS), file=self.out, end="")
            return EXITS["refused"]
        for index, name in enumerate(names):
            try:
                failed = not self._both(name) or failed
            except _Stopped:
                stopped = True
            except (KeyboardInterrupt, _Left):
                print(printer.said(LEFT, {"name": name}), file=self.err)
                self.left.append(_again(name, self.at, self.flag))
                stopped = True
            except _Unreached as gone:
                print(remote._unreached(self.controller, gone.lost), file=self.err)
                self.left.append(_again(name, self.at, self.flag))
                unreached = True
            if (stopped or unreached) and names[index + 1 :]:
                print(NOT_BEGUN.format(names=", ".join(names[index + 1 :])), file=self.err)
            if stopped or unreached:
                break
        if GITHUB in self.wants and not (stopped or unreached):
            self.at = GITHUB
            try:
                failed = not self._given(names) or failed
            except _Stopped:
                stopped = True
            except _Unreached as gone:
                print(remote._unreached(self.controller, gone.lost), file=self.err)
                self.left.append(_again(", ".join(names), GITHUB, self.flag))
                unreached = True
        if self.unhosted and not unreached:
            unasked = {one: Line(LOGIN, {NAMES: list(names), "only": one}, host_flag="") for one in (TAILSCALE, GITHUB)}
            print(printer.said(UNHOSTED, unasked), file=self.out)
            self.left += [printer.line(LOGIN, line.values, refused=False, host_flag="") for line in unasked.values()]
        return self._ending(failed, stopped, unreached)

    def own(self) -> int:
        """The controller itself signed in to GitHub, no VM named: GitHub asked first whether it takes the login kept
        there, by a renewal's check, and only where none is kept or GitHub refuses it a sign-in started, its code and
        page said here; the run's exit, as signed gives it. An agent starts nothing, and nobody to ask leaves the
        line."""
        failed, stopped, unreached, why = False, False, False, ""
        line = printer.line(LOGIN, {"only": GITHUB}, refused=False, host_flag="")
        if self.agent:
            print(printer.said(OWN_AGENT, {"line": line}), file=self.out)
            self.left.append(line)
            return self._ending(failed, stopped, unreached)
        try:
            if self._github_off():
                print(_off([OWN]), file=self.err)
                return EXITS["refused"]
            ended, why = self._renewal({"check": True})
            if self.drawn.wanted and not self.answers:
                print(printer.said(OWN_UNASKED, {"said": self.drawn.wanted, "line": line}), file=self.out)
                self.left.append(line)
                return self._ending(failed, stopped, unreached)
            if self.drawn.wanted:
                print(OWN_FIRST, file=self.out)
                ended, why = self._renewal({"signin": True})
            failed = ended != "succeeded"
        except (_Interrupted, KeyboardInterrupt):
            print(printer.said(OWN_STOPPED, {"line": line}), file=self.err)
            stopped = True
        except _Unreached as gone:
            print(remote._unreached(self.controller, gone.lost), file=self.err)
            unreached = True
        except (transport.Answered, transport.Lost, transport.Skewed) as error:
            failed, why = True, _why(error)
        if failed:
            print(printer.said(OWN_FAILED, {"why": why, "line": line}), file=self.err)
        elif not (stopped or unreached):
            print(f"GitHub: {self.drawn.signed}", file=self.out)
        self.left += [line] if failed or stopped or unreached else []
        return self._ending(failed, stopped, unreached)

    def _ending(self, failed: bool, stopped: bool, unreached: bool) -> int:
        """NEXT STEPS said where a line is left, and the run's exit."""
        from claude_vm.runs import live
        from claude_vm.text import banner

        if self.left:
            print(banner(self.left, live.NEXT_STEPS), file=self.out, end="")
        if unreached:
            return EXITS["refused"]
        if stopped:
            return EXITS["cancelled"]
        return EXITS["failed"] if failed else EXITS["done"]

    def _used(self) -> tuple[str, ...]:
        """Claude's sign-in, then Tailscale's where the fleet's vpn is tailscale and GitHub's where its github_auth is
        on, each as the controller's jobs read it (its settings' FLEET); all three where it gives none or refuses;
        _Unreached where no connection opened."""
        from claude_vm.fleet import registry

        every = (claude.MATTER, TAILSCALE, GITHUB)
        try:
            answer = self._call(SETTINGS, {FLEET: True})
        except (transport.Answered, transport.Lost, transport.Skewed):
            return every
        fleet = answer.get(FLEET) if isinstance(answer, Mapping) else None
        if not isinstance(fleet, Mapping):
            return every
        vpn = fleet.get(VPN, registry.row(VPN).default) == TAILSCALE
        github = fleet.get(GITHUB_AUTH, registry.row(GITHUB_AUTH).default) is not False
        return (claude.MATTER, *((TAILSCALE,) if vpn else ()), *((GITHUB,) if github else ()))

    def _both(self, name: str) -> bool:
        """name's sign-ins wanted, Claude's then Tailscale's: whether neither failed."""
        ok = True
        for wanted in self.wants:
            self.at = wanted
            if wanted == claude.MATTER:
                ok = self._one(name) and ok
            elif wanted == TAILSCALE:
                ok = self._joined(name) and ok
        return ok

    def _joined(self, name: str) -> bool:
        """name's Tailscale web login (card L21m): a start job's page said and opened here, then a check job asked at
        each Enter until tailscale_login_timeout; whether it ended without a failure. A Ctrl-C stops the run."""
        from claude_vm.guest.signin import tailscale as web

        line = _again(name, TAILSCALE, self.flag)
        if self.agent or not self.answers:
            print(printer.said(JOIN_AGENT if self.agent else JOIN_NOBODY, {"name": name, "line": line}), file=self.out)
            self.left.append(line)
            return True
        print(JOINS.format(name=name), file=self.out)
        try:
            found = self._tailed(methods.START_TAILSCALE, name)
            if found.get("state") != "waiting":
                return True
            page, timeout = str(found.get("page", "")), found.get("timeout")
            until = time.monotonic() + (timeout if type(timeout) is int else 0)
            if page and self.browse(page):
                print(printer.said(JOIN_OPENED, {"name": name}), file=self.out)
            if self._checked(name, until):
                return True
        except (_Interrupted, KeyboardInterrupt):
            print(printer.said(JOIN_STOPPED, {"name": name, "line": line}), file=self.err)
            self.left.append(line)
            raise _Stopped from None
        except (transport.Answered, transport.Lost, transport.Skewed, _Refused) as error:
            print(printer.said(JOIN_FAILED, {"name": name, "why": _why(error), "line": line}), file=self.err)
            self.left.append(line)
            return False
        wait = web.wait_said(timeout if type(timeout) is int else 0)
        print(printer.said(JOIN_UNFINISHED, {"name": name, "wait": wait, "line": line}), file=self.out)
        self.left.append(line)
        return True

    def _github_off(self) -> bool:
        """Whether the fleet's github_auth is off as the controller's jobs read it (card L21l), so --only github gives
        the token to none of the VMs named: asked before any renewal; not where the controller gives no fleet."""
        from claude_vm.fleet import registry

        try:
            answer = self._call(SETTINGS, {FLEET: True})
        except (transport.Answered, transport.Lost, transport.Skewed):
            return False
        fleet = answer.get(FLEET) if isinstance(answer, Mapping) else None
        return isinstance(fleet, Mapping) and fleet.get(GITHUB_AUTH, registry.row(GITHUB_AUTH).default) is False

    def _given(self, names: Sequence[str]) -> bool:
        """The controller's GitHub token given to names by one renewal that delivers (card L21l), each VM said; where
        no login is kept there, under --only github at a terminal, its first sign-in, which waits for the person;
        whether it ended without a failure. A Ctrl-C cancels the renewal and stops the run."""
        line = printer.line(LOGIN, {NAMES: list(names), "only": GITHUB}, refused=False, host_flag=self.flag)
        if self.agent:
            print(printer.said(GIVE_AGENT, {"line": line}), file=self.out)
            self.left.append(line)
            return True
        print(GIVES.format(names=", ".join(names)), file=self.out)
        asked: dict[str, object] = {"deliver": True, "names": ",".join(names)}
        try:
            ended, why = self._renewal(asked)
            if self.drawn.wanted and not (self.wants == (GITHUB,) and self.answers):
                print(printer.said(GIVE_UNKEPT, {"said": self.drawn.wanted, "line": line}), file=self.out)
                self.left.append(line)
                return True
            if self.drawn.wanted:
                print(GIVE_FIRST, file=self.out)
                ended, why = self._renewal({**asked, "signin": True})
        except (_Interrupted, KeyboardInterrupt):
            print(printer.said(GIVE_STOPPED, {"line": line}), file=self.err)
            self.left.append(line)
            raise _Stopped from None
        except (transport.Answered, transport.Lost, transport.Skewed) as error:
            ended, why = "failed", _why(error)
        if ended == "succeeded" and set(names) <= set(self.drawn.off):
            print(_off(names), file=self.err)
            return False
        if ended == "succeeded":
            return True
        print(printer.said(GIVE_FAILED, {"why": why, "line": line}), file=self.err)
        self.left.append(line)
        return False

    def _renewal(self, asked: Mapping[str, object]) -> tuple[str, str]:
        """A renewal asked and followed to its end, a first Ctrl-C cancelling it: how it ended and, where it did not
        succeed, why; each VM's delivery said."""
        job, ended, why = self._followed(self._call(methods.RENEW_GITHUB, {**asked, **self._id()}), follow.ASKS)
        for name, said in self.drawn.given:
            print(said if said.startswith(f"{name}: ") else f"{name}: {said}", file=self.out)
        return ended, "" if ended == "succeeded" else (self.drawn.wanted or _job_said(job, ended, why))

    def _shown(self, said: str, page: str) -> None:
        """GitHub's code and page said as the controller's first sign-in waits, the page opened here where it is
        GitHub's own."""
        from claude_vm.guest.signin import github as device

        print(f"GitHub: {said}", file=self.out)
        if page == device.PAGE and self.browse(page):
            print(printer.said(JOIN_OPENED, {"name": "GitHub"}), file=self.out)

    def _checked(self, name: str, until: float) -> bool:
        """A check job asked for name at each Enter until it reads signed in (True) or the monotonic clock passes
        until, or nobody answers (False): a loop of its own, out of _joined's try (tests/unit/test_aw_back_edges.py)."""
        while self.read(JOIN_PROMPT) is not None:
            if self._tailed(methods.CHECK_TAILSCALE, name).get("state") == "signed_in":
                return True
            if time.monotonic() >= until:
                return False
        return False

    def _tailed(self, kind: str, name: str) -> Mapping[str, object]:
        """kind's job for name followed to its end: its tailscale event's fields, its words said, the line it leaves
        for NEXT STEPS kept; _Refused with why where it ended otherwise or said nothing."""
        job, ended, why = self._followed(self._call(kind, {MACHINE: name, **self._id()}), follow.WAITS)
        found = self.drawn.joined
        left = found.get("left") if found is not None else None
        if isinstance(left, str) and left.strip():
            self.left.append(plain_text(left))
        if ended != "succeeded" or found is None:
            raise _Refused(self.drawn.said or _job_said(job, ended, why))
        print(self.drawn.said, file=self.out)
        return found

    def _one(self, name: str) -> bool:
        """name's sign-in: whether it ended without a failure (signed in, skipped, or left waiting for a person); any
        failure after its start cancels its attempt, and so does a Ctrl-C, which stops the run."""
        line = _again(name, claude.MATTER, self.flag)
        if not (self.agent or self.answers):
            print(printer.said(NOBODY, {"name": name}), file=self.out)
            self.left.append(line)
            return True
        try:
            hosted = {printer.HOST: self.flag} if self.flag else {}
            begun = self._call(methods.START_SIGNIN, {MACHINE: name, **hosted, **self._id()})
        except (transport.Answered, transport.Lost, transport.Skewed) as error:
            return self._failed(name, "", line, error)
        attempt = str(begun.get(ATTEMPT, "")) if isinstance(begun, Mapping) else ""
        try:
            noted = self._after(begun)
            found = self._read(attempt)
            return self._attended(name, attempt, found, line, noted)
        except (_Interrupted, KeyboardInterrupt):
            self._stop(name, attempt, line)
        except (transport.Answered, transport.Lost, transport.Skewed) as error:
            return self._failed(name, attempt, line, error)

    def _failed(self, name: str, attempt: str, line: str, error: Exception) -> bool:
        """A refusal or a lost connection at name said, and its attempt, where one began, cancelled: whether it signed
        in all the same."""
        if isinstance(error, transport.Answered):
            command = Line(LOGIN, {NAMES: [name]}, host_flag=self.flag)
            message = one_line(error.message, 400)
            refused = printer.said(remote.REFUSED, {"command": command, "message": message})
            print(remote.awaits(error, command, self.controller) or refused, file=self.err)
        else:
            print(printer.said(LOST, {"name": name, "why": _why(error), "line": line}), file=self.err)
        signed = self._given_up(name, attempt, line)
        if self.interrupted:
            raise _Stopped
        return signed

    def _given_up(self, name: str, attempt: str, line: str) -> bool:
        """name's attempt, where one began, cancelled: True where it signed in meanwhile, said so; else a miss said and
        name's line kept."""
        ended, missed = self._cancelled(attempt) if attempt else ("", "")
        if ended == "signed_in":
            print(claude.SIGNED.format(name=name), file=self.out)
            return True
        if missed:
            print(printer.said(UNCANCELLED, {"name": name, "why": missed}), file=self.err)
        self.left.append(line)
        return False

    def _attended(self, name: str, attempt: str, found: Mapping[str, object], line: str, noted: str) -> bool:
        tried = False
        while True:
            state_, page = str(found.get("state", "")), str(found.get("page", ""))
            if noted and not one_line(found.get("said"), 400):
                print(printer.said(JOB_ENDED, {"name": name, "ended": noted}), file=self.err)
            if state_ == "signed_in":
                print(claude.SIGNED.format(name=name), file=self.out)
                return True
            if state_ in MOVING:
                print(printer.said(MOVED, {"name": name, "state": state_, "line": line}), file=self.err)
                return self._given_up(name, attempt, line)
            if state_ != "waiting":
                return self._ended(name, found, line)
            if self.agent:
                said = {"name": name, "page": plain_text(page), "controller": self.controller.controller, "line": line}
                print(printer.said(AGENT, said), file=self.out)
                self.left.append(line)
                return True
            if not (found.get("again") or tried):
                tried, back = True, self._returned(name, found)
                if back is not None:
                    try:
                        given = {ATTEMPT: attempt, CODE: back.reveal(), **self._id()}
                        sent = self._call(methods.COMPLETE_SIGNIN, given)
                    except transport.Answered as answered:
                        if answered.code != FORM:
                            raise
                        if not back.reveal().startswith("http://localhost:"):
                            print(printer.said(UNFORMED, {"name": name}), file=self.out)
                            found = {**found, "again": True}
                    else:
                        noted = self._after(sent)
                        found = self._read(attempt)
                        continue
            if not found.get("again"):
                print(claude.PASTE.format(name=name, page=plain_text(page), opens=""), file=self.out)
            try:
                code = self._code(name, attempt, line, found.get("expires_at"))
            except _Over as over:
                found, noted = over.found, ""
                continue
            if code is None:
                return self._skipped(name, attempt, line)
            try:
                sent = self._call(methods.COMPLETE_SIGNIN, {ATTEMPT: attempt, CODE: code.reveal(), **self._id()})
            except transport.Answered as answered:
                if answered.code != FORM:
                    raise
                print(printer.said(UNFORMED, {"name": name}), file=self.out)
                found, noted = {**found, "again": True}, ""
                continue
            noted = self._after(sent)
            found = self._read(attempt)
            if found.get("state") == "waiting" and found.get("again"):
                said = one_line(found.get("said"), 400)
                print(claude.AGAIN.format(name=name, said=said), file=self.out)

    def _returned(self, name: str, found: Mapping[str, object]) -> Secret | None:
        """Where the controller showed the attempt's full page and the run is not over SSH (desk), this computer's
        loopback listened on at its port, and the terminal read, for the browser's return to the attempt's own callback
        (keeper.callback): its address, or a code pasted meanwhile; None for the paste's prompt, where the port is held
        here, Enter was pressed, Claude's refusal came back, or nothing came back within RETURN_SECONDS."""
        from claude_vm.guest.signin import keeper

        full, port = found.get("full_page"), found.get("port")
        if not (self.desk and isinstance(full, str) and full and type(port) is int and 0 < port < 65536):
            return None
        signin = claude.Signin("", "", name, "waiting", full_page=full, port=port)
        servers = _listened(port, lambda path: _back(signin, path))
        if not servers:
            print(printer.said(HELD_HERE, {"name": name, "port": port}), file=self.out)
            return None
        wait = _wait()

        def said() -> None:
            print(claude.COMES_BACK.format(name=name, page=plain_text(full), opens="", wait=wait), file=self.out)
            if self.typing is not None:
                print(INSTEAD.format(name=name), file=self.out, flush=True)

        try:
            with _quiet(self.typing, said, lambda: print(INSTEAD.format(name=name), file=self.out, flush=True)):
                came = _awaited(servers, time.monotonic() + RETURN_SECONDS, self.typing)
                typed = _typed_now(self.typing) if came == TYPED else None
        finally:
            _closed(servers)
        if came == TYPED:
            return pasted(Secret(typed)) if typed else None
        if came and keeper.callback(signin, Secret(f"http://localhost:{port}{came}")) is not None:
            return Secret(f"http://localhost:{port}{came}")
        if came:
            print(printer.said(ERRED, {"name": name, "said": _erred(signin, came)}), file=self.out)
            return None
        print(printer.said(NOT_BACK, {"name": name, "wait": wait}), file=self.out)
        return None

    def _skipped(self, name: str, attempt: str, line: str) -> bool:
        """No code given: the attempt cancelled, a miss said; whether it was (or signed in meanwhile)."""
        ended, missed = self._cancelled(attempt)
        if ended == "signed_in":
            print(claude.SIGNED.format(name=name), file=self.out)
            return True
        if missed:
            print(printer.said(UNCANCELLED, {"name": name, "why": missed}), file=self.err)
        print(printer.said(claude.SKIPPED, {"name": name, "login": line}), file=self.out)
        self.left.append(line)
        return not missed

    def _ended(self, name: str, found: Mapping[str, object], line: str) -> bool:
        said = one_line(found.get("said"), 400)
        if found.get("state") == "expired":
            print(printer.said(EXPIRED, {"name": name, "line": line}), file=self.err)
        elif said:
            sentence = said if said.endswith((".", "!", "?")) else f"{said}."
            print(printer.said(claude.LATER, {"said": f"{name}: {sentence}", "login": line}), file=self.err)
        else:
            state_ = one_line(found.get("state"), 32) or "unread"
            print(printer.said(ENDED, {"name": name, "state": state_, "line": line}), file=self.err)
        self.left.append(line)
        return False

    def _code(self, name: str, attempt: str, line: str, expires: object) -> Secret | None:
        """The code typed hidden after CODE_PROMPT, None for none; at a terminal (typing) waited for only while a read
        of the attempt, each POLL and once its expires_at has passed, says it waits, else _Over with that read."""
        try:
            typed = self.read(CODE_PROMPT) if self.typing is None else self._typed(name, attempt, expires)
        except UnicodeDecodeError:
            typed = None
        except KeyboardInterrupt:
            self._stop(name, attempt, line)
        return None if typed is None else pasted(Secret(typed))

    def _typed(self, name: str, attempt: str, expires: object) -> str:
        from claude_vm.fleet import editor

        with editor.quit_as_ctrl_c(), _quiet(self.typing, self._prompted, self._prompted, self._ended_line):
            return self._waited(name, attempt, expires)

    def _prompted(self) -> None:
        print(CODE_PROMPT, end="", file=self.err, flush=True)

    def _ended_line(self) -> None:
        print(file=self.err, flush=True)

    def _waited(self, name: str, attempt: str, expires: object) -> str:
        """The line typed at the terminal, the attempt polled each time none came within _step (_polled). A loop of its
        own, out of _typed's with (tests/unit/test_aw_back_edges.py)."""
        assert self.typing is not None
        unread: list[str] = []
        while True:
            typed = _line(self.typing, _step(expires))
            if typed is not None:
                return typed
            self._polled(name, attempt, expires, unread)

    def _polled(self, name: str, attempt: str, expires: object, unread: list[str]) -> None:
        """The attempt read once while its code is waited for: _Over where it no longer waits or moves; a read that
        fails said once (unread keeps it) and waited past, but once expires (its expires_at) and GRACE have passed,
        _Over as expired; an attempt the controller does not know (UNKNOWN) raised as its refusal."""
        try:
            found = self._call(READ, {ATTEMPT: attempt})
        except (transport.Answered, transport.Lost, transport.Skewed) as error:
            if isinstance(error, transport.Answered) and error.code == UNKNOWN:
                raise
            if type(expires) is int and time.time() >= expires + GRACE:
                raise _Over({"state": "expired"}) from None
            if not unread:
                unread.append(_why(error))
                print(file=self.err)
                print(printer.said(UNREAD, {"name": name, "why": unread[0]}), file=self.err)
                self._prompted()
            return
        if not isinstance(found, Mapping):
            raise transport.Lost("the controller answered the attempt's read with no attempt")
        if found.get("state") not in MOVING | {"waiting"}:
            raise _Over(found)

    def _stop(self, name: str, attempt: str, line: str) -> NoReturn:
        """A Ctrl-C at name: its attempt cancelled, what that came to said, its line kept but where it signed in
        meanwhile, and the run stopped."""
        ended, missed = self._cancelled(attempt) if attempt else ("", "")
        if ended == "signed_in":
            print(claude.SIGNED.format(name=name), file=self.out)
            print(printer.said(STOPPED_SIGNED, {"name": name}), file=self.err)
            raise _Stopped from None
        expired = STOPPED_EXPIRED if ended == "expired" else STOPPED
        sentence = STOPPED_UNCANCELLED if missed else expired if attempt else LEFT
        print(printer.said(sentence, {"name": name, "why": missed}), file=self.err)
        self.left.append(line)
        raise _Stopped from None

    def _cancelled(self, attempt: str, again: bool = True) -> tuple[str, str]:
        """The attempt cancelled on the controller, its job followed with no job.cancel, and, where that job did not
        end it, the attempt read: the state it ended in ("cancelled" by the job, else the read's: "signed_in",
        "expired", ...; "" where unknown), and why it may still wait ("" where it ended). A waiting one is cancelled
        once again; a Ctrl-C leaves the cancel going on (_Left)."""
        missed = ""
        try:
            asked = self._call(methods.CANCEL_SIGNIN, {ATTEMPT: attempt, **self._id()})
            job, ended, why = self._followed(asked, follow.STOPS)
            if ended == "succeeded":
                return "cancelled", ""
            missed = _job_said(job, ended, why)
        except transport.Answered as answered:
            if answered.code != NOT_WAITING:
                return "", one_line(answered.message, 400)
        except (transport.Lost, transport.Skewed) as lost:
            return "", _why(lost)
        except KeyboardInterrupt:
            raise _Left from None
        try:
            found = self._read(attempt)
        except KeyboardInterrupt:
            raise _Left from None
        except (transport.Answered, transport.Lost, transport.Skewed) as error:
            return "", missed or _why(error)
        state_ = one_line(found.get("state"), 32) or "unread"
        if state_ == "signed_in":
            return state_, ""
        if state_ == "waiting" and again and not missed:
            return self._cancelled(attempt, again=False)
        if state_ in ENDS and not missed:
            return state_, ""
        return "", missed or printer.said(READS_AS, {"state": state_})

    def _after(self, answer: object) -> str:
        """A start's or complete's job followed to its end, a first Ctrl-C waiting for it: "" where it succeeded, else
        what to say of it, with its why and its log's line."""
        job, ended, why = self._followed(answer, follow.WAITS)
        return "" if ended == "succeeded" else _job_said(job, ended, why)

    def _followed(self, answer: object, first: str) -> tuple[str, str, str]:
        """The job answer names followed to its end, first saying what a first Ctrl-C does: its ID, how it ended and
        what its events said of a failure. A Ctrl-C that stops following raises KeyboardInterrupt; one the job's end
        waited for stops the run, raising _Interrupted where that end was read."""
        job = answer.get(JOB, answer.get(ID)) if isinstance(answer, Mapping) else None
        if not isinstance(job, str) or not JOB_ID.fullmatch(job):
            raise transport.Lost("the controller answered with no job's ID")
        drawn = self.drawn = _Drawn(self._shown)
        try:
            ended = follow.follow(job, drawn.draw, self._opened, say=self._said, first=first)
        finally:
            while self.made:
                self.made.pop().close()
        if ended.stopped:
            raise KeyboardInterrupt
        self.interrupted = self.interrupted or ended.interrupted
        if ended.lost or ended.skewed:
            raise transport.Lost(ended.lost or ended.skewed)
        if ended.interrupted:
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
        """method asked on a session of its own; a connection that fails to open is the controller unreached
        (_Unreached) only where none has opened this run, else Lost."""
        try:
            session = self._session()
        except transport.Lost as lost:
            if self.reached:
                raise
            raise _Unreached(lost) from None
        try:
            return session.call(method, params)
        finally:
            session.close()

    def _said(self, line: str) -> None:
        print(line, file=self.err)

    def _session(self) -> transport.Session:
        session = self.connect(self.controller, self.control_dir)
        self.reached = True
        return session

    def _opened(self) -> transport.Session:
        self.made.append(self._session())
        return self.made[-1]

    @staticmethod
    def _id() -> dict[str, str]:
        return {remote.REQUEST_ID: secrets.token_hex(16)}


def _off(names: Sequence[str]) -> str:
    """GIVE_OFF for names, its line the setting's that turns github_auth on."""
    on = Line("settings", {"name": GITHUB_AUTH, "value": "true"}, host_flag="")
    return printer.said(GIVE_OFF, {"names": ", ".join(names), "line": on})


def _why(error: Exception) -> str:
    """A refusal's, a lost connection's or a skew's words, one line; a lock's with the line that follows its holder."""
    if isinstance(error, transport.Answered):
        holder = one_line(error.facts.get("holder", ""), 64)
        if error.code == "lock.held" and holder:
            logs = Line("logs", {remote.JOB: holder, "follow": True}, host_flag="")
            return printer.said(HELD_BY, {"why": one_line(error.message, 400), "logs": logs})
        return one_line(error.message, 400)
    return one_line(error.why if isinstance(error, transport.Lost) else str(error), 400)


def _job_said(job: str, ended: str, why: str) -> str:
    """A job's end other than succeeded, for a sentence: its ID, state, why and the line that shows its log."""
    logs = Line("logs", {remote.JOB: job}, host_flag="")
    said = {"id": job, "state": ended or "unread", "why": f": {why}" if why else "", "logs": logs}
    return printer.said(JOB_SAID, said)


def _step(expires: object) -> float:
    """Seconds to wait for the code before the attempt is read again: POLL, or GRACE past expires (the attempt's
    expires_at, seconds since the epoch) where that comes first."""
    left = expires - time.time() if type(expires) is int else -1.0
    return left + GRACE if 0 <= left < POLL else POLL


def _line(typing: int, seconds: float) -> str | None:
    """The line typed at the terminal typing within seconds, read where it waits (never through a change of the
    terminal's mode, which would discard it), its end of line taken off ("" at the input's end); None where none came.
    UnicodeDecodeError where it is not UTF-8 text."""
    import select

    if not select.select([typing], [], [], seconds)[0]:
        return None
    return _taken(typing).decode("utf-8").rstrip("\r\n")


def _taken(typing: int) -> bytes:
    """One line read from typing up to its end of line, a byte at a time, so that no line after it is taken."""
    got = b""
    while not got.endswith(b"\n"):
        more = os.read(typing, 1)
        if not more:
            break
        got += more
    return got


def _wait() -> str:
    """RETURN_SECONDS, said."""
    return f"{RETURN_SECONDS // 60} minutes" if RETURN_SECONDS >= 120 else f"{RETURN_SECONDS} seconds"


def _back(signin: claude.Signin, path: str) -> bool:
    """Whether path is the attempt signin's return: to its own callback (keeper.callback), or Claude's refusal of it
    (_erred)."""
    from claude_vm.guest.signin import keeper

    return keeper.callback(signin, Secret(f"http://localhost:{signin.port}{path}")) is not None or bool(
        _erred(signin, path)
    )


def _erred(signin: claude.Signin, path: str) -> str:
    """Claude's refusal path brought back, an OAuth error to /callback with the attempt's own state (card L21k, review
    674's L5), said plainly; "" for any other path."""
    import urllib.parse

    url = urllib.parse.urlsplit(path)
    query = urllib.parse.parse_qs(url.query, keep_blank_values=True)
    state = urllib.parse.parse_qs(urllib.parse.urlsplit(signin.full_page).query).get("state", [])
    error = query.get("error", [""])[0]
    if url.path != "/callback" or not error or len(state) != 1 or query.get("state") != state:
        return ""
    described = query.get("error_description", [""])[0]
    return one_line(plain_text(f"{error}: {described}" if described else error), 200)


def _typed_now(typing: int | None) -> str | None:
    """The line waiting at the terminal typing, read at once (_line); None where there is none or it is not text."""
    try:
        return _line(typing, 0.0) if typing is not None else None
    except UnicodeDecodeError:
        return None


@contextlib.contextmanager
def _quiet(
    typing: int | None,
    said: Callable[[], None],
    again: Callable[[], None] | None = None,
    done: Callable[[], None] | None = None,
) -> Generator[None]:
    """said, then what is inside, with the terminal typing, where it is one, in cooked mode with its echo off, set and
    put back as found by TCSAFLUSH's changes (tui/live_region.py's change and put_back, as runs/ask.py's hidden
    answer): the keys typed before are flushed, what is left unread is discarded; again once its mode is back after a
    Ctrl-Z, done at its end."""
    import termios

    from claude_vm.tui import live_region

    if typing is None or not os.isatty(typing):
        said()
        try:
            yield
        finally:
            if done is not None:
                done()
        return
    found = termios.tcgetattr(typing)
    mode = list(found)
    mode[3] = (found[3] | termios.ICANON | termios.ISIG) & ~(termios.ECHO | termios.ECHONL)
    live_region.change(typing, termios.TCSAFLUSH, mode, wait=True, back=again)
    try:
        said()
        yield
    finally:
        with live_region.uninterrupted():
            try:
                if done is not None:
                    done()
            finally:
                live_region.put_back(typing, termios.TCSAFLUSH, found)


def _listened(port: int, ours: Callable[[str], object]) -> list[Any]:
    """HTTP servers on this computer's loopback at port, one a family (IPv6 where there is one), each taking a GET of
    a path ours holds as the return, answered BACK, any other NOT_OURS; [] where port is held here on either."""
    import errno
    import http.server
    import socket
    import socketserver

    class Server(http.server.HTTPServer):
        allow_reuse_address = False
        came = ""

        @override
        def server_bind(self) -> None:
            socketserver.TCPServer.server_bind(self)
            self.server_name, self.server_port = str(self.server_address[0]), int(self.server_address[1])

    class Return(http.server.BaseHTTPRequestHandler):
        timeout = QUIET

        def do_GET(self) -> None:
            kept = bool(ours(self.path))
            if kept and isinstance(self.server, Server):
                self.server.came = self.path
            body = (BACK if kept else NOT_OURS).encode()
            self.send_response(200 if kept else 404)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        @override
        def log_message(self, format: str, *args: object) -> None:
            return None

    made: list[Any] = []
    for family, host in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
        server = type("Server", (Server,), {"address_family": family})
        try:
            made.append(server((host, port), Return))
        except OSError as error:
            if family == socket.AF_INET6 and error.errno in (errno.EADDRNOTAVAIL, errno.EAFNOSUPPORT):
                continue
            _closed(made)
            return []
    return made


def _came(servers: Sequence[Any], seconds: float, typing: int | None = None) -> str:
    """One request taken by each of servers that has one within seconds: the path of the browser's return; TYPED
    where a line waits at the terminal typing instead; else ""."""
    import selectors

    with selectors.DefaultSelector() as chosen:
        typed = _served(chosen, servers, seconds, typing)
    return TYPED if typed else next((server.came for server in servers if server.came), "")


def _served(chosen: Any, servers: Sequence[Any], seconds: float, typing: int | None) -> bool:
    """servers, and the terminal typing where there is one, registered with chosen, a selector, and one request taken
    by each server that has one within seconds: whether a line waits at the terminal. A loop of its own, out of _came's
    with (tests/unit/test_aw_back_edges.py)."""
    import selectors

    for server in servers:
        chosen.register(server, selectors.EVENT_READ, server)
    if typing is not None:
        chosen.register(typing, selectors.EVENT_READ, None)
    typed = False
    for key, _ in chosen.select(seconds):
        if key.data is None:
            typed = True
        else:
            key.data.handle_request()
    return typed


def _awaited(servers: Sequence[Any], until: float, typing: int | None = None) -> str:
    """The path of the browser's return to one of servers, or TYPED for a line at the terminal typing, taken a STEP
    at a time until the monotonic clock passes until; "" where neither came."""
    while time.monotonic() < until:
        came = _came(servers, STEP, typing)
        if came:
            return came
    return ""


def _closed(servers: Sequence[Any]) -> None:
    """Each of servers closed, its port free again."""
    for server in servers:
        server.server_close()
