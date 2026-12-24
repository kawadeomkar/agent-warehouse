"""aw host at a controller's client (§16.11): the fleet's hosts as the controller reads them, by name, with how a run
reaches one; a name made current, --remove and --json (with --for or --host) refused with what each is at a
controller, nothing asked."""

from __future__ import annotations

import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import IO, Final

from claude_vm.control.client import remote, state, transport
from claude_vm.control.service import lists
from claude_vm.schema import patterns, printer
from claude_vm.schema.words import EXITS, Line

HOST: Final = lists.HOST
CURRENT: Final = (
    "error: {command}: this computer keeps no current host at a client of the controller {controller}, which runs each"
    " command on the host its --host names, or on the fleet's one host: nothing was asked of it"
)
REMOVE: Final = (
    "error: {command}: the fleet's hosts are the controller {controller}'s, and none is removed from a client: nothing"
    " was asked of it"
)
DOCUMENT: Final = (
    "error: {command}: the hosts' document is a computer's, read from its own files, and which host a run reaches is"
    " said by the controller {controller} when the run is asked; {hosts} lists its hosts: nothing was asked of it"
)
LISTED: Final = (
    "The controller {controller} reads these hosts: --host <name> on a command reaches one, and a command that names"
    " none reaches the fleet's one host."
)
NONE: Final = "No host yet on the controller {controller}."
UNREAD: Final = "error: the controller {controller} answered {command} in a form this aw does not read"

Connect = Callable[[state.Controller, Path], transport.Session]


def asked(
    controller: state.Controller,
    control_dir: Path,
    values: Mapping[str, object],
    *,
    connect: Connect | None = None,
    out: IO[str] | None = None,
    err: IO[str] | None = None,
) -> int:
    """aw host with values at a client of controller: its exit status, each line said on out or err."""
    out, err = out or sys.stdout, err or sys.stderr
    given = {name: value for name, value in values.items() if value not in (None, False, "", [], ())}
    command = Line(HOST, dict(given), host_flag="")
    named = {"controller": controller.controller, "command": command}
    for refused, sentence in (("remove", REMOVE), ("name", CURRENT)):
        if refused in given:
            print(printer.said(sentence, {**named, "hosts": Line(HOST, host_flag="")}), file=err)
            return EXITS["refused"]
    if given:
        print(printer.said(DOCUMENT, {**named, "hosts": Line(HOST, host_flag="")}), file=err)
        return EXITS["refused"]
    try:
        session = (connect or transport.connect)(controller, control_dir)
    except (KeyboardInterrupt, transport.Skewed, transport.Lost) as cause:
        return remote._unasked(cause, command, controller, err)
    try:
        answer = session.call(HOST, {})
    except KeyboardInterrupt:
        session.end()
        print(printer.said(remote.UNASKED, {"command": command}), file=err)
        return EXITS["cancelled"]
    except transport.Answered as answered:
        session.close()
        print(remote.refusal(answered, command, controller, session), file=err)
        return EXITS["refused"]
    except transport.Lost as lost:
        session.end()
        print(remote._unreached(controller, lost), file=err)
        return EXITS["failed"]
    session.close()
    hosts = answer.get("hosts") if isinstance(answer, dict) else None
    if not isinstance(hosts, list) or not all(isinstance(each, str) for each in hosts):
        print(printer.said(UNREAD, named), file=err)
        return EXITS["failed"]
    shown = [each for each in hosts if patterns.full("current_host", each)]
    if not shown:
        print(printer.said(NONE, named), file=out)
        return EXITS["done"]
    print("HOST", *shown, "", printer.said(LISTED, named), sep="\n", file=out)
    return EXITS["done"]
