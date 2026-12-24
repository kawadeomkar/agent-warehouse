"""The service runs no job's step (docs/architecture/engine/11-control.md §16.11; .claude/rules/control.md's group "On a
controller, the service keeps no secret"; review 612's M3, card L43a).

The service imports the job kinds' modules for their operations, plans, grants, rows and names. No module under
lib/claude_vm/control/service/ reaches a kind's work: none names a value of the job's table (job/main.py's WORK), the
class one is made of, a module's work or works, or the job's Context or main, and the table itself is read only for
its names, inside set, sorted, frozenset or len. A scan of each module's source holds it, following a job module however
imported (whole, by an alias, or a name from it), and its own made-up modules hold the scan.

What it does not follow: a work reached through getattr with a name in a string, or kept by another module first.
"""

from __future__ import annotations

import ast
import importlib
import types
from pathlib import Path

import pytest

from claude_vm.control.job import main as job_main

REPO = Path(__file__).resolve().parents[2]
SERVICE = REPO / "lib" / "claude_vm" / "control" / "service"
JOB = "claude_vm.control.job"
NAMES_ONLY = frozenset({"set", "sorted", "frozenset", "len"})


def _forbidden() -> dict[int, str]:
    """Each object a step is reached by, by its id: the table's values, the classes of ours they are made of, every
    job module's work and works, and the job's Context and main."""
    found: dict[int, str] = {}
    for kind, work in job_main.WORK.items():
        found[id(work)] = f"the work of {kind}"
        made = type(work)
        if made.__module__.startswith(JOB):
            found[id(made)] = f"{made.__name__}, the class of {kind}'s work"
    for path in sorted((SERVICE.parent / "job").glob("*.py")):
        module = importlib.import_module(f"{JOB}.{path.stem}")
        for name in ("work", "works"):
            if callable(each := getattr(module, name, None)):
                found.setdefault(id(each), f"{path.stem}.{name}")
    found[id(job_main.Context)] = "main.Context"
    found[id(job_main.main)] = "main.main"
    return found


def _bound(tree: ast.AST) -> dict[str, object]:
    """Each name a module binds to a job module or to a name of one, wherever it imports it."""
    bound: dict[str, object] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module in {JOB, "claude_vm.control"}:
            for alias in node.names:
                if node.module == JOB or alias.name == "job":
                    bound[alias.asname or alias.name] = importlib.import_module(f"{node.module}.{alias.name}")
        elif isinstance(node, ast.ImportFrom) and node.module and node.module.startswith(JOB + "."):
            for alias in node.names:
                bound[alias.asname or alias.name] = getattr(importlib.import_module(node.module), alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith(JOB):
                    if alias.asname:
                        bound[alias.asname] = importlib.import_module(alias.name)
                    else:
                        bound[alias.name.split(".")[0]] = importlib.import_module(alias.name.split(".")[0])
    return bound


def _resolved(node: ast.AST, bound: dict[str, object]) -> object | None:
    if isinstance(node, ast.Name):
        return bound.get(node.id)
    if isinstance(node, ast.Attribute):
        base = _resolved(node.value, bound)
        if isinstance(base, types.ModuleType):
            return getattr(base, node.attr, None)
    return None


def _steps(source: str, forbidden: dict[int, str]) -> list[str]:
    """Each line of source that reaches a step: a forbidden object named, or the job's table read but for its names."""
    tree = ast.parse(source)
    bound = _bound(tree)
    parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Name, ast.Attribute)):
            continue
        target = _resolved(node, bound)
        if target is None:
            continue
        if id(target) in forbidden:
            found.append(f"{node.lineno}: {forbidden[id(target)]}")
        elif target is job_main.WORK:
            above = parents.get(node)
            while isinstance(above, ast.IfExp):
                above = parents.get(above)
            if not (isinstance(above, ast.Call) and isinstance(above.func, ast.Name) and above.func.id in NAMES_ONLY):
                found.append(f"{node.lineno}: the job's table read for more than its names")
    return found


def test_no_module_of_the_service_reaches_a_job_s_step() -> None:
    forbidden = _forbidden()
    found = {
        str(path.relative_to(REPO)): steps
        for path in sorted(SERVICE.rglob("*.py"))
        if (steps := _steps(path.read_text(), forbidden))
    }
    assert found == {}


@pytest.mark.parametrize(
    ("source", "steps"),
    [
        ("from claude_vm.control.job import verbs\nverbs.operation\nverbs.HOSTED\n", []),
        ("from claude_vm.control.job import main as job\nset(job.WORK if x else y)\nsorted(job.WORK)\n", []),
        ("from claude_vm.control.job.main import Work, framed\nframed\n", []),
        ("from claude_vm.control.job import verbs\nverbs.Deploy(opened=a, opted=b)\n", [(2, "Deploy, the class")]),
        ("from claude_vm.control.job import github_manifest as m\nawait m.complete(ctx)\n", [(2, "the work of")]),
        ("from claude_vm.control.job.apikey import work\nawait work(ctx)\n", [(2, "the work of")]),
        ("from claude_vm.control.job import status_read\nstatus_read.work()\n", [(2, "status_read.work")]),
        ("from claude_vm.control.job import main as job\nawait job.WORK[kind](ctx)\n", [(2, "the job's table")]),
        ("from claude_vm.control.job import main\nfor w in main.WORK.values(): pass\n", [(2, "the job's table")]),
        ("import claude_vm.control.job.main as j\nj.Context(a)\n", [(2, "main.Context")]),
        ("import claude_vm.control.job.main\nclaude_vm.control.job.main.main()\n", [(2, "main.main")]),
        ("from claude_vm.control import job\njob.verbs.Destroy(opened=a)\n", [(2, "Destroy, the class")]),
        ("from claude_vm.control.job import images\nimages.Build(hosts=h)\n", [(2, "Build, the class")]),
    ],
)
def test_the_scan_sees_each_way_to_a_step(source: str, steps: list[tuple[int, str]]) -> None:
    found = _steps(source, _forbidden())
    assert [said.split(": ", 1)[0] for said in found] == [str(line) for line, _ in steps]
    assert all(start in said for said, (_, start) in zip(found, steps, strict=True)), found
