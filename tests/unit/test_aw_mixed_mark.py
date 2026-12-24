"""A mixed fleet's copy of the pool's mark in fleet.json (card J18: lib/claude_vm/fleet/mode.py, engine/init.py's
mark_copied, engine/init_import.py, status's and init --check's line; docs/architecture/engine/9-fleet.md §16.9).

In this process: copy_mark takes the mark's controller, at the add-on's format where it names one, keeping a hand-over,
and refuses another fleet's mark, a mark of none over a record naming a control VM (review 605's H1) or another control
VM than its hand-over's, naming both, and a copy above record.FORMAT, held at 1 as a release's before card L18j; behind
says one line of its fixed list only where the mark and the record name different controllers, each naming the same aw
commands (none); mark_copied writes fleet.json only where the copy changes it, and nothing where it is refused; status's
reader says behind's line beside the mark's refusal, and nothing where this computer has no record; mode.py imports
nothing of claude_vm.engine; init --import, a stand-in mark through the test's own seam, copies it into the staged
fleet.json before the rename, and a refused copy leaves the home byte for byte; and the invariant, with a test of its
own: nothing that reads the comment (status/, status's entry, init --check's modules) names the copy or calls
record.write or record.raised, and each command that changes the fleet's mode calls mark_copied.

Through tools/aw, against E4's fake Proxmox, whose pool's comment carries the mark: init with a host on a fleet of
machines alone (init --host, its first run with a host), and init --import, each leave fleet.json's controller the
comment's; then in a fleet with a host and a stand-in machine, the comment changed by hand to name a control VM:
status and init --check each say behind's line and leave fleet.json byte for byte, every aw command the line names
is run from there and taken, and a deploy of the machine sends Proxmox nothing and adopts it as the record says,
controller=none; and a record naming the controller under a mark of none (review 605's H1) is refused the copy by
init, and said by init --check with no word of a retire.
"""

from __future__ import annotations

import ast
import dataclasses
import json
import os
import re
import shlex
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import harness
import pytest
from aw_kit import imports_of, run_aw
from aw_machine import SSH_FOLDER
from fleet_fixture import ENGINE_POOL, mark_pool, refusing_ssh, with_port
from harness import REPO, _pve
from test_aw_adopt import _four, _play, made, worker_fleet  # noqa: F401
from test_aw_adopt import _given as _adopt_given
from test_aw_adopt import _listed as _adopt_listed
from test_aw_adopt import _no_terminal as _adopt_deploy
from test_aw_engine_init import _due, _given, _home, _init, fake, pki, secret_file, short_home  # noqa: F401
from test_aw_fleet_import import _imported, _snapshot, lab  # noqa: F401
from test_aw_status_pool import FLEET as STATUS_FLEET
from test_aw_status_pool import _given as _status_given

from claude_vm.cli import status_pool
from claude_vm.engine import init as engine_init
from claude_vm.engine import init_import
from claude_vm.fleet import importing, mark, mode, paths, record, sealed, vaultkey
from claude_vm.guest import marker
from claude_vm.schema.patterns import full
from claude_vm.schema.words import EXITS

FLEET = "7c9e6679-7425-40de-944c-e07fc1f90ae7"
OTHER = "0f1e2d3c-4b5a-4968-8776-a5b4c3d2e1f0"
CONTROLLER = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
SECOND = "2b3c4d5e-6f7a-4b8c-9d0e-1f2a3b4c5d6e"
# What behind's line says in words, of the add-on's import: no command of base-next's, each of which that state refuses.
WAY = ", or bring in a current export of the fleet over this record with the add-on's import"
# An aw command as a line may print it, up to the punctuation that ends it.
COMMAND = re.compile(r"\baw(?: [^\s,;:]+)+")
# A UUID-shaped word, as behind's line may name one: each must be an ID the line was given.
UUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
LIB = REPO / "lib" / "claude_vm"


def _controlled(controller: str = CONTROLLER) -> record.FleetRecord:
    return record.FleetRecord(record.CONTROLLED, FLEET, record.KNOWN, controller)


def _comment(base: str) -> str:
    return str(_pve(base, "GET", "pools", poolid=ENGINE_POOL)["data"][0]["comment"])


def _newer(controller: str) -> str:
    return f"copying the pool's mark (controller={controller}) needs fleet.json at format {record.CONTROLLED}, where"


def _the_same(base: str) -> str:
    """The controller fleet.json and the pool's mark both name, held equal, a lowercase UUID or none."""
    held, found = record.read(paths.home(REPO)), mark.parse(_comment(base))
    assert held is not None and found is not None and (held.fleet, held.controller) == (found.fleet, found.controller)
    assert held.controller == mark.NONE or full("fleet_id", held.controller), held
    return held.controller


# ---------------------------------------------------------------- in this process ----


def test_copy_mark_takes_the_mark_s_controller_and_refuses_another_fleet_naming_both(monkeypatch) -> None:
    monkeypatch.setattr(record, "FORMAT", 1)
    first = record.first(FLEET)
    assert mode.copy_mark(first, mark.Mark(FLEET, mark.NONE)) is first
    rows = (
        (first, mark.Mark(FLEET, CONTROLLER), CONTROLLER, record.CONTROLLED),
        (_controlled(), mark.Mark(FLEET, SECOND), SECOND, record.CONTROLLED),
    )
    for held, found, controller, _ in rows:
        with pytest.raises(mode.Refused) as refused:
            mode.copy_mark(held, found)
        assert _newer(controller) + f" this program writes format {record.FORMAT} at most" in str(refused.value)
    monkeypatch.setattr(record, "FORMAT", record.CONTROLLED)
    for held, found, controller, form in rows:
        copy = mode.copy_mark(held, found)
        assert (copy.format, copy.fleet, copy.controller) == (form, FLEET, controller), (held, found)
        assert dict(copy.stores) == dict(held.stores)
    for held, found in ((first, mark.Mark(OTHER, mark.NONE)), (_controlled(), mark.Mark(OTHER, CONTROLLER))):
        with pytest.raises(mode.Refused) as refused:
            mode.copy_mark(held, found)
        assert f"names the fleet {OTHER}, where this computer's record (fleet.json) is the fleet {FLEET}'s" in str(
            refused.value
        )
    with pytest.raises(mode.Refused) as refused:
        mode.copy_mark(_controlled(), mark.Mark(FLEET, mark.NONE))
    assert str(refused.value) == mode.NAMED.format(file=record.FILE, record=CONTROLLER)
    for held, found in ((first, mark.Mark(FLEET, mark.NONE).line), ({"fleet": FLEET}, mark.Mark(FLEET, mark.NONE))):
        with pytest.raises(TypeError):
            mode.copy_mark(held, found)  # type: ignore[arg-type]


def test_copy_mark_keeps_a_hand_over_under_way_and_refuses_another_control_vm_than_its_own(home, monkeypatch) -> None:
    # Card J15 (review 392's M1): the copy keeps the machines still to hand over, the record naming the control VM last
    # (none once no machine is left), and refuses a mark naming another control VM than the hand-over's, naming both;
    # at the add-on's format, as the copy's other tests run, and through init's mark_copied to fleet.json.
    monkeypatch.setattr(record, "FORMAT", record.CONTROLLED)
    listed = record.HandingOver(CONTROLLER, ("pi",))
    handing = record.FleetRecord(record.CONTROLLED, FLEET, record.KNOWN, mark.NONE, listed)
    client = record.FleetRecord(record.CONTROLLED, FLEET, record.KNOWN, CONTROLLER, listed)
    done = record.FleetRecord(record.CONTROLLED, FLEET, record.KNOWN, mark.NONE, record.HandingOver(CONTROLLER, ()))
    assert mode.copy_mark(handing, mark.Mark(FLEET, CONTROLLER)) == client
    assert mode.copy_mark(done, mark.Mark(FLEET, CONTROLLER)) == _controlled()
    assert mode.copy_mark(client, mark.Mark(FLEET, CONTROLLER)) is client
    with pytest.raises(mode.Refused, match=re.escape(mode.NAMED.format(file=record.FILE, record=CONTROLLER))):
        mode.copy_mark(client, mark.Mark(FLEET, mark.NONE))
    for held in (handing, client):
        with pytest.raises(mode.Refused) as refused:
            mode.copy_mark(held, mark.Mark(FLEET, SECOND))
        said = str(refused.value)
        assert f"names the control VM {SECOND}, where this computer's record (fleet.json) is handing the fleet" in said
        assert f" over to the control VM {CONTROLLER}: nothing is copied into it" in said
    where = paths.home(REPO)
    record.write(where, handing)
    assert len(engine_init.mark_copied(where, mark.Mark(FLEET, CONTROLLER))) == 1
    assert record.read(where) == client


def test_a_control_vm_s_own_record_is_judged_against_the_mark_naming_it_and_never_by_a_computer_s_rule() -> None:
    """Card L66 (X25a's F8) and review 684's D1, D6: at the control VM whose own ID the service hands, its record and
    the mark both naming it agree, which a computer's may_change refuses, as both naming none agree; never by the
    record alone (no own ID: may_change's sentence). The mark naming another control VM is THERE; any other pair is
    OWN, naming both; no mark or another fleet's is may_change's own sentence. In-process, one row a case."""
    first, mine = record.first(FLEET), _controlled()
    assert mark.at_control(mark.Mark(FLEET, CONTROLLER), mine, CONTROLLER) is None
    assert mark.at_control(mark.Mark(FLEET, mark.NONE), first, CONTROLLER) is None
    assert mark.at_control(mark.Mark(FLEET, mark.NONE), first, "") is None
    assert mark.may_change(mark.Mark(FLEET, CONTROLLER), mine) is not None
    for own in ("", SECOND):
        found = mark.Mark(FLEET, CONTROLLER)
        assert mark.at_control(found, mine, own) == mark.may_change(found, mine) is not None, own
    held_c, held_s, none = f"the control VM {CONTROLLER}", f"the control VM {SECOND}", "no control VM"
    for held, found, record_s, mark_s, said in (
        (first, mark.Mark(FLEET, CONTROLLER), none, held_c, mark.OWN),
        (mine, mark.Mark(FLEET, mark.NONE), held_c, none, mark.OWN),
        (mine, mark.Mark(FLEET, SECOND), held_c, held_s, mark.THERE),
        (first, mark.Mark(FLEET, SECOND), none, held_s, mark.THERE),
    ):
        filled = {"file": record.FILE, "held": record_s, "marked": mark_s}
        assert mark.at_control(found, held, CONTROLLER) == said.format_map(filled), (held, found)
    for found in (None, mark.Mark(OTHER, CONTROLLER)):
        assert mark.at_control(found, mine, CONTROLLER) == mark.may_change(found, mine) is not None, found
    # The comment's reader: a computer's run (own None) is may_change's, a control VM's at_control's.
    line = mark.Mark(FLEET, CONTROLLER).line
    assert mark.refusal(line, mine, CONTROLLER) is None and mark.refusal(line, mine) == mark.may_change(
        mark.Mark(FLEET, CONTROLLER), mine
    )


def test_behind_says_one_line_of_its_fixed_list_only_where_the_controllers_differ() -> None:
    first = record.first(FLEET)
    for held, found in (
        (first, None),
        (first, mark.Mark(FLEET, mark.NONE)),
        (_controlled(), mark.Mark(FLEET, CONTROLLER)),
        (first, mark.Mark(OTHER, CONTROLLER)),
    ):
        assert mode.behind(held, found) is None, (held, found)
    lines = []
    for held, found, record_s, mark_s in (
        (first, mark.Mark(FLEET, CONTROLLER), "no control VM", f"the control VM {CONTROLLER}"),
        (_controlled(), mark.Mark(FLEET, mark.NONE), f"the control VM {CONTROLLER}", "none"),
        (_controlled(), mark.Mark(FLEET, SECOND), f"the control VM {CONTROLLER}", f"the control VM {SECOND}"),
    ):
        line = mode.behind(held, found)
        named = f"names {record_s}, where the pool's mark names {mark_s}"
        assert line is not None and "\n" not in line, (held, found)
        assert line.startswith(f"this computer's record of the fleet (fleet.json) {named}: the record is behind"), line
        assert set(re.findall(UUID, line)) <= {held.controller, found.controller}, line
        lines.append(line)
    # Review 605's H1: a record naming a control VM under a mark of none tells nobody to retire it.
    assert [line.split("behind the pool")[-1] for line in lines] == [
        f"; where adding that control VM stopped half way, add it again{WAY}",
        f", which no copy brings over a record naming a control VM; {mode.ELSEWHERE}",
        f"; where the change of control VM stopped half way, make it again{WAY}",
    ], lines
    # The first case is the one base-next reaches, whose program test runs each aw command it names.
    assert all(COMMAND.findall(line) == COMMAND.findall(lines[0]) for line in lines), lines


def test_mark_copied_writes_fleet_json_only_where_the_copy_changes_it(home, monkeypatch) -> None:
    monkeypatch.setattr(record, "FORMAT", 1)
    where = paths.home(REPO)
    record.write(where, record.first(FLEET))
    kept = record.path(where).read_bytes()
    stood = os.stat(record.path(where))
    assert engine_init.mark_copied(where, mark.Mark(FLEET, mark.NONE)) == []
    for found, said in ((mark.Mark(OTHER, CONTROLLER), OTHER), (mark.Mark(FLEET, CONTROLLER), _newer(CONTROLLER))):
        with pytest.raises(mode.Refused, match=re.escape(said)):
            engine_init.mark_copied(where, found)
    after = os.stat(record.path(where))
    assert record.path(where).read_bytes() == kept
    assert (after.st_ino, after.st_mtime_ns) == (stood.st_ino, stood.st_mtime_ns)
    monkeypatch.setattr(record, "FORMAT", record.CONTROLLED)
    [said] = engine_init.mark_copied(where, mark.Mark(FLEET, CONTROLLER))
    assert said == f"{paths.FLEET}/{record.FILE} (its controller, {CONTROLLER}, the pool's mark's)", said
    written = json.loads(record.path(where).read_text())
    assert (written["format"], written["fleet"], written["controller"]) == (record.CONTROLLED, FLEET, CONTROLLER)


def test_status_s_reader_says_behind_s_line_beside_the_mark_s_refusal_in_one_item(tmp_path) -> None:
    for comment, said, late, held in (
        (mark.Mark(STATUS_FLEET, mark.NONE).line, (), False, True),
        (mark.Mark(STATUS_FLEET, CONTROLLER).line, (f"this fleet has a control VM ({CONTROLLER})", WAY), True, True),
        ("agent-warehouse fleet=x", ("does not read as one",), False, True),
        (mark.Mark(STATUS_FLEET, CONTROLLER).line, (), False, False),
    ):
        reader = status_pool.Pool({**_status_given(tmp_path), **({} if held else {"fleet": None})})
        answer = {"status": 200, "json": {"data": [{"comment": comment, "members": []}]}}
        api = SimpleNamespace(later=lambda asked, answer=answer: answer)
        assert reader.members(None, api, [], lambda future: future) == []
        assert [item["level"] for item in reader.said] == (["problem"] if said else []), comment
        assert all(part in reader.said[0]["text"] for part in said), reader.said
        assert ("the record is behind the pool" in str(reader.said)) == late, reader.said


def test_mode_imports_nothing_of_the_engine_nor_outside_the_standard_library(home) -> None:
    added = imports_of(module="claude_vm.fleet.mode", home=home) - imports_of(module="claude_vm.fleet", home=home)
    assert "claude_vm.fleet.mode" in added, sorted(added)
    assert not {name for name in added if name.startswith("claude_vm.engine")}, sorted(added)
    assert sorted({name.split(".")[0] for name in added} - set(sys.stdlib_module_names) - {"claude_vm"}) == []


# ---------------------------------------------------------------- the invariant: a read never copies ----

# The names of the copy: mode.py's function, D2's name for it, and init's caller that writes it.
COPIES = frozenset({"copy_mark", "copy_into", "mark_copied"})
# What reads the pool's comment and writes nothing: today's status, status's entry and its readers, init --check's.
READS = ("status", "cli/status.py", "cli/status_pool.py", "cli/status_inputs.py", "engine/init_checks.py",
         "engine/init_machines.py")  # fmt: skip
# record.py's writers, which no read calls.
WRITERS = frozenset({"write", "raised"})
# The commands that change the fleet's mode or bring a record in, and the adopted machines' hand-over (card L20b),
# which names the controller in the record by the copy alone: each copies it.
CHANGES = ("control/adopted.py", "control/retire.py", "engine/init.py", "engine/init_import.py")
DEFINES = ("fleet/mode.py",)


def _copies(source: str) -> set[str]:
    """Each name of COPIES the source names, but as a definition: a name, an attribute, an import, or a string."""
    found = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Name):
            found.add(node.id)
        elif isinstance(node, ast.Attribute):
            found.add(node.attr)
        elif isinstance(node, ast.alias):
            found.add(node.name.rsplit(".", 1)[-1])
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            found.add(node.value)
    return found & COPIES


def _calls(source: str) -> set[str]:
    """Each name of COPIES the source calls, by its name or as an attribute, or hands to asyncio.to_thread (the
    hand-over's, card L20b)."""
    found = set()
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        threaded = isinstance(node.func, ast.Attribute) and node.func.attr == "to_thread"
        called = [node.func, *(node.args[:1] if threaded else ())]
        for each in called:
            if isinstance(each, ast.Name):
                found.add(each.id)
            elif isinstance(each, ast.Attribute):
                found.add(each.attr)
    return found & COPIES


def _writes(source: str) -> set[str]:
    """Each of record.py's WRITERS the source reaches: an attribute of a name bound to fleet/record.py, or an import."""
    tree, bound = ast.parse(source), {"record"}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "claude_vm.fleet":
            bound |= {alias.asname or alias.name for alias in node.names if alias.name == "record"}
        elif isinstance(node, ast.Import):
            bound |= {alias.asname for alias in node.names if alias.name == "claude_vm.fleet.record" and alias.asname}
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in bound:
            found.add(node.attr)
        elif isinstance(node, ast.ImportFrom) and node.module == "claude_vm.fleet.record":
            found |= {alias.name for alias in node.names}
    return found & WRITERS


def _module(path: Path) -> str:
    relative = path.relative_to(LIB).as_posix()
    return relative.split("/", 1)[0] if relative.startswith("status/") else relative


@pytest.mark.parametrize(
    ("source", "found", "called", "wrote"),
    [
        ("mode.copy_mark(held, found)", {"copy_mark"}, {"copy_mark"}, set()),
        ("from claude_vm.fleet.mode import copy_mark as copied", {"copy_mark"}, set(), set()),
        ("mark_copied(home, found)", {"mark_copied"}, {"mark_copied"}, set()),
        ("asyncio.to_thread(init.mark_copied, home, found)", {"mark_copied"}, {"mark_copied"}, set()),
        ("getattr(mark, 'copy_into')(held, found)", {"copy_into"}, set(), set()),
        ("record.write(home, copy)", set(), set(), {"write"}),
        ("from claude_vm.fleet import record as records\nrecords.raised(home)", set(), set(), {"raised"}),
        ("from claude_vm.fleet.record import write as kept", set(), set(), {"write"}),
        ("files.write(path, text); record.read(home)", set(), set(), set()),
    ],
)
def test_the_scan_sees_each_way_to_name_the_copy(source: str, found: set[str], called: set[str], wrote: set) -> None:
    assert (_copies(source), _calls(source), _writes(source)) == (found, called, wrote)


def test_no_read_of_the_comment_names_the_copy_and_each_command_that_changes_the_mode_does() -> None:
    named = {}
    for path in sorted(LIB.rglob("*.py")):
        if _copies(path.read_text()) and _module(path) not in DEFINES:
            named.setdefault(_module(path), set()).update(_copies(path.read_text()))
    assert all((LIB / each).exists() for each in READS), READS
    assert not set(named) & set(READS), named
    reads = [path for path in sorted(LIB.rglob("*.py")) if _module(path) in READS]
    assert {_module(path) for path in reads} == set(READS)
    assert {str(path): _writes(path.read_text()) for path in reads if _writes(path.read_text())} == {}
    assert sorted(named) == sorted(CHANGES), named
    assert all("mark_copied" in _calls((LIB / each).read_text()) for each in CHANGES), CHANGES


# ---------------------------------------------------------------- the program's own runs ----


def test_init_s_first_run_with_a_host_on_a_fleet_of_machines_alone_leaves_the_record_the_mark_s(
    fake,  # noqa: F811
    secret_file,  # noqa: F811
) -> None:
    assert _init(fake, "--no-prompt", "--machines").returncode == EXITS["done"]
    held = record.read(_home())
    assert held is not None
    mark_pool(fake.base, held.fleet)
    with_port(fake.port)
    ran = _init(fake, *_given(fake, "--host", "pve", secret=secret_file))
    assert ran.returncode == _due(ran.stdout), ran
    assert _the_same(fake.base) == mark.NONE and record.read(_home()) == held


def test_init_at_a_computer_whose_record_names_the_controller_never_copies_a_mark_of_none_over_it(
    fake,  # noqa: F811
    secret_file,  # noqa: F811
) -> None:
    """Review 605's H1, its probe: the record as a hand-over leaves it, the controller named, under a mark of none:
    init --check says behind's line, which tells nobody to retire, and init is refused (card L67's HANDED, X25a's F6),
    the record kept byte for byte; under the mark naming that controller, as control's last step leaves it, with the
    vault and its key gone as the take leaves them, refused alike, no vault or key written, and --check says HANDED."""
    assert _init(fake, "--no-prompt", "--machines").returncode == EXITS["done"]
    held = record.read(_home())
    assert held is not None
    mark_pool(fake.base, held.fleet)
    with_port(fake.port)
    given = _given(fake, "--host", "pve", secret=secret_file)
    ran = _init(fake, *given)
    assert ran.returncode == _due(ran.stdout), ran
    hosted = record.read(_home())
    assert hosted is not None
    record.write(_home(), dataclasses.replace(hosted, format=record.CONTROLLED, controller=CONTROLLER))
    kept = record.path(_home()).read_bytes()
    checked = _init(fake, "--check")
    said = " ".join(checked.stdout.split())
    assert checked.returncode == EXITS["refused"] and "retire it again" not in said, said
    assert f"names the control VM {CONTROLLER}, where the pool's mark names none" in said, said
    handed = engine_init.HANDED.format(file=record.path(_home()), controller=CONTROLLER, elsewhere=mode.ELSEWHERE)
    again = _init(fake, *given)
    assert (again.returncode, again.stderr.strip().splitlines()[-1]) == (EXITS["refused"], handed), again
    assert record.path(_home()).read_bytes() == kept
    mark_pool(fake.base, held.fleet, controller=CONTROLLER)
    vault, key = sealed.path(_home()), paths.key_file(_home())
    vault.unlink()
    key.unlink()
    named = _init(fake, *given)
    assert (named.returncode, named.stderr.strip().splitlines()[-1]) == (EXITS["refused"], handed), named
    assert record.path(_home()).read_bytes() == kept and not vault.exists() and not key.exists()
    # Review 684's D8, a case of its own: --check with no vault left says HANDED in place of the vault's line, which
    # said it has none yet and that init makes it.
    checked = _init(fake, "--check")
    assert (checked.returncode, checked.stderr.strip().splitlines()[-1]) == (EXITS["refused"], handed), checked
    assert "has none yet" not in checked.stdout + checked.stderr, checked
    assert mark.parse(_comment(fake.base)) == mark.Mark(held.fleet, CONTROLLER)


def test_init_import_leaves_the_record_the_mark_s(lab) -> None:  # noqa: F811
    ssh = refusing_ssh(lab.home)
    ran = run_aw("init", "--import", str(lab.file), "--confirm", lab.made.fleet, home=lab.home, first_on_path=[ssh])
    assert ran.returncode == EXITS["done"], ran.stderr
    assert _the_same(lab.made.base) == mark.NONE


def test_the_import_copies_a_stand_in_mark_into_the_staged_record_before_the_rename_and_a_refused_copy_leaves_the_home(
    lab,  # noqa: F811
    engine_guard,
    capsys,
    monkeypatch,
) -> None:
    monkeypatch.setattr(vaultkey, "undumpable", lambda: None)
    engine_guard.first_on_path(refusing_ssh(lab.home))
    fleet, read, written, staged = lab.made.fleet, init_import._read, importing.written, []
    marked = [OTHER]

    async def stand_in(host: object) -> object:
        found = await read(host)
        return mark.Mark(marked[0], CONTROLLER) if isinstance(found, mark.Mark) else found

    def at_the_rename(home: paths.Home, where: paths.Home, *rest: object, **named: object) -> list[str]:
        staged.append(record.read(where))
        return written(home, where, *rest, **named)

    monkeypatch.setattr(init_import, "_read", stand_in)
    monkeypatch.setattr(importing, "written", at_the_rename)
    before = _snapshot(lab.home)
    assert _imported(import_=str(lab.file), confirm=fleet) == EXITS["refused"]
    assert f"names the fleet {OTHER}, where" in capsys.readouterr().err
    assert (_snapshot(lab.home), staged) == (before, [])
    marked[0] = fleet
    assert _imported(import_=str(lab.file), confirm=fleet) == EXITS["done"], capsys.readouterr().err
    assert [(each.fleet, each.controller) for each in staged if each is not None] == [(fleet, CONTROLLER)], staged
    assert record.read(paths.home(REPO)) == staged[0]
    shutil.rmtree(paths.fleet_dir(paths.home(REPO)))


def test_a_comment_changed_by_hand_is_said_by_status_and_init_check_and_a_machine_s_run_goes_by_the_record(
    made,  # noqa: F811
    tmp_path,
) -> None:
    pi = _adopt_listed(made, "pi")["pi"]
    where = paths.home(REPO)
    first = (made.root / SSH_FOLDER,)
    assert _the_same(made.base) == mark.NONE
    fleet = record.read(where)
    assert fleet is not None
    mark_pool(made.base, fleet.fleet, controller=CONTROLLER)
    kept = record.path(where).read_bytes()
    behind = f"names no control VM, where the pool's mark names the control VM {CONTROLLER}: the record is behind"
    ran = run_aw("status", "--json", "--only", "vms", home=made.home, first_on_path=first, timeout=180)
    report = json.loads(ran.stdout)
    [line] = [item["text"] for item in report["attention"] if behind in item["text"]]
    ran = run_aw("init", "--check", home=made.home, first_on_path=first, timeout=180)
    said = " ".join(ran.stdout.split())
    assert ran.returncode == EXITS["refused"], said
    assert f"!! this computer's record of the fleet (fleet.json) {behind}" in said, said
    assert record.path(where).read_bytes() == kept
    # Every aw command behind's line names, run from the state that says it, is taken.
    for command in COMMAND.findall(line):
        ran = run_aw(*shlex.split(command)[1:], home=made.home, first_on_path=first, timeout=180)
        assert ran.returncode == EXITS["done"], (command, ran.stderr)
    sent = len(harness._pve_requests(made.directory))
    ran, said = _adopt_deploy(made, _adopt_given({"pi": pi}, _play(tmp_path)), "--adopt", "pi")
    assert ran.returncode == EXITS["done"], said[-3000:]
    assert len(harness._pve_requests(made.directory)) == sent
    assert (pi.directory / "slash" / marker.PATH.lstrip("/")).read_bytes() == _four("pi", fleet.fleet)
    assert record.path(where).read_bytes() == kept
