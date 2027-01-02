"""control's later words at a controller's client (§16.11): unlock hands the passphrase, read hidden, to the key
holder through the bridge's input channel; sync collects every save waiting (client/saves.py); reviewed ends a
rebuild's review; app makes the GitHub App, or with --replace replaces it (client/app.py); --update, --reboot and
--add-device each wait for a person's approval; --join spends a computer's link to make this computer's client folder;
--approval reads one approval this device asked for, once."""

from __future__ import annotations

import contextlib
import functools
import json
import os
import re
import secrets
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import IO, Final

from claude_vm.control.client import state, transport
from claude_vm.schema import printer
from claude_vm.schema.words import EXITS, Line

WORD: Final = "word"
ADD_DEVICE: Final = "add_device"
UPDATE: Final = "update"
REBOOT: Final = "reboot"
APPROVAL: Final = "approval"
APPROVE: Final = "approve"
REPLACE: Final = "replace"
LIFT: Final = "lift"
FIELDS: Final = (WORD, ADD_DEVICE, UPDATE, REBOOT, APPROVAL, LIFT)
JOIN: Final = "join"
UNLOCK: Final = "unlock"
SYNC: Final = "sync"
REVIEWED: Final = "reviewed"
APP: Final = "app"
TAKE: Final = "take"
REKEY: Final = "rekey"
WORDS: Final = (UNLOCK, SYNC, REVIEWED, APP, TAKE, REKEY)
UNFINISHED_TAKE: Final = (
    "error: the hand-over to the controller {controller} stopped in its take, after the fleet's record named it, so"
    " control run again does not go on with it: {names} still keep the person's key, and this computer the fleet's"
    " vault, until {take} finishes it: nothing was asked"
)
TAKE_HERE: Final = "error: take runs at the computer that handed the fleet over to the controller {controller}"
REKEY_HERE: Final = "error: rekey runs at the computer whose retire of the controller {controller} owes it"
ENDED_REVIEW: Final = "devices.reviewed"
UNOWED_LISTED: Final = (
    "The adopted machines {names} are still on this computer's record's hand-over list: {control} goes on to prove"
    " them."
)
UNOWED_LISTED_ONE: Final = (
    "The adopted machine {names} is still on this computer's record's hand-over list: {control} goes on to prove it."
)
REVIEW_ENDED: Final = (
    "The controller {controller} answers every device again: the review its rebuild owed is ended. A device revoked or"
    " a passkey removed since stays so."
)
UNBOOTSTRAPPED: Final = (
    "The bootstrap key a hand-over left in {folder} is removed: the fleet's record names the controller {controller}."
)
BOOTSTRAP_KEPT: Final = "error: the bootstrap key a hand-over left in {folder} could not be removed ({why}): remove it"
SLOT: Final = "passphrase"
INPUT: Final = "input"
REQUEST_ID: Final = "request_id"
REQUIRED: Final = "approval.required"
READ: Final = "approval.read"
APPROVED: Final = "approved"
PENDING: Final = "pending"
JOB_ID: Final = "job_id"
UNKNOWN_APPROVAL: Final = "approval.unknown"
REFUSAL: Final = "approval.refused"
REFUSED_STATE: Final = "refused"
REUSED: Final = "request.reused"
UNWRITTEN: Final = "enrolment.unwritten"
ENROLMENT: Final = "enrolment."
BY_UPDATER: Final = "controller.refused"
UNANSWERED: Final = "controller.unanswered"
UNLOADED: Final = "unlock.unloaded"
NAME: Final = re.compile(r"[a-z0-9]{1,40}")
LINK: Final = re.compile(r"https://([a-z0-9][a-z0-9.-]{0,252})/join/([0-9a-f]{32})/#([A-Za-z0-9_-]{22})")
HOST_KEY: Final = re.compile(r"ssh-ed25519 [A-Za-z0-9+/]{68}")
JOINED_KINDS: Final = frozenset({"phone", "computer"})
METHODS: Final = {
    UPDATE: "controller.update",
    REBOOT: "controller.reboot",
    ADD_DEVICE: "device.add",
    LIFT: "retire.lift",
}
HOLDER: Final = "holder"
LIFTED: Final = "The controller {controller}'s hold for the retire of {holder} is lifted: it starts jobs again."
UNLIFTED: Final = "The controller {controller} is not held for a retire of {holder}: nothing was lifted."
ENROL: Final = "device.enrol"
KEYED: Final = frozenset({"agent", "editor"})
POLL: Final = 3.0
RECONNECT: Final = 300.0
PROMPT: Final = "The controller's passphrase: "
LINK_PROMPT: Final = "The one-time link: "
NO_TERMINAL: Final = "error: unlock reads the passphrase at a terminal, and standard input is none: nothing was sent"
EMPTY: Final = "error: no passphrase was typed: nothing was sent"
NOT_TEXT: Final = "error: what was typed is not UTF-8 text: nothing was sent"
UNLOCKED: Final = "The controller {controller} is unlocked."
WRONG: Final = "error: the controller {controller} refused the passphrase: nothing is unlocked"
WAIT: Final = "error: the controller {controller} takes a passphrase again in {seconds} seconds: nothing is unlocked"
BUSY: Final = (
    "error: the controller {controller} was too busy to try the passphrase, which counts as no wrong one: try again in"
    " a minute: nothing is unlocked"
)
UNLOADED_SAID: Final = (
    "error: the controller {controller} is unlocked, but its key holder did not load the fleet's key: {message}"
)
SENT: Final = "Stopped after the passphrase was sent: the controller {controller} may be unlocked."
REFUSED: Final = "error: the controller {controller} refused it: {message}"
UPDATER_REFUSED: Final = "error: the controller {controller}'s updater refused it: {said}"
UPDATER_LOST: Final = (
    "error: the controller {controller} asked its updater, and its answer was lost: what it did is not known here"
)
ONE: Final = (
    f"error: control takes one word ({', '.join(WORDS[:-1])} or {WORDS[-1]}) or one option"
    f" ({', '.join('--' + name.replace('_', '-') for name in FIELDS if name != WORD)}) at a time: nothing was asked"
)
UNAPPROVED: Final = (
    "error: --approve is a word of --add-device agent's, the device it adds waiting for a person on that: nothing was"
    " asked"
)
PENDS: Final = (
    "Approval {approval} waits for a person on the controller {controller}: {operation}, approved at {link} or at a"
    " terminal, until {expires}."
)
RAN: Final = "Approval {approval} is approved on the controller {controller}: {operation} runs as job {job} ({state})."
GIVEN: Final = "Approval {approval} is approved on the controller {controller}: {operation} runs at its asker's repeat."
SPENT: Final = "approval.spent"
SPENT_SAID: Final = (
    "Approval {approval} was approved on the controller {controller}, but it is spent: the controller began switching"
    " to another release as {operation} started, so nothing was started. Ask for the request again."
)
# §16.11
MAKING: Final = ("address", "gateway", "nameserver", "name", "no_tpm", "replan", "export", "on")
MADE: Final = (
    "error: this fleet's controller {controller} is made already, and control makes a control VM only at a computer"
    " whose fleet names none: nothing was asked"
)
WAITS: Final = "Approval {approval} waits for a person on the controller {controller}'s page. Ctrl-C stops waiting."
OPENED: Final = (
    "Approval {approval} waits for a person on the controller {controller}'s page, opened in this computer's browser"
    " (Ctrl-C stops waiting): {link}"
)
LINKED: Final = (
    "Approval {approval} waits for a person on the controller {controller}'s page; open it in this computer's browser,"
    " where its passkey approves it (Ctrl-C stops waiting): {link}"
)
APPROVAL_LINK: Final = re.compile(r"https://[a-z0-9][a-z0-9.-]{0,252}/approvals/([0-9a-f]{32})")
LEFT: Final = "Stopped waiting: nothing was done, and approval {approval} expires unsigned."
LEFT_SIGNED: Final = "Stopped waiting: nothing was done, and approval {approval} expires unrun."
EXPIRED: Final = (
    "error: approval {approval} ended on the controller {controller} before it ran (it expired, or the device that"
    " asked it or the passkey that approved it was revoked or removed): nothing was done"
)
REFUSED_APPROVAL: Final = "error: approval {approval} was refused on the controller {controller}: nothing was started"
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
    "phone": (
        "Open this link once, within ten minutes, in the new phone's browser, on its tailnet: it adds the phone as the"
        " device {device}, and the page it opens shows the code {code}: {link}"
    ),
    "computer": (
        "On the new computer, with this fleet's folder copied to it, run {join} once, within ten minutes, and give it"
        " this link: it adds that computer as the device {device}, and its browser shows the code {code}: {link}"
    ),
}
JOIN_HELD: Final = (
    "error: this computer has a client folder for a controller already, {folder}: nothing was asked; remove it only"
    " where its device is revoked"
)
JOIN_ALONE: Final = "error: --join takes no other word of control with it: nothing was sent"
JOIN_UNTYPED: Final = (
    "error: --join reads the one-time link at a terminal, and standard input is none: nothing was sent"
)
JOIN_NOT_LINK: Final = (
    "error: that is not a computer's one-time link, https://<the controller>/join/<32 hex digits>/#<its token>:"
    " nothing was sent"
)
JOIN_REFUSED: Final = "error: the controller {host} refused the link: {message}"
JOIN_UNADMITTED: Final = (
    "error: the controller {host}'s page did not admit this computer ({status}): the link is used, expired or never"
    " made, or this computer is not on the tailnet as a person's node"
)
JOIN_UNREACHED: Final = "error: the controller {host}'s page could not be reached: {why}. Nothing was spent"
JOIN_UNKNOWN: Final = (
    "error: the link was sent to the controller {host} and no answer came back ({why}): whether this computer joined is"
    " not known here; where its devices list it, revoke it and ask for a new link"
)
JOIN_OUT: Final = (
    "error: the controller {host} answered the link out of form ({why}): nothing was written here; revoke the device"
    " it may have added and ask for a new link"
)
JOIN_UNWRITABLE: Final = (
    "error: {path} could not be written here ({why}): the controller {host} added this computer as {device}; revoke"
    " it on the page and ask for a new link"
)
JOINED: Final = (
    "This computer is the device {device} of the controller {controller}; its client folder is {folder}. Open this"
    " link once, within ten minutes, in this computer's browser to make its passkey; the page shows the code {code}:"
    " {link}"
)
JOINED_UNWRITTEN: Final = (
    "The controller wrote no key file for {device} yet: its next rewrite does, and aw reaches it then."
)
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
Browse = Callable[[str], bool]


def browse(link: str) -> bool:
    """link opened in this computer's browser (guest/signin's opener, a child no run holds): False where no opener is
    found or it cannot start."""
    from claude_vm.guest import signin
    from claude_vm.runs import children

    argv = signin.opener(link, os.environ)
    if not argv:
        return False
    try:
        children.start_opener(argv, os.environ)
    except OSError:
        return False
    return True


def waits(approval: object, link: object, controller: str, browse: Browse | None) -> str:
    """The line an approval that waits is said in: its ID and its page's link, the page opened by browse where browse
    is given and the link is the approval's own page; the link left out where it is not."""
    from claude_vm.text import one_line

    named = {"approval": one_line(str(approval), 64), "controller": controller}
    found = APPROVAL_LINK.fullmatch(link) if isinstance(link, str) else None
    if found is None or found.group(1) != approval:
        return WAITS.format(**named)
    opened = browse is not None and browse(found.group(0))
    return (OPENED if opened else LINKED).format(link=found.group(0), **named)


class Unwaited(Exception):
    """An act answered approval.required by an asker that waits on none (an agents' server's run): the answer."""

    def __init__(self, answered: transport.Answered) -> None:
        super().__init__(answered.code)
        self.answered = answered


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
    browse: Browse | None = None,
    listed: Sequence[str] = (),
) -> int:
    """control's word in values asked of controller, each line said on out or err: its exit status, an approval's page
    opened by browse. The bootstrap's options (control/bootstrap.py's, MAKING) are refused here, the fleet's controller
    being made already, and none naming the take where the hand-over stopped in it (UNFINISHED_TAKE); listed, the
    adopted machines the record still hands over, which reviewed names (card L99a)."""
    out, err = out or sys.stdout, err or sys.stderr
    named = {"controller": controller.controller}
    if any(values.get(name) not in (None, False, "") for name in MAKING):
        print(MADE.format(**named), file=err)
        return EXITS["refused"]
    if values.get(REPLACE) and values.get(WORD) != APP:
        from claude_vm.control.client import app

        print(app.REPLACE_ALONE, file=err)
        return EXITS["refused"]
    given = [name for name in FIELDS if values.get(name) not in (None, False, "")]
    if len(given) != 1:
        from claude_vm.control.client import taken

        left = () if given else taken.owed(controller.folder)
        lines = {**named, "names": ", ".join(left), "take": taken.TAKE_LINE}
        print(printer.said(UNFINISHED_TAKE, lines) if left else ONE.format(**named), file=err)
        return EXITS["refused"]
    if values.get(APPROVE) and values.get(ADD_DEVICE) != "agent":
        print(UNAPPROVED, file=err)
        return EXITS["refused"]
    if given == [WORD] and values[WORD] in (TAKE, REKEY):
        print((TAKE_HERE if values[WORD] == TAKE else REKEY_HERE).format(**named), file=err)
        return EXITS["refused"]
    if given == [WORD] and values[WORD] == SYNC:
        return _synced(controller, control_dir, err)
    if given == [WORD] and values[WORD] == REVIEWED:
        return _reviewed(controller, control_dir, connect or transport.connect, out, err, listed)
    if given == [WORD] and values[WORD] == APP:
        from claude_vm.control.client import app

        replace, connected = values.get(REPLACE) is True, connect or transport.connect
        made = {"out": out, "err": err, "browse": browse, "sleep": sleep, "clock": clock}
        return app.asked(controller, control_dir, replace, connect=connected, opened=opened or _input, **made)
    if given == [WORD]:
        return _unlock(controller, control_dir, opened or _input, read or _hidden, out, err)
    if given == [APPROVAL]:
        return _read(controller, control_dir, str(values[APPROVAL]), connect or transport.connect, out, err)
    word = given[0]
    if word == ADD_DEVICE and values[word] == "editor" and _taken(controller.folder / state.EDITOR_KEY):
        print(HELD.format(path=controller.folder / state.EDITOR_KEY), file=err)
        return EXITS["refused"]
    params: dict[str, object] = {REQUEST_ID: secrets.token_hex(16)}
    if word == LIFT:
        params[HOLDER] = values[word]
    elif word == UPDATE:
        params["version"] = values[word]
    elif word == ADD_DEVICE:
        params["kind"] = values[word]
        params |= {APPROVE: values[APPROVE]} if values.get(APPROVE) else {}
        if values[word] == "computer":
            params["name"] = f"computer{secrets.token_hex(4)}"
    acting = _Acting(controller, control_dir, connect or transport.connect, sleep, clock, err, browse)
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
    if word == LIFT:
        lifted = isinstance(answer, Mapping) and answer.get(HOLDER) == values[word]
        print((LIFTED if lifted else UNLIFTED).format(holder=values[word], **named), file=out)
        return EXITS["done"]
    return _added(acting, str(values[word]), answer, out, err, params.get("name"))


def unbootstrapped(folder: Path, controller: str, err: IO[str]) -> None:
    """The bootstrap key's halves a hand-over cut short between the fleet's record and their removal left in the
    client's folder removed, and said; one that cannot be removed said (§16.12)."""
    found = [each for end in ("", ".pub") if os.path.lexists(each := folder / f"{state.BOOTSTRAP_KEY}{end}")]
    try:
        for each in found:
            each.unlink()
    except OSError as error:
        why = error.strerror or type(error).__name__
        print(BOOTSTRAP_KEPT.format(folder=folder, why=why), file=err)
        return
    if found:
        print(UNBOOTSTRAPPED.format(folder=folder, controller=controller), file=err)


def _synced(controller: state.Controller, control_dir: Path, err: IO[str]) -> int:
    from claude_vm.control.client import saves

    try:
        root = saves.root()
    except ValueError as error:
        print(f"error: {error}: the saves wait on the controller", file=err)
        return EXITS["refused"]
    try:
        return saves.sync(controller, control_dir, root, err=err)
    except KeyboardInterrupt:
        print(saves.STOPPED, file=err)
        return EXITS["cancelled"]


class Ended(Exception):
    """An act that ended unanswered, its end said: the exit status it ends the run with, and the code the controller
    refused it with, "" where it did not."""

    def __init__(self, status: int, code: str = "") -> None:
        super().__init__(status)
        self.status, self.code = status, code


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
        raise Ended(_refused(answered, named, err), answered.code) from None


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
    print(REFUSED.format(message=transport.told(answered), **named), file=err)
    return EXITS["refused"]


def _unlock(
    controller: state.Controller, control_dir: Path, opened: Opened, read: Read, out: IO[str], err: IO[str]
) -> int:
    named = {"controller": controller.controller}
    secret = passphrase(read, err)
    if isinstance(secret, int):
        return secret
    try:
        session = opened(controller, control_dir)
    except KeyboardInterrupt:
        print(UNASKED, file=err)
        return EXITS["cancelled"]
    except transport.Lost as lost:
        print(transport.unreachable(controller, lost.why), file=err)
        return EXITS["refused"]
    try:
        session.call(UNLOCK, {"slot": SLOT, "secret": secret})
    except transport.Answered as answered:
        if answered.code == "unlock.refused":
            print(WRONG.format(**named), file=err)
        elif answered.code == "unlock.wait":
            print(WAIT.format(seconds=answered.facts.get("seconds", "?"), **named), file=err)
        elif answered.code == "unlock.busy":
            print(BUSY.format(**named), file=err)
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


def _reviewed(
    controller: state.Controller, control_dir: Path, connect: Connect, out: IO[str], err: IO[str], listed: Sequence[str]
) -> int:
    """devices.reviewed asked once, by this computer's own key: the review a rebuild owes ended (§16.11). None owed
    where the record still lists adopted machines (listed, as after a stop) names control (UNOWED_LISTED, card L99a)."""
    named = {"controller": controller.controller}
    try:
        session = connect(controller, control_dir)
    except transport.Skewed as skewed:
        print(skewed, file=err)
        return EXITS["refused"]
    except transport.Lost as lost:
        print(transport.unreachable(controller, lost.why), file=err)
        return EXITS["refused"]
    try:
        session.call(ENDED_REVIEW, {})
    except transport.Answered as answered:
        session.end()
        from claude_vm.control.service import controls

        status = _refused(answered, named, err)
        if answered.code == controls.NONE_OWED and listed:
            filled = {"names": ", ".join(listed), "control": Line("control", {}, host_flag="")}
            print(printer.said(UNOWED_LISTED if len(listed) > 1 else UNOWED_LISTED_ONE, filled), file=err)
        return status
    except transport.Lost as lost:
        print(LOST.format(why=lost.why, **named), file=err)
        return EXITS["failed"]
    session.close()
    print(REVIEW_ENDED.format(**named), file=out)
    return EXITS["done"]


def _input(controller: state.Controller, control_dir: Path) -> transport.Session:
    """A session on the bridge's input channel, the key holder's, on the master made sure of: no hello there."""
    transport.master(controller, control_dir)
    return transport.Session.open(controller, control_dir, channel=INPUT)


def passphrase(read: Read, err: IO[str], none: str = NO_TERMINAL) -> str | int:
    """The controller's passphrase read by read once this process dumps no core (vaultkey.undumpable): the text, or the
    exit status where it is not, said to err (not UTF-8, a Ctrl-C, none where standard input is none, nothing typed);
    unlock's and control rekey's (card L25c)."""
    from claude_vm.fleet import vaultkey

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
        print(none, file=err)
        return EXITS["refused"]
    if not secret:
        print(EMPTY, file=err)
        return EXITS["refused"]
    return secret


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
        browse: Browse | None = None,
        wait: bool = True,
    ) -> None:
        self.controller = controller
        self.wait = wait
        self.control_dir = control_dir
        self.connect = connect
        self.sleep = sleep
        self.clock = clock
        self.err = err
        self.browse = browse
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
        _Expired where the approval it waits for expires or another is named. An approval read refused is asked
        again, which the controller answers approval.refused, raised as its answer."""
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
                signed = _field(session.call(READ, {APPROVAL: approval}), "state") in (APPROVED, REFUSED_STATE)
            except transport.Answered as answered:
                if answered.code == REUSED and lost:
                    return None
                if approval is not None and answered.code in (UNKNOWN_APPROVAL, REQUIRED):
                    if answered.facts.get(APPROVAL) != approval:
                        raise _Expired(approval) from None
                    signed = False
                elif answered.code != REQUIRED:
                    raise
                elif not self.wait:
                    raise Unwaited(answered) from None
                else:
                    approval = answered.facts.get(APPROVAL)
                    link = answered.facts.get("link")
                    print(waits(approval, link, self.controller.controller, self.browse), file=self.err)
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


def _read(
    controller: state.Controller, control_dir: Path, approval: str, connect: Connect, out: IO[str], err: IO[str]
) -> int:
    """approval.read of approval, once, said on out: waiting, with its link and end, or approved, with its job; one
    a person refused said on err, the run refused."""
    import datetime

    from claude_vm.text import one_line

    named = {"controller": controller.controller, "approval": approval}
    session: transport.Session | None = None
    try:
        session = connect(controller, control_dir)
        answer = session.call(READ, {APPROVAL: approval})
    except transport.Skewed as skewed:
        print(skewed, file=err)
        return EXITS["refused"]
    except transport.Answered as answered:
        return _refused(answered, named, err)
    except transport.Lost as lost:
        print(LOST.format(why=lost.why, **named), file=err)
        return EXITS["failed"]
    finally:
        if session is not None:
            session.close()
    operation = answer.get("operation") if isinstance(answer, dict) else None
    said = {**named, "operation": one_line(_field(operation, "method") or "a request", 64)}
    if _field(answer, "state") == REFUSED_STATE:
        print(REFUSED_APPROVAL.format(**named), file=err)
        return EXITS["refused"]
    if _field(answer, "state") == PENDING:
        expires = answer.get("expires_at") if isinstance(answer, dict) else None
        when = datetime.datetime.fromtimestamp(expires, datetime.UTC) if isinstance(expires, int) else None
        ends = when.strftime("%Y-%m-%d %H:%M UTC") if when is not None else "it expires"
        print(PENDS.format(link=one_line(_field(answer, "link"), 200), expires=ends, **said), file=out)
        return EXITS["done"]
    job = _field(answer, JOB_ID)
    if _field(answer, "refused") == SPENT:
        print(SPENT_SAID.format(**said), file=out)
    elif job:
        ended = one_line(_field(answer, "job_state") or "unknown", 32)
        print(RAN.format(job=one_line(job, 64), state=ended, **said), file=out)
    else:
        print(GIVEN.format(**said), file=out)
    return EXITS["done"]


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


def _added(acting: _Acting, asked: str, answer: object, out: IO[str], err: IO[str], name: object = None) -> int:
    """A device's link said, or, for an agent or an editor, its key made and written here, then enrolled by the link:
    an agent's in a state folder of its own, an editor's as the client's editor_key; what this run made removed where
    the controller refuses it, kept and said where its answer is lost."""
    named = {"controller": acting.controller.controller}
    kind, device, link, token, code = (_field(answer, name) for name in ("kind", "device", "link", "token", "code"))
    why = _out_of_form(asked, kind, device, name)
    if why:
        acting.close()
        print(OUT_OF_FORM.format(act=METHODS[ADD_DEVICE], why=why, **named), file=err)
        return EXITS["failed"]
    if kind not in KEYED:
        joining = printer.line("control", {JOIN: True}, refused=False)
        filled = {"device": device, "code": code, "link": link, "join": joining}
        print(printer.said(WHERE.get(kind, ""), filled), file=out)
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


def _out_of_form(asked: str, kind: str, device: str, name: object = None) -> str:
    if kind != asked:
        return f"the kind {kind!r}, where {asked!r} was asked"
    named = device == name if name is not None else kind not in (*KEYED, "phone") or device.startswith(kind)
    if not NAME.fullmatch(device) or not named:
        return f"the device {device!r}"
    return ""


Post = Callable[[str, str, Mapping[str, object]], tuple[int, object]]


def joined(
    where: Path,
    controller: str,
    *,
    values: Mapping[str, object] | None = None,
    read: Read | None = None,
    post: Post | None = None,
    out: IO[str] | None = None,
    err: IO[str] | None = None,
) -> int:
    """--join on a new computer whose fleet's record names controller: the one-time link read at the terminal, a key
    made here and sent with it to the page's /join/<handle>/open, then the client folder where written whole from the
    answer (the controller's address the link's host, its host key the answer's), and the passkey's link said."""
    out, err = out or sys.stdout, err or sys.stderr
    if any(value not in (None, False, "") for field, value in (values or {}).items() if field != JOIN):
        print(JOIN_ALONE, file=err)
        return EXITS["refused"]
    if _taken(where):
        print(JOIN_HELD.format(folder=where), file=err)
        return EXITS["refused"]
    try:
        given = (read or functools.partial(_hidden, LINK_PROMPT))()
    except (UnicodeDecodeError, KeyboardInterrupt):
        print(UNASKED, file=err)
        return EXITS["cancelled"]
    if given is None:
        print(JOIN_UNTYPED, file=err)
        return EXITS["refused"]
    parts = LINK.fullmatch(given.strip())
    if parts is None:
        print(JOIN_NOT_LINK, file=err)
        return EXITS["refused"]
    host, handle, token = parts.groups()
    private, public = _made("")
    try:
        status, said = (post or _posted)(host, f"/join/{handle}/open", {"link": token, "key": public})
    except _Unsent as unsent:
        print(JOIN_UNREACHED.format(host=host, why=unsent), file=err)
        return EXITS["failed"]
    except _Unanswered as unanswered:
        print(JOIN_UNKNOWN.format(host=host, why=unanswered), file=err)
        return EXITS["failed"]
    if status != 200:
        print(JOIN_UNADMITTED.format(host=host, status=status), file=err)
        return EXITS["refused"]
    error = said.get("error") if isinstance(said, dict) else None
    if isinstance(error, dict):
        print(JOIN_REFUSED.format(host=host, message=error.get("message")), file=err)
        return EXITS["refused"]
    result = said.get("result") if isinstance(said, dict) else None
    device, line, link, code = (_field(result, name) for name in ("device", "host_key", "link", "code"))
    why = _joined_out_of_form(result, host, device, line, link)
    if why:
        print(JOIN_OUT.format(host=host, why=why), file=err)
        return EXITS["failed"]
    record = {"format": state.FORMAT, "controller": controller, "address": host, "device": device}
    made: list[Path] = []
    try:
        os.makedirs(where.parent, mode=0o700, exist_ok=True)
        os.mkdir(where, 0o700)
        made.append(where)
        for name, data in (
            (state.FILE, json.dumps(record).encode()),
            (state.KEY, private),
            (state.KNOWN_HOSTS, f"{controller} {line}\n".encode()),
        ):
            _write(where / name, data)
            made.append(where / name)
    except OSError as failed:
        _removed(made)
        path = failed.filename or where
        print(JOIN_UNWRITABLE.format(path=path, why=failed.strerror or failed, host=host, device=device), file=err)
        return EXITS["failed"]
    print(JOINED.format(device=device, controller=controller, folder=where, code=code, link=link), file=out)
    if isinstance(result, dict) and result.get("written") is False:
        print(JOINED_UNWRITTEN.format(device=device), file=out)
    return EXITS["done"]


def _joined_out_of_form(result: object, host: str, device: str, line: str, link: str) -> str:
    if not isinstance(result, dict) or result.get("kind") != "computer":
        return "not a computer's enrolment"
    if not NAME.fullmatch(device):
        return f"the device {device!r}"
    if not HOST_KEY.fullmatch(line):
        return "its host key"
    if re.fullmatch(rf"https://{re.escape(host)}/enrol#[A-Za-z0-9_-]{{22}}", link) is None:
        return "its passkey's link"
    return ""


class _Unsent(Exception):
    """The link could not be sent: nothing was spent."""


class _Unanswered(Exception):
    """The link was sent and no answer came: what the controller did is not known."""


def _posted(host: str, path: str, body: Mapping[str, object]) -> tuple[int, object]:
    """body posted as JSON to the page of host at path as its own module posts, verified by the vendors' context: the
    status and the JSON answered, None where it is not JSON; _Unsent or _Unanswered where it failed."""
    from claude_vm.vendors import transport as https
    from claude_vm.vendors import trust

    try:
        client = https.Transport(f"https://{host}", context=trust.context(), user_agent="agent-warehouse")
    except (ValueError, OSError) as failed:
        raise _Unsent(str(failed)) from None
    origin = {"origin": f"https://{host}", "sec-fetch-site": "same-origin"}
    try:
        with client:
            answer = client.request("POST", path, headers=origin, json=dict(body))
    except https.Unknown as unknown:
        raise _Unanswered(str(unknown)) from None
    except https.TransportError as failed:
        raise _Unsent(str(failed)) from None
    try:
        return answer.status, json.loads(answer.body)
    except ValueError:
        return answer.status, None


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
