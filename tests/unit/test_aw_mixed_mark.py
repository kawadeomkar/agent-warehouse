"""A mixed fleet's copy of the pool's mark in fleet.json (card J18: lib/claude_vm/fleet/mode.py, engine/init.py's
mark_copied, engine/init_import.py, status's and init --check's line; docs/architecture/engine.md §16.9).

In this process: copy_mark takes the mark's controller, at the add-on's format where it names one, and refuses another
fleet's mark naming both IDs; behind says one line of its fixed list only where the mark and the record name different
controllers; mark_copied writes fleet.json only where the copy changes it, and nothing where it is refused; status's
reader says behind's line beside the mark's refusal; mode.py imports nothing of claude_vm.engine; and the invariant,
with a test of its own: nothing that reads the comment (status/, status's entry, init --check's modules) names the
copy, and each command that changes the fleet's mode does.

Through tools/aw, against E4's fake Proxmox, whose pool's comment carries the mark: init with a host on a fleet of
machines alone (init --host, its first run with a host), and init --import, each leave fleet.json's controller the
comment's; then in a fleet with a host and a stand-in machine, the comment changed by hand to name a control VM:
status and init --check each say behind's line and leave fleet.json byte for byte, and a deploy of the machine sends
Proxmox nothing and adopts it as the record says, controller=none.
"""

from __future__ import annotations

import ast
import json
import os
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import harness
import pytest
from aw_kit import imports_of, run_aw
from aw_machine import SSH_FOLDER
from fleet_fixture import ENGINE_POOL, mark_pool, refusing_ssh, with_port
from harness import REPO, _pve
from test_aw_adopt import _given as _adopt_given
from test_aw_adopt import _listed as _adopt_listed
from test_aw_adopt import _no_terminal as _adopt_deploy
from test_aw_adopt import _play, _three, made, worker_fleet  # noqa: F401
from test_aw_engine_init import _due, _given, _home, _init, fake, pki, secret_file, short_home  # noqa: F401
from test_aw_fleet_import import lab  # noqa: F401
from test_aw_status_pool import FLEET as STATUS_FLEET
from test_aw_status_pool import _given as _status_given

from claude_vm.cli import status_pool
from claude_vm.engine import init as engine_init
from claude_vm.fleet import mark, mode, paths, record
from claude_vm.guest import marker
from claude_vm.schema.patterns import full
from claude_vm.schema.words import EXITS

FLEET = "7c9e6679-7425-40de-944c-e07fc1f90ae7"
OTHER = "0f1e2d3c-4b5a-4968-8776-a5b4c3d2e1f0"
CONTROLLER = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
SECOND = "2b3c4d5e-6f7a-4b8c-9d0e-1f2a3b4c5d6e"
IMPORT = "aw init --import <file>"
# A UUID-shaped word, as behind's line may name one: each must be an ID the line was given.
UUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
LIB = REPO / "lib" / "claude_vm"


def _controlled(controller: str = CONTROLLER) -> record.FleetRecord:
    return record.FleetRecord(record.CONTROLLED, FLEET, record.KNOWN, controller)


def _comment(base: str) -> str:
    return str(_pve(base, "GET", "pools", poolid=ENGINE_POOL)["data"][0]["comment"])


def _the_same(base: str) -> str:
    """The controller fleet.json and the pool's mark both name, held equal, a lowercase UUID or none."""
    held, found = record.read(paths.home(REPO)), mark.parse(_comment(base))
    assert held is not None and found is not None and (held.fleet, held.controller) == (found.fleet, found.controller)
    assert held.controller == mark.NONE or full("fleet_id", held.controller), held
    return held.controller


# ---------------------------------------------------------------- in this process ----


def test_copy_mark_takes_the_mark_s_controller_and_refuses_another_fleet_naming_both() -> None:
    first = record.first(FLEET)
    assert mode.copy_mark(first, mark.Mark(FLEET, mark.NONE)) is first
    for held, found, controller, form in (
        (first, mark.Mark(FLEET, CONTROLLER), CONTROLLER, record.CONTROLLED),
        (_controlled(), mark.Mark(FLEET, mark.NONE), mark.NONE, record.CONTROLLED),
        (_controlled(), mark.Mark(FLEET, SECOND), SECOND, record.CONTROLLED),
    ):
        copy = mode.copy_mark(held, found)
        assert (copy.format, copy.fleet, copy.controller) == (form, FLEET, controller), (held, found)
        assert dict(copy.stores) == dict(held.stores)
    for held, found in ((first, mark.Mark(OTHER, mark.NONE)), (_controlled(), mark.Mark(OTHER, CONTROLLER))):
        with pytest.raises(mode.Refused) as refused:
            mode.copy_mark(held, found)
        assert f"names the fleet {OTHER}, where this computer's record (fleet.json) is the fleet {FLEET}'s" in str(
            refused.value
        )
    for held, found in ((first, mark.Mark(FLEET, mark.NONE).line), ({"fleet": FLEET}, mark.Mark(FLEET, mark.NONE))):
        with pytest.raises(TypeError):
            mode.copy_mark(held, found)  # type: ignore[arg-type]


def test_behind_says_one_line_of_its_fixed_list_only_where_the_controllers_differ() -> None:
    first = record.first(FLEET)
    for held, found in (
        (first, None),
        (first, mark.Mark(FLEET, mark.NONE)),
        (_controlled(), mark.Mark(FLEET, CONTROLLER)),
        (first, mark.Mark(OTHER, CONTROLLER)),
    ):
        assert mode.behind(held, found) is None, (held, found)
    said = {}
    for held, found, record_s, mark_s in (
        (first, mark.Mark(FLEET, CONTROLLER), "no control VM", f"the control VM {CONTROLLER}"),
        (_controlled(), mark.Mark(FLEET, mark.NONE), f"the control VM {CONTROLLER}", "none"),
        (_controlled(), mark.Mark(FLEET, SECOND), f"the control VM {CONTROLLER}", f"the control VM {SECOND}"),
    ):
        line = mode.behind(held, found)
        named = f"names {record_s}, where the pool's mark names {mark_s}"
        assert line is not None and "\n" not in line, (held, found)
        assert line.startswith(f"this computer's record of the fleet (fleet.json) {named}: the record is behind"), line
        assert f"a current export of the fleet, {IMPORT}, or, where " in line, line
        assert set(re.findall(UUID, line)) <= {held.controller, found.controller}, line
        said[line.split("where ")[-1]] = line
    assert sorted(said) == sorted(
        [
            "adding that control VM stopped half way, by adding it again",
            "retiring the control VM stopped half way, by retiring it again",
            "the change of control VM stopped half way, by making it again",
        ]
    ), said


def test_mark_copied_writes_fleet_json_only_where_the_copy_changes_it(home) -> None:
    where = paths.home(REPO)
    record.write(where, record.first(FLEET))
    kept = record.path(where).read_bytes()
    stood = os.stat(record.path(where))
    assert engine_init.mark_copied(where, mark.Mark(FLEET, mark.NONE)) == []
    with pytest.raises(mode.Refused, match=OTHER):
        engine_init.mark_copied(where, mark.Mark(OTHER, CONTROLLER))
    after = os.stat(record.path(where))
    assert record.path(where).read_bytes() == kept
    assert (after.st_ino, after.st_mtime_ns) == (stood.st_ino, stood.st_mtime_ns)
    [said] = engine_init.mark_copied(where, mark.Mark(FLEET, CONTROLLER))
    assert said == f"{paths.FLEET}/{record.FILE} (its controller, {CONTROLLER}, the pool's mark's)", said
    written = json.loads(record.path(where).read_text())
    assert (written["format"], written["fleet"], written["controller"]) == (record.CONTROLLED, FLEET, CONTROLLER)


def test_status_s_reader_says_behind_s_line_beside_the_mark_s_refusal_in_one_item(tmp_path) -> None:
    for comment, said, late in (
        (mark.Mark(STATUS_FLEET, mark.NONE).line, (), False),
        (mark.Mark(STATUS_FLEET, CONTROLLER).line, (f"this fleet has a control VM ({CONTROLLER})", IMPORT), True),
        ("agent-warehouse fleet=x", ("does not read as one",), False),
    ):
        reader = status_pool.Pool(_status_given(tmp_path))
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
# The commands that change the fleet's mode or bring a record in, each of which copies it.
CHANGES = ("engine/init.py", "engine/init_import.py")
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
    """Each name of COPIES the source calls, by its name or as an attribute."""
    found = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            found.add(node.func.id)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            found.add(node.func.attr)
    return found & COPIES


def _module(path: Path) -> str:
    relative = path.relative_to(LIB).as_posix()
    return relative.split("/", 1)[0] if relative.startswith("status/") else relative


@pytest.mark.parametrize(
    ("source", "found", "called"),
    [
        ("mode.copy_mark(held, found)", {"copy_mark"}, {"copy_mark"}),
        ("from claude_vm.fleet.mode import copy_mark as copied", {"copy_mark"}, set()),
        ("mark_copied(home, found)", {"mark_copied"}, {"mark_copied"}),
        ("getattr(mark, 'copy_into')(held, found)", {"copy_into"}, set()),
    ],
)
def test_the_scan_sees_each_way_to_name_the_copy(source: str, found: set[str], called: set[str]) -> None:
    assert (_copies(source), _calls(source)) == (found, called)


def test_no_read_of_the_comment_names_the_copy_and_each_command_that_changes_the_mode_does() -> None:
    named = {}
    for path in sorted(LIB.rglob("*.py")):
        if _copies(path.read_text()) and _module(path) not in DEFINES:
            named.setdefault(_module(path), set()).update(_copies(path.read_text()))
    assert all((LIB / each).exists() for each in READS), READS
    assert not set(named) & set(READS), named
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


def test_init_import_leaves_the_record_the_mark_s(lab) -> None:  # noqa: F811
    ssh = refusing_ssh(lab.home)
    ran = run_aw("init", "--import", str(lab.file), "--confirm", lab.made.fleet, home=lab.home, first_on_path=[ssh])
    assert ran.returncode == EXITS["done"], ran.stderr
    assert _the_same(lab.made.base) == mark.NONE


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
    assert any(behind in item["text"] for item in report["attention"]), report["attention"]
    ran = run_aw("init", "--check", home=made.home, first_on_path=first, timeout=180)
    said = " ".join(ran.stdout.split())
    assert ran.returncode == EXITS["refused"], said
    assert f"!! this computer's record of the fleet (fleet.json) {behind}" in said, said
    assert record.path(where).read_bytes() == kept
    sent = len(harness._pve_requests(made.directory))
    ran, said = _adopt_deploy(made, _adopt_given({"pi": pi}, _play(tmp_path)), "--adopt", "pi")
    assert ran.returncode == EXITS["done"], said[-3000:]
    assert len(harness._pve_requests(made.directory)) == sent
    assert (pi.directory / "slash" / marker.PATH.lstrip("/")).read_bytes() == _three("pi", fleet.fleet)
    assert record.path(where).read_bytes() == kept
