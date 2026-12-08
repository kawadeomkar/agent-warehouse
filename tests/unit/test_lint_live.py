"""`just lint` drawn live: the real recipe, each check behind tools/live, at a pseudo-terminal of the test's own.

The checks are test_justfile.py's stand-ins (_linters: BIN, UV, LOG_DIR and LIVE_DIR in the test's directory), each
saying a few lines; tools/live runs with the environment's Python. What a person sees: the checks as rows, each to
come until it runs, the running one's last line; a check that fails, its end whole above and the checks it left
unrun named; the region gone, the state removed, and every line the checks said in the run's log
(docs/architecture/custom-code.md §7.8).
"""

from __future__ import annotations

import re
import sys

import live_kit as kit
import pytest
from test_justfile import JUST, JUSTFILE, _env, _linters, _merged, _stand_in

SAYS = 'for n in 1 2 3; do echo "{tool}: checked file-$n"; sleep 0.1; done'


def _drawn_just(root, settings, *words, says, logs, timeout=120):
    """just with test_justfile's settings, then words, at a pseudo-terminal of its own: each linter in root/bin a
    stand-in whose body is says(tool), and tools/live run by the environment's Python. Its log is every log in
    root/logs that matches logs, in their order: the run's own."""
    # The environment's Python itself, its packages with it: a link to it elsewhere finds no virtualenv.
    (root / "bin" / "python").unlink()
    (root / "bin" / "python").write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    (root / "bin" / "python").chmod(0o755)
    for tool in ("yamllint", "ansible-lint", "ruff", "pyrefly", "ansible-playbook", "pre-commit"):
        _stand_in(root / "bin", tool, says(tool))
    env = kit.environment(root, "", **_env())
    env.pop("ANSIBLE_LOG_PATH")
    ran = kit.at_a_terminal([JUST, *_merged(settings), *words], kit.REPO, env, timeout=timeout)
    ran.log = "".join(log.read_text() for log in sorted((root / "logs").glob(logs)))
    return ran


def _lint(root, *args, fails="", settings_too=()):
    def says(tool):
        return SAYS.format(tool=tool) + (f'\necho "{tool}: something is wrong"; exit 2' if tool == fails else "")

    return _drawn_just(root, _linters(root), *settings_too, "lint", *args, says=says, logs="*-lint.log")


@pytest.fixture(scope="module")
def passed(tmp_path_factory):
    return _lint(tmp_path_factory.mktemp("lint_passed"), "yaml", "ansible", "python")


@pytest.fixture(scope="module")
def failed(tmp_path_factory):
    return _lint(tmp_path_factory.mktemp("lint_failed"), "yaml", "ansible", "python", "syntax", fails="ansible-lint")


def test_lint_is_drawn_as_its_checks_each_to_come_until_it_runs(passed):
    assert passed.rc == 0, passed.text
    passed.assert_drawn_and_gone()
    first = next(frame for frame in passed.frames if " yaml " in frame)
    assert re.search(r"^ ○ ansible\s*$", first, re.M) and re.search(r"^ ○ python\s*$", first, re.M), first
    assert any("yamllint: checked file-" in frame for frame in passed.frames), "the running check's last line"
    assert not any(re.search(r"\d+/\d+", frame) for frame in passed.frames), "a check is one command: no counts"
    screen = passed.transcript
    assert re.search(r"^agent-warehouse  lint yaml ansible python · done in \d+ s · ", screen, re.M), screen
    table = passed.table("CHECKS")
    assert [line.split()[1] for line in table.splitlines()[1:]] == ["yaml", "ansible", "python"], table


def test_every_line_a_check_said_is_in_the_run_s_one_log(passed):
    for tool in ("yamllint", "ansible-lint", "ruff"):
        assert f"| {tool}: checked file-3\n" in passed.log, passed.log
    assert "agent-warehouse  lint yaml ansible python · done in" in passed.log


def test_a_check_that_fails_is_said_whole_and_what_it_left_unrun_named(failed):
    # The check's own exit code, through the trap that says the run's end.
    assert failed.rc == 2, failed.text
    failed.assert_drawn_and_gone()
    screen = failed.transcript
    assert re.search(r"^✗ ansible: ansible-lint \(.*\) · exit 2$", screen, re.M), screen
    assert "    ansible-lint: something is wrong" in screen
    head = r"^agent-warehouse  lint yaml ansible python syntax · failed after \d+ s at ansible"
    assert re.search(head, screen, re.M), screen
    assert re.search(r"^ not run  python · syntax$", screen, re.M), screen
    assert failed.screen.titles[-1] == "lint yaml ansible python syntax · failed"


def test_the_types_check_is_a_row_of_its_own_after_python(tmp_path):
    ran = _lint(tmp_path, "types", "python")
    assert ran.rc == 0, ran.text
    table = ran.table("CHECKS")
    assert [line.split()[1] for line in table.splitlines()[1:]] == ["python", "types"], table
    assert "| pyrefly: checked file-3\n" in ran.log, ran.log


def test_a_just_that_is_not_the_pinned_one_leaves_its_check_out_and_the_run_done(tmp_path):
    # Only the just CI pins checks the justfile's format: with another, the check is no step of the run, not one
    # it stopped before.
    ran = _lint(tmp_path, "just", "yaml", settings_too=["just_pin=0.0.1"])
    assert ran.rc == 0, ran.text
    screen = ran.transcript
    assert re.search(r"^agent-warehouse  lint just yaml · done in \d+ s · ", screen, re.M), screen
    assert "not run" not in screen and "just: not checked" in screen, screen


def test_the_justfile_hands_tools_live_no_ansible_args_so_lint_is_drawn(tmp_path):
    # ANSIBLE_ARGS went with the product's recipes (K14), whose -v passed every check through: lint is drawn.
    assert "ANSIBLE_ARGS" not in JUSTFILE.read_text() and "--ansible-args" not in JUSTFILE.read_text()
    ran = _lint(tmp_path, "yaml")
    assert ran.rc == 0 and kit.SYNC_ON in ran.raw, ran.text
