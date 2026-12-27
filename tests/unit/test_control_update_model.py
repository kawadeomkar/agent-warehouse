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

import re

from formal_kit import anchors, in_a_block, runner, steps, unmatched
from harness import REPO

MODEL = REPO / "tests" / "formal" / "ControlUpdate.tla"
# The steps that are systemd's or the machine's alone, with no code of the product's to quote.
UNQUOTED = {"UnitBegins", "UpdaterDies"}


def _actions() -> set[str]:
    """The actions Next takes: each name the step groups and Next list."""
    text = MODEL.read_text()
    listed = text[text.index("JobStep(j) ==") : text.index("Spec ==")]
    named = set(re.findall(r"(?<!\\)\b([A-Z]\w*)(?:\(j\))?", listed))
    return named - {"JobStep", "ServiceStep", "UpdaterStep", "Next", "Jobs"}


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
    formal = runner()
    planted = "".join(new for each in formal.BREAKS for _, new in each.edits)
    taken = steps(MODEL.read_text() + planted)
    told = set(formal.SAID)
    assert taken - told == set(), f"steps the runner does not tell: {sorted(taken - told)}"
    assert told - taken == set(), f"words for steps the model no longer takes: {sorted(told - taken)}"


def test_each_property_the_runner_checks_is_the_models() -> None:
    text = MODEL.read_text()
    formal = runner()
    absent = [name for name in formal.PROPERTIES if not re.search(rf"^{name} ==", text, re.M)]
    assert not absent, f"properties the model does not define: {absent}"
    assert {prop for prop, _ in formal.KNOWN} <= set(formal.PROPERTIES)


def test_a_known_finding_is_one_whose_counterexample_takes_its_steps_in_their_order() -> None:
    # KNOWN names a finding by the steps its counterexample takes, so that another failure of the same property is
    # not taken for it: each mark is a step the runner tells, and they must come in their order, others between.
    formal = runner()
    for known in formal.KNOWN.values():
        assert known.marks and set(known.marks) <= set(formal.SAID), known
    assert formal.marked(["init", "drain_stop", "drain_empty", "switch", "begins"], ("drain_empty", "begins"))
    assert not formal.marked(["init", "begins", "drain_empty", "switch"], ("drain_empty", "begins"))
    assert not formal.marked(["init", "cancelling", "cancel_kept"], ("cancel_unfound",))


def test_a_block_is_lines_that_follow_one_another() -> None:
    source = "def f():\n    a = 1\n\n    if a:\n        return False\n    await b()\n    return False\n"
    assert in_a_block(source, ["a = 1", "if a:", "return False"])
    assert not in_a_block(source, ["a = 1", "return False"])
    assert not in_a_block(source, ["if a:", "await b()"])


def test_each_planted_break_changes_the_model_where_it_says() -> None:
    """Each break's edits match the model once each, so `just formal --breaks` runs every one."""
    text = MODEL.read_text()
    formal = runner()
    stale = [f"{each.name}: {old!r}" for each in formal.BREAKS for old, _ in each.edits if text.count(old) != 1]
    assert not stale, "breaks whose edit no longer matches the model once:\n" + "\n".join(stale)
    assert {each.prop for each in formal.BREAKS} <= set(formal.PROPERTIES)


def test_tlc_and_java_are_each_pinned_to_one_version() -> None:
    formal = runner()
    assert f"/v{formal.TLA_VERSION}/" in formal.TLA_URL
    assert re.fullmatch(r"[0-9a-f]{64}", formal.TLA_SHA256)
    tag = formal.JAVA_VERSION.replace("+", "_")
    for name, sha256 in formal.JAVA.values():
        assert f"_{tag}." in name and re.fullmatch(r"[0-9a-f]{64}", sha256)
    assert formal.JAVA_VERSION.replace("+", "%2B") in formal.JAVA_URL
