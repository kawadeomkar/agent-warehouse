"""aw release where the fleet's record names a controller (card L44, §16.11): the person's computer runs J13's steps
itself, engine/release.py's run under the machine's run lock; once the machine is released it is taken off the
record's hand-over and retire lists (off), and the controller told by machine.released, naming it and its identity
(tell). Either not done is said with the line that does it again, and never undoes the release; --tell tells alone."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from claude_vm.control.client import state, transport
from claude_vm.schema.printer import line, said
from claude_vm.schema.words import EXITS, Line
from claude_vm.text import one_line

if TYPE_CHECKING:
    from claude_vm.fleet.opened import Host
    from claude_vm.fleet.paths import Home
    from claude_vm.fleet.record import FleetRecord
    from claude_vm.runs.attached import Context

TOLD: Final = "The controller {controller} recorded {name}'s release."
UNTOLD: Final = "{name} is released, but the controller {controller} was not told ({why}): {line} tells it again."
UNLISTED: Final = "{name} is released, but {file} still lists it ({why}): {line} takes it off again."
UNREAD: Final = "it answered in a form this aw does not read"
UNNAMED: Final = "{line} tells a controller of a release made here, and this fleet's record names no controller"
HELD: Final = "{file} still lists {name} {where}, so it was not released here: {line} releases it"
UNASKED: Final = "--tell reaches no machine and asks nothing, so it takes no --confirm"

Connect = Callable[[state.Controller, Path], transport.Session]


def run(given: Any, **values: object) -> int:
    """release's handler (words.py's row): engine/release.py's run, at a computer and at a client alike, told after;
    with --tell, told_alone."""
    from claude_vm.engine import release

    if values.get("tell") is True:
        return told_alone(str(values.get("name") or ""), bool(values.get("confirm")))
    return release.run(given, told=told, **values)


def told_alone(name: str, confirmed: bool) -> int:
    """aw release <name> --tell: the controller told of name's release (tell), never reaching the machine nor reading
    machines.yml, where this computer's record names a controller and holds name released (on neither its hand-over
    nor its retire list); else refused. The exit status: 0 told, 1 refused, 2 not told."""
    import os
    import sys

    from claude_vm.engine import release
    from claude_vm.fleet import paths
    from claude_vm.fleet import record as records
    from claude_vm.ssh import runner

    environ, retold = dict(os.environ), _retold(name)
    try:
        if confirmed:
            raise ValueError(UNASKED)
        runner.listed_identity(name)
        home = paths.home(release.PROGRAM_ROOT, environ)
        found = records.read(home)
    except ValueError as refusal:
        return _refused(str(refusal))
    held = _held(home, found, name)
    if held or found is None or found.controller == records.NONE:
        return _refused(held or said(UNNAMED, {"line": retold}))
    done, sentence = tell(home, found, name, environ, retold)
    print(sentence, file=sys.stdout if done else sys.stderr)
    return EXITS["done"] if done else EXITS["failed"]


def _held(home: Home, found: FleetRecord | None, name: str) -> str:
    """Why found still holds name unreleased, on its hand-over or its retire's list, said; "" where on neither."""
    from claude_vm.fleet import record as records

    over, retire = (None, None) if found is None else (found.handing_over, found.retiring)
    lists = {
        "on its hand-over list": () if over is None else over.machines,
        "on its retire's list": () if retire is None else retire.machines,
    }
    for where, names in lists.items():
        if any(each.casefold() == name.casefold() for each in names):
            again = Line("release", {"name": name}, host_flag="")
            return said(HELD, {"file": records.path(home), "name": name, "where": where, "line": again})
    return ""


def _refused(sentence: str) -> int:
    import sys

    print(f"error: {one_line(sentence, None).removeprefix('error: ')}", file=sys.stderr)
    return EXITS["refused"]


def _retold(name: str) -> Line:
    return Line("release", {"name": name, "tell": True}, host_flag="")


def _typed(again: Line) -> str:
    return line(again.verb, dict(again.values), refused=False, host_flag=again.host_flag)


async def told(ctx: Context, host: Host, name: str) -> int:
    """After name's release by ctx's run: nothing where host's record names no controller; else off and tell, each
    said: the run's exit status, failed where either was not done."""
    import asyncio

    from claude_vm.engine import release, report
    from claude_vm.fleet import record
    from claude_vm.ssh import runner

    if host.fleet.controller == record.NONE:
        return EXITS["done"]
    again = Line("release", {"name": name}, host_flag="")
    unlisted = await asyncio.to_thread(off, host.home, name, again)
    done, sentence = await asyncio.to_thread(tell, host.home, host.fleet, name, host.environ, _retold(name))
    identity = runner.listed_identity(name)
    if unlisted:
        report.say(ctx, identity, release.MATTER, unlisted, _typed(again))
    report.say(ctx, identity, release.MATTER, sentence, "" if done else _typed(_retold(name)))
    return EXITS["done"] if done and not unlisted else EXITS["failed"]


def off(home: Home, name: str, again: Line) -> str:
    """name taken off the record's hand-over list (a hand-over left with none dropped, as bootstrap._off drops it) and
    its retire's (Retiring.finished), where it stands on either: "" once it stands on neither, else why not, said."""
    from dataclasses import replace

    from claude_vm.fleet import record as records

    try:
        found = records.read(home)
        if found is None:
            return ""
        over, retire = found.handing_over, found.retiring
        if over is not None:
            left = tuple(each for each in over.machines if each.casefold() != name.casefold())
            over = records.HandingOver(over.controller, left) if left else None
        retire = None if retire is None else retire.finished(name)
        if (over, retire) != (found.handing_over, found.retiring):
            records.write(home, replace(found, handing_over=over, retiring=retire))
    except (records.Refused, ValueError) as refusal:
        why = one_line(str(refusal), 400).removeprefix("error: ").rstrip(".")
        return said(UNLISTED, {"name": name, "file": records.path(home), "why": why, "line": again})
    return ""


def tell(
    home: Home,
    record: FleetRecord,
    name: str,
    environ: Mapping[str, str],
    again: Line,
    connect: Connect | None = None,
) -> tuple[bool, str]:
    """The controller record names told by machine.released that name, of this computer's device (an agents' server's
    run, its agent's: admission refuses it), was released: whether it answered so, and the sentence that says it."""
    from claude_vm.control.service import controls
    from claude_vm.fleet import paths
    from claude_vm.ssh import runner

    named: dict[str, object] = {"name": name, "controller": record.controller, "line": again}
    params = {"machine": name, "identity": runner.listed_identity(name)}
    why = ""
    try:
        controller = state.switch(home, record, environ.get(state.AGENT_DEVICE))
        assert controller is not None
        session = (connect or transport.connect)(controller, paths.control_dir(environ))
    except (state.Unenrolled, transport.Skewed, transport.Lost) as unreached:
        why = str(unreached)
    else:
        try:
            answer = session.call(controls.RELEASED, params)
        except transport.Answered as answered:
            why = f"{answered.code}: {answered.message}"
        except transport.Lost as lost:
            session.end()
            why = str(lost)
        else:
            why = "" if answer == {**params, "released": True} else UNREAD
        finally:
            session.close()
    if why:
        return False, said(UNTOLD, {**named, "why": one_line(why, 400).removeprefix("error: ").rstrip(".")})
    return True, said(TOLD, named)
