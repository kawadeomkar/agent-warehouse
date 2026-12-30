"""aw vault at a controller's client (§16.11): the closed list, each secret set or not, as the controller's vault
answers it, with no name why no editor opens; vault <name> one of the fleet's, typed hidden or read from --file, its
entry's approval waited for, then handed to the key holder's secret.put on the bridge's input channel, never said back;
--remove <name> of a secret the key holder lets go asks secret.remove and waits for its approval; a host's token, any
other --remove and --rotate refused with what each is at a controller, nothing asked."""

from __future__ import annotations

import sys
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import IO, Final

from claude_vm.control.client import control, remote, state, transport
from claude_vm.control.service import lists
from claude_vm.fleet import secrets
from claude_vm.schema import patterns, printer
from claude_vm.schema.words import EXITS, PLACEHOLDER, Line

VAULT: Final = lists.VAULT
PUT: Final = "secret.put"
UNLOCK: Final = Line("control", {control.WORD: control.UNLOCK}, host_flag="")
ASK: Final = "{secret}, typed hidden, then Enter: "
NO_EDITOR: Final = (
    "No editor opens here: the fleet's secrets are the controller {controller}'s key holder's, which says none back."
    " {put} puts one, typed hidden."
)
SECRET_NAMED: Final = (
    "error: what was given as the secret's name has the shape of a secret's value, which is not printed, but your"
    " shell's history may keep it: nothing was asked of the controller {controller}"
)
EACH_HOST: Final = (
    "error: {name} is each host's own, and a host's token is renewed at a computer, with {init}: nothing was asked of"
    " the controller {controller}"
)
REMOVE: Final = (
    "error: {command}: the controller {controller}'s key holder takes out only {removable}, and puts any other secret"
    " over the one it keeps, so nothing was asked of it"
)
REMOVED: Final = "Removed {secret} from the vault of the controller {controller}."
ROTATE: Final = (
    "error: {command}: the controller {controller}'s store is sealed by its key holder's slots, never by a key of this"
    " computer's, so nothing was asked of it"
)
NO_VALUE: Final = (
    "error: {put} reads the value hidden at a terminal, and none is here: give it in a file, {from_file}; nothing was"
    " sent"
)
EMPTY: Final = "error: nothing was typed, and a secret is never empty: nothing was sent"
NOT_TEXT: Final = "error: what was typed is not UTF-8 text: nothing was sent"
NOT_OF_ITS_KIND: Final = "error: that value of {name} is not {kind}: nothing was sent"
NO_SUCH_HOST: Final = "error: the controller {controller} keeps no host {host}: {hosts} lists them"
NO_HOST_READ: Final = (
    "error: " + lists.NO_FLEET + ", and the vault of the controller {controller} keeps nothing for the host {host}"
)
SEALED: Final = (
    "error: the controller {controller} is locked: which secrets are set is said once it is unlocked, with {unlock}"
)
PUT_DONE: Final = "Put {secret} in the vault of the controller {controller}."
REFUSED: Final = "error: the controller {controller}'s key holder refused {secret}: {message}"
SENT_LOST: Final = (
    "error: the connection to the controller {controller} ended after {secret} was sent ({why}): whether it was put"
    " is not known here: {list} says whether it is set, never which value it keeps, so put it again to be sure"
)
SENT_STOPPED: Final = (
    "Stopped after {secret} was sent: the controller {controller} may have put it. {list} says whether it is set,"
    " never which value it keeps, so put it again to be sure"
)
UNREAD: Final = "error: the controller {controller} answered {command} in a form this aw does not read"

Connect = Callable[[state.Controller, Path], transport.Session]
Read = Callable[[str], str | None]


def asked(
    controller: state.Controller,
    control_dir: Path,
    values: Mapping[str, object],
    *,
    connect: Connect | None = None,
    opened: Connect | None = None,
    read: Read | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    out: IO[str] | None = None,
    err: IO[str] | None = None,
) -> int:
    """aw vault with values at a client of controller: its exit status, each line said on out or err. read gives the
    value typed hidden after its prompt, None with no terminal; opened gives the input channel's session, connect the
    API's; sleep and clock pace the wait for a put's approval."""
    from claude_vm.control.service import settings

    out, err = out or sys.stdout, err or sys.stderr
    given = {name: value for name, value in values.items() if value not in (None, False, "")}
    name, host = given.get("name"), given.get("host")
    named = {"controller": controller.controller}
    if isinstance(name, str) and settings.secret([name]):
        print(printer.said(SECRET_NAMED, named), file=err)
        return EXITS["refused"]
    removing = given.get("remove") is True and given.get("rotate") is not True
    if removing and isinstance(name, str) and name in _removable() and host is None:
        return _removed(controller, control_dir, name, connect or transport.connect, (sleep, clock), out, err)
    for word, sentence in (("rotate", ROTATE), ("remove", REMOVE)):
        if given.get(word) is True:
            command = Line(VAULT, {**({"name": name} if isinstance(name, str) else {}), word: True}, host_flag="")
            removable = ", ".join(sorted(_removable()))
            print(printer.said(sentence, {**named, "command": command, "removable": removable}), file=err)
            return EXITS["refused"]
    if isinstance(name, str):
        sessions, reading = (connect or transport.connect, opened or control._input), read or control._hidden
        return _put(controller, control_dir, name, host, given.get("file"), sessions, reading, (sleep, clock), out, err)
    return _listed(controller, control_dir, host, given.get("list") is True, connect or transport.connect, out, err)


def _put(
    controller: state.Controller,
    control_dir: Path,
    name: str,
    host: object,
    file: object,
    sessions: tuple[Connect, Connect],
    read: Read,
    paced: tuple[Callable[[float], None], Callable[[], float]],
    out: IO[str],
    err: IO[str],
) -> int:
    from secrets import token_hex

    from claude_vm.control.service import credentials
    from claude_vm.fleet import vault_verb, vaultkey

    named = {"controller": controller.controller, "name": name}
    each = secrets.row(name)
    try:
        if each is None or each.scope == "global":
            secrets.entry(name, host=host if isinstance(host, str) else None)
    except secrets.Refused as refused:
        print(f"{refused}: nothing was asked of the controller {controller.controller}", file=err)
        return EXITS["refused"]
    assert each is not None
    if each.scope == "host":
        init = Line("init", {"host": host if isinstance(host, str) else PLACEHOLDER}, host_flag="")
        print(printer.said(EACH_HOST, {**named, "init": init}), file=err)
        return EXITS["refused"]
    try:
        vaultkey.undumpable()
    except vaultkey.Failed as failed:
        print(failed, file=err)
        return EXITS["refused"]
    secret = {**named, "secret": each.name, "list": Line(VAULT, {"list": True}, host_flag="")}
    try:
        value = vault_verb._from_file(file) if isinstance(file, str) else read(printer.said(ASK, secret))
    except vault_verb._Refused as refused:
        print(refused, file=err)
        return EXITS["refused"]
    except UnicodeDecodeError:
        print(NOT_TEXT, file=err)
        return EXITS["refused"]
    except KeyboardInterrupt:
        print(printer.said(remote.UNASKED, {"command": Line(VAULT, {"name": name}, host_flag="")}), file=err)
        return EXITS["cancelled"]
    if value is None:
        put = Line(VAULT, {"name": each.name}, host_flag="")
        from_file = Line(VAULT, {"name": each.name, "file": PLACEHOLDER}, host_flag="")
        print(printer.said(NO_VALUE, {"put": put, "from_file": from_file}), file=err)
        return EXITS["refused"]
    if not value:
        print(EMPTY, file=err)
        return EXITS["refused"]
    if not secrets.held(each, value):
        print(printer.said(NOT_OF_ITS_KIND, {**named, "kind": secrets.KINDS[each.kind].said}), file=err)
        return EXITS["refused"]
    acting = control._Acting(controller, control_dir, sessions[0], *paced, err)
    try:
        control.acted(acting, credentials.REPLACE, {credentials.NAME: each.name, control.REQUEST_ID: token_hex(16)})
    except control.Ended as ended:
        return ended.status
    finally:
        acting.close()
    return _sent(controller, control_dir, sessions[1], each.name, value, secret, out, err)


def _removable() -> frozenset[str]:
    from claude_vm.control.keys.service import REMOVABLE

    return REMOVABLE


def _removed(
    controller: state.Controller,
    control_dir: Path,
    name: str,
    connect: Connect,
    paced: tuple[Callable[[float], None], Callable[[], float]],
    out: IO[str],
    err: IO[str],
) -> int:
    """name, one the key holder lets go, taken out by secret.remove once a person's passkey approved it: a name alone
    is sent, never a value."""
    from secrets import token_hex

    from claude_vm.control.service import credentials

    acting = control._Acting(controller, control_dir, connect, *paced, err)
    try:
        answer = control.acted(acting, credentials.REMOVE, {credentials.NAME: name, control.REQUEST_ID: token_hex(16)})
    except control.Ended as ended:
        return ended.status
    finally:
        acting.close()
    if answer is None:
        print(control.ANSWER_LOST.format(act=credentials.REMOVE, controller=controller.controller), file=err)
        return EXITS["failed"]
    print(printer.said(REMOVED, {"secret": name, "controller": controller.controller}), file=out)
    return EXITS["done"]


def _sent(
    controller: state.Controller,
    control_dir: Path,
    opened: Connect,
    entry: str,
    value: str,
    secret: Mapping[str, object],
    out: IO[str],
    err: IO[str],
) -> int:
    """value put under entry by the key holder, on the input channel's session opened gives."""
    from claude_vm.text import one_line

    try:
        session = opened(controller, control_dir)
    except KeyboardInterrupt:
        print(printer.said(remote.UNASKED, {"command": Line(VAULT, {"name": entry}, host_flag="")}), file=err)
        return EXITS["cancelled"]
    except transport.Lost as lost:
        print(remote._unreached(controller, lost), file=err)
        return EXITS["refused"]
    try:
        session.call(PUT, {"name": entry, "value": value})
    except transport.Answered as answered:
        session.close()
        print(printer.said(REFUSED, {**secret, "message": one_line(answered.message, 400)}), file=err)
        return EXITS["refused"]
    except transport.Lost as lost:
        session.end()
        print(printer.said(SENT_LOST, {**secret, "why": lost.why}), file=err)
        return EXITS["failed"]
    except KeyboardInterrupt:
        session.end()
        print(printer.said(SENT_STOPPED, secret), file=err)
        return EXITS["cancelled"]
    session.close()
    print(printer.said(PUT_DONE, secret), file=out)
    return EXITS["done"]


def _listed(
    controller: state.Controller,
    control_dir: Path,
    host: object,
    listing: bool,
    connect: Connect,
    out: IO[str],
    err: IO[str],
) -> int:
    """The closed list, the fleet's secrets and each host's own, or with host that host's alone, set or not set."""
    command = Line(VAULT, {"list": True, **({"host": host} if isinstance(host, str) else {})}, host_flag="")
    named = {"controller": controller.controller, "command": command}
    answer = _asked(controller, control_dir, command, connect, err)
    if isinstance(answer, int):
        return answer
    kept, hosts = answer
    if isinstance(host, str) and host not in (hosts or ()) and not any(owner == host for _, owner in kept):
        sentence = NO_SUCH_HOST if hosts is not None else NO_HOST_READ
        print(printer.said(sentence, {**named, "host": host, "hosts": Line("host", host_flag="")}), file=err)
        return EXITS["refused"]
    lines: list[tuple[str, str]] = []
    for each in secrets.ROWS:
        if each.scope == "global" and not isinstance(host, str):
            lines.append((each.name, "set" if (each.name, None) in kept else "not set"))
        elif each.scope == "host":
            owners = [host] if isinstance(host, str) else _owners(each.name, kept, hosts or [])
            lines += [(each.name, _state(each.name, owner, kept)) for owner in owners]
            if hosts is None and not isinstance(host, str):
                lines.append((each.name, f"not known{' for any other host' if owners else ''}: {lists.NO_FLEET}"))
            elif not owners:
                lines.append((each.name, "not set: the controller has no host yet"))
    widest = max(len(name) for name, _ in lines)
    for name, said in lines:
        print(f"{name.ljust(widest)}  {said}", file=out)
    if not listing:
        put = Line(VAULT, {"name": PLACEHOLDER}, host_flag="")
        print(printer.said(NO_EDITOR, {**named, "put": put}), file=out)
    return EXITS["done"]


def _owners(name: str, kept: frozenset[tuple[str, str | None]], hosts: list[str]) -> list[str]:
    """Each host the controller reads, and each a kept entry of name belongs to, in order."""
    return sorted({*hosts, *(owner for each, owner in kept if each == name and owner is not None)})


def _state(name: str, owner: str, kept: frozenset[tuple[str, str | None]]) -> str:
    return f"{'set' if (name, owner) in kept else 'not set'} for the host {owner}"


def _asked(
    controller: state.Controller, control_dir: Path, command: Line, connect: Connect, err: IO[str]
) -> tuple[frozenset[tuple[str, str | None]], list[str] | None] | int:
    """The entries the controller's vault keeps, each its name and owner, and its hosts (None while it reads none), each
    read as the closed list and a host's name take it; or the exit status asking it ended with, said on err."""
    try:
        session = connect(controller, control_dir)
    except (KeyboardInterrupt, transport.Skewed, transport.Lost) as cause:
        return remote._unasked(cause, command, controller, err)
    try:
        answer = session.call(VAULT, {})
    except KeyboardInterrupt:
        session.end()
        print(printer.said(remote.UNASKED, {"command": command}), file=err)
        return EXITS["cancelled"]
    except transport.Answered as answered:
        session.close()
        if answered.code == lists.SEALED:
            print(printer.said(SEALED, {"controller": controller.controller, "unlock": UNLOCK}), file=err)
        else:
            print(remote.refusal(answered, command, controller, session), file=err)
        return EXITS["refused"]
    except transport.Lost as lost:
        session.end()
        print(remote._unreached(controller, lost), file=err)
        return EXITS["failed"]
    session.close()
    entries = answer.get("secrets") if isinstance(answer, dict) else None
    hosts = answer.get("hosts") if isinstance(answer, dict) else None
    if not isinstance(entries, list) or not (hosts is None or isinstance(hosts, list)):
        print(printer.said(UNREAD, {"controller": controller.controller, "command": command}), file=err)
        return EXITS["failed"]
    kept = frozenset(
        (row.name, owner)
        for row, owner in (secrets.parsed(entry) for entry in entries if isinstance(entry, str) and lists.listed(entry))
    )
    if hosts is None:
        return kept, None
    return kept, [each for each in hosts if isinstance(each, str) and patterns.full("current_host", each)]
