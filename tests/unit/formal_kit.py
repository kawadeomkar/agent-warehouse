"""What the quote tests of tests/formal/'s models share (test_control_update_model.py, test_fleet_ownership_model.py).

Each action of a model follows "code:" comments that name a function of the code and quote lines of it: the lines the
action stands for. A "block:" comment's lines follow one another in the function, in their order, blank lines aside,
so that an await or a step put between them is seen too. This reads those comments, finds the functions they name,
and says which quotes no longer match; the runner, tools/formal.py, gives each model's words, breaks and properties.
TLC itself never runs here: this reads text alone.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType

from harness import REPO, load_module

RUNNER = REPO / "tools" / "formal.py"

CODE = re.compile(r"^\\\* (code|block): (\S+) (\S+)$")
QUOTE = re.compile(r'^\\\*   "(.*)"$')
DEFINED = re.compile(r"^([A-Z]\w*)(?:\([^)]*\))? ==")
STEP = re.compile(r'<<"(\w+)"')


@dataclass
class Anchor:
    path: str
    name: str
    block: bool = False
    quotes: list[str] = field(default_factory=list)


def runner() -> ModuleType:
    return load_module(RUNNER, "formal_runner")


def anchors(model: Path) -> dict[str, list[Anchor]]:
    """Each definition of model that follows code: comments, with what they name and quote."""
    found: dict[str, list[Anchor]] = {}
    waiting: list[Anchor] = []
    for line in model.read_text().splitlines():
        if code := CODE.match(line):
            waiting.append(Anchor(code.group(2), code.group(3), code.group(1) == "block"))
        elif (quote := QUOTE.match(line)) and waiting:
            waiting[-1].quotes.append(re.sub(r"\\(.)", r"\1", quote.group(1)))
        elif defined := DEFINED.match(line):
            if waiting:
                found[defined.group(1)] = waiting
            waiting = []
    return found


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
