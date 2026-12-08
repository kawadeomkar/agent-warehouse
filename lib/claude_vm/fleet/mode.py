"""A fleet's mode in this computer's record: the pool's mark copied into fleet.json by the commands that change the
mode, and the one line a read says where the record is behind the mark (docs/architecture/engine.md §16.9).

Pure: each caller reads the pool's comment and writes fleet.json through record.py's writer. Standard library only,
with mark.py, record.py and the printer; nothing of claude_vm.engine, so that status may call `behind`."""

from __future__ import annotations

from claude_vm.fleet import mark as marks
from claude_vm.fleet import record as records
from claude_vm.schema.printer import said
from claude_vm.schema.words import PLACEHOLDER, Line

ANOTHER = (
    "error: the pool's mark names the fleet {mark}, where this computer's record ({file}) is the fleet {record}'s:"
    " nothing is copied into it, since a fleet's ID never changes"
)
# §16.9
HEAD = "this computer's record of the fleet ({file}) names {held}, where the pool's mark names {marked}: the record is"
BEHIND = {
    "added": HEAD + " behind the pool; bring it up with a current export of the fleet, {import_}, or, where adding"
    " that control VM stopped half way, by adding it again",
    "retired": HEAD + " behind the pool; bring it up with a current export of the fleet, {import_}, or, where retiring"
    " the control VM stopped half way, by retiring it again",
    "changed": HEAD + " behind the pool; bring it up with a current export of the fleet, {import_}, or, where the"
    " change of control VM stopped half way, by making it again",
}
IMPORT = Line("init", {"import_": PLACEHOLDER})


class Refused(ValueError):
    """The mark cannot be copied into the record: the sentence names both fleets' IDs, and nothing is written."""


def _checked(record: records.FleetRecord, mark: marks.Mark) -> None:
    if not isinstance(record, records.FleetRecord):
        raise TypeError(f"a fleet's record is a FleetRecord, not a {type(record).__name__}")
    if not isinstance(mark, marks.Mark):
        raise TypeError(f"a pool's mark is a Mark, not a {type(mark).__name__}")


def copy_mark(record: records.FleetRecord, mark: marks.Mark) -> records.FleetRecord:
    """record with the mark's controller: record itself where it names it already; at CONTROLLED where the mark names a
    control VM, the record's own format kept otherwise. Refused, naming both IDs, where the mark is another fleet's."""
    _checked(record, mark)
    if mark.fleet != record.fleet:
        raise Refused(ANOTHER.format(mark=mark.fleet, record=record.fleet, file=records.FILE))
    if mark.controller == record.controller:
        return record
    form = record.format if mark.controller == marks.NONE else max(record.format, records.CONTROLLED)
    return records.FleetRecord(form, record.fleet, record.stores, mark.controller)


def behind(record: records.FleetRecord, mark: marks.Mark | None) -> str | None:
    """The one line of BEHIND where the mark is this fleet's and names another controller than record does, naming
    both and the ways to bring the record up; None where they agree, or where there is no mark or it is another
    fleet's, which mark.may_change says."""
    if mark is None:
        return None
    _checked(record, mark)
    if mark.fleet != record.fleet or mark.controller == record.controller:
        return None
    if record.controller == marks.NONE:
        case, held, marked = "added", "no control VM", f"the control VM {mark.controller}"
    elif mark.controller == marks.NONE:
        case, held, marked = "retired", f"the control VM {record.controller}", "none"
    else:
        case, held, marked = "changed", f"the control VM {record.controller}", f"the control VM {mark.controller}"
    filled = {"file": records.FILE, "held": held, "marked": marked, "import_": IMPORT}
    return said(BEHIND[case], filled)
