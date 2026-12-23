"""aw settings at a controller's client (§16.11): a read shows the fleet's settings as the controller keeps them, with
this computer's own (client.yml's) beside them; --value and --reset change a fleet-wide one on the controller through
settings.set, waiting for its approval where the list names one (an agents' server's run says it and waits on none),
and one of this computer's own here, as at a computer; --json says a change as the base's write does."""

from __future__ import annotations

import contextlib
import dataclasses
import json
import secrets
import sys
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import IO, Any, Final, override

from claude_vm.control.client import control, remote, state, transport
from claude_vm.fleet import overrides, paths, registry, settings_verb
from claude_vm.schema import printer
from claude_vm.schema.words import EXITS, PLACEHOLDER, Line

SHOWN: Final = "settings"
SET: Final = "settings.set"
REQUEST_ID: Final = "request_id"
LAYER: Final = "layer"
LAYERLESS: Final = "the controller {controller} answers no layer of its jobs' settings: its release is an earlier one"
HOST: Final = (
    "error: {command}: the controller {controller} keeps the fleet's settings, one value for every host, and this"
    " computer keeps no host: --host is not taken here, so nothing was asked of it"
)
EDIT: Final = (
    "error: {command} opens this computer's files in an editor, and the fleet's settings are the controller"
    " {controller}'s: change each with {set}, so nothing was asked of it"
)
EACH_HOST: Final = (
    "error: {name} is each host's own, and the controller {controller} keeps the fleet's settings alone: nothing was"
    " asked of it"
)
UNTYPED: Final = "error: {why}: nothing was asked of the controller {controller}"
SECRET_SHAPED: Final = (
    "{name}'s value has the shape of a secret the vault holds (a GitHub token, a Tailscale key, an Anthropic key or an"
    " age key), which no setting keeps; it was not printed, but your shell's history may keep it"
)
EACH_HOST_SAID: Final = "each host's own, which the controller {controller} keeps no value of"
STALE_SAID: Final = "{where}; the last job of {kinds} ran with another value"
NOW: Final = "{name} is now {value}, on the controller {controller}."
RESET: Final = "{name} is at its default now, on the controller {controller}."
APPROVED: Final = " (approval {approval})"
UNREAD: Final = "error: the controller {controller} answered {command} in a form this aw does not read"
SECRETS: Final = (
    "the fleet's secrets are the controller's key holder's, which says none back, so whether each is set is not shown"
    " here"
)

Connect = Callable[[state.Controller, Path], transport.Session]


def asked(
    controller: state.Controller,
    control_dir: Path,
    values: Mapping[str, object],
    run: object,
    *,
    connect: Connect | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    out: IO[str] | None = None,
    err: IO[str] | None = None,
    browse: control.Browse | None = None,
) -> int:
    """aw settings with values at a client of controller: its exit status, each line said on out or err, an approval's
    page opened by browse."""
    out, err = out or sys.stdout, err or sys.stderr
    given = {name: value for name, value in values.items() if value not in (None, False)}
    name = given.get("name")
    command = Line(SHOWN, {"name": name} if isinstance(name, str) else {}, host_flag="")
    named = {"command": command, "controller": controller.controller}
    if given.get("host"):
        print(printer.said(HOST, named), file=err)
        return EXITS["refused"]
    if name == settings_verb.EDIT:
        set_line = Line(SHOWN, {"name": PLACEHOLDER, "value": PLACEHOLDER})
        print(printer.said(EDIT, {**named, "set": set_line}), file=err)
        return EXITS["refused"]
    if "value" in given or given.get("reset") is True:
        opened = connect or transport.connect
        return _changed(controller, control_dir, given, run, opened, sleep, clock, out, err, browse)
    if not name and given.get("all") is not True and given.get("changed") is not True:
        with contextlib.redirect_stdout(out):
            return settings_verb.usage(given.get("json") is True)
    held = _held(controller, control_dir, command, connect or transport.connect, err)
    if isinstance(held, int):
        return held
    return _shown(controller, *held, given, out, err)


def _held(
    controller: state.Controller, control_dir: Path, command: Line, connect: Connect, err: IO[str]
) -> tuple[Mapping[str, object], Mapping[str, list[str]]] | int:
    """The settings the controller keeps and its stale (service/settings.py's), or the exit status its asking ended
    with, said on err."""
    answer = _answered(controller, control_dir, command, connect, err, {})
    if not isinstance(answer, dict):
        return answer if isinstance(answer, int) else EXITS["failed"]
    from claude_vm.text import one_line

    stale = answer.get("stale")
    listed = stale.items() if isinstance(stale, dict) else ()
    held = {str(name): kinds for name, kinds in listed if isinstance(kinds, list)}
    return answer["settings"], {name: [one_line(kind, 64) for kind in kinds] for name, kinds in held.items()}


def layer_of(
    controller: state.Controller, control_dir: Path, command: Line, connect: Connect, err: IO[str], host: str
) -> Mapping[str, Any] | str | int:
    """The layer the controller's jobs against host read (service/settings.py's LAYER, card L82); why it gives none,
    an earlier release's that takes no LAYER among them; or the exit status its asking ended with, said on err."""
    answer = _answered(controller, control_dir, command, connect, err, {LAYER: host})
    if isinstance(answer, str | int):
        return answer
    found = answer.get(LAYER)
    if isinstance(found, str):
        return found
    return found if isinstance(found, dict) else LAYERLESS.format(controller=controller.controller)


def _answered(
    controller: state.Controller,
    control_dir: Path,
    command: Line,
    connect: Connect,
    err: IO[str],
    given: Mapping[str, object],
) -> dict[str, Any] | str | int:
    """The controller's answer to SHOWN asked with given, its settings a map; LAYERLESS where it does not take given;
    else the exit status its asking ended with, said on err."""
    try:
        session = connect(controller, control_dir)
    except (KeyboardInterrupt, transport.Skewed, transport.Lost) as cause:
        return remote._unasked(cause, command, controller, err)
    try:
        answer = session.call(SHOWN, dict(given))
    except KeyboardInterrupt:
        session.end()
        print(printer.said(remote.UNASKED, {"command": command}), file=err)
        return EXITS["cancelled"]
    except transport.Answered as answered:
        session.close()
        if given and answered.code == f"{SHOWN}:unknown":
            return LAYERLESS.format(controller=controller.controller)
        print(remote.refusal(answered, command, controller, session), file=err)
        return EXITS["refused"]
    except transport.Lost as lost:
        session.end()
        print(remote._unreached(controller, lost), file=err)
        return EXITS["failed"]
    session.close()
    if not isinstance(answer, dict) or not isinstance(answer.get("settings"), dict):
        print(printer.said(UNREAD, {"controller": controller.controller, "command": command}), file=err)
        return EXITS["failed"]
    return answer


def layered(home: paths.Home, host: str, given: Mapping[str, Any], environ: Mapping[str, str]) -> overrides.Layers:
    """host's layers for a client's repair (card L82): the fleet's and host's of given, the layer the controller's jobs
    read (layer_of's, read as control/layer.py's layers reads it), this computer's client.yml beside them. layer.Unread
    and overrides.Refused as those refuse."""
    from claude_vm.control import layer

    found = layer.layers(given, host, environ)
    return dataclasses.replace(found, client=overrides.read(home, None, environ=environ).client)


class Controlled(settings_verb.Read):
    """A read whose fleet-wide values are the controller's, this computer's own its client.yml's; no vault opened."""

    def __init__(
        self,
        home: paths.Home,
        environ: Mapping[str, str],
        held: Mapping[str, object],
        controller: str,
        stale: Mapping[str, list[str]] | None = None,
    ):
        named = Path(f"the controller {controller}")
        fleet = overrides.mapped(named, dict(held), overrides.FLEET, environ)
        client = overrides.read(home, None, environ=environ).client
        super().__init__(home, None, False, environ, overrides.Layers(fleet, None, client))
        self.where[overrides.FLEET] = str(named)
        self.controller = controller
        self.stale = {} if stale is None else stale

    @override
    def row(self, each: registry.Row) -> dict[str, Any]:
        """A row as the base's, a host's own said to be each host's at the controller, with no change of it here."""
        found = super().row(each)
        if each.home == overrides.HOST or (each.home == overrides.FLEET and each.scope == "host"):
            found |= {"set_in": printer.said(EACH_HOST_SAID, {"controller": self.controller}), "change": None}
        kinds = self.stale.get(each.name)
        if kinds:
            where = found.get("set_in")
            found |= {"stale": kinds, "set_in": STALE_SAID.format(where=where, kinds=", ".join(map(str, kinds)))}
        return found

    @override
    def open_vault(self) -> None:
        self.unread = SECRETS


def _shown(
    controller: state.Controller,
    held: Mapping[str, object],
    stale: Mapping[str, list[str]],
    given: Mapping[str, Any],
    out: IO[str],
    err: IO[str],
) -> int:
    """The base read's forms (settings_verb.show), the values Controlled's, a stale row said so."""

    def made(home: paths.Home, host: str | None, many: bool, environ: Mapping[str, str]) -> settings_verb.Read:
        return Controlled(home, environ, held, controller.controller, stale)

    taken = {key: given[key] for key in ("name", "all", "changed", "json") if key in given}
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        return settings_verb.show(None, made=made, **taken)


def _changed(
    controller: state.Controller,
    control_dir: Path,
    given: Mapping[str, Any],
    run: object,
    connect: Connect,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
    out: IO[str],
    err: IO[str],
    browse: control.Browse | None = None,
) -> int:
    """One setting changed: this computer's own by the base write here; a fleet-wide one by settings.set, typed here
    first as the controller types it again."""
    from claude_vm.control.service import settings as kept

    name = str(given.get("name") or "")
    named = {"controller": controller.controller, "name": name}
    row, why, _ = settings_verb.settable(name)
    if row is not None and row.home == overrides.CLIENT:
        return settings_verb.settings(run, **given)
    if row is None:
        print(printer.said(UNTYPED, {**named, "why": why}), file=err)
        return EXITS["refused"]
    if kept.row_of(name) is None:
        print(printer.said(EACH_HOST, named), file=err)
        return EXITS["refused"]
    params: dict[str, object] = {REQUEST_ID: secrets.token_hex(16), "name": name}
    value = given.get("value")
    if isinstance(value, str):
        try:
            kept.typed(row, value)
        except kept.Secret:
            print(printer.said(UNTYPED, {**named, "why": printer.said(SECRET_SHAPED, named)}), file=err)
            return EXITS["refused"]
        except overrides.Refused as refused:
            print(printer.said(UNTYPED, {**named, "why": str(refused).removeprefix("error: ")}), file=err)
            return EXITS["refused"]
        params["value"] = value
    else:
        params["reset"] = True
    waits = not remote.agents_device(controller)
    acting = control._Acting(controller, control_dir, connect, sleep, clock, err, browse, waits)
    try:
        answer = control.acted(acting, SET, params)
    except control.Ended as ended:
        return ended.status
    except control.Unwaited as unwaited:
        said = remote.awaits(unwaited.answered, Line(SHOWN, {"name": name}, host_flag=""), controller)
        if not said:
            return control._refused(unwaited.answered, {"controller": controller.controller}, err)
        print(said, file=err)
        return EXITS["refused"]
    finally:
        acting.close()
    if answer is None:
        print(control.ANSWER_LOST.format(act=SET, controller=controller.controller), file=err)
        return EXITS["failed"]
    if not isinstance(answer, dict) or not isinstance(answer.get("set"), bool):
        print(printer.said(UNREAD, {**named, "command": Line(SHOWN, {"name": name}, host_flag="")}), file=err)
        return EXITS["failed"]
    approval = answer.get("approval") if isinstance(answer.get("approval"), str) else None
    said = printer.said(NOW if answer["set"] else RESET, {**named, "value": settings_verb.shown(_row(answer))})
    said += APPROVED.format(approval=approval) if approval else ""
    if given.get("json") is True:
        result: dict[str, object] = {"asked": name, "name": name, "approval": approval, **named}
        key = "wrote" if answer["set"] else "reset"
        changed: dict[str, object] = {"value": answer.get("value")} if answer["set"] else {"removed": [name]}
        now = {"name": name, **_row(answer)}
        report = {key: {**result, **changed}, "now": now, "notes": [said]}
        print(json.dumps(report, indent=2, ensure_ascii=False), file=out)
        return EXITS["done"]
    print(said, file=out)
    return EXITS["done"]


def _row(answer: Mapping[str, object]) -> Mapping[str, object]:
    return {"kind": "value", "value": answer.get("value")}
