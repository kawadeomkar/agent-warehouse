"""The model of the control VM's update against the jobs it runs, tests/formal/ControlUpdate.tla, kept in step with the
code it describes (docs/architecture/engine/11-control.md §16.11; the verify skill is
.claude/skills/verify-control-update/SKILL.md).

Each action of the model follows "code:" comments that name a function of the code and quote lines of it: the lines
the action stands for. A "block:" comment's lines follow one another in the function, in their order, blank lines
aside, so that an await or a step put between them is seen too. A quoted line no longer in its function, or a block
whose lines no longer follow one another, fails here, naming the action, so a change to the code the model describes is
seen: the model is brought in step and checked again with `just formal` on a lane, or, the model
confirmed to still describe the code, the quote follows the line. The runner's words for each step, its planted breaks
and its properties are held to the model the same way. TLC itself never runs here: this reads text alone.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from types import ModuleType

from harness import REPO, load_module

TOP = REPO
MODEL = TOP / "tests" / "formal" / "ControlUpdate.tla"
RUNNER = TOP / "tools" / "formal.py"
# The steps that are systemd's or the machine's alone, with no code of the product's to quote.
UNQUOTED = {"UnitBegins", "UpdaterDies"}

CODE = re.compile(r"^\\\* (code|block): (\S+) (\S+)$")
QUOTE = re.compile(r'^\\\*   "(.*)"$')
DEFINED = re.compile(r"^([A-Z]\w*)(?:\([^)]*\))? ==")


@dataclass
class Anchor:
    path: str
    name: str
    block: bool = False
    quotes: list[str] = field(default_factory=list)


def _anchors() -> dict[str, list[Anchor]]:
    """Each definition of the model that follows code: comments, with what they name and quote."""
    found: dict[str, list[Anchor]] = {}
    waiting: list[Anchor] = []
    for line in MODEL.read_text().splitlines():
        if code := CODE.match(line):
            waiting.append(Anchor(code.group(2), code.group(3), code.group(1) == "block"))
        elif (quote := QUOTE.match(line)) and waiting:
            waiting[-1].quotes.append(re.sub(r"\\(.)", r"\1", quote.group(1)))
        elif defined := DEFINED.match(line):
            if waiting:
                found[defined.group(1)] = waiting
            waiting = []
    return found


def _source(path: str, name: str) -> str | None:
    """The source of name (a function, a class's method as Class.method, or a module's constant) in path."""
    text = (TOP / path).read_text()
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


def _in_a_block(source: str, quotes: list[str]) -> bool:
    """Whether quotes are lines of source that follow one another, each as quoted once its indentation is stripped,
    blank lines between them left out."""
    lines = [line.strip() for line in source.splitlines() if line.strip()]
    return any(lines[at : at + len(quotes)] == quotes for at in range(len(lines) - len(quotes) + 1))


def _actions() -> set[str]:
    """The actions Next takes: each name the step groups and Next list."""
    text = MODEL.read_text()
    steps = text[text.index("JobStep(j) ==") : text.index("Spec ==")]
    named = set(re.findall(r"(?<!\\)\b([A-Z]\w*)(?:\(j\))?", steps))
    return named - {"JobStep", "ServiceStep", "UpdaterStep", "Next", "Jobs"}


def _runner() -> ModuleType:
    return load_module(RUNNER, "formal_runner")


def test_each_quoted_line_is_still_in_its_function() -> None:
    """A quote that no longer matches names the action to bring in step with the code, or to move the quote for."""
    missing = []
    for action, anchors in sorted(_anchors().items()):
        for anchor in anchors:
            source = _source(anchor.path, anchor.name)
            if source is None:
                missing.append(f"{action}: {anchor.path} has no {anchor.name}")
                continue
            missing += [
                f"{action}: {anchor.path} {anchor.name} no longer has {quote!r}"
                for quote in anchor.quotes
                if quote not in source
            ]
            apart = anchor.block and not _in_a_block(source, anchor.quotes)
            if apart and all(quote in source for quote in anchor.quotes):
                missing.append(f"{action}: {anchor.path} {anchor.name} has the block's lines apart")
    assert not missing, "the model's code quotes no longer match:\n" + "\n".join(missing)


def test_each_action_quotes_the_code_it_stands_for() -> None:
    anchors = _anchors()
    unquoted = sorted(action for action in _actions() - UNQUOTED if not any(a.quotes for a in anchors.get(action, [])))
    assert not unquoted, f"actions with no code quoted: {unquoted}"
    assert UNQUOTED <= _actions()


def test_the_runner_tells_each_step_the_model_or_a_planted_break_takes_and_no_other() -> None:
    runner = _runner()
    planted = "".join(new for each in runner.BREAKS for _, new in each.edits)
    steps = set(re.findall(r'<<"(\w+)"', MODEL.read_text() + planted))
    told = set(runner.SAID)
    assert steps - told == set(), f"steps the runner does not tell: {sorted(steps - told)}"
    assert told - steps == set(), f"words for steps the model no longer takes: {sorted(told - steps)}"


def test_each_property_the_runner_checks_is_the_models() -> None:
    text = MODEL.read_text()
    runner = _runner()
    absent = [name for name in runner.PROPERTIES if not re.search(rf"^{name} ==", text, re.M)]
    assert not absent, f"properties the model does not define: {absent}"
    assert {prop for prop, _ in runner.KNOWN} <= set(runner.PROPERTIES)


def test_a_known_finding_is_one_whose_counterexample_takes_its_steps_in_their_order() -> None:
    # KNOWN names a finding by the steps its counterexample takes, so that another failure of the same property is
    # not taken for it: each mark is a step the runner tells, and they must come in their order, others between.
    runner = _runner()
    for known in runner.KNOWN.values():
        assert known.marks and set(known.marks) <= set(runner.SAID), known
    assert runner.marked(["init", "drain_stop", "drain_empty", "switch", "begins"], ("drain_empty", "begins"))
    assert not runner.marked(["init", "begins", "drain_empty", "switch"], ("drain_empty", "begins"))
    assert not runner.marked(["init", "cancelling", "cancel_kept"], ("cancel_unfound",))


def test_a_block_is_lines_that_follow_one_another() -> None:
    source = "def f():\n    a = 1\n\n    if a:\n        return False\n    await b()\n    return False\n"
    assert _in_a_block(source, ["a = 1", "if a:", "return False"])
    assert not _in_a_block(source, ["a = 1", "return False"])
    assert not _in_a_block(source, ["if a:", "await b()"])


def test_each_planted_break_changes_the_model_where_it_says() -> None:
    """Each break's edits match the model once each, so `just formal --breaks` runs every one."""
    text = MODEL.read_text()
    runner = _runner()
    stale = [f"{each.name}: {old!r}" for each in runner.BREAKS for old, _ in each.edits if text.count(old) != 1]
    assert not stale, "breaks whose edit no longer matches the model once:\n" + "\n".join(stale)
    assert {each.prop for each in runner.BREAKS} <= set(runner.PROPERTIES)


def test_tlc_and_java_are_each_pinned_to_one_version() -> None:
    runner = _runner()
    assert f"/v{runner.TLA_VERSION}/" in runner.TLA_URL
    assert re.fullmatch(r"[0-9a-f]{64}", runner.TLA_SHA256)
    tag = runner.JAVA_VERSION.replace("+", "_")
    for name, sha256 in runner.JAVA.values():
        assert f"_{tag}." in name and re.fullmatch(r"[0-9a-f]{64}", sha256)
    assert runner.JAVA_VERSION.replace("+", "%2B") in runner.JAVA_URL
