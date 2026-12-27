"""The model of who may change the fleet's machines, tests/formal/FleetOwnership.tla, kept in step with the code it
describes (docs/architecture/engine/11-control.md §16.11; the verify skill is
.claude/skills/verify-fleet-ownership/SKILL.md): the hand-over, the take, the scheduled export, the retire, the
take-over and the re-key, against the pool's mark, the records, the controller's store and hold and one job.

A quoted line no longer in its function, or a block whose lines no longer follow one another, fails here, naming the
action, so a change to the code the model describes is seen: the model is brought in step and checked again with
`just formal` on a lane, or, the model confirmed to still describe the code, the quote follows the line. The runner's
words for each step, its planted breaks and its properties are held to the model the same way (formal_kit.py reads
the quotes; test_control_update_model.py holds the pins both models share). TLC itself never runs here.
"""

from __future__ import annotations

import re
from typing import Any

from formal_kit import anchors, runner, steps, unmatched
from harness import REPO

MODEL = REPO / "tests" / "formal" / "FleetOwnership.tla"
# The person's choice of a command and the world's faults, with no code of the product's to quote.
UNQUOTED = {"Run", "Stop", "CtrlStops", "CtrlBoots"}


def _model() -> Any:
    """The runner's model whose module this test holds."""
    (model,) = [each for each in runner().MODELS if each.path == MODEL]
    return model


def _actions() -> set[str]:
    """The actions Next takes: each name the step groups list, their comments left out."""
    text = MODEL.read_text()
    listed = text[text.index("HereStep ==") : text.index("Fair ==")]
    code = "\n".join(line for line in listed.splitlines() if not line.lstrip().startswith("\\*"))
    named = set(re.findall(r"(?<!\\)\b([A-Z]\w*)", code))
    return named - {"HereStep", "ThereStep", "WorldStep", "Next", "Commands", "VMs", "Mach"}


def test_each_quoted_line_is_still_in_its_function() -> None:
    """A quote that no longer matches names the action to bring in step with the code, or to move the quote for."""
    missing = unmatched(MODEL)
    assert not missing, "the model's code quotes no longer match:\n" + "\n".join(missing)


def test_each_action_quotes_the_code_it_stands_for() -> None:
    found = anchors(MODEL)
    unquoted = sorted(action for action in _actions() - UNQUOTED if not any(a.quotes for a in found.get(action, [])))
    assert not unquoted, f"actions with no code quoted: {unquoted}"
    assert UNQUOTED <= _actions()


def test_the_runner_tells_each_step_the_model_or_a_planted_break_takes_and_no_other() -> None:
    model = _model()
    edits = [*(each.edits for each in model.breaks), *(known.closed for known in model.known.values())]
    planted = "".join(new for each in edits for _, new in each)
    taken = steps(MODEL.read_text() + planted)
    told = set(model.said)
    assert taken - told == set(), f"steps the runner does not tell: {sorted(taken - told)}"
    assert told - taken == set(), f"words for steps the model no longer takes: {sorted(told - taken)}"


def test_each_property_the_runner_checks_is_the_models_and_no_other_models() -> None:
    # `just formal NAME` finds a property or a break by its name in whichever model has it, so no name is two models'.
    model, text = _model(), MODEL.read_text()
    absent = [name for name in model.properties if not re.search(rf"^{name} ==", text, re.M)]
    assert not absent, f"properties the model does not define: {absent}"
    assert {prop for prop, _ in model.known} <= set(model.properties)
    for names in (lambda each: set(each.properties), lambda each: {b.name for b in each.breaks}):
        seen = [names(each) for each in runner().MODELS]
        assert sum(map(len, seen)) == len(set().union(*seen)), "a name two models share"


def test_a_known_finding_takes_steps_the_runner_tells_and_closes_where_its_edits_say() -> None:
    """Each known finding's steps are the runner's, under a setting its property is checked under, and it carries the
    edits that close it, each matching the model once, which `just formal --breaks` checks its property under."""
    model, text = _model(), MODEL.read_text()
    for (prop, setting), known in model.known.items():
        for marks in (known.marks, *known.also):
            assert marks and set(marks) <= set(model.said), known
        assert setting in model.properties[prop].settings, prop
        assert known.closed, f"{prop}'s known finding closes nothing, so another failure of it could hide behind it"
        made = text
        for old, new in known.closed:
            assert made.count(old) == 1, f"{prop}'s closing no longer matches the model once: {old!r}"
            made = made.replace(old, new)


def test_each_planted_break_changes_the_model_where_it_says() -> None:
    """Each break's edits match the model once each, made after the edits that close its property's known finding,
    under a setting its property is checked under, so `just formal --breaks` runs every one."""
    text, model, formal = MODEL.read_text(), _model(), runner()
    stale: list[str] = []
    for each in model.breaks:
        made = text
        for whose, edits in (("closing", formal.closing(model, each.prop, each.setting)), ("its own", each.edits)):
            stale += [f"{each.name}, {whose}: {old!r}" for old, _ in edits if made.count(old) != 1]
            for old, new in edits:
                made = made.replace(old, new)
    assert not stale, "breaks whose edit no longer matches the model once:\n" + "\n".join(stale)
    unchecked = [each.name for each in model.breaks if each.setting not in model.properties[each.prop].settings]
    assert not unchecked, f"breaks under a setting their property is not checked under: {unchecked}"
