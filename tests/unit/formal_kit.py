"""What the quote tests of tests/formal/'s models share (test_control_update_model.py, test_fleet_ownership_model.py).

Each action of a model follows "code:" comments that name a function of the code and quote lines of it: the lines the
action stands for. A "block:" comment's lines follow one another in the function, in their order, blank lines aside,
so that an await or a step put between them is seen too. The runner, tools/formal.py, reads those comments, as its
--covers does for CI's formal job, and gives each model's words, breaks and properties; this finds the functions they
name and says which quotes no longer match. TLC itself never runs here: this reads text alone.
"""

from __future__ import annotations

import ast
import functools
import re
from pathlib import Path
from types import ModuleType
from typing import Any

from harness import REPO, load_module

RUNNER = REPO / "tools" / "formal.py"

STEP = re.compile(r'<<"(\w+)"')


@functools.cache
def runner() -> ModuleType:
    return load_module(RUNNER, "formal_runner")


def anchors(model: Path) -> dict[str, list[Any]]:
    """Each definition of model that follows code: comments, with what they name and quote: the runner's reading,
    the one CI's formal job takes its files from."""
    return runner().anchors(model)


def source(path: str, name: str) -> str | None:
    """The source of name (a function, a class's method as Class.method, or a module's constant) in path."""
    text = (REPO / path).read_text()
    nodes: list[ast.AST] = list(ast.parse(text).body)
    for part in name.split("."):
        match = None
        for node in nodes:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == part:
                match = node
            targets = node.targets if isinstance(node, ast.Assign) else [getattr(node, "target", None)]
            if isinstance(node, (ast.Assign, ast.AnnAssign)) and any(
                isinstance(target, ast.Name) and target.id == part for target in targets
            ):
                match = node
        if match is None:
            return None
        nodes = list(getattr(match, "body", []))
        found = match
    return ast.get_source_segment(text, found)


def in_a_block(source: str, quotes: list[str]) -> bool:
    """Whether quotes are lines of source that follow one another, each as quoted once its indentation is stripped,
    blank lines between them left out."""
    lines = [line.strip() for line in source.splitlines() if line.strip()]
    return any(lines[at : at + len(quotes)] == quotes for at in range(len(lines) - len(quotes) + 1))


def unmatched(model: Path) -> list[str]:
    """Each quote of model no longer in its function, each function no longer there, and each block whose lines no
    longer follow one another, naming the action to bring in step with the code or to move the quote for."""
    missing = []
    for action, found in sorted(anchors(model).items()):
        for anchor in found:
            code = source(anchor.path, anchor.name)
            if code is None:
                missing.append(f"{action}: {anchor.path} has no {anchor.name}")
                continue
            missing += [
                f"{action}: {anchor.path} {anchor.name} no longer has {quote!r}"
                for quote in anchor.quotes
                if quote not in code
            ]
            apart = anchor.block and not in_a_block(code, anchor.quotes)
            if apart and all(quote in code for quote in anchor.quotes):
                missing.append(f"{action}: {anchor.path} {anchor.name} has the block's lines apart")
    return missing


def steps(text: str) -> set[str]:
    """The steps text names by their tags, as each action's last' writes them."""
    return set(STEP.findall(text))
