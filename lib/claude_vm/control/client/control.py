"""control's later words at a controller's client (§16.11): unlock hands the passphrase, read hidden, to the key
holder through the bridge's input channel; --update and --reboot ask the service for the updater's two requests; and
--add-device asks for a single-use link, then makes and enrols an agent's or an editor's key here. Each of the three
waits for a person's approval, read until it is given, then asked again by its request_id, or until it expires."""

from __future__ import annotations

import contextlib
import os
import re
import secrets
import sys
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import IO, Final

from claude_vm.control.client import state, transport
from claude_vm.schema.words import EXITS

WORD: Final = "word"
ADD_DEVICE: Final = "add_device"
UPDATE: Final = "update"
REBOOT: Final = "reboot"
FIELDS: Final = (WORD, ADD_DEVICE, UPDATE, REBOOT)
UNLOCK: Final = "unlock"
SLOT: Final = "passphrase"
INPUT: Final = "input"
REQUEST_ID: Final = "request_id"
REQUIRED: Final = "approval.required"
READ: Final = "approval.read"
APPROVAL: Final = "approval"
APPROVED: Final = "approved"
UNKNOWN_APPROVAL: Final = "approval.unknown"
REUSED: Final = "request.reused"
UNWRITTEN: Final = "enrolment.unwritten"
ENROLMENT: Final = "enrolment."
BY_UPDATER: Final = "controller.refused"
UNANSWERED: Final = "controller.unanswered"
UNLOADED: Final = "unlock.unloaded"
NAME: Final = re.compile(r"[a-z0-9]{1,40}")
METHODS: Final = {UPDATE: "controller.update", REBOOT: "controller.reboot", ADD_DEVICE: "device.add"}
ENROL: Final = "device.enrol"
KEYED: Final = frozenset({"agent", "editor"})
POLL: Final = 3.0
RECONNECT: Final = 300.0
PROMPT: Final = "The controller's passphrase: "
NO_TERMINAL: Final = "error: unlock reads the passphrase at a terminal, and standard input is none: nothing was sent"
EMPTY: Final = "error: no passphrase was typed: nothing was sent"
NOT_TEXT: Final = "error: what was typed is not UTF-8 text: nothing was sent"
UNLOCKED: Final = "The controller {controller} is unlocked."
WRONG: Final = "error: the controller {controller} refused the passphrase: nothing is unlocked"
WAIT: Final = "error: the controller {controller} takes a passphrase again in {seconds} seconds: nothing is unlocked"
UNLOADED_SAID: Final = (
    "error: the controller {controller} is unlocked, but its key holder did not load the fleet's key: {message}"
)
SENT: Final = "Stopped after the passphrase was sent: the controller {controller} may be unlocked."
REFUSED: Final = "error: the controller {controller} refused it: {message}"
UPDATER_REFUSED: Final = "error: the controller {controller}'s updater refused it: {said}"
UPDATER_LOST: Final = (
    "error: the controller {controller} asked its updater, and its answer was lost: what it did is not known here"
)
ONE: Final = "error: control takes one of unlock, --add-device, --update and --reboot at a time: nothing was asked"
# §16.11
MAKING: Final = ("address", "gateway", "nameserver", "name", "no_tpm")
MADE: Final = (
    "error: this fleet's controller {controller} is made already, and control makes a control VM only at a computer"
    " whose fleet names none: nothing was asked"
)
RETIRING: Final = "error: control --retire is not built yet (card L25): nothing was asked"
WAITS: Final = "Approval {approval} waits for a person on the controller {controller}'s page. Ctrl-C stops waiting."
LEFT: Final = "Stopped waiting: nothing was done, and approval {approval} expires unsigned."
LEFT_SIGNED: Final = "Stopped waiting: nothing was done, and approval {approval} expires unrun."
EXPIRED: Final = "error: approval {approval} expired on the controller {controller} before it ran: nothing was done"
UNASKED: Final = "Stopped before anything was asked of the controller: nothing was asked of it"
MAY_RUN: Final = (
    "Stopped before the controller {controller} answered {act}: it was asked, and what it does is not known here."
)
LOST: Final = "error: the connection to the controller {controller} ended and did not come back ({why})"
ANSWER_LOST: Final = (
    "error: the connection to the controller {controller} ended after {act} was approved and asked: what it did is not"
    " known here"
)
UPDATED: Final = "The controller {controller} runs release {release}."
NOT_UPDATED: Final = (
    "error: the controller {controller} runs release {release}, not {version}: the update did not take, or its updater"
    " still waits; its journal says which"
)
SAID: Final = "The controller {controller}: {said}"
HELD: Final = (
    "error: an editor device's key is here already, {path}: nothing was asked; where its device is not enrolled, or"
    " is revoked, remove the file and ask again"
)
WHERE: Final = {
    "passkey": (
        "Use this link once, within ten minutes, in this computer's browser (its tailnet node), whose page shows the"
        " code {code}; the passkey it makes, here or on a phone through the browser, approves for {device}: {link}"
    ),
    "computer": (
        "Paste this token once, within ten minutes, on the controller's page, /control, in this computer's own browser,"
        " beside the SSH public key of the computer to enrol as the device {device}: {token}"
    ),
}
ADDED: Final = "The {kind} device {device} is enrolled; its key is {path}."
UNWRITTEN_SAID: Final = "error: the {kind} device {device} is enrolled, but the controller wrote no key file ({said})"
NOT_TOLD: Final = "The controller's key holder learns of {device} at its next connection."
OUT_OF_FORM: Final = (
    "error: the controller {controller} answered {act} out of form ({why}): nothing was written here, and its link"
    " expires unspent"
)
UNWRITABLE: Final = (
    "error: {path} could not be written here ({why}): nothing more was asked of the controller {controller}, and its"
    " link expires unspent"
)
KEPT: Final = (
    "error: the {kind} device {device}'s key is kept at {path}; whether the controller {controller} enrolled it is not"
    " known here ({why}): use it, or revoke {device} and remove {path}"
)

AT_A_COMPUTER: Final = (
    "error: control asks the fleet's controller, and this fleet's record names none: nothing was asked"
)

Connect = Callable[[state.Controller, Path], transport.Session]
Opened = Callable[[state.Controller, Path], transport.Session]
Read = Callable[[], str | None]


class _Stopped(Exception):
    def __init__(self, approval: str | None, unread: bool, signed: bool) -> None:
        super().__init__(approval)
        self.approval = approval
        self.unread = unread
        self.signed = signed


class _Expired(Exception):
    def __init__(self, approval: str) -> None:
        super().__init__(approval)
        self.approval = approval


def asked(
    controller: state.Controller,
    control_dir: Path,
    values: Mapping[str, object],
    *,
    connect: Connect | None = None,
    opened: Opened | None = None,
    read: Read | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    out: IO[str] | None = None,
    err: IO[str] | None = None,
) -> int:
    """control's word in values asked of controller, each line said on out or err: its exit status. The bootstrap's
    options (control/bootstrap.py's, MAKING) are refused here, the fleet's controller being made already."""
    out, err = out or sys.stdout, err or sys.stderr
    named = {"controller": controller.controller}
    if values.get("retire") is True:
        print(RETIRING, file=err)
        return EXITS["refused"]
    if any(values.get(name) not in (None, False, "") for name in MAKING):
        print(MADE.format(**named), file=err)
        return EXITS["refused"]
    given = [name for name in FIELDS if values.get(name) not in (None, False, "")]
    if len(given) != 1:
        print(ONE.format(**named), file=err)
        return EXITS["refused"]
    if given == [WORD]:
        return _unlock(controller, control_dir, opened or _input, read or _hidden, out, err)
    word = given[0]
    if word == ADD_DEVICE and values[word] == "editor" and _taken(controller.folder / state.EDITOR_KEY):
        print(HELD.format(path=controller.folder / state.EDITOR_KEY), file=err)
        return EXITS["refused"]
    params: dict[str, object] = {REQUEST_ID: secrets.token_hex(16)}
    if word == UPDATE:
        params["version"] = values[word]
    elif word == ADD_DEVICE:
        params["kind"] = values[word]
    acting = _Acting(controller, control_dir, connect or transport.connect, sleep, clock, err)
    try:
        answer = acted(acting, METHODS[word], params)
    except Ended as ended:
        return ended.status
    if word == UPDATE:
        return _updated(acting, str(values[word]), answer, out, err)
    if answer is None:
        print(ANSWER_LOST.format(act=METHODS[word], **named), file=err)
        return EXITS["failed"]
    if word == REBOOT:
        print(SAID.format(said=_field(answer, "said"), **named), file=out)
        return EXITS["done"]
    return _added(acting, str(values[word]), answer, out, err)


class Ended(Exception):
    """An act that ended unanswered, its end said: the exit status it ends the run with."""

    def __init__(self, status: int) -> None:
        super().__init__(status)
        self.status = status


def acted(acting: _Acting, method: str, params: Mapping[str, object]) -> object:
    """method's answer, asked by acting and waited for through its approval; Ended where it ends otherwise, said on
    acting's err."""
    named, err = {"controller": acting.controller.controller}, acting.err
    try:
        return acting.act(method, params)
    except _Stopped as stopped:
        if stopped.unread:
            print(MAY_RUN.format(act=method, **named), file=err)
        elif stopped.approval is None:
            print(UNASKED, file=err)
        else:
            print((LEFT_SIGNED if stopped.signed else LEFT).format(approval=stopped.approval), file=err)
        raise Ended(EXITS["cancelled"]) from None
    except _Expired as expired:
        print(EXPIRED.format(approval=expired.approval, **named), file=err)
        raise Ended(EXITS["refused"]) from None
    except transport.Skewed as skewed:
        print(skewed, file=err)
        raise Ended(EXITS["refused"]) from None
    except transport.Lost as lost:
        print(LOST.format(why=lost.why, **named), file=err)
        raise Ended(EXITS["failed"]) from None
    except transport.Answered as answered:
        raise Ended(_refused(answered, named, err)) from None


def computer(run: object, **values: object) -> int:
    """control's later words at a computer whose fleet's record names no controller, which control/bootstrap.py's
    handler hands here: refused, with nothing asked."""
    print(AT_A_COMPUTER, file=sys.stderr)
    return EXITS["refused"]


def _refused(answered: transport.Answered, named: Mapping[str, str], err: IO[str]) -> int:
    if answered.code == BY_UPDATER:
        print(UPDATER_REFUSED.format(said=answered.facts.get("said") or answered.message, **named), file=err)
        return EXITS["refused"]
    if answered.code == UNANSWERED:
        print(UPDATER_LOST.format(**named), file=err)
        return EXITS["failed"]
    print(REFUSED.format(message=answered.message, **named), file=err)
    return EXITS["refused"]


def _unlock(
    controller: state.Controller, control_dir: Path, opened: Opened, read: Read, out: IO[str], err: IO[str]
) -> int:
    from claude_vm.fleet import vaultkey

    named = {"controller": controller.controller}
    try:
        vaultkey.undumpable()
    except vaultkey.Failed as failed:
        print(failed, file=err)
        return EXITS["refused"]
    try:
        secret = read()
    except UnicodeDecodeError:
        print(NOT_TEXT, file=err)
        return EXITS["refused"]
    except KeyboardInterrupt:
        print(UNASKED, file=err)
        return EXITS["cancelled"]
    if secret is None:
        print(NO_TERMINAL, file=err)
        return EXITS["refused"]
    if not secret:
        print(EMPTY, file=err)
        return EXITS["refused"]
    try:
        session = opened(controller, control_dir)
    except KeyboardInterrupt:
        print(UNASKED, file=err)
        return EXITS["cancelled"]
    except transport.Lost as lost:
        print(transport.UNREACHABLE.format(address=controller.address, why=lost.why, **named), file=err)
        return EXITS["refused"]
    try:
        session.call(UNLOCK, {"slot": SLOT, "secret": secret})
    except transport.Answered as answered:
        if answered.code == "unlock.refused":
            print(WRONG.format(**named), file=err)
        elif answered.code == "unlock.wait":
            print(WAIT.format(seconds=answered.facts.get("seconds", "?"), **named), file=err)
        elif answered.code == UNLOADED:
            print(UNLOADED_SAID.format(message=answered.message, **named), file=err)
            return EXITS["failed"]
        else:
            print(REFUSED.format(message=answered.message, **named), file=err)
        return EXITS["refused"]
    except transport.Lost as lost:
        print(LOST.format(why=lost.why, **named), file=err)
        return EXITS["failed"]
    except KeyboardInterrupt:
        session.end()
        print(SENT.format(**named), file=err)
        return EXITS["cancelled"]
    session.close()
    print(UNLOCKED.format(**named), file=out)
    return EXITS["done"]


def _input(controller: state.Controller, control_dir: Path) -> transport.Session:
    """A session on the bridge's input channel, the key holder's, on the master made sure of: no hello there."""
    transport.master(controller, control_dir)
    return transport.Session.open(controller, control_dir, channel=INPUT)


def _hidden(prompt: str = PROMPT) -> str | None:
    """One line typed at standard input's terminal with its echo off, after prompt, the passphrase's unless given; None
    where standard input is none. UnicodeDecodeError where it is not UTF-8 text (aw vault's put at a client too)."""
    from claude_vm.fleet import editor, vault_verb
    from claude_vm.runs import ask

    fd = ask.terminal()
    if fd is None:
        return None
    try:
        with editor.quit_as_ctrl_c():
            return vault_verb._typed(fd, prompt)
    except vault_verb._Refused:
        raise UnicodeDecodeError("utf-8", b"", 0, 1, "not text") from None


class _Acting:
    """One act asked with its request_id: while it waits, its approval read until approved, then the act asked again;
    on a new connection where one ends, until RECONNECT passes with none."""

    def __init__(
        self,
        controller: state.Controller,
        control_dir: Path,
        connect: Connect,
        sleep: Callable[[float], None],
        clock: Callable[[], float],
        err: IO[str],
    ) -> None:
        self.controller = controller
        self.control_dir = control_dir
        self.connect = connect
        self.sleep = sleep
        self.clock = clock
        self.err = err
        self.session: transport.Session | None = None

    def open(self) -> transport.Session:
        """A greeted session, a new one where the last ended, tried every POLL seconds within RECONNECT."""
        if self.session is not None:
            return self.session
        until = self.clock() + RECONNECT
        while True:
            try:
                self.session = self.connect(self.controller, self.control_dir)
                return self.session
            except transport.Lost:
                if self.clock() >= until:
                    raise
            self.sleep(POLL)

    def act(self, method: str, params: Mapping[str, object]) -> object:
        """The act's answer; None where a connection ended once it was asked and its repeat is a request spent;
        _Expired where the approval it waits for expires or another is named."""
        approval: str | None = None
        lost = unread = signed = False
        try:
            session = self.open()
        except KeyboardInterrupt:
            raise _Stopped(None, False, False) from None
        while True:
            asking = approval is None or signed
            try:
                if asking:
                    return session.call(method, params)
                signed = _field(session.call(READ, {APPROVAL: approval}), "state") == APPROVED
            except transport.Answered as answered:
                if answered.code == REUSED and lost:
                    return None
                if approval is not None and answered.code in (UNKNOWN_APPROVAL, REQUIRED):
                    if answered.facts.get(APPROVAL) != approval:
                        raise _Expired(approval) from None
                    signed = False
                elif answered.code != REQUIRED:
                    raise
                else:
                    approval = answered.facts.get(APPROVAL)
                    print(WAITS.format(approval=approval, controller=self.controller.controller), file=self.err)
                unread = False
            except transport.Lost:
                if asking:
                    lost = unread = True
                self.drop()
            except KeyboardInterrupt:
                self.drop()
                raise _Stopped(approval, asking or unread, signed) from None
            try:
                if self.session is not None:
                    self.sleep(POLL)
                session = self.open()
            except KeyboardInterrupt:
                raise _Stopped(approval, unread, signed) from None

    def drop(self) -> None:
        if self.session is not None:
            self.session.end()
            self.session = None

    def close(self) -> None:
        if self.session is not None:
            self.session.close()
            self.session = None


def _field(answer: object, name: str) -> str:
    value = answer.get(name) if isinstance(answer, dict) else None
    return value if isinstance(value, str) else ""


def _updated(acting: _Acting, version: str, answer: object, out: IO[str], err: IO[str]) -> int:
    """After an update asked: where the updater answered, its sentence; else the release the controller's service runs
    once it is back, which is version's where the update took."""
    named = {"controller": acting.controller.controller}
    if answer is not None:
        acting.close()
        print(SAID.format(said=_field(answer, "said"), **named), file=out)
        return EXITS["done"]
    try:
        release = acting.open().hello.release
    except transport.Lost as lost:
        print(LOST.format(why=lost.why, **named), file=err)
        return EXITS["failed"]
    finally:
        acting.close()
    if release.removeprefix("v") != version.removeprefix("v"):
        print(NOT_UPDATED.format(release=release, version=version, **named), file=err)
        return EXITS["failed"]
    print(UPDATED.format(release=release, **named), file=out)
    return EXITS["done"]


def _added(acting: _Acting, asked: str, answer: object, out: IO[str], err: IO[str]) -> int:
    """A device's link said, or, for an agent or an editor, its key made and written here, then enrolled by the link:
    an agent's in a state folder of its own, an editor's as the client's editor_key; what this run made removed where
    the controller refuses it, kept and said where its answer is lost."""
    named = {"controller": acting.controller.controller}
    kind, device, link, token, code = (_field(answer, name) for name in ("kind", "device", "link", "token", "code"))
    why = _out_of_form(asked, kind, device)
    if why:
        acting.close()
        print(OUT_OF_FORM.format(act=METHODS[ADD_DEVICE], why=why, **named), file=err)
        return EXITS["failed"]
    if kind not in KEYED:
        print(WHERE.get(kind, "").format(device=device, code=code, link=link, token=token), file=out)
        acting.close()
        return EXITS["done"]
    private, public = _made(device)
    folder = acting.controller.folder
    agent = folder / state.AGENTS / device if kind == "agent" else None
    path = agent / state.KEY if agent is not None else folder / state.EDITOR_KEY
    made: list[Path] = []
    try:
        if agent is not None:
            _agent(acting.controller, agent, device, made)
        _write(path, private)
        made.append(path)
    except OSError as error:
        _removed(made)
        acting.close()
        print(UNWRITABLE.format(path=error.filename or path, why=error.strerror or error, **named), file=err)
        return EXITS["failed"]
    said = {"kind": kind, "device": device, "path": path, **named}
    try:
        enrolled = acting.open().call(ENROL, {"token": token, "key": public})
    except transport.Answered as answered:
        acting.close()
        if answered.code == UNWRITTEN:
            print(UNWRITTEN_SAID.format(said=answered.facts.get("said", ""), **said), file=err)
            return EXITS["failed"]
        if answered.code.startswith(ENROLMENT):
            _removed(made)
            print(REFUSED.format(message=answered.message, **named), file=err)
            return EXITS["refused"]
        print(KEPT.format(why=answered.message, **said), file=err)
        return EXITS["failed"]
    except transport.Lost as lost:
        acting.drop()
        print(KEPT.format(why=lost.why, **said), file=err)
        return EXITS["failed"]
    except KeyboardInterrupt:
        acting.drop()
        print(KEPT.format(why="stopped before its answer", **said), file=err)
        return EXITS["cancelled"]
    acting.close()
    print(ADDED.format(kind=kind, device=_field(enrolled, "device") or device, path=path), file=out)
    if isinstance(enrolled, dict) and enrolled.get("pushed") is False:
        print(NOT_TOLD.format(device=device), file=out)
    return EXITS["done"]


def _out_of_form(asked: str, kind: str, device: str) -> str:
    if kind != asked:
        return f"the kind {kind!r}, where {asked!r} was asked"
    if not NAME.fullmatch(device) or (kind in KEYED and not device.startswith(kind)):
        return f"the device {device!r}"
    return ""


def _made(device: str) -> tuple[bytes, str]:
    """A new ed25519 key: its private key in OpenSSH's form and its public key's line, the device its comment."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ed25519

    key = ed25519.Ed25519PrivateKey.generate()
    openssh, none = serialization.PrivateFormat.OpenSSH, serialization.NoEncryption()
    private = key.private_bytes(serialization.Encoding.PEM, openssh, none)
    public = key.public_key().public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH)
    return private, public.decode("ascii")


def _taken(path: Path) -> bool:
    return os.path.lexists(path)


def _write(path: Path, data: bytes) -> None:
    """data in a new file at path, the account's alone; FileExistsError where one is there."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
    handle = os.open(path, flags, 0o600)
    with os.fdopen(handle, "wb") as stream:
        stream.write(data)


def _agent(controller: state.Controller, folder: Path, device: str, made: list[Path]) -> None:
    """An agent device's state folder, the client's own form: its controller.json and the controller's pinned host
    key, each put in made once made; its key is written next."""
    import json

    os.makedirs(folder.parent, mode=0o700, exist_ok=True)
    os.mkdir(folder, 0o700)
    made.append(folder)
    said = {"format": state.FORMAT, "controller": controller.controller, "address": controller.address}
    for path, data in (
        (folder / state.FILE, json.dumps({**said, "device": device}).encode()),
        (folder / state.KNOWN_HOSTS, controller.known_hosts.read_bytes()),
    ):
        _write(path, data)
        made.append(path)


def _removed(made: list[Path]) -> None:
    """What this run made, its files before its folder; never a path it did not make."""
    for path in reversed(made):
        with contextlib.suppress(OSError):
            if path.is_dir():
                os.rmdir(path)
            else:
                os.unlink(path)
