"""A live run of the repository's tasks, as drawn: lib/claude_vm/run/model.py and tui/run.py, fed as run/parts.py
feeds them, with the time given.

A Run is what a drawn run keeps - its stages, each step's tasks - and every frame, line and summary is worked out from
it alone, so each is checked here without a child: what a running, a failed and a finished `just test` and `just lint`
look like, that no line is wider than the terminal at any width, and that a frame folds to the height
(docs/architecture/custom-code.md §7.5). The declarations are run/recipes.py's own, which tests/unit/test_test_live.py
holds to the justfile's tasks. The region that draws it is test_live_region.py's, the lines' helpers test_screen.py's.
"""

from __future__ import annotations

import re
import time

import pytest

from claude_vm.run import recipes
from claude_vm.tui import run as drawn

STARTED = time.mktime((2026, 10, 25, 9, 30, 0, 0, 0, -1))
LOG = ".logs/20261025-093000-test.log"
SGR = re.compile(r"\x1b\[[0-9;]*m")


def _plain(lines):
    return [SGR.sub("", line) for line in lines]


class Parts:
    """A run fed as its parts feed it (run/parts.py): each of lint's checks a command, each test a task beside the
    others, the clock moved by each."""

    def __init__(self, title="test", stages=("lint", "unit")):
        self.run = drawn.Run(title, 0.0, log=LOG, started_at=STARTED)
        self.run.parts = True
        self.run.planned_stages(stages)
        self.run.planned("lint", recipes.LINT)
        self.now = 0.0

    def check(self, step, took=1.0, outcome="ok"):
        """One of lint's checks, run and ended: outcome None leaves it running."""
        task = self.run.command("lint", step, f"{step} check", self.now)
        self.now += took
        if outcome is not None:
            self.run.result(task.key, "localhost", outcome, self.now)
        return task

    def unit(self, count):
        """The unit tests' part, once pytest has collected count tests."""
        self.run.part("unit", None)
        self.run.expect("unit", None, count)

    def test(self, name, took=1.0, outcome="ok"):
        task = self.run.parallel(f"test:{name}", name, self.now)
        self.now += took
        if outcome is not None:
            self.run.result(task.key, "localhost", outcome, self.now)
        return task

    def to_unit(self):
        """lint passed, and the unit tests under way: five of eight ended and the sixth running."""
        for step in recipes.LINT:
            self.check(step, took=2.0)
        self.unit(8)
        for number in range(5):
            self.test(f"test_{number}")
        self.test("test_running", took=0, outcome=None)
        return self

    def into_lint(self):
        """lint under way: three checks passed and python's running."""
        for step in recipes.LINT[:3]:
            self.check(step)
        self.check("python", took=0, outcome=None)
        return self


def test_a_running_frame_shows_the_stages_the_running_stage_s_tests_and_where_the_run_is():
    parts = Parts().to_unit()
    lines = parts.run.frame(parts.now + 2.5, 100, 40, "⠋", color=False)
    started = time.strftime("%H:%M", time.localtime(STARTED))
    assert lines[0] == f"agent-warehouse  test · started {started}"
    assert lines[1] == ""
    text = "\n".join(lines)
    # lint ended whole; unit runs at six of the eight tests pytest collected, the one running its window.
    assert re.search(r"^ ✓ lint +█{20} +9/9 .* no changes +18 s$", text, re.M), text
    assert re.search(r"^ ⠋ unit +█{15}░{5} +6/8 +0:07$", text, re.M), text
    window = [line.strip() for line in lines if line.startswith(" " * 9)]
    assert len(window) == 1 and window[0].startswith("⠋ test_running") and window[0].endswith("0:02"), window
    assert lines[-2] == ""
    assert lines[-1] == f"⠋ 0:25 · stage 2 of 2 · {LOG}"
    # 15 tasks reached of 17: lint's 9 and unit's 8.
    assert parts.run.title_text(parts.now) == "test · unit 88%"


def test_colour_is_on_the_screen_only_when_asked_for():
    parts = Parts().to_unit()
    coloured = parts.run.frame(parts.now, 100, 40, "⠋", color=True)
    plain = parts.run.frame(parts.now, 100, 40, "⠋", color=False)
    assert any("\x1b[" in line for line in coloured)
    assert not any("\x1b" in line for line in plain)
    assert _plain(coloured) == plain


@pytest.mark.parametrize("cols", [30, 40, 51, 52, 63, 64, 79, 80, 100, 200])
@pytest.mark.parametrize("rows", [6, 10, 14, 24, 50])
def test_no_line_of_a_frame_is_wider_than_the_terminal_and_a_frame_folds_to_its_height(cols, rows):
    parts = Parts(stages=("lint", "unit", "role", "system", "molecule")).into_lint()
    lines = _plain(parts.run.frame(parts.now, cols, rows, "⠋", color=True))
    assert all(len(line) <= cols - 1 for line in lines), [line for line in lines if len(line) > cols - 1]
    if rows >= 14:
        assert len(lines) <= rows - 1, "\n".join(lines)


def test_a_folded_frame_says_what_is_to_come_on_one_line():
    parts = Parts(stages=("lint", "unit", "role")).into_lint()
    lines = parts.run.frame(parts.now, 100, 10, "⠋", color=False)
    assert "     ○ then types, comments, just, syntax, hooks" in lines
    assert " ○ then unit, role" in lines


def test_a_failed_check_marks_its_step_and_stage_and_the_summary_says_where_the_run_stopped():
    parts = Parts()
    for step in recipes.LINT[:3]:
        parts.check(step)
    parts.check("python", outcome="failed")
    lines = parts.run.frame(parts.now, 100, 40, "⠋", color=False)
    assert any(line.startswith(" ✗ lint") for line in lines)
    assert any(line.startswith("     ✗ python") for line in lines)
    assert any(line.strip().startswith("✗ python check") for line in lines)
    parts.run.end(parts.now, failed=True)
    summary = parts.run.summary(parts.now, 100, color=False, failed_hosts=["localhost"])
    assert summary[0].startswith("agent-warehouse  test · failed after 4 s at python · ")
    assert any(line.startswith(" ✗ lint") for line in summary)
    assert " not run  unit" in summary
    assert summary[summary.index("FAILED") + 1] == " ✗ python  python check"
    assert summary[-1] == f"4 tasks · 1 failed · log {LOG}"


def test_output_that_is_not_a_terminal_gets_a_line_as_each_step_and_stage_ends_once():
    parts = Parts()
    parts.check("lock", took=0.4)
    assert parts.run.ended_lines(parts.now) == []
    parts.check("yaml", took=0.6)
    assert parts.run.ended_lines(parts.now) == [f"✓ {'lint / lock':<28} {'1 task':<36} 0.4 s"]
    assert parts.run.ended_lines(parts.now) == []
    for step in recipes.LINT[2:]:
        parts.check(step)
    parts.unit(1)
    parts.test("test_a", outcome="failed")
    ended = parts.run.ended_lines(parts.now)
    assert [line.split()[1] for line in ended[:-1]] == ["lint"] * 8
    assert ended[-1] == f"✓ {'lint':<28} {'9 tasks':<36} 8.0 s"
    assert parts.run.ended_lines(parts.now, final=True) == [f"✗ {'unit':<28} {'1 task · 1 failed':<36} 1.0 s"]


def test_a_failed_run_says_so_in_the_title():
    parts = Parts().to_unit()
    parts.run.end(parts.now, failed=True)
    assert parts.run.title_text(parts.now) == "test · failed"


def test_a_title_follows_the_run_to_done():
    parts = Parts(title="lint", stages=("lint",))
    assert parts.run.title_text(0) == "lint"
    parts.check("lock")
    # lint is drawn as its checks: where it is, the check, and 1 of its 9.
    assert parts.run.title_text(parts.now) == "lint · lock 11%"
    parts.run.end(parts.now)
    assert parts.run.title_text(parts.now) == "lint · done"


def test_the_titles_percentage_never_falls_when_a_count_grows():
    parts = Parts()
    for step in recipes.LINT:
        parts.check(step)
    parts.unit(8)
    for number in range(4):
        parts.test(f"test_{number}")
    before = int(parts.run.title_text(parts.now).rsplit(" ", 1)[1].rstrip("%"))
    parts.run.expect("unit", None, 40)
    after = int(parts.run.title_text(parts.now).rsplit(" ", 1)[1].rstrip("%"))
    assert after >= before


def test_a_run_in_parts_shows_no_percentage_while_a_listed_stage_has_no_size():
    run = drawn.Run("test", 0.0, recipe=recipes.RECIPES["test"])
    run.parts = True
    run.planned_stages(["lint", "unit"])
    run.planned("lint", ["lock", "yaml"])
    task = run.command("lint", "lock", "uv", 0.0)
    run.result(task.key, "localhost", "ok", 1.0)
    run.command("lint", "yaml", "yamllint", 1.0)
    # unit, listed, has no size yet: where the run is, and no percentage that would read whole at lint's end.
    assert run.title_text(1.5) == "test · lint"
    run.part("unit", None)
    run.expect("unit", None, 2000)
    run.parallel("test:a", "test_a", 2.0)
    assert re.fullmatch(r"test · unit \d+%", run.title_text(2.5)), run.title_text(2.5)
