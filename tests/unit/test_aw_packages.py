"""The new engine's layout: its subpackages of lib/claude_vm/, and tools/aw, which runs them (§16.1).

Ten subpackages, secret.py and tui/typed.py beside them, and tools/aw: each subpackage says in its docstring what it
holds and what it imports, and the import cost test walks every one. The scans of other tests read the engine's files
by NEW and its imports through the helpers here.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

import pytest
from aw_kit import run_aw
from harness import repo_files
from test_claude_vm import _core_modules

from claude_vm.schema.check import no_such_command

REPO = Path(__file__).resolve().parents[2]
LIB = REPO / "lib"
AW = REPO / "tools" / "aw"

# The new engine's subpackages of lib/claude_vm/, and secret.py beside them; tui/typed.py is its own in today's tui.
NEW = ("schema", "cli", "engine", "pve", "ssh", "vendors", "runs", "fleet", "guest", "control")
NEW_FILES = ("secret.py", "tui/typed.py")
NEW_MODULES = (*NEW, "secret")


def _is_new(path: Path) -> bool:
    rel = path.relative_to(REPO)
    if rel.parts[:2] == ("lib", "claude_vm") and len(rel.parts) > 2:
        return rel.parts[2] in NEW or "/".join(rel.parts[2:]) in NEW_FILES
    # tools/comments, the comment rule's check, is the new engine's too: it names the new engine's files.
    return str(rel).startswith("tools/aw") or str(rel) == "tools/comments"


def _is_python(path: Path, text: str) -> bool:
    return path.suffix == ".py" or (text.startswith("#!") and "python" in text.split("\n", 1)[0])


def _package(path: Path) -> str | None:
    """The package a file's relative imports start from, for a module of lib/; None for any other file."""
    if not path.is_relative_to(LIB):
        return None
    return ".".join(path.relative_to(LIB).with_suffix("").parts[:-1])


def _exists(module: str) -> bool:
    where = LIB / module.replace(".", "/")
    return where.with_suffix(".py").is_file() or (where / "__init__.py").is_file()


def _imported(tree: ast.AST, package: str | None, *, every: bool = False) -> list[str]:
    """Each module an import statement brings in, by its absolute name, at the top or inside a function: for `from a
    import b`, a.b where it is a module or a package, a where b is a name a holds - or with every, both, whatever is on
    disk. And a module named whole to import_module or __import__."""
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                if package is None:
                    continue
                parts = package.split(".")
                base = ".".join(parts[: len(parts) - node.level + 1] + ([node.module] if node.module else []))
            else:
                base = node.module or ""
            for alias in node.names:
                module = f"{base}.{alias.name}"
                found += [base, module] if every else [module if _exists(module) else base]
        elif isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant):
            name = getattr(node.func, "attr", getattr(node.func, "id", ""))
            if name in ("import_module", "__import__") and isinstance(node.args[0].value, str):
                found.append(node.args[0].value)
    return found


def _within(module: str, names: tuple[str, ...] | dict[str, str]) -> bool:
    """Whether module is claude_vm.<one of names>, or inside one of them."""
    parts = module.split(".")
    return parts[0] == "claude_vm" and any(".".join(parts[1:end]) in names for end in range(2, len(parts) + 1))


def _module_files(module: str) -> list[Path]:
    """What importing module runs: its own file, and the __init__.py of each package it is in."""
    parts = module.split(".")
    where = LIB.joinpath(*parts)
    own = where.with_suffix(".py") if where.with_suffix(".py").is_file() else where / "__init__.py"
    return [own, *(LIB.joinpath(*parts[:end], "__init__.py") for end in range(1, len(parts)))]


def _reached(starts: list[str]) -> dict[str, str]:
    """Each module of claude_vm outside the engine's subpackages that starts are or import in turn, all the way down,
    at the top of a file or inside a function, with the module that first brought it in (a start, itself). Not the
    engine's own modules; nor a package for its __init__.py alone, whose imports are followed all the same."""
    reached = {module: module for module in starts}
    queue = list(starts)
    while queue:
        module = queue.pop()
        for path in _module_files(module):
            for found in _imported(ast.parse(path.read_text()), _package(path)):
                if found.split(".")[0] == "claude_vm" and found != "claude_vm" and not _within(found, NEW_MODULES):
                    if found not in reached:
                        reached[found] = module
                        queue.append(found)
    return reached


def _imported_by_the_engine() -> list[str]:
    """Each module of claude_vm outside the engine's subpackages that a file of the engine's imports itself."""
    found = set()
    for path in repo_files("lib/claude_vm", "tools", untracked=True):
        text = path.read_text() if _is_new(path) else ""
        if path.suffix == ".py" or (text.startswith("#!") and "python" in text.split("\n", 1)[0]):
            for module in _imported(ast.parse(text), _package(path)):
                if module.split(".")[0] == "claude_vm" and module != "claude_vm" and not _within(module, NEW_MODULES):
                    found.add(module)
    return sorted(module for module in found if _exists(module))


@pytest.mark.parametrize("name", NEW)
def test_each_subpackage_is_a_package_that_says_what_it_holds_and_imports(name) -> None:
    init = LIB / "claude_vm" / name / "__init__.py"
    doc = ast.get_docstring(ast.parse(init.read_text())) or ""
    assert "import" in doc, init


def test_no_file_of_the_engine_takes_today_s_lock_of_a_folder() -> None:
    # store.locked, a folder's lock of today's, is no lock of the engine's, whose are runs/locks.py's (§16.8).
    taking = re.compile(r"\bstore\.locked\b|from claude_vm\.store import[^\n]*\blocked\b")
    files = [path for path in repo_files("lib/claude_vm", "tools", untracked=True) if _is_new(path)]
    assert AW in files and len(files) > 50, len(files)
    assert [str(path) for path in files if taking.search(path.read_text())] == []
    assert taking.search("from claude_vm.store import replace, locked") and not taking.search("store.locked_out")


def test_the_import_cost_test_walks_every_new_subpackage() -> None:
    # test_claude_vm.py's parametrised test imports each in a fresh python -I and fails on ansible, yaml, asyncio or
    # subprocess loaded at import.
    assert {f"claude_vm.{name}" for name in NEW} <= set(_core_modules())


def test_aw_version_names_this_checkout(tmp_path, home) -> None:
    # From another working directory, by its absolute path, and from the checkout by a relative one: the line names
    # the checkout tools/aw is in, never the directory it was started from.
    said = f"aw from the checkout {REPO}, on Python {'.'.join(str(part) for part in sys.version_info[:3])}\n"
    for cwd, program in ((tmp_path, AW), (REPO, "tools/aw")):
        result = run_aw("--version", home=home, cwd=cwd, program=program)
        assert (result.returncode, result.stdout, result.stderr) == (0, said, ""), cwd


@pytest.mark.parametrize(
    ("words", "said"),
    [
        (("hunter2",), no_such_command()),
    ],
)
def test_aw_refuses_what_is_not_built_in_one_sentence_that_repeats_nothing(tmp_path, home, words, said) -> None:
    # Every verb is built since G12: the not-built sentence is tests/unit/test_aw_cli_parse.py's, on a stand-in row.
    result = run_aw(*words, home=home, cwd=tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (1, "", said + "\n")
    assert "hunter2" not in said
