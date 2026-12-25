"""A fleet's mode in this computer's record: the pool's mark copied into fleet.json by the commands that change the
mode, and the one line a read says where the record is behind the mark (docs/architecture/engine/9-fleet.md §16.9).

Pure: each caller reads the pool's comment and writes fleet.json through record.py's writer. Standard library only,
with mark.py, record.py and the printer; nothing of claude_vm.engine, so that status may call `behind`."""

from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING

from claude_vm.fleet import mark as marks
from claude_vm.fleet import record as records
from claude_vm.schema.printer import said
from claude_vm.schema.words import Line

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence

ANOTHER = (
    "error: the pool's mark names the fleet {mark}, where this computer's record ({file}) is the fleet {record}'s:"
    " nothing is copied into it, since a fleet's ID never changes"
)
HANDING = (
    "error: the pool's mark names the control VM {mark}, where this computer's record ({file}) is handing the fleet"
    " over to the control VM {handing}: nothing is copied into it, since a hand-over goes to one control VM"
)
RETIRING = (
    "error: the pool's mark names the control VM {mark}, where this computer's record ({file}) is retiring the control"
    " VM {retiring}: nothing is copied into it, since a retire writes the record before the mark; control --retire run"
    " again at this computer finishes the retire"
)
NEWER = (
    "error: copying the pool's mark (controller={controller}) needs {file} at format {needs}, where this program writes"
    " format {writes} at most: nothing is copied, and the control VM's add-on records it"
)
# §16.9
HEAD = "this computer's record of the fleet ({file}) names {held}, where the pool's mark names {marked}: the record is"
# §16.9
IMPORT = "bring in a current export of the fleet over this record with the add-on's import"
WAY = f", or {IMPORT}"
ELSEWHERE = f"where the control VM was retired at another computer, {IMPORT}"
RETIRED_COPY = (
    "error: the pool's mark names the control VM {mark}, which this computer's record ({file}) keeps as retired:"
    " nothing is copied into it; where its retire stopped before the mark, control --retire run again at this computer"
    " finishes it, and where it finished, the mark was set back by hand and is to name none again"
)
NAMED = (
    "error: the pool's mark names no control VM, where this computer's record ({file}) names the control VM {record}:"
    " nothing is copied over it, since a hand-over names the mark before the record and a retire the record before"
    f" the mark; {ELSEWHERE}"
)
BEHIND = {
    "added": HEAD + " behind the pool; where adding that control VM stopped half way, add it again" + WAY,
    "retired": HEAD + f" behind the pool, which no copy brings over a record naming a control VM; {ELSEWHERE}",
    "changed": HEAD + " behind the pool; where the change of control VM stopped half way, make it again" + WAY,
    "retiring": HEAD + " ahead of the pool, whose mark is behind it: the retire of that control VM stopped between the"
    " two, and control --retire run again at this computer finishes it",
    "retired_mark": HEAD + " ahead of the pool, whose mark names a control VM it keeps as retired: where that retire"
    " stopped before the mark, control --retire run again at this computer finishes it; where it finished, the mark was"
    " set back by hand and is to name none again",
}

# §16.11
LEFT = (
    "this computer's retire of the control VM {controller} has still to finish {names}: control --retire run again at"
    " this computer finishes it"
)
# §16.11
JOINED = "joined"
# §16.11
MINE = "joined_listed"
RETIRE = Line("control", {"retire": True}, host_flag="")
# §16.11
JOINED_WAY = (
    "{name} is listed by the controller's machines.yml alone, not by yours: list it in machines.yml here, copying its"
    " entry from machines.yml in the fleet's folder at the computer that adopted it, and run {retire} again, and it is"
    " yours from then on; taking it out of machines.yml then takes it off the retire's list, a line of the retired"
    " controller's key it may still hold left there."
)


class Refused(ValueError):
    """The mark cannot be copied into the record: another fleet's, another control VM than its hand-over's (both
    named), a mark naming a control VM over a record retiring one (RETIRING), a mark of none over a record naming a
    control VM (NAMED), or above FORMAT. Nothing is written."""


def _checked(record: records.FleetRecord, mark: marks.Mark) -> None:
    if not isinstance(record, records.FleetRecord):
        raise TypeError(f"a fleet's record is a FleetRecord, not a {type(record).__name__}")
    if not isinstance(mark, marks.Mark):
        raise TypeError(f"a pool's mark is a Mark, not a {type(mark).__name__}")


def copy_mark(record: records.FleetRecord, mark: marks.Mark) -> records.FleetRecord:
    """record with the mark's controller and its hand-over kept (none once it names that control VM with no machine
    left): record itself where it names it already; at CONTROLLED where the mark names a control VM. Refused, naming
    both, where the mark is another fleet's, names none over a record naming a control VM (NAMED), names one over a
    record retiring one (RETIRING), or another control VM than the hand-over's (HANDING), and where the copy's format is
    above record.FORMAT (NEWER)."""
    _checked(record, mark)
    if mark.fleet != record.fleet:
        raise Refused(ANOTHER.format(mark=mark.fleet, record=record.fleet, file=records.FILE))
    if mark.controller == record.controller:
        return record
    retire = record.retiring
    if retire is not None and mark.controller != marks.NONE:
        raise Refused(RETIRING.format(mark=mark.controller, file=records.FILE, retiring=retire.controller))
    if marks.retires(record, mark.controller):
        raise Refused(RETIRED_COPY.format(mark=mark.controller, file=records.FILE))
    if mark.controller == marks.NONE:
        raise Refused(NAMED.format(file=records.FILE, record=record.controller))
    handing = record.handing_over
    if handing is not None and mark.controller != handing.controller:
        filled = {"mark": mark.controller, "file": records.FILE, "handing": handing.controller}
        raise Refused(HANDING.format_map(filled))
    form = max(record.format, records.CONTROLLED)
    if form > records.FORMAT:
        filled = {"controller": mark.controller, "file": records.FILE, "needs": form, "writes": records.FORMAT}
        raise Refused(NEWER.format_map(filled))
    finished = handing is not None and mark.controller == handing.controller and not handing.machines
    kept = None if finished else handing
    return dataclasses.replace(record, format=form, controller=mark.controller, handing_over=kept)


def behind(record: records.FleetRecord, mark: marks.Mark | None) -> str | None:
    """The one line of BEHIND where the mark is this fleet's and names another controller than record does, naming
    both and, in words, the add-on's ways to bring the record up, or the mark's where record's retire retires it; None
    where they agree, or where there is no mark or it is another fleet's, which mark.may_change says."""
    if mark is None:
        return None
    _checked(record, mark)
    if mark.fleet != record.fleet or mark.controller == record.controller:
        return None
    if marks.retires(record, mark.controller):
        case = "retired_mark" if marks.kept_retired(record, mark.controller) else "retiring"
        held, marked = "no control VM", f"the control VM {mark.controller}"
    elif record.controller == marks.NONE:
        case, held, marked = "added", "no control VM", f"the control VM {mark.controller}"
    elif mark.controller == marks.NONE:
        case, held, marked = "retired", f"the control VM {record.controller}", "none"
    else:
        case, held, marked = "changed", f"the control VM {record.controller}", f"the control VM {mark.controller}"
    return BEHIND[case].format_map({"file": records.FILE, "held": held, "marked": marked})


def left(record: records.FleetRecord, among: Collection[str] | None = None) -> str | None:
    """LEFT where record's retire has machines still to finish (card L25), naming the controller and each, or each of
    among alone (one host's VMs, so that no line is said twice across hosts); None where none is left to name."""
    if not isinstance(record, records.FleetRecord):
        raise TypeError(f"a fleet's record is a FleetRecord, not a {type(record).__name__}")
    retire = record.retiring
    held = None if among is None else {name.casefold() for name in among}
    listed: tuple[str, ...] = () if retire is None else retire.machines
    names = [one for one in listed if held is None or one.casefold() in held]
    if retire is None or not names:
        return None
    return LEFT.format(controller=retire.controller, names=", ".join(names))


def way_off(name: str) -> str:
    """The way off the retire's list of name, a machine the controller's machines.yml alone lists (JOINED_WAY, review
    746's H2)."""
    return said(JOINED_WAY, {"retire": RETIRE, "name": name})


def joined(record: records.FleetRecord, exported: Sequence[str], held: Collection[str]) -> list[str]:
    """The way off (way_off) of each of exported, the machines the export's machines.yml lists (JOINED), on record's
    retire's list that held, this computer's machines.yml's and its own since (MINE), does not name, each in any case,
    in exported's order: none outside a retire (card L98b)."""
    if not isinstance(record, records.FleetRecord):
        raise TypeError(f"a fleet's record is a FleetRecord, not a {type(record).__name__}")
    retire = record.retiring
    listed = set() if retire is None else {one.casefold() for one in retire.machines}
    own = {one.casefold() for one in held}
    return [way_off(one) for one in exported if one.casefold() in listed and one.casefold() not in own]
