"""aw release where the fleet's record names a controller (card L44, §16.11): the person's computer runs J13's steps
itself, engine/release.py's run under the machine's run lock; once the machine is released it is taken off the
record's hand-over and retire lists (off), and the controller told by machine.released, naming it and its identity
(tell). Either not done is said with the line that does it again, and never undoes the release."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from claude_vm.control.client import state, transport
from claude_vm.control.service import controls
from claude_vm.schema.printer import said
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

Connect = Callable[[state.Controller, Path], transport.Session]


def run(given: Any, **values: object) -> int:
    """release's handler (words.py's row): engine/release.py's run, at a computer and at a client alike, told after."""
    from claude_vm.engine import release

    return release.run(given, told=told, **values)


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
    done, sentence = await asyncio.to_thread(tell, host.home, host.fleet, name, host.environ, again)
    identity = runner.listed_identity(name)
    if unlisted:
        report.say(ctx, identity, release.MATTER, unlisted, str(again))
    report.say(ctx, identity, release.MATTER, sentence, "" if done and not unlisted else str(again))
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
