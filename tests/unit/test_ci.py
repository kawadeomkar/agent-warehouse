"""The CI workflow's gate, and the releases: each workflow's own script run on what GitHub would hand it.

`CI result`, the one check branch protection requires, holds every other job to it. Required alone, it fails open
where a list of required job names failed closed: a job added to the workflow and left out of its `needs`, or one
allowed to fail, could fail and the pull request still merge. So the job set is held here, and so is the Molecule
image every scenario runs, pinned by digest, which the weekly canary runs unpinned, and the wait for its containers'
boot that every scenario starts with, since the boot empties /tmp under a module's payload.

A release is an annotated SemVer tag on main (release.yml), signed under its own name by a key release_signers names
at its commit, its notes the pull requests merged since the last one, grouped by the label labels.yml gives each from
its title's tag (.github/release.yml). Their scripts run here against a stand-in gh, which records what it was asked,
and a scratch repository with keys of the test's own, never GitHub. What a version
number promises about, as CONTRIBUTING.md lists it, is held to the justfile.
"""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import tomllib
import yaml
from harness import GIT_ENV, load_module
from molecule.constants import DEFAULT_CONFIG

from claude_vm.cli import release
from claude_vm.fleet import registry

REPO = Path(__file__).resolve().parents[2]
WORKFLOW = yaml.safe_load((REPO / ".github" / "workflows" / "ci.yml").read_text())
JOBS = WORKFLOW["jobs"]
RESULT = JOBS["result"]
# Not part of the gate: the canary runs on the weekly schedule against the unpinned image and may fail on purpose; the
# trials of the runs layer run by hand alone, on a manual run with trials set, and keep their findings.
OUTSIDE = {"canary", "trials"}
NEEDS_JQ = pytest.mark.skipif(shutil.which("jq") is None, reason="jq is not installed (GitHub's runners have it)")


def test_ci_result_needs_every_job_but_the_canary():
    gate = set(JOBS) - {"result"} - OUTSIDE
    assert RESULT["name"] == "CI result"
    assert set(RESULT["needs"]) == gate, (sorted(RESULT["needs"]), sorted(gate))


def test_ci_result_runs_whatever_its_jobs_did():
    # Without always() a failed job skips it, and a skipped required check passes. The area stack's gate alone skips
    # it, on a pull request of the stack, where no job runs (the tests below).
    assert RESULT["if"] == f"always() && {STACK_GATE}"


def test_no_job_of_the_gate_can_fail_and_still_succeed():
    # continue-on-error makes a failure a success in `needs`, whether set on the job or one of its steps.
    for name in set(JOBS) - OUTSIDE:
        job = JOBS[name]
        assert "continue-on-error" not in job, name
        for step in job.get("steps", []):
            assert "continue-on-error" not in step, (name, step.get("name"))


# The engine's tries: a half GitHub found no runner for runs again in the next, each try's job read from the jobs before
# it by one step, which CI result takes too; and the pattern by which the gate knows a try's job by its key.
TRIES = ["engine", "engine-2", "engine-3"]
READERS = ["runners-1", "runners-2"]
TRY_KEY = "^engine(-[0-9]+)?$"
HALVES = JOBS["runners-1"]["steps"][0]


def _half(os_: str, python: str, half: int, tries: int = 1, ran: bool = True, ended: str = "success") -> dict:
    """A half as the reading writes it: run when a try had a step, no runner when every try was cancelled with none.
    ended is its tries' ends, as the reading joins them; the one that ran is the last, as the tries make them."""
    failed = ran and ended.rpartition(", ")[2] != "success"
    norunner = not ran and ended == "cancelled"
    return {"os": os_, "python": python, "half": half, "tries": tries, "ran": ran, "failed": failed} | {
        "norunner": norunner,
        "ended": ended,
    }


def _matrix_halves() -> list[tuple[str, str, int]]:
    """Every half the engine job's matrix makes: its rows crossed, less what it excludes."""
    matrix = JOBS["engine"]["strategy"]["matrix"]
    rows = [(os_, python, half) for os_ in matrix["os"] for python in matrix["python"] for half in matrix["half"]]
    left_out = {(each["os"], each["python"]) for each in matrix["exclude"]}
    return [row for row in rows if row[:2] not in left_out]


EVERY_HALF_PASSED = [_half(*row) for row in _matrix_halves()]


def _but(changed: dict) -> list[dict]:
    """Every half passed but one, changed as given."""
    key = (changed["os"], changed["python"], changed["half"])
    return [changed if (each["os"], each["python"], each["half"]) == key else each for each in EVERY_HALF_PASSED]


MAC = ("macos-26", "3.14", 2)
LINUX = ("ubuntu-latest", "3.13", 1)
SAID_NO_RUNNER = "got no runner (tries: 3): GitHub found no hosted runner for it, and none of its tests ran"


@NEEDS_JQ
@pytest.mark.parametrize(
    ("results", "halves", "cancelled", "passes", "said"),
    [
        ({}, EVERY_HALF_PASSED, False, True, []),
        ({"dependency-review": "skipped"}, EVERY_HALF_PASSED, False, True, []),
        ({"molecule": "failure"}, EVERY_HALF_PASSED, False, False, []),
        # A half with no runner at its first try, run at its second: the engine job's cancel is the try's, not a fault.
        (
            {"engine": "cancelled", "engine-3": "skipped"},
            _but(_half(*MAC, tries=2, ended="cancelled, success")),
            False,
            True,
            ["Engine tests (macos-26, Python 3.14, 2/2) ran at try 2, after GitHub found no runner for it"],
        ),
        # The owner's word of 2026-12-24, "Name it, don't fail": a macOS half no try got a runner for passes, named.
        (
            {"engine": "cancelled", "engine-2": "cancelled", "engine-3": "cancelled"},
            _but(_half(*MAC, tries=3, ran=False, ended="cancelled")),
            False,
            True,
            [f"::warning::Engine tests (macos-26, Python 3.14, 2/2) {SAID_NO_RUNNER}"],
        ),
        # An Ubuntu half with no runner still fails, named as an error.
        (
            {"engine": "cancelled", "engine-2": "cancelled", "engine-3": "cancelled"},
            _but(_half(*LINUX, tries=3, ran=False, ended="cancelled")),
            False,
            False,
            [f"::error::Engine tests (ubuntu-latest, Python 3.13, 1/2) {SAID_NO_RUNNER}"],
        ),
        # In a cancelled run a half no runner took was the run's cancelling, never GitHub's want of a runner.
        (
            {"engine": "cancelled", "engine-2": "skipped", "engine-3": "skipped"},
            _but(_half(*MAC, ran=False, ended="cancelled")),
            True,
            False,
            ["Engine tests (macos-26, Python 3.14, 2/2) was cancelled with the run before a runner took it"],
        ),
        # A half that ended with no step but not cancelled did not start: it fails by its end.
        (
            {"engine": "failure"},
            _but(_half(*MAC, ran=False, ended="failure")),
            False,
            False,
            ["::error::Engine tests (macos-26, Python 3.14, 2/2) did not start (failure, tries: 1)"],
        ),
        # A half that ran and failed, or was cancelled at its limit, which its try's result alone would not say.
        ({"engine": "failure"}, _but(_half(*MAC, ended="failure")), False, False, []),
        ({"engine": "cancelled"}, _but(_half(*LINUX, ended="cancelled")), False, False, []),
        # A reading that lacks a half the matrix makes (a try renamed past the pattern, a short listing) passes nothing.
        ({}, EVERY_HALF_PASSED[1:], False, False, []),
    ],
)
def test_ci_result_passes_only_when_each_job_succeeded_or_was_skipped_and_each_half_ran_and_passed(
    tmp_path, results, halves, cancelled, passes, said
):
    halves_read, told, verdict = RESULT["steps"]
    assert halves_read is HALVES
    # The run's cancel, which a status function reads in an if: alone, handed on to the verdict by the environment.
    assert told == {
        "name": "Whether the run was cancelled",
        "if": "cancelled()",
        "run": 'echo "CANCELLED=true" >> "$GITHUB_ENV"',
    }
    # The count the gate holds the reading to is the matrix's, every half it makes.
    assert set(verdict["env"]) == {"NEEDS", "HALVES"}
    assert verdict["env"]["HALVES"] == len(_matrix_halves()) == len(EVERY_HALF_PASSED)
    needs = {name: {"result": results.get(name, "success"), "outputs": {}} for name in RESULT["needs"]}
    (tmp_path / "halves.json").write_text(json.dumps(halves))
    summary = tmp_path / "summary.md"
    env = {"NEEDS": json.dumps(needs), "RUNNER_TEMP": str(tmp_path), "GITHUB_STEP_SUMMARY": str(summary)}
    env |= {"HALVES": str(verdict["env"]["HALVES"])} | ({"CANCELLED": "true"} if cancelled else {})
    run, _ = _run(verdict["run"], tmp_path, tmp_path, **env)
    assert (run.returncode == 0) is passes, (results, halves, run.stdout, run.stderr)
    for name in RESULT["needs"]:
        assert f"{name}: {results.get(name, 'success')}" in run.stdout
    # Each line the summary takes, and as a warning or an error those the run's page shows above its jobs.
    assert summary.read_text().splitlines() == [re.sub(r"^::\w+::", "", line) for line in said]
    assert [line for line in run.stdout.splitlines() if line.startswith("::")] == [
        line for line in said if line.startswith("::")
    ]


def _try_name(template: str, os_: str, python: str, half: int) -> str:
    values = {"os": os_, "python": python, "half": str(half)}
    return re.sub(r"\$\{\{ matrix\.(\w+) \}\}", lambda found: values[found[1]], template)


def _job(name: str, conclusion: str, ran: bool = True) -> dict:
    steps = [{"name": "Set up job", "conclusion": "success"}] if ran else []
    return {"name": name, "status": "completed", "conclusion": conclusion, "steps": steps}


@NEEDS_JQ
def test_the_reading_of_the_run_s_jobs_lists_the_halves_no_try_ran_and_each_half_s_end(tmp_path):
    # GitHub's jobs as its API lists them, read by the step the tries and CI result share. A half no try got a runner
    # for (no step run, cancelled) is to be run again; one that ran is not, whatever it did, a cancel at its limit
    # included; nor one that ended otherwise with no step, which did not start. Other jobs, a skipped one and a try's
    # job that has not ended (waiting with its matrix unread, or asking for a runner) are no try.
    first, second, third = (JOBS[name]["name"] for name in TRIES)
    jobs = [
        _job(_try_name(first, "ubuntu-latest", "3.13", 1), "success"),
        _job(_try_name(first, "macos-26", "3.13", 1), "success"),
        _job(_try_name(first, "macos-26", "3.13", 2), "cancelled", ran=False),
        _job(_try_name(first, "macos-26", "3.14", 1), "failure"),
        _job(_try_name(first, "macos-26", "3.14", 2), "cancelled", ran=False),
        _job(_try_name(first, "ubuntu-latest", "3.13", 2), "cancelled"),
        # No row of the matrix, so a half of its own: the reading knows halves by their names alone.
        _job(_try_name(first, "ubuntu-latest", "3.14", 1), "failure", ran=False),
        _job("Unit tests (1/6)", "success"),
        _job("Trials of the runs layer (${{ matrix.os }})", "skipped", ran=False),
    ]
    waiting = {"name": second, "status": "waiting", "conclusion": None, "steps": []}
    asking = waiting | {"name": _try_name(second, "macos-26", "3.13", 2), "status": "queued"}
    after_first = _read_halves(tmp_path, [*jobs, waiting, asking])
    assert after_first["again"] == [
        {"os": "macos-26", "python": "3.13", "half": 2},
        {"os": "macos-26", "python": "3.14", "half": 2},
    ]
    assert after_first["said"] == [
        "Engine tests (macos-26, Python 3.13, 1/2): passed (tries: 1)",
        "Engine tests (macos-26, Python 3.13, 2/2): no runner (tries: 1)",
        "Engine tests (macos-26, Python 3.14, 1/2): failed (tries: 1)",
        "Engine tests (macos-26, Python 3.14, 2/2): no runner (tries: 1)",
        "Engine tests (ubuntu-latest, Python 3.13, 1/2): passed (tries: 1)",
        "Engine tests (ubuntu-latest, Python 3.13, 2/2): failed (tries: 1)",
        "Engine tests (ubuntu-latest, Python 3.14, 1/2): did not start, failure (tries: 1)",
    ]
    jobs += [
        _job(_try_name(second, "macos-26", "3.13", 2), "success"),
        _job(_try_name(second, "macos-26", "3.14", 2), "cancelled", ran=False),
        _job(_try_name(third, "macos-26", "3.14", 2), "cancelled", ran=False),
    ]
    after_third = _read_halves(tmp_path, jobs)
    assert after_third["again"] == [{"os": "macos-26", "python": "3.14", "half": 2}]
    assert after_third["halves"][1] == _half("macos-26", "3.13", 2, tries=2, ended="cancelled, success")
    assert after_third["halves"][3] == _half("macos-26", "3.14", 2, tries=3, ran=False, ended="cancelled")
    assert after_third["halves"][5] == _half("ubuntu-latest", "3.13", 2, ended="cancelled")
    assert after_third["halves"][6] == _half("ubuntu-latest", "3.14", 1, ran=False, ended="failure")


def _read_halves(tmp_path: Path, jobs: list[dict]) -> dict:
    """The reading step run on jobs, as GitHub's API lists them, through a stand-in gh: what it put out, printed and
    wrote."""
    (tmp_path / "jobs-api").write_text("".join(json.dumps(job) + "\n" for job in jobs))
    output = tmp_path / "output"
    output.write_text("")
    env = {"GH_JOBS": str(tmp_path / "jobs-api"), "GITHUB_OUTPUT": str(output), "RUNNER_TEMP": str(tmp_path)}
    run, calls = _run(HALVES["run"], tmp_path, tmp_path, GITHUB_REPOSITORY="o/r", GITHUB_RUN_ID="7", **env)
    assert run.returncode == 0, (run.stdout, run.stderr)
    assert calls == ["api --paginate repos/o/r/actions/runs/7/jobs?filter=latest&per_page=100 --jq .jobs[]"]
    (again,) = output.read_text().splitlines()
    assert again.startswith("again="), again
    halves = json.loads((tmp_path / "halves.json").read_text())
    return {"again": json.loads(again.removeprefix("again=")), "said": run.stdout.splitlines(), "halves": halves}


def test_a_half_with_no_runner_is_tried_twice_more_as_the_engine_job_runs_it():
    # Each further try is the engine job for the halves its reader lists: the same runner, limit and steps (the one
    # list, by YAML's anchor), and its name the engine's own, which the reading parses: a commit's checks show the
    # latest check run of a name alone, so a try that runs takes the place of the cancelled one, which a try named
    # apart left on the pull request as a check not passed. Each reader reads the run's jobs once the try before it
    # has ended, with the run's token given actions: read alone (which reads every run of the repository's, and
    # writes nothing).
    engine = JOBS["engine"]
    for before, reader, after in zip(TRIES[:-1], READERS, TRIES[1:], strict=True):
        read, tried = JOBS[reader], JOBS[after]
        assert set(read) == {"name", "needs", "if", "runs-on", "timeout-minutes", "permissions", "outputs", "steps"}
        assert read["needs"] == before and read["runs-on"] == "ubuntu-latest", read
        assert read["permissions"] == {"actions": "read"}
        assert read["outputs"] == {"again": "${{ steps.halves.outputs.again }}"}
        (step,) = read["steps"]
        assert step is HALVES and step["id"] == "halves" and step["env"] == {"GH_TOKEN": "${{ github.token }}"}
        assert set(tried) == {"name", "needs", "if", "runs-on", "timeout-minutes", "strategy", "steps"}, sorted(tried)
        assert tried["name"] == engine["name"]
        assert tried["needs"] == reader
        assert (tried["runs-on"], tried["timeout-minutes"]) == (engine["runs-on"], engine["timeout-minutes"])
        include = f"${{{{ fromJSON(needs.{reader}.outputs.again) }}}}"
        assert tried["strategy"] == {"fail-fast": False, "matrix": {"include": include}}, tried["strategy"]
        assert tried["steps"] is engine["steps"]
    # CI result reads the halves by the same step, and knows the tries' jobs by one pattern, which names them alone.
    assert RESULT["permissions"] == {"actions": "read"}
    assert {name for name in JOBS if re.fullmatch(TRY_KEY, name)} == set(TRIES)
    assert f'test("{TRY_KEY}")' in RESULT["steps"][-1]["run"]


# GitHub's status functions, which it reads in an if: alone: anywhere else (an env:, a with:, a name) it refuses the
# whole workflow ("Unrecognized function"), so no job of it runs.
STATUS_FUNCTION = re.compile(r"\$\{\{[^}]*\b(?:always|success|failure|cancelled)\s*\(")


def _values(node, key=None):
    """Each string of a workflow with the key it is the value of."""
    if isinstance(node, dict):
        for name, value in node.items():
            yield from _values(value, name)
    elif isinstance(node, list):
        for value in node:
            yield from _values(value, key)
    elif isinstance(node, str):
        yield key, node


def test_a_status_function_is_called_in_an_if_alone():
    setup = REPO / ".github" / "actions" / "setup" / "action.yml"
    files = [*sorted((REPO / ".github" / "workflows").glob("*.yml")), setup]
    found = [
        (path.name, key, value)
        for path in files
        for key, value in _values(yaml.safe_load(path.read_text()))
        if key != "if" and STATUS_FUNCTION.search(value)
    ]
    assert found == []
    assert STATUS_FUNCTION.search("${{ cancelled() }}") and not STATUS_FUNCTION.search("cancelled with the run")


TRIED = {"needs.runners-1.result": "success", "needs.runners-2.result": "success"}
TRIED |= {f"needs.{reader}.outputs.again": '[{"os": "macos-26", "python": "3.14", "half": 2}]' for reader in READERS}


@pytest.mark.parametrize(
    ("needs", "cancelled", "running"),
    [
        ({}, False, {"runners-1", "engine-2"}),
        ({"needs.runners-1.outputs.again": "[]"}, False, {"runners-1"}),
        ({"needs.runners-1.result": "failure", "needs.runners-1.outputs.again": ""}, False, {"runners-1"}),
        ({}, True, set()),
    ],
    ids=["a half with no runner", "none", "a reading that failed", "a cancelled run"],
)
def test_a_try_runs_only_for_the_halves_its_reading_lists_and_never_in_a_cancelled_run(
    monkeypatch, needs, cancelled, running
):
    # !cancelled() runs a reader and a try after a half whose job GitHub cancelled for want of a runner; a run that
    # was cancelled, a superseded pull request's, starts none of them.
    monkeypatch.setitem(EXPRESSION_FUNCTIONS, "cancelled", lambda: cancelled)
    context = BASE_FIRST_PULL | TRIED | needs
    assert {name for name in ("runners-1", "engine-2") if _runs(JOBS[name]["if"], context)} == running


# ---------------------------------------------------------------------------------- the area stack's pull requests ---

# The gate every job runs under: a pull request from a branch whose name starts with stack/ onto another (the area
# stack's above its lowest, each a part of the tree the pull request from base-first carries whole, whose run is a
# batch's whole run) runs no job, CI result included. Both branches are read: a pull request to main from a branch
# named stack/... runs every job, since CI result is main's required check and a skipped one passes. And a fork's pull
# request is never skipped: its base changed to main afterwards starts no run (an edited), and the skipped check would
# stand. github.head_ref and github.base_ref are a pull request's branches and empty for every other event, whose
# github.event.pull_request is null.
STACK_GATE = (
    "!(startsWith(github.head_ref, 'stack/') && startsWith(github.base_ref, 'stack/')"
    " && github.event.pull_request.head.repo.full_name == github.repository)"
)
# A job's own condition, where it has one, which the gate is joined after.
OWN_CONDITION = {
    "dependency-review": "github.event_name == 'pull_request'",
    "canary": "(github.event_name == 'schedule' || github.event_name == 'workflow_dispatch')",
    "trials": "github.event_name == 'workflow_dispatch' && github.event.inputs.trials == 'true'",
    "result": "always()",
    "runners-1": "!cancelled()",
    "runners-2": "!cancelled()",
    "engine-2": "!cancelled() && needs.runners-1.result == 'success' && needs.runners-1.outputs.again != '[]'",
    "engine-3": "!cancelled() && needs.runners-2.result == 'success' && needs.runners-2.outputs.again != '[]'",
}
# Each kind of run that starts ci.yml, by the contexts GitHub hands its jobs' conditions: one in which a half of the
# engine's got no runner at its first and second tries, so that each try runs.
STACK_PULL = {
    "github.event_name": "pull_request",
    "github.head_ref": "stack/aw-11-batch-1",
    "github.base_ref": "stack/aw-10-ci",
    "github.ref": "refs/pull/322/merge",
    "github.repository": "owner/agent-warehouse",
    "github.event.pull_request.head.repo.full_name": "owner/agent-warehouse",
    "github.event.inputs.trials": None,
    **TRIED,
}
BASE_FIRST_PULL = {
    "github.event_name": "pull_request",
    "github.head_ref": "base-first",
    "github.base_ref": "main",
    "github.ref": "refs/pull/310/merge",
    "github.repository": "owner/agent-warehouse",
    "github.event.pull_request.head.repo.full_name": "owner/agent-warehouse",
    "github.event.inputs.trials": None,
    **TRIED,
}
# A pull request from a branch of another name onto base-first.
OTHER_PULL = BASE_FIRST_PULL | {"github.head_ref": "ci/a35-stack-gate", "github.base_ref": "base-first"}
# A stack/ head on main: the stack's lowest (#311), or any branch named stack/... a pull request to main comes from.
STACK_HEAD_ON_MAIN = BASE_FIRST_PULL | {"github.head_ref": "stack/aw-01-foundations", "github.base_ref": "main"}
# Another head on a stack/ base: a pull request onto a branch of the stack from a branch that is none of its.
OTHER_HEAD_ON_STACK = STACK_PULL | {"github.head_ref": "ci/a35-stack-gate"}
# A fork's stack/ onto a stack/ branch of the repository's: never skipped.
FORK_STACK_ON_STACK = STACK_PULL | {"github.event.pull_request.head.repo.full_name": "someone/agent-warehouse"}
PUSH = {
    "github.event_name": "push",
    "github.head_ref": "",
    "github.base_ref": "",
    "github.ref": "refs/heads/main",
    "github.repository": "owner/agent-warehouse",
    "github.event.pull_request.head.repo.full_name": None,
    "github.event.inputs.trials": None,
    **TRIED,
}
SCHEDULE = PUSH | {"github.event_name": "schedule"}
# A manual run's inputs are strings in github.event.inputs: a boolean left at its default reads 'false'.
DISPATCH = PUSH | {"github.event_name": "workflow_dispatch", "github.event.inputs.trials": "false"}
TRIALS = DISPATCH | {"github.event.inputs.trials": "true"}

# The words of GitHub's expressions that ci.yml's conditions use; any other character is a token of its own, refused.
EXPRESSION_TOKENS = re.compile(
    r"\s*(?:(?P<string>'[^']*')|(?P<op>&&|\|\||==|!=|[!(),])|(?P<name>[A-Za-z_][\w.-]*)|(?P<other>\S))"
)
EXPRESSION_FUNCTIONS = {
    # GitHub compares strings ignoring case, startsWith's included.
    "startsWith": lambda text, prefix: str(text).casefold().startswith(str(prefix).casefold()),
    # The status functions, read for a run in which every job a job needs passed.
    "always": lambda: True,
    "success": lambda: True,
    "cancelled": lambda: False,
}


def _runs(condition: str, context: dict[str, str]) -> bool:
    """Whether a job whose if: is condition runs, for a run GitHub hands context: its expressions as far as ci.yml's
    conditions use them (a string with no quote in it, a context, a call of EXPRESSION_FUNCTIONS, !, == and !=
    between strings or null, && and ||, parentheses), each operator at GitHub's precedence. Anything else raises, so
    that a condition this cannot read fails the test it is read in, rather than being taken for true or for false."""
    wrapped = re.fullmatch(r"\s*\$\{\{(.*)\}\}\s*", condition, re.S)
    words = EXPRESSION_TOKENS.finditer(wrapped[1] if wrapped else condition)
    tokens = [(each.lastgroup, each[each.lastgroup]) for each in words]
    at = 0

    def peek() -> str | None:
        return tokens[at][1] if at < len(tokens) else None

    def take(expected: str | None = None) -> tuple[str, str]:
        nonlocal at
        if at == len(tokens) or expected not in (None, tokens[at][1]):
            raise ValueError(f"{condition!r}: {expected or 'a word'} expected at its token {at}")
        at += 1
        return tokens[at - 1]

    def either():
        value = both()
        while peek() == "||":
            take()
            right = both()
            value = value or right
        return value

    def both():
        value = compared()
        while peek() == "&&":
            take()
            right = compared()
            value = value and right
        return value

    def compared():
        left = negated()
        if peek() not in ("==", "!="):
            return left
        _, operator = take()
        right = negated()
        if not all(isinstance(each, str) or each is None for each in (left, right)):
            raise ValueError(f"{condition!r}: only strings and null are compared here")
        same = left == right if None in (left, right) else left.casefold() == right.casefold()
        return same is (operator == "==")

    def negated():
        if peek() == "!":
            take()
            return not negated()
        return operand()

    def operand():
        kind, word = take()
        if word == "(":
            value = either()
            take(")")
            return value
        if kind == "string":
            return word[1:-1]
        if kind == "name" and peek() == "(":
            take("(")
            arguments = []
            while peek() != ")":
                if arguments:
                    take(",")
                arguments.append(either())
            take(")")
            return EXPRESSION_FUNCTIONS[word](*arguments)
        if kind == "name":
            return context[word]
        raise ValueError(f"{condition!r}: {word!r} where a value goes")

    value = either()
    if at != len(tokens):
        raise ValueError(f"{condition!r}: words left after its token {at}")
    return bool(value)


def test_every_job_runs_under_the_area_stack_s_gate_joined_after_its_own_condition():
    # Every job, read from the workflow, the canary too, which runs on no pull request, so that one rule reads every
    # job: a job added later without the gate fails here, as does a gate written another way.
    for name, job in JOBS.items():
        own = OWN_CONDITION.get(name)
        assert job.get("if") == (f"{own} && {STACK_GATE}" if own else STACK_GATE), (name, job.get("if"))
    assert set(OWN_CONDITION) <= set(JOBS), sorted(OWN_CONDITION)


@pytest.mark.parametrize(
    ("context", "running"),
    [
        (STACK_PULL, set()),
        (BASE_FIRST_PULL, set(JOBS) - OUTSIDE),
        (OTHER_PULL, set(JOBS) - OUTSIDE),
        (STACK_HEAD_ON_MAIN, set(JOBS) - OUTSIDE),
        (OTHER_HEAD_ON_STACK, set(JOBS) - OUTSIDE),
        (FORK_STACK_ON_STACK, set(JOBS) - OUTSIDE),
        (PUSH, set(JOBS) - OUTSIDE - {"dependency-review"}),
        (SCHEDULE, set(JOBS) - {"dependency-review", "trials"}),
        (DISPATCH, set(JOBS) - {"dependency-review", "trials"}),
        (TRIALS, set(JOBS) - {"dependency-review"}),
    ],
    ids=[
        "stack/ onto stack/",
        "base-first's",
        "another branch's",
        "stack/ onto main",
        "another branch onto stack/",
        "a fork's stack/ onto stack/",
        "a push",
        "the schedule",
        "a manual run",
        "a manual run with the trials",
    ],
)
def test_a_pull_request_of_the_area_stack_runs_no_job_and_every_other_run_the_jobs_it_ran(context, running):
    # Each job's if: read as GitHub reads it, a job with none run as GitHub runs it: on a pull request of the
    # repository's own from stack/ onto stack/ no job takes a runner, CI result included; on any other pull request, a
    # stack/ head on main, another head on a stack/ base and a fork's stack/ onto stack/ among them, every job of the
    # gate, dependency review included; on a push the same but
    # dependency review; on the schedule and a manual run those and the canary; on a manual run with trials set, the
    # trials too.
    ran = {name for name, job in JOBS.items() if _runs(job.get("if", "success()"), context)}
    assert ran == running, (sorted(ran - running), sorted(running - ran))


@pytest.mark.parametrize(
    ("condition", "runs"),
    [
        ("!startsWith(github.head_ref, 'stack/')", False),
        ("${{ !startsWith(github.head_ref, 'Stack/') }}", False),
        ("!startsWith(github.head_ref, 'stack/aw-12')", True),
        ("!(github.event_name == 'pull_request') || github.head_ref != 'stack/aw-11-batch-1'", False),
        ("github.event_name == 'pull_request' || github.event_name == 'push' && github.head_ref == ''", True),
        ("!github.base_ref", False),
        ("'Base-First' == 'base-first'", True),
    ],
)
def test_the_reading_of_a_condition_is_github_s(condition, runs):
    # The reader the test above holds the jobs with, on a pull request of the stack: GitHub's precedence (&& before
    # ||), its strings compared ignoring case, a string that is not empty true.
    assert _runs(condition, STACK_PULL) is runs


@pytest.mark.parametrize(
    "condition",
    [
        "contains(github.head_ref, 'stack/')",
        "github.event.pull_request.head.ref == 'x'",
        "always() &&",
        "always() always()",
        "github.head_ref == 1",
        "(always()",
        "always() & true",
        "!github.base_ref == 'x'",
        "github.head_ref == 'it''s'",
    ],
)
def test_a_condition_the_reading_does_not_know_fails_it(condition):
    # A function, a context or a form it was not taught is refused, never taken for true or false.
    with pytest.raises((ValueError, KeyError)):
        _runs(condition, STACK_PULL)


# ------------------------------------------------------------------------------------------ the Molecule image ---

IMAGE = re.compile(r"\$\{MOLECULE_IMAGE:-(?P<repository>[\w./-]+)@sha256:[0-9a-f]{64}\}")
# Each scenario's folder, the playbook scenarios' and the roles' own.
SCENARIOS = [
    path.parent
    for path in [*sorted(REPO.glob("molecule/*/molecule.yml")), *sorted(REPO.glob("roles/*/molecule/*/molecule.yml"))]
]
SHARED_MOLECULE = yaml.safe_load((REPO / ".config" / "molecule" / "config.yml").read_text())


def _molecule_images() -> dict[str, list[str]]:
    """The image of each platform, by scenario. The shared configuration names none: Molecule replaces a list."""
    return {
        str(path.relative_to(REPO)): [platform["image"] for platform in yaml.safe_load(path.read_text())["platforms"]]
        for path in (scenario / "molecule.yml" for scenario in SCENARIOS)
    }


def test_every_scenario_runs_the_one_image_pinned_by_digest():
    # Each scenario names its own platforms, so each repeats the image: a bump that missed one would leave that
    # scenario on the old image without a word. A platform in the shared configuration would never be used.
    assert "platforms" not in SHARED_MOLECULE
    images = _molecule_images()
    found = {image for each in images.values() for image in each}
    assert len(found) == 1, images
    (image,) = found
    assert IMAGE.fullmatch(image), image


def test_every_molecule_scenario_the_justfile_orders_is_a_job_of_ci_s_and_none_that_is_gone():
    # The justfile's molecule_order names every scenario (test_justfile.py holds that), and CI runs each: a role's in
    # the molecule job's matrix, by --role, and the new engine's seven scenarios of molecule/, its system play, its
    # adoption marker, the add-on's keeper, automation account, job unit, controller role and control --on, in the
    # system job's matrix, by the part of just test that runs each. No job runs a scenario that is gone.
    order = re.search(r"^molecule_order := '([^']*)'$", (REPO / "justfile").read_text(), re.M)[1].split()
    roles = JOBS["molecule"]["strategy"]["matrix"]["role"]
    runs = [step["run"] for step in JOBS["molecule"]["steps"] if "run" in step]
    assert runs == ["just test --role ${{ matrix.role }}"]
    parts = {name: name for name in ("system", "marker", "keeper", "account", "job", "controller", "on")}
    assert sorted(order) == sorted([*roles, *parts])
    assert sorted(path.parent.name for path in REPO.glob("molecule/*/molecule.yml")) == sorted(parts)
    assert {entry["type"] for entry in JOBS["system"]["strategy"]["matrix"]["include"]} == set(parts.values())
    runs = [step["run"] for step in JOBS["system"]["steps"] if "run" in step]
    assert runs == ["just test ${{ matrix.type }}"]
    # The automation account runs again on Ubuntu 26.04's image, pinned by digest (review 648): its logind names every
    # session c<N>, which 24.04's does not.
    images = {entry["type"]: entry.get("image") for entry in JOBS["system"]["strategy"]["matrix"]["include"]}
    again = [entry for entry in JOBS["system"]["strategy"]["matrix"]["include"] if entry.get("image")]
    assert [entry["type"] for entry in again] == ["account"] and images
    assert re.fullmatch(r"geerlingguy/docker-ubuntu2604-ansible@sha256:[0-9a-f]{64}", again[0]["image"])
    assert [step.get("env") for step in JOBS["system"]["steps"] if "run" in step] == [
        {"MOLECULE_IMAGE": "${{ matrix.image }}"}
    ]
    canary = [step["run"] for step in JOBS["canary"]["steps"] if "run" in step and "just test" in step["run"]]
    assert canary == ["just test system"]
    every = "\n".join(step.get("run", "") for job in JOBS.values() for step in job.get("steps", []))
    assert not re.search(r"just test (integration|provision)\b|molecule/(configure|image|provision)\b", every)


def test_the_debian_job_runs_the_vpn_and_editor_roles_on_debian_pinned_by_digest():
    debian = JOBS["debian"]
    assert re.fullmatch(r"geerlingguy/docker-debian12-ansible@sha256:[0-9a-f]{64}", debian["env"]["MOLECULE_IMAGE"])
    assert debian["strategy"]["matrix"]["role"] == ["tailscale", "vscode_server"]
    assert [step["run"] for step in debian["steps"] if "run" in step] == ["just test --role ${{ matrix.role }}"]


def test_one_unit_shard_runs_on_the_oldest_python_the_project_takes_and_every_other_job_on_the_actions():
    # The setup action's default is the checkout's own environment's Python, the newest (test_justfile.py holds it
    # to the launcher's managed_python); one shard of the unit suite runs again on requires-python's floor, so that
    # what only a newer Python has fails there.
    requires = tomllib.loads((REPO / "pyproject.toml").read_text())["project"]["requires-python"]
    floor = re.fullmatch(r">=([0-9]+\.[0-9]+)", requires)
    assert floor, requires
    oldest = JOBS["unit-oldest"]
    assert oldest["name"] == f"Unit tests on Python {floor[1]} (1/6)"
    setups = [step for step in oldest["steps"] if step.get("uses") == "./.github/actions/setup"]
    assert [step.get("with") for step in setups] == [{"python-version": floor[1]}]
    shards = len(JOBS["unit"]["strategy"]["matrix"]["shard"])
    assert [step["run"] for step in oldest["steps"] if "run" in step] == [f"just test unit --shard 1/{shards}"]
    # The engine job's matrix names the floor and the default both, which the test below holds it to, and its tries
    # take the Python of the half they run again.
    named = {("ci.yml", "unit-oldest"), *(("ci.yml", name) for name in TRIES)}
    others = []
    for workflow in sorted((REPO / ".github" / "workflows").glob("*.yml")):
        for name, job in yaml.safe_load(workflow.read_text())["jobs"].items():
            for step in job.get("steps", []):
                if step.get("uses") == "./.github/actions/setup" and (workflow.name, name) not in named:
                    others.append((workflow.name, name, (step.get("with") or {}).get("python-version")))
    assert others and all(version is None for _, _, version in others), others


# A hosted macOS runner named by its version alone: macos-26, never macos-latest or a larger runner's name.
MACOS_BY_VERSION = re.compile(r"macos-[0-9]+\Z")
# The engine job's limit by its row's system, as GitHub reads it: the first number on a macos- row, the other elsewhere.
LIMIT_BY_SYSTEM = re.compile(r"\$\{\{ startsWith\(matrix\.os, 'macos-'\) && ([0-9]+) \|\| ([0-9]+) \}\}\Z")


def test_the_engine_job_runs_on_linux_and_on_macos_pinned_by_its_version_on_the_oldest_python_and_the_actions():
    # The new engine's suite on both systems it runs on and both ends of the Pythons it takes: requires-python's floor
    # and the setup action's default (test_justfile.py holds that to the launcher's managed_python). Its macOS is
    # named by its version, never macos-latest, which GitHub moves under a workflow; its Linux is the one every other
    # job runs on.
    requires = tomllib.loads((REPO / "pyproject.toml").read_text())["project"]["requires-python"]
    floor = re.fullmatch(r">=([0-9]+\.[0-9]+)", requires)
    assert floor, requires
    action = yaml.safe_load((REPO / ".github" / "actions" / "setup" / "action.yml").read_text())
    default = str(action["inputs"]["python-version"]["default"])
    engine = JOBS["engine"]
    # The job whole, with no key of its own beyond these: an if: but the area stack's gate would skip it (on pull
    # requests, say), which CI result takes as passed; an env: (a PYTEST_ADDOPTS) would narrow the suite it runs; and
    # without its limit a job hung on a macOS runner would hold it for GitHub's 360 minutes.
    assert set(engine) == {"name", "if", "runs-on", "timeout-minutes", "strategy", "steps"}, sorted(engine)
    assert engine["if"] == STACK_GATE
    assert set(engine["strategy"]) == {"fail-fast", "matrix"}, engine["strategy"]
    assert engine["name"] == "Engine tests (${{ matrix.os }}, Python ${{ matrix.python }}, ${{ matrix.half }}/2)"
    assert engine["runs-on"] == "${{ matrix.os }}"
    assert engine["strategy"]["fail-fast"] is False
    matrix = engine["strategy"]["matrix"]
    assert set(matrix) == {"os", "python", "half", "exclude"}, matrix
    assert sorted(matrix["python"]) == sorted({floor[1], default}) and len(matrix["python"]) == 2, matrix["python"]
    linux, macos = matrix["os"]
    assert linux == JOBS["unit"]["runs-on"], matrix["os"]
    assert MACOS_BY_VERSION.fullmatch(macos), macos
    # Every row in two halves, and the one pair left out: the other jobs' Ubuntu on the default Python, where the unit
    # shards run the same tests, every one of them, with nothing that narrows them.
    assert matrix["half"] == [1, 2], matrix["half"]
    assert matrix["exclude"] == [{"os": linux, "python": default}], matrix["exclude"]
    unit = JOBS["unit"]
    assert set(unit) == {"name", "if", "runs-on", "timeout-minutes", "strategy", "steps"}, sorted(unit)
    assert set(unit["strategy"]["matrix"]) == {"shard"}, unit["strategy"]
    shards = unit["strategy"]["matrix"]["shard"]
    assert shards == list(range(1, len(shards) + 1)), shards
    _, plain, every = unit["steps"]
    assert plain == {"uses": "./.github/actions/setup"}
    assert every["run"] == "just test unit --shard ${{ matrix.shard }}/${{ strategy.job-total }}"
    assert set(every) == {"name", "run", "env"} and set(every["env"]) == {"PYTEST_XDIST_AUTO_NUM_WORKERS"}, every
    # Its limit by the row's system, about twice what a half should take there; never one number for both.
    limit = LIMIT_BY_SYSTEM.fullmatch(str(engine["timeout-minutes"]))
    assert limit, engine["timeout-minutes"]
    minutes = {system: int(limit[1] if system.startswith("macos-") else limit[2]) for system in matrix["os"]}
    assert minutes == {linux: 25, macos: 35}, minutes
    # Each step as the unit job's: its checkout, the setup action given the matrix's Python, then its half; before
    # it, on Linux, the image of the guest helper's floor pulled, so that its test runs there and is not skipped (the
    # test never pulls; macOS's runner has no docker).
    checkout, setup, pull, run, processes = engine["steps"]
    assert checkout == JOBS["unit"]["steps"][0]
    assert setup == {"uses": "./.github/actions/setup", "with": {"python-version": "${{ matrix.python }}"}}
    assert pull == {
        "name": "Pull the guest helper's floor",
        "if": "runner.os == 'Linux'",
        "run": f"docker pull {_helper_floor_image()}",
    }
    assert run == {"name": "Engine tests", "run": "just test engine --shard ${{ matrix.half }}/2"}
    # proc.py ends every run of aw's on a Mac too, and its tests are no engine file's: the first half of each macOS row
    # runs them after its own, and Ubuntu's unit shards run them there.
    # Read word by word: a test that names a run of pytest whole is one test_aw_guards.py takes for starting it.
    assert {**processes, "run": processes["run"].split()} == {
        "name": "The processes' tests on macOS",
        "if": "runner.os == 'macOS' && matrix.half == 1",
        "run": ["tools/env-run", "pytest", "tests/unit/test_processes.py", "-n", "auto", "--dist", "loadgroup"],
    }
    assert (REPO / "tests" / "unit" / "test_processes.py").is_file()


def _helper_floor_image() -> str:
    """The image tests/unit/test_aw_guest_helper.py runs the helper's floor on, its IMAGE, read without importing
    it."""
    tree = ast.parse((REPO / "tests" / "unit" / "test_aw_guest_helper.py").read_text())
    (image,) = [
        node.value.value
        for node in tree.body
        if isinstance(node, ast.Assign) and [getattr(target, "id", None) for target in node.targets] == ["IMAGE"]
    ]
    return image


# The trials' artifact: the folder their --trials names, under the runner's own temporary folder.
TRIALS_FOLDER = "$RUNNER_TEMP/trials"
PINNED = re.compile(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}")


def test_the_trials_run_by_hand_alone_on_linux_and_on_macos_outside_the_gate_and_keep_their_findings():
    # A manual run with trials set starts them (the reading above holds when); no other run does, and CI result never
    # waits on them. They run where the engine's tests run, each system's whatever the other's does, and the folder
    # they write their findings into is kept as an artifact, also where a trial failed.
    trials = JOBS["trials"]
    assert "trials" not in RESULT["needs"]
    asked = WORKFLOW["on"]["workflow_dispatch"]["inputs"]["trials"]
    assert (asked["type"], asked["default"]) == ("boolean", False), asked
    assert trials["runs-on"] == "${{ matrix.os }}"
    assert trials["strategy"] == {"fail-fast": False, "matrix": {"os": JOBS["engine"]["strategy"]["matrix"]["os"]}}
    checkout, setup, run, kept = trials["steps"]
    assert checkout["with"] == {"persist-credentials": False} and setup["uses"] == "./.github/actions/setup"
    assert run["run"].split()[:4] == ["tools/env-run", "pytest", "tests/unit/test_aw_trials.py", "--trials"]
    assert run["run"].split()[4] == f'"{TRIALS_FOLDER}"', run["run"]
    assert PINNED.fullmatch(kept["uses"]) and kept["uses"].startswith("actions/upload-artifact@"), kept
    assert kept["if"] == "always()" and kept["with"]["path"] == "${{ runner.temp }}/trials", kept


def test_nothing_at_the_workflow_s_level_narrows_or_skips_the_jobs_it_runs():
    # Above every job's keys, the workflow's own: its env: reaches each job (a PYTEST_ADDOPTS there would narrow the
    # engine's suite and the unit shards with every test green), its defaults: would run each step under another
    # shell, and an on: without pull_request, or one that filters them, would leave CI result unsaid on a pull request.
    assert set(WORKFLOW["env"]) == {"PY_COLORS", "ANSIBLE_FORCE_COLOR"}, WORKFLOW["env"]
    assert "defaults" not in WORKFLOW, WORKFLOW["defaults"]
    assert "pull_request" in WORKFLOW["on"], WORKFLOW["on"]
    assert WORKFLOW["on"]["pull_request"] is None, WORKFLOW["on"]["pull_request"]


ZEROS = "0" * 40


def _commit_scan(tmp_path: Path, back: int | None, fail_git_log: bool = False):
    """The lint job's commit scan, run as GitHub runs a step (bash -e) for a pull request onto a scratch repository's
    HEAD~back (a base never fetched where back is None), with a docker that records each call: the run, the range the
    pull request brings, and each call's argv with what was piped to it, or None."""
    repo, bin_dir, calls = tmp_path / "repo", tmp_path / "bin", tmp_path / "calls"
    for folder in (repo, bin_dir, calls):
        folder.mkdir()
    _git(repo, "init", "-q")
    for word in ("init", "first", "second", "third"):
        _git(repo, "commit", "--allow-empty", "-q", "-m", word, "-m", f"the body of {word}")
    (bin_dir / "docker").write_text(
        '#!/bin/bash\nn=$(ls "$CALLS" | grep -c argv)\nprintf "%s\\n" "$@" > "$CALLS/$n.argv"\n'
        'case " $* " in *" stdin "*) cat > "$CALLS/$n.stdin";; esac\n'
    )
    (bin_dir / "git").write_text(
        f'#!/bin/bash\n[ "$1" = log ] && [ -n "$FAIL_LOG" ] && exit 3\nexec {shutil.which("git")} "$@"\n'
    )
    for tool in ("docker", "git"):
        (bin_dir / tool).chmod(0o755)
    base = ZEROS if back is None else _git(repo, "rev-parse", f"HEAD~{back}").strip()
    (step,) = [step for step in JOBS["lint"]["steps"] if step.get("name") == "Secret scan (new commits)"]
    env = {**GIT_ENV, "PATH": f"{bin_dir}:/usr/bin:/bin", "HOME": str(tmp_path), "CALLS": str(calls)}
    env |= {"EVENT_NAME": "pull_request", "PR_BASE": base, "PR_HEAD": _git(repo, "rev-parse", "HEAD").strip()}
    env |= {"GITLEAKS_IMAGE": "gitleaks-image", "FAIL_LOG": "1" if fail_git_log else ""}
    run = subprocess.run(
        ["bash", "--noprofile", "--norc", "-e", "-c", step["run"]],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    made = []
    for argv in sorted(calls.glob("*.argv"), key=lambda path: int(path.stem)):
        piped = argv.with_suffix(".stdin")
        made.append((argv.read_text().splitlines(), piped.read_text() if piped.exists() else None))
    return run, _git(repo, "log", "--format=%H%n%B", f"{base}..HEAD") if back is not None else None, made


def test_the_commit_scan_reads_the_messages_the_pull_request_brings_under_the_session_rules(tmp_path):
    """gitleaks' git scan reads a commit's patch and never its message, so a Claude-Session trailer or a session's
    link in a message passed it (2026-11-29, v8.30.0 on a lane). The step pipes the messages of the commits a pull
    request or a push brings, each after its hash, to the pinned image's stdin, under every rule .gitleaks.toml holds
    of its own (test_tracked_files.py)."""
    run, brought, calls = _commit_scan(tmp_path, back=2)
    assert run.returncode == 0, run.stdout + run.stderr
    rules = sorted(rule["id"] for rule in tomllib.loads((REPO / ".gitleaks.toml").read_text())["rules"])
    expected = ["gitleaks-image", "stdin", "--config", ".gitleaks.toml"]
    expected += [word for rule in rules for word in ("--enable-rule", rule)]
    expected += ["--redact", "--no-banner", "--exit-code", "1"]
    assert [(argv[argv.index("gitleaks-image") :], stdin) for argv, stdin in calls if stdin is not None] == [
        (expected, brought)
    ]
    assert "the body of second" in brought and "the body of first" not in brought


def test_the_commit_scan_reads_no_message_where_it_reads_all_of_head_s_history(tmp_path):
    """Where the base was never fetched, the patches are read over all of head's history, and main's own history
    from before the session rules names sessions in 56 messages (review 155): no message is read then, and a notice
    says so."""
    run, _, calls = _commit_scan(tmp_path, back=None)
    assert run.returncode == 0, run.stdout + run.stderr
    assert [argv for argv, stdin in calls if stdin is not None or "stdin" in argv] == []
    assert [argv[argv.index("gitleaks-image") + 1] for argv, _ in calls] == ["rev-list", "git"]
    assert "::notice::No base in the clone: no commit message is scanned" in run.stdout


def test_the_commit_scan_fails_when_git_cannot_read_the_messages(tmp_path):
    run, _, _ = _commit_scan(tmp_path, back=2, fail_git_log=True)
    assert run.returncode != 0, run.stdout


@pytest.mark.parametrize("runs_on", ["macos-latest", "macos-latest-large", "macos-26-xlarge", "macos-26\n", "macos"])
def test_a_macos_runner_named_by_anything_but_its_version_is_not_taken(runs_on):
    # The names GitHub gives the runners that move under a workflow (latest) or are larger, paid ones.
    assert not MACOS_BY_VERSION.fullmatch(runs_on)


def test_the_canary_runs_the_pinned_image_unpinned():
    (image,) = {image for each in _molecule_images().values() for image in each}
    assert JOBS["canary"]["env"]["MOLECULE_IMAGE"] == IMAGE.fullmatch(image)["repository"] + ":latest"


# ------------------------------------------------------------------------------------------- the formal check ---

FORMAL = JOBS["formal"]
FORMAL_RUNNER = REPO / "tools" / "formal.py"
TOUCHED = "steps.touched.outputs.run == 'true'"
(FORMAL_TOUCHED,) = [step for step in FORMAL["steps"] if step.get("id") == "touched"]


def _formal_paths() -> list[str]:
    """The pathspecs the formal job reads a pull request's change by."""
    found = re.search(r'^\s*paths="([^"]*)"', FORMAL_TOUCHED["run"], re.M)
    assert found, FORMAL_TOUCHED["run"]
    return found[1].split()


def test_the_formal_check_runs_the_model_and_its_breaks_on_linux_where_the_change_touches_it():
    # Checked out whole (the pull request's merge base must be there) and with no token left behind, it decides at its
    # first step, then caches the tools, sets up and runs both commands only where that step says so: a job-level if:
    # on a filter would stand skipped, which CI result takes too, but this keeps every job under the one gate alone.
    assert FORMAL["if"] == STACK_GATE and FORMAL["runs-on"] == "ubuntu-latest"
    checkout, touched, pins, cache, setup, model, breaks = FORMAL["steps"]
    assert PINNED.fullmatch(checkout["uses"]) and checkout["uses"].startswith("actions/checkout@"), checkout
    assert checkout["with"] == {"fetch-depth": 0, "persist-credentials": False}, checkout
    assert touched is FORMAL_TOUCHED and "if" not in touched
    assert (pins["id"], pins["if"]) == ("pins", TOUCHED), pins
    assert PINNED.fullmatch(cache["uses"]) and cache["uses"].startswith("actions/cache@"), cache
    assert cache["if"] == TOUCHED and cache["with"]["path"] == "${{ steps.pins.outputs.path }}", cache
    assert cache["with"]["key"].endswith("-${{ steps.pins.outputs.pins }}"), cache
    assert setup == {"uses": "./.github/actions/setup", "if": TOUCHED}, setup
    assert (model["run"], model["if"]) == ("just formal", TOUCHED), model
    assert (breaks["run"], breaks["if"]) == ("just formal --breaks", TOUCHED), breaks


def test_the_formal_check_reads_the_files_tlc_and_its_runner_read_and_no_other():
    # TLC reads the model and tools/formal.py alone, so a change to the code the model describes runs it to no end:
    # that change is the quote test's to see, in every unit run, and a green check here would read as a model checked
    # against it. The quote test and the justfile that runs the check are read too, and this workflow. Each path is one
    # that exists, so a move is seen here.
    paths = _formal_paths()
    own = ["tests/formal", "tools/formal.py", "tests/unit/test_control_update_model.py", "justfile"]
    assert sorted(paths) == sorted([*own, ".github/workflows/ci.yml"]), paths
    assert all((REPO / each).exists() for each in paths), [each for each in paths if not (REPO / each).exists()]


def test_the_formal_tools_are_cached_by_their_pins_where_the_runner_keeps_what_it_fetches():
    # The cache's key is a digest of every 64-digit hexadecimal string of the runner, which must be its SHA256 pins and
    # nothing else, so that a new pin is a new key; the folder is the runner's downloads/, each file of which it holds
    # to its pin again where it is used, so a cache can hand it nothing it would run unchecked.
    runner = load_module(FORMAL_RUNNER, "formal_runner_for_ci")
    found = set(re.findall(r"[0-9a-f]{64}", FORMAL_RUNNER.read_text()))
    assert found == {runner.TLA_SHA256, *(sha256 for _, sha256 in runner.JAVA.values())}, found
    (pins,) = [step for step in FORMAL["steps"] if step.get("id") == "pins"]
    assert "grep -oE '[0-9a-f]{64}' tools/formal.py | sort | sha256sum" in pins["run"], pins["run"]
    assert 'echo "path=$(tools/env-run --data)/tla/downloads"' in pins["run"], pins["run"]
    source = FORMAL_RUNNER.read_text()
    assert 'return Path(out.stdout.strip()) / "tla"' in source and 'downloads = home / "downloads"' in source


def _formal_touched(tmp_path: Path, event: str, changed: str | None, base_known: bool = True) -> tuple[str, str]:
    """The formal job's first step, run as GitHub runs a step, for a pull request (or another event) whose head
    changes the file changed on a scratch repository, its base meanwhile changing the model: what it wrote to
    GITHUB_OUTPUT, and what it printed."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "README.md").write_text("first\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "first")
    _git(repo, "switch", "-q", "-c", "change")
    if changed:
        (repo / changed).parent.mkdir(parents=True, exist_ok=True)
        (repo / changed).write_text("changed\n")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "the change")
    head = _git(repo, "rev-parse", "HEAD").strip()
    _git(repo, "switch", "-q", "main")
    moved = repo / "tests" / "formal" / "ControlUpdate.tla"
    moved.parent.mkdir(parents=True, exist_ok=True)
    moved.write_text("main moved on\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "main moves on")
    base = _git(repo, "rev-parse", "HEAD").strip() if base_known else "1" * 40
    output = tmp_path / "output"
    env = {**GIT_ENV, "PATH": os.environ["PATH"], "HOME": str(tmp_path), "GITHUB_OUTPUT": str(output)}
    env |= {"EVENT_NAME": event, "PR_BASE": base if event == "pull_request" else "", "PR_HEAD": head}
    run = subprocess.run(
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", FORMAL_TOUCHED["run"]],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 0, run.stderr
    return output.read_text(), run.stdout


@pytest.mark.parametrize(
    ("event", "changed", "base_known", "runs"),
    [
        ("pull_request", "tests/formal/ControlUpdate.tla", True, True),
        ("pull_request", "tools/formal.py", True, True),
        ("pull_request", "tests/unit/test_control_update_model.py", True, True),
        ("pull_request", "justfile", True, True),
        ("pull_request", ".github/workflows/ci.yml", True, True),
        # The code the model describes is the quote test's to see: TLC reads none of it.
        ("pull_request", "lib/claude_vm/control/service/starter.py", True, False),
        # The base's own change to the model is not the pull request's: it is read from their merge base.
        ("pull_request", "docs/README.md", True, False),
        ("pull_request", None, True, False),
        # A base the clone lacks: the step cannot say what changed, so it runs the check.
        ("pull_request", "docs/README.md", False, True),
        ("push", "docs/README.md", True, True),
        ("schedule", None, True, True),
        ("workflow_dispatch", None, True, True),
    ],
)
def test_the_formal_check_runs_on_a_pull_request_only_where_it_changes_what_the_model_describes(
    tmp_path, event, changed, base_known, runs
):
    written, printed = _formal_touched(tmp_path, event, changed, base_known)
    assert written == f"run={'true' if runs else 'false'}\n", (written, printed)
    if event == "pull_request" and changed and runs and base_known:
        assert changed in printed.splitlines(), printed


# ------------------------------------------------------------------------------- the Molecule containers' boot ---

BOOT_WAIT = REPO / "tests" / "molecule" / "boot_wait.yml"
NEEDS_TIMEOUT = pytest.mark.skipif(shutil.which("timeout") is None, reason="coreutils' timeout is not installed")


def _plays(playbook: Path) -> list[tuple[Path, dict]]:
    """Each play a playbook runs, in order, with the file it is in: an imported playbook's plays in its place."""
    plays = []
    for play in yaml.safe_load(playbook.read_text()):
        imported = play.get("ansible.builtin.import_playbook") or play.get("import_playbook")
        plays += _plays((playbook.parent / imported).resolve()) if imported else [(playbook, play)]
    return plays


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda path: str(path.relative_to(REPO)))
def test_every_scenario_waits_for_its_containers_to_boot_before_a_module_runs_there(scenario):
    # A container's boot empties /tmp, where a module's payload is unpacked, and Molecule's create returns before the
    # boot is over: five scenarios lost their first module's payload on a busy CI round. So prepare comes straight
    # after create in every sequence the scenario has - Molecule's own, the converge and create ones too, and any it
    # sets - its own prepare.yml is the playbook prepare runs, and the first play of that, an import followed, is the
    # wait.
    config = yaml.safe_load((scenario / "molecule.yml").read_text())
    sequences = {**DEFAULT_CONFIG["scenario"], **SHARED_MOLECULE.get("scenario", {}), **config.get("scenario", {})}
    for name, sequence in sequences.items():
        if name.endswith("_sequence") and "create" in sequence:
            assert sequence[sequence.index("create") + 1] == "prepare", (name, sequence)
    for provisioner in (SHARED_MOLECULE.get("provisioner", {}), config.get("provisioner", {})):
        assert "prepare" not in provisioner.get("playbooks", {}), provisioner["playbooks"]
    prepare = scenario / "prepare.yml"
    assert prepare.is_file(), f"{prepare.relative_to(REPO)}: a scenario prepares, and waits there first"
    (first, play), *_ = _plays(prepare)
    assert first == BOOT_WAIT, f"{prepare.relative_to(REPO)} runs {play.get('name')!r} before the boot wait"


def test_the_boot_wait_runs_no_module_in_a_container():
    # Gathering facts runs the setup module, the very one CI saw lose its payload; raw sends none, assert runs on the
    # controller, and a play with nothing but these two tasks has nowhere to put another.
    (play,) = yaml.safe_load(BOOT_WAIT.read_text())
    assert set(play) == {"name", "hosts", "gather_facts", "tasks"}
    assert play["hosts"] == "all"
    assert play["gather_facts"] is False
    wait, said = play["tasks"]
    assert [key for key in wait if "." in key] == ["ansible.builtin.raw"]
    assert [key for key in said if "." in key] == ["ansible.builtin.assert"]
    # Never changed, for an idempotence stage; a boot that is over is running, or degraded where a unit failed.
    assert wait["changed_when"] is False
    assert said["ansible.builtin.assert"]["that"] == f"({wait['register']}.stdout | trim) in ['running', 'degraded']"


def _boot_wait(tmp_path: Path, pid1: str, answers: list[str], seconds: int = 120) -> subprocess.CompletedProcess:
    """The wait's own script, run by sh against a stand-in systemctl that gives the next of its answers at each call
    and its last for good, `nobus` as systemctl says it before systemd's socket is up; PID 1's name read from a file of
    the test's in place of /proc/1/comm, the 120 s cut to `seconds`, and each second between two calls to 0.05 s."""
    (play,) = yaml.safe_load(BOOT_WAIT.read_text())
    script = play["tasks"][0]["ansible.builtin.raw"]
    assert script.count("/proc/1/comm") == 1 and script.count("timeout 120 ") == 1
    (tmp_path / "comm").write_text(pid1 + "\n")
    script = script.replace("/proc/1/comm", str(tmp_path / "comm")).replace("timeout 120 ", f"timeout {seconds} ")
    (tmp_path / "answers").write_text("".join(f"{answer}\n" for answer in answers))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "systemctl").write_text(
        "#!/bin/sh\n"
        'echo "$*" >> "$BOOT_CALLS"\n'
        'n=$(( $(wc -l < "$BOOT_CALLS") )); last=$(( $(wc -l < "$BOOT_ANSWERS") ))\n'
        '[ "$n" -le "$last" ] || n=$last\n'
        'answer=$(sed -n "${n}p" "$BOOT_ANSWERS")\n'
        "case $answer in\n"
        'nobus) echo "Failed to connect to bus: No such file or directory" >&2; exit 1 ;;\n'
        "running) echo running ;;\n"
        '*) echo "$answer"; exit 1 ;;\n'
        "esac\n"
    )
    (bin_dir / "sleep").write_text("#!/bin/sh\nexec /bin/sleep 0.05\n")
    for tool in bin_dir.iterdir():
        tool.chmod(0o755)
    env = {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "BOOT_CALLS": str(tmp_path / "calls"),
        "BOOT_ANSWERS": str(tmp_path / "answers"),
    }
    return subprocess.run(["/bin/sh", "-c", script], env=env, capture_output=True, text=True, timeout=60)


@NEEDS_TIMEOUT
@pytest.mark.parametrize(
    ("pid1", "answers", "seconds", "said", "waits"),
    [
        # Asked at the very start of a boot, systemctl cannot reach systemd, then says offline: asked again each time.
        pytest.param("systemd", ["nobus", "offline", "degraded"], 120, "degraded", 3, id="early"),
        pytest.param("systemd", ["running"], 120, "running", 1, id="booted"),
        # A boot not over in time: what systemd says then, which the assert refuses.
        pytest.param("systemd", ["starting"], 1, "starting", None, id="too-slow"),
        # No systemd at all, as a platform with the driver's own command would run: said at once, systemctl unasked.
        pytest.param("bash", ["running"], 120, "PID 1 is bash, not systemd", 0, id="no-systemd"),
    ],
)
def test_the_boot_wait_asks_systemd_until_it_says_the_boot_is_over(tmp_path, pid1, answers, seconds, said, waits):
    run = _boot_wait(tmp_path, pid1, answers, seconds)
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == said, (run.stdout, run.stderr)
    calls = (tmp_path / "calls").read_text().splitlines() if (tmp_path / "calls").exists() else []
    if waits is None:
        assert len(calls) > 2 and set(calls[:-1]) == {"is-system-running --wait"}, calls
        assert calls[-1] == "is-system-running", calls
    else:
        assert calls == ["is-system-running --wait"] * waits + ["is-system-running"] * bool(waits), calls


# ----------------------------------------------------------------------- pull requests' labels, and releases ---

LABELS = yaml.safe_load((REPO / ".github" / "workflows" / "labels.yml").read_text())
RELEASE = yaml.safe_load((REPO / ".github" / "workflows" / "release.yml").read_text())
NOTES = yaml.safe_load((REPO / ".github" / "release.yml").read_text())


def _title_tags() -> list[str]:
    """The tags CONTRIBUTING.md asks a pull request's title to start with, in its order."""
    text = (REPO / "CONTRIBUTING.md").read_text()
    paragraph = text[text.index("**PR titles**") :].split("\n\n", 1)[0]
    return list(dict.fromkeys(re.findall(r"`\[(\w+)\]", paragraph)))


def _step(workflow: dict, job: str) -> str:
    (step,) = [step for step in workflow["jobs"][job]["steps"] if "run" in step]
    return step["run"]


def _stand_in_gh(tmp_path: Path) -> Path:
    """A gh that records each call, a line of its arguments. release list answers with the file $GH_RELEASES, a tag a
    line as its --jq leaves them, and fails where $GH_FAILS is set; release create adds its tag to that file; api
    --paginate answers with the file $GH_JOBS, a job a line as its --jq leaves them."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "gh").write_text(
        '#!/bin/sh\nprintf "%s\\n" "$*" >> "$GH_CALLS"\ncase "$1 $2" in\n'
        '  "release list") [ -z "$GH_FAILS" ] && cat "$GH_RELEASES" ;;\n'
        '  "release create") printf "%s\\n" "$3" >> "$GH_RELEASES" ;;\n'
        '  "api --paginate") if [ -n "$GH_JOBS" ]; then cat "$GH_JOBS"; fi ;;\nesac\n'
    )
    (bin_dir / "gh").chmod(0o755)
    return bin_dir


def _run(script: str, tmp_path: Path, cwd: Path, **env: str) -> tuple[subprocess.CompletedProcess, list[str]]:
    """script under bash -e with pipefail, and the calls it made of gh. GitHub runs a step that sets no shell: under
    bash -e alone, without pipefail."""
    calls = tmp_path / "gh-calls"
    calls.unlink(missing_ok=True)
    if not (tmp_path / "bin").exists():
        _stand_in_gh(tmp_path)
    path = [str(tmp_path / "bin")]
    path += [str(Path(found).parent) for found in (shutil.which("jq"), shutil.which("git")) if found]
    run = subprocess.run(
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", script],
        cwd=cwd,
        env={"PATH": ":".join([*path, "/usr/bin", "/bin"]), "GH_CALLS": str(calls), "HOME": str(tmp_path), **env},
        capture_output=True,
        text=True,
        check=False,
    )
    return run, calls.read_text().splitlines() if calls.exists() else []


def _label(tmp_path: Path, title: str, labels=(), author: str = "octocat", head: str = "o/r"):
    env = {"REPO": "o/r", "HEAD_REPO": head, "NUMBER": "7", "TITLE": title, "AUTHOR": author}
    env["LABELS"] = json.dumps(list(labels))
    return _run(_step(LABELS, "label"), tmp_path, tmp_path, **env)


def test_the_labels_are_written_on_pull_request_with_nothing_of_the_pull_request_checked_out():
    """pull_request, which GitHub starts on a public repository where it no longer starts pull_request_target unless
    an Actions policy allows it: the token writes for this repository's own branches, so nothing of the pull request
    is checked out, its title reaches the script as a variable, never inside it, and a fork's is told by the head
    repository GitHub writes into the event."""
    assert LABELS["on"] == {"pull_request": {"types": ["opened", "edited", "reopened"]}}
    assert LABELS["permissions"] == {"pull-requests": "write"}
    (step,) = LABELS["jobs"]["label"]["steps"]
    assert "uses" not in step and "${{" not in step["run"]
    assert step["env"]["TITLE"] == "${{ github.event.pull_request.title }}"
    assert step["env"]["REPO"] == "${{ github.repository }}"
    assert step["env"]["HEAD_REPO"] == "${{ github.event.pull_request.head.repo.full_name }}"


@NEEDS_JQ
def test_every_title_tag_is_a_label_and_every_label_a_section_of_the_notes(tmp_path):
    tags = _title_tags()
    assert tags == ["feat", "fix", "cleanup", "docs", "test", "ci", "build"], tags
    sections = [category["labels"] for category in NOTES["changelog"]["categories"]]
    assert sections[-1] == ["*"], "the last section takes every pull request no other one does"
    for tag in tags:
        run, calls = _label(tmp_path, f"[{tag}] A change")
        assert run.returncode == 0, run.stderr
        (call,) = calls
        label = call.rsplit("labels[]=", 1)[1]
        assert any(label in labels for labels in sections[:-1]), (tag, label)


@NEEDS_JQ
@pytest.mark.parametrize(
    ("title", "labels", "calls"),
    [
        ("[feat] Draw just test live", [], ["POST repos/o/r/issues/7/labels -f labels[]=enhancement"]),
        # A stacked pull request's title: its first kind of change.
        ("[1/2] [VSCodeRemote] [feat] open each VM", [], ["POST repos/o/r/issues/7/labels -f labels[]=enhancement"]),
        # Retagged: the old tag's label goes, and a label of another kind stays.
        (
            "[fix] Hold Ctrl-C off",
            ["enhancement", "python"],
            ["DELETE repos/o/r/issues/7/labels/enhancement", "POST repos/o/r/issues/7/labels -f labels[]=bug"],
        ),
        ("[docs] Show aw status", ["documentation"], []),
        ("[ci] Shard the unit tests", [], ["POST repos/o/r/issues/7/labels -f labels[]=ci"]),
    ],
)
def test_a_pull_request_is_labelled_as_its_titles_tag_says(tmp_path, title, labels, calls):
    run, made = _label(tmp_path, title, labels)
    assert run.returncode == 0, run.stderr
    assert made == [f"api --method {call}" for call in calls]


@NEEDS_JQ
def test_a_title_without_a_tag_is_warned_of_and_its_old_label_taken_off(tmp_path):
    run, made = _label(tmp_path, "Draw just test live", ["enhancement"])
    assert run.returncode == 0, run.stderr
    assert made == ["api --method DELETE repos/o/r/issues/7/labels/enhancement"]
    assert "::warning::The title has none of [feat]" in run.stdout


@NEEDS_JQ
def test_a_forks_pull_request_is_left_unlabelled_with_one_notice_and_asks_nothing_of_gh(tmp_path):
    """A fork's pull request gets a token that cannot write: no gh call, not even the old tag's label taken off, and
    one notice naming the label its title's tag gives, for the maintainer, or that its title has none. A head
    repository GitHub left empty (the fork deleted) is a fork's too."""
    for title, head, said in (
        ("[fix] Hold Ctrl-C off", "someone/agent-warehouse", "its title's [fix] gives bug,"),
        ("[fix] Hold Ctrl-C off", "", "its title's [fix] gives bug,"),
        ("Hold Ctrl-C off", "someone/agent-warehouse", "its title has no tag to give one"),
    ):
        run, made = _label(tmp_path, title, ["enhancement"], head=head)
        assert run.returncode == 0 and made == [], (title, head, run.stdout, run.stderr, made)
        (line,) = run.stdout.splitlines()
        assert line.startswith("::notice::A pull request from a fork is not labelled here") and said in line, line


@NEEDS_JQ
def test_dependabots_pull_requests_are_left_as_it_labels_them(tmp_path):
    run, made = _label(tmp_path, "build(deps): Bump ruff from 0.16.10 to 0.17.0", ["dependencies"], "dependabot[bot]")
    assert run.returncode == 0 and made == [] and run.stdout == "", (run.stdout, run.stderr)


@NEEDS_JQ
def test_a_title_is_never_run(tmp_path):
    title = '[feat] $(touch ran-1) `touch ran-2` "; touch ran-3; "'
    run, made = _label(tmp_path, title)
    assert run.returncode == 0, run.stderr
    assert made == ["api --method POST repos/o/r/issues/7/labels -f labels[]=enhancement"]
    assert not list(tmp_path.glob("ran-*"))


def _git(cwd: Path, *args: str) -> str:
    env = {"PATH": os.environ["PATH"], "HOME": str(cwd), **GIT_ENV}
    return subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True, check=True).stdout


def _signers(key: Path) -> str:
    """release_signers naming key, an Ed25519 key made here with no passphrase, under git's namespace."""
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", key.name, "-f", str(key)], check=True)
    return f'releases@agent-warehouse namespaces="git" {Path(f"{key}.pub").read_text().strip()}\n'


@pytest.fixture(scope="module")
def tagged(tmp_path_factory) -> Path:
    """An origin with main, a branch off it, and a tag of each kind; and a clone of it as actions/checkout leaves
    one: every branch and tag fetched, each tag lightweight, since it fetches a pushed tag by its commit. main's
    first commit has no release_signers (v0.0.1); the tags on its second are checked against a release_signers naming
    the owner's key; its third names the owner's and the newcomer's (v1.0.0, v1.1.0-rc.1, v1.4.0, v1.5.0-rc.1 and
    v1.6.0, signed by the owner), its fourth the newcomer's alone (v1.1.0-rc.2, v1.3.0-rc.1 and v1.3.0, signed by the
    newcomer), and its tip, which the clone holds, the stranger's alone (v2.0.0 and v1.5.0, signed by the stranger, and
    a lightweight v1.2.5). Which tags have a GitHub release is each test's own: _release's published."""
    root = tmp_path_factory.mktemp("release")
    origin, work, checkout = root / "origin.git", root / "work", root / "checkout"
    owner, newcomer, stranger = root / "owner", root / "newcomer", root / "stranger"
    signers = {key: _signers(key) for key in (owner, newcomer, stranger)}
    _git(root, "init", "--quiet", "--bare", "--initial-branch=main", str(origin))
    _git(root, "clone", "--quiet", str(origin), str(work))
    _git(work, "commit", "--quiet", "--allow-empty", "-m", "zero")
    _git(work, "tag", "-a", "v0.0.1", "-m", "Before release_signers")
    (work / "release_signers").write_text(signers[owner])
    _git(work, "add", "release_signers")
    _git(work, "commit", "--quiet", "-m", "one")
    _git(work, "push", "--quiet", "origin", "HEAD:main")
    by_owner, by_newcomer, by_stranger = (
        ("-c", "gpg.format=ssh", "-c", f"user.signingkey={key}") for key in (owner, newcomer, stranger)
    )
    _git(work, *by_owner, "tag", "-s", "v0.1.0", "-m", "First release\n\nEvery VM in one command.")
    _git(work, *by_owner, "tag", "-s", "v1.0.0-rc.1", "-m", "The first candidate")
    _git(work, *by_stranger, "tag", "-s", "v0.4.0", "-m", "Signed by a key its commit does not name")
    _git(work, "tag", "-a", "v0.5.0", "-m", "Unsigned")
    _git(work, "update-ref", "refs/tags/v0.7.0", _git(work, "rev-parse", "refs/tags/v0.1.0").strip())
    _git(work, *by_owner, "tag", "-s", "v0.8.0", "-m", "Signed, then an armoured block after its signature")
    junk = _git(work, "cat-file", "tag", "refs/tags/v0.8.0") + "-----BEGIN JUNK-----\n"
    env = {"PATH": os.environ["PATH"], "HOME": str(work), **GIT_ENV}
    made = subprocess.run(["git", "mktag"], cwd=work, env=env, input=junk, capture_output=True, text=True, check=True)
    _git(work, "update-ref", "refs/tags/v0.8.0", made.stdout.strip())
    _git(work, "tag", "-a", "v1.2", "-m", "Two parts")
    _git(work, "tag", "v0.2.0")
    (work / "release_signers").write_text(signers[owner] + signers[newcomer])
    _git(work, "commit", "--quiet", "-am", "two")
    _git(work, *by_owner, "tag", "-s", "v1.0.0", "-m", "Names the newcomer's key beside the owner's")
    _git(work, *by_owner, "tag", "-s", "v1.1.0-rc.1", "-m", "A candidate naming both keys")
    _git(work, *by_owner, "tag", "-s", "v1.4.0", "-m", "Names both keys, after a refused v1.3.0")
    _git(work, *by_owner, "tag", "-s", "v1.5.0-rc.1", "-m", "The candidate of a final refused and left on main")
    _git(work, *by_owner, "tag", "-s", "v1.6.0", "-m", "Names both keys, after a refused v1.5.0")
    (work / "release_signers").write_text(signers[newcomer])
    _git(work, "commit", "--quiet", "-am", "three")
    _git(work, *by_newcomer, "tag", "-s", "v1.3.0", "-m", "Names the newcomer's key alone")
    _git(work, *by_newcomer, "tag", "-s", "v1.3.0-rc.1", "-m", "The candidate of the change's second release")
    _git(work, *by_newcomer, "tag", "-s", "v1.1.0-rc.2", "-m", "A change of key begun in a candidate")
    (work / "release_signers").write_text(signers[stranger])
    _git(work, "commit", "--quiet", "-am", "four")
    _git(work, *by_stranger, "tag", "-s", "v2.0.0", "-m", "Signed by a key only its own commit names")
    _git(work, "tag", "v1.2.5")
    _git(work, *by_stranger, "tag", "-s", "v1.5.0", "-m", "Signed by a key its candidate's commit does not name")
    _git(work, "push", "--quiet", "origin", "HEAD:main")
    _git(work, "checkout", "--quiet", "-b", "side")
    _git(work, "commit", "--quiet", "--allow-empty", "-m", "off main")
    _git(work, "push", "--quiet", "origin", "side")
    _git(work, "tag", "-a", "v0.3.0", "-m", "Off main")
    _git(work, "tag", "-a", "v1.2.0", "-m", "Off main, between the change of key's two releases")
    _git(work, "push", "--quiet", "origin", "--tags")
    _git(root, "clone", "--quiet", str(origin), str(checkout))
    for tag in _git(checkout, "tag", "--list").split():
        _git(checkout, "tag", "--force", tag, f"{tag}^{{commit}}")
    return checkout


LIST = "release list --exclude-drafts --limit 1000 --json tagName --jq .[].tagName"
# Releases made by hand on GitHub, of a tag off main and of a name that is no version: neither is ever a release before.
BY_HAND = ("v1.2.0", "v1.2")


def _release(tmp_path: Path, checkout: Path, tag: str, published: tuple[str, ...] = (), **env: str):
    """The step run for tag, with the GitHub releases published before the first run in tmp_path and those its runs
    there published since."""
    runner = tmp_path / "runner"
    runner.mkdir(exist_ok=True)
    releases = tmp_path / "releases"
    if not releases.exists():
        releases.write_text("".join(f"{each}\n" for each in published))
    script = _step(RELEASE, "release")
    run, calls = _run(script, tmp_path, checkout, TAG=tag, RUNNER_TEMP=str(runner), GH_RELEASES=str(releases), **env)
    _git(checkout, "tag", "--force", tag, f"{tag}^{{commit}}")  # as the next run's checkout finds it
    return run, calls, runner


def test_an_annotated_semver_tag_on_main_is_released_its_message_first(tmp_path, tagged):
    """v0.1.0 is the first release: none is published before it, so its own commit's release_signers alone checks it."""
    run, calls, runner = _release(tmp_path, tagged, "v0.1.0")
    assert run.returncode == 0, (run.stdout, run.stderr)
    notes = runner / "notes.md"
    assert calls == [LIST, f"release create v0.1.0 --verify-tag --title v0.1.0 --notes-file {notes} --generate-notes"]
    assert notes.read_text().startswith("First release\n\nEvery VM in one command.")
    assert "SIGNATURE" not in notes.read_text()


def test_a_prerelease_is_released_as_one(tmp_path, tagged):
    run, calls, _ = _release(tmp_path, tagged, "v1.0.0-rc.1")
    assert run.returncode == 0, (run.stdout, run.stderr)
    read, call = calls
    assert (
        read == LIST
        and call.startswith("release create v1.0.0-rc.1 ")
        and call.endswith(" --generate-notes --prerelease")
    )


@pytest.mark.parametrize(
    ("tag", "said"),
    [
        ("v0.2.0", "is a lightweight tag"),
        ("v0.3.0", "is on a commit main does not have"),
        ("v1.2", "is not vMAJOR.MINOR.PATCH"),
    ],
)
def test_a_tag_that_is_no_release_is_refused_before_anything_is_published(tmp_path, tagged, tag, said):
    run, calls, _ = _release(tmp_path, tagged, tag)
    assert run.returncode == 1 and calls == [], (run.stdout, run.stderr, calls)
    assert f"::error::{tag} {said}" in run.stdout
    assert ": delete the tag " in run.stdout.splitlines()[-1]


UNSIGNED = "is not signed by a key release_signers names at its commit: delete the tag and sign it again with that key"
ARMOUR = "carries no SSH signature as its last armoured block: delete the tag and sign it again (git tag -s)"


@pytest.mark.parametrize(
    ("tag", "said"),
    [
        pytest.param("v0.4.0", UNSIGNED, id="signed-by-a-key-only-main-s-tip-names"),
        pytest.param("v0.5.0", ARMOUR, id="unsigned"),
        # Only this case catches an armour check that reads a block but the last: v0.8.0's signature is good.
        pytest.param("v0.8.0", ARMOUR, id="an-armoured-block-after-its-ssh-signature"),
        pytest.param(
            "v0.7.0",
            "is a signed tag named v0.1.0: delete the tag and sign the release again under its own name",
            id="v0.1.0-s-signed-object-under-a-new-version-s-name",
        ),
    ],
)
def test_a_tag_aw_install_would_refuse_is_refused_before_anything_is_published(tmp_path, tagged, tag, said):
    run, calls, _ = _release(tmp_path, tagged, tag)
    assert run.returncode == 1 and calls == [], (run.stdout, run.stderr, calls)
    assert f"::error::{tag} {said}" in run.stdout
    assert ": delete the tag " in run.stdout.splitlines()[-1]


def test_the_tag_is_checked_against_release_signers_at_its_commit_as_aw_install_checks_it_before_it_is_published():
    script = _step(RELEASE, "release")
    checked = re.sub(r"\\\n\s*", "", script[: script.index("gh release create")])
    assert 'git show "refs/tags/$1^{commit}:release_signers" > "$signers"' in checked
    (settings,) = re.findall(r"! git ((?:-c \S+ )+)verify-tag \"refs/tags/\$TAG\"; then", checked)
    words = release.git("$signers", "verify-tag")
    pinned = [word for before, word in zip(words, words[1:], strict=False) if before == "-c"]
    assert sorted(each.strip('"') for each in re.findall(r"-c (\S+)", settings)) == sorted(pinned)
    armour = checked.index("grep -a -- '^-----BEGIN ' | tail -n 1)\" != '-----BEGIN SSH SIGNATURE-----' ]; then")
    named = checked.index('done <<< "$(git cat-file tag "refs/tags/$TAG")"')
    assert armour < checked.index("verify-tag") < checked.index('vouched "$TAG"\n') < named
    assert named < checked.index('if [ "$named" != "$TAG" ]; then') < checked.index("gh release list")


def _published(run, calls: list[str], tag: str) -> None:
    assert run.returncode == 0, (tag, run.stdout, run.stderr)
    read, made = calls
    assert read == LIST and made.startswith(f"release create {tag} --verify-tag "), calls


def _refused(run, calls: list[str], said: str) -> None:
    assert run.returncode == 1 and calls == [LIST], (run.stdout, run.stderr, calls)
    assert run.stdout.splitlines()[-1] == said


def _upgrade_refusal(tag: str, at: str, what: str) -> str:
    return (
        f"::error::{tag} is not signed by a key release_signers names at {at}, {what}, which an upgrade from {at}"
        " checks it against: delete the tag and sign it again with a key named both there and at its own commit, or,"
        f" where no key is named at both, first commit to main a release_signers naming a key of {at}'s beside the new"
        " one (a change of key takes two final releases: CONTRIBUTING.md, Releasing)"
    )


def test_a_change_of_key_in_two_final_releases_is_published_both_times(tmp_path, tagged):
    """CONTRIBUTING's change of key: v1.0.0 names the newcomer's key beside the owner's and the owner signs it, as
    v1.0.0-rc.1 and v0.1.0 ask; v1.3.0 names the newcomer's alone and the newcomer signs it, as v1.0.0, published by
    the run before, asks. v1.0.0-rc.1, which names the owner's alone, is below v1.0.0 (sort -V puts it above), and
    neither BY_HAND release counts, though each is newer than v1.0.0: v1.2.0 is off main and v1.2 no version."""
    for tag in ("v1.0.0", "v1.3.0"):
        run, calls, _ = _release(tmp_path, tagged, tag, ("v0.1.0", "v1.0.0-rc.1", *BY_HAND))
        _published(run, calls, tag)


def test_a_tag_signed_by_a_key_only_its_own_commit_names_is_refused_as_an_upgrade_would_refuse_it(tmp_path, tagged):
    """v2.0.0's own release_signers names the stranger's key, which signed it, but v1.3.0's, the release before it,
    names the newcomer's alone: every program installed from v1.3.0 checks v2.0.0 against that file (§16.3)."""
    run, calls, _ = _release(tmp_path, tagged, "v2.0.0", ("v0.1.0", "v1.0.0", "v1.3.0"))
    _refused(run, calls, _upgrade_refusal("v2.0.0", "v1.3.0", "the release before it"))


def test_a_final_release_is_checked_against_the_final_release_before_it_across_a_candidate(tmp_path, tagged):
    """v1.1.0-rc.1 names both keys and the owner signs it; v1.3.0, signed by the newcomer, passes it, but plain aw
    install, which takes no prerelease, upgrades v0.1.0's programs to v1.3.0 straight, against v0.1.0's file."""
    run, calls, _ = _release(tmp_path, tagged, "v1.1.0-rc.1", ("v0.1.0",))
    _published(run, calls, "v1.1.0-rc.1")
    run, calls, _ = _release(tmp_path, tagged, "v1.3.0")
    _refused(run, calls, _upgrade_refusal("v1.3.0", "v0.1.0", "the final release before it"))


def test_a_change_of_key_begun_in_a_candidate_is_refused_at_the_candidate_s_own_push(tmp_path, tagged):
    """v1.1.0-rc.1 names both keys and the owner signs it; v1.1.0-rc.2 names the newcomer's alone and the newcomer
    signs it, as v1.1.0-rc.1 asks, but a program of v0.1.0, the final release before it, whose file names the owner's
    alone, takes it by aw install --version v1.1.0-rc.2: a candidate is checked against the final release before it
    too."""
    run, calls, _ = _release(tmp_path, tagged, "v1.1.0-rc.1", ("v0.1.0",))
    _published(run, calls, "v1.1.0-rc.1")
    run, calls, _ = _release(tmp_path, tagged, "v1.1.0-rc.2")
    _refused(run, calls, _upgrade_refusal("v1.1.0-rc.2", "v0.1.0", "the final release before it"))


def test_a_candidate_of_the_second_release_of_a_change_of_key_is_published_and_then_its_release(tmp_path, tagged):
    """CONTRIBUTING's way with a candidate: after v1.0.0, naming both keys, v1.3.0-rc.1 and v1.3.0 name the newcomer's
    alone and the newcomer signs them; v1.0.0 is the release before the candidate and the final release before both."""
    for tag in ("v1.3.0-rc.1", "v1.3.0"):
        run, calls, _ = _release(tmp_path, tagged, tag, ("v0.1.0", "v1.0.0"))
        _published(run, calls, tag)


def test_a_release_counts_as_published_by_its_whole_name_never_by_its_candidate_s(tmp_path, tagged):
    """v1.5.0, signed by the stranger, is refused against v1.5.0-rc.1, its published candidate, and left on main; the
    releases gh lists hold the name v1.5.0 inside v1.5.0-rc.1, but v1.6.0 is checked against the candidate, never
    against v1.5.0's file, which names the stranger's alone."""
    run, calls, _ = _release(tmp_path, tagged, "v1.5.0", ("v0.1.0", "v1.5.0-rc.1"))
    _refused(run, calls, _upgrade_refusal("v1.5.0", "v1.5.0-rc.1", "the release before it"))
    run, calls, _ = _release(tmp_path, tagged, "v1.6.0")
    _published(run, calls, "v1.6.0")


def test_a_lightweight_tag_left_on_main_is_no_release_before_the_next(tmp_path, tagged):
    """v1.2.5, lightweight on main's tip, which names the stranger's key alone, is refused and never published: v1.3.0
    is checked against v1.0.0, the release before it, which its programs run."""
    run, calls, _ = _release(tmp_path, tagged, "v1.2.5", ("v0.1.0", "v1.0.0"))
    assert run.returncode == 1 and calls == [], (run.stdout, run.stderr, calls)
    assert run.stdout.splitlines()[-1].startswith("::error::v1.2.5 is a lightweight tag: delete the tag ")
    run, calls, _ = _release(tmp_path, tagged, "v1.3.0")
    _published(run, calls, "v1.3.0")


def test_a_refused_tag_left_on_main_is_no_release_before_contributing_s_next_release(tmp_path, tagged):
    """v1.3.0, signed by the newcomer alone straight after v0.1.0, is refused and left on main; v1.4.0, CONTRIBUTING's
    first release of the change, naming both keys and signed by the owner, is checked against v0.1.0, not v1.3.0."""
    run, calls, _ = _release(tmp_path, tagged, "v1.3.0", ("v0.1.0",))
    _refused(run, calls, _upgrade_refusal("v1.3.0", "v0.1.0", "the release before it"))
    run, calls, _ = _release(tmp_path, tagged, "v1.4.0")
    _published(run, calls, "v1.4.0")


def test_a_release_before_whose_commit_has_no_release_signers_refuses_the_tag(tmp_path, tagged):
    """v0.0.1's commit has no release_signers, so no program of it can check v0.1.0: a missing file is refused, never
    read as no release before."""
    run, calls, _ = _release(tmp_path, tagged, "v0.1.0", ("v0.0.1",))
    _refused(
        run,
        calls,
        "::error::v0.0.1, the release before it, has no release_signers at its commit, so no program of it can check"
        " v0.1.0: delete the tag",
    )


def test_a_failed_read_of_the_releases_or_the_tags_stops_the_step_before_anything_is_published(tmp_path, tagged):
    """A gh release list or a git tag --merged that fails stops the step, never read as no release before: v0.1.0,
    which none precedes, would be published."""
    reading = tmp_path / "gh"
    reading.mkdir()
    run, calls, _ = _release(reading, tagged, "v0.1.0", GH_FAILS="1")
    assert run.returncode != 0 and calls == [LIST], (run.stdout, run.stderr, calls)
    failing = tmp_path / "git"
    failing.mkdir()
    _stand_in_gh(failing)
    real = shutil.which("git")
    (failing / "bin" / "git").write_text(
        f'#!/bin/sh\ncase " $* " in *" --merged "*) exit 128 ;; esac\nexec {real} "$@"\n'
    )
    (failing / "bin" / "git").chmod(0o755)
    run, calls, _ = _release(failing, tagged, "v0.1.0")
    assert run.returncode != 0 and calls == [], (run.stdout, run.stderr, calls)


# Semantic Versioning's precedence, rising: semver.org's item 11, its examples first; then numbers past 64 bits, ASCII
# order and a release's own prereleases.
RISING = (
    "v1.0.0-alpha",
    "v1.0.0-alpha.1",
    "v1.0.0-alpha.beta",
    "v1.0.0-beta",
    "v1.0.0-beta.2",
    "v1.0.0-beta.11",
    "v1.0.0-rc.1",
    "v1.0.0",
    "v1.9.0",
    "v1.10.0",
    "v1.11.0",
    "v2.0.0",
    "v2.1.0",
    "v2.1.1",
    "v2.7.0",
    "v3.0.0-RC.9",
    "v3.0.0-rc.3",
    "v3.0.0-rc.99999999999999999999",
    "v3.0.0-rc.100000000000000000000",
    "v3.0.0-rc.100000000000000000000.0",
    "v3.0.0-rc-1",
    "v3.0.0",
    "v99999999999999999999.0.0",
)


def test_the_release_before_a_tag_is_found_by_semantic_versioning_s_precedence():
    """The step's own order and below, run once over every pair of RISING in its order, each pair both ways and each
    version against itself: sort -V and a comparison of the numbers as words both put a pair here the wrong way. Run
    under en_US.UTF-8 where the system has it, whose collation is not ASCII's, which the step's order asks."""
    script = _step(RELEASE, "release")
    functions = script[script.index("order() {") : script.index("\n}\n", script.index("below() {")) + 3]
    probe = functions + 'for a in "$@"; do for b in "$@"; do below "$a" "$b" && echo "$a $b"; done; done; true'
    listed = subprocess.run(["locale", "-a"], capture_output=True, text=True, check=False).stdout.split()
    env = dict(os.environ)
    if any(name.lower().replace("-", "") == "en_us.utf8" for name in listed):
        env["LC_ALL"] = "en_US.UTF-8"  # its collation puts rc below RC, where ASCII puts RC first
    run = subprocess.run(
        ["bash", "-c", probe, "-", *RISING], capture_output=True, text=True, check=False, timeout=60, env=env
    )
    assert run.returncode == 0 and run.stderr == "", run.stderr
    said = run.stdout.splitlines()
    assert said == [f"{a} {b}" for i, a in enumerate(RISING) for b in RISING[i + 1 :]], said


# ----------------------------------------------------------------------------- what a version promises about ---


def _promised(pattern: str) -> set[str]:
    """The names in backticks of the part of CONTRIBUTING.md's Releasing section that pattern's group holds."""
    text = (REPO / "CONTRIBUTING.md").read_text()
    section = text[text.index("## Releasing") :]
    return set(re.findall(r"`([\w-]+)`", re.search(pattern, section, re.S).group(1)))


def _recipes(group: str) -> set[str]:
    """The justfile's recipes in a group: each recipe's [group] attribute sits in the lines above its header."""
    found, attributes = set(), []
    for line in (REPO / "justfile").read_text().splitlines():
        if line.startswith("["):
            attributes.append(line)
        elif header := re.match(r"^([a-z][\w-]*)\b(?! *:=)[^#]*:$", line):
            if f"[group('{group}')]" in attributes:
                found.add(header.group(1))
            attributes = []
    return found


def test_the_interface_a_version_promises_is_aw_s():
    """CONTRIBUTING.md names what a version number promises about - aw's verbs, the roles --tags takes, what aw reads
    from the environment, the verbs that print JSON - and what it does not, the justfile's tasks. A verb, a role, a
    variable or a --json added to aw, or a recipe to the justfile, would otherwise fall outside the promise, or inside
    it, without a word; the launcher reads PYTHON and UV."""
    from claude_vm.cli import before
    from claude_vm.engine import init
    from claude_vm.fleet import paths, vaultkey
    from claude_vm.schema.rules import CONFIGURE_ROLES
    from claude_vm.schema.words import VERBS

    assert _promised(r"the verbs of `aw` - (.*?) - with their words") == set(VERBS)
    assert _promised(r"The repository's own tasks, the recipes of `just` - (.*?) - the\s+role variables") == _recipes(
        "develop"
    )
    assert _promised(r"the role names `aw deploy --tags` takes: (.*?);") == set(CONFIGURE_ROLES)
    own = {paths.VARIABLE, vaultkey.VARIABLE, init.SECRET_VARIABLE, *before.ENVIRONMENT, "PYTHON", "UV"}
    assert _promised(r"what is read from the environment: (.*?);") == own
    text = (REPO / "CONTRIBUTING.md").read_text()
    printed = re.search(r"^- the JSON (.*?) print,", text[text.index("## Releasing") :], re.M | re.S).group(1)
    json = {verb.name for verb in VERBS.values() if any(each.long == "json" for each in verb.options)}
    assert set(re.findall(r"`aw (\w+) --json`", printed)) == json


def test_no_checkout_leaves_the_workflow_s_token_in_git_s_config():
    # actions/checkout writes the job's token into .git/config unless told not to, where every later step - and
    # whatever a test, a hook or a dependency runs - can read it. No step after a checkout fetches or pushes.
    checkouts = []
    for workflow in sorted((REPO / ".github" / "workflows").glob("*.yml")):
        for name, job in yaml.safe_load(workflow.read_text())["jobs"].items():
            for step in job.get("steps", []):
                if str(step.get("uses", "")).startswith("actions/checkout@"):
                    checkouts.append((workflow.name, name, (step.get("with") or {}).get("persist-credentials")))
    assert checkouts and all(kept is False for _, _, kept in checkouts), checkouts


# A module of the Proxmox collection, or its group, as a task, a module_defaults or an action names it.
PROXMOX_MODULE = re.compile(r"(?:group/)?community\.proxmox\.\w+")


def _named(node: object) -> list[str]:
    """Every mapping key and string of a YAML document that is a module of the Proxmox collection, or its group."""
    if isinstance(node, dict):
        return [found for key, value in node.items() for found in (*_named(key), *_named(value))]
    if isinstance(node, list):
        return [found for item in node for found in _named(item)]
    return [node] if isinstance(node, str) and PROXMOX_MODULE.fullmatch(node.strip()) else []


def test_no_tracked_yaml_names_a_module_of_the_proxmox_collection():
    """Card K25: the collection left requirements.yml, so a task or a module_defaults that names one of its modules
    would fail where it runs."""
    listed = subprocess.run(["git", "ls-files", "-z", "*.yml", "*.yaml"], cwd=REPO, capture_output=True, text=True)
    named = {}
    for path in filter(None, listed.stdout.split("\0")):
        try:
            documents = list(yaml.safe_load_all((REPO / path).read_text(encoding="utf-8")))
        except (yaml.YAMLError, UnicodeDecodeError, FileNotFoundError):
            continue
        if found := [each for document in documents for each in _named(document)]:
            named[path] = found
    assert named == {}
    tasks = [{"community.proxmox.proxmox_kvm": {}, "vars": {"said": "community.proxmox is gone"}}]
    assert _named({"tasks": tasks, "module_defaults": {"group/community.proxmox.proxmox": {}}}) == [
        "community.proxmox.proxmox_kvm",
        "group/community.proxmox.proxmox",
    ]


def test_the_canary_reads_the_image_and_its_list_from_the_rows_defaults():
    # The two patterns of its step each find one literal of the settings table, the rows' defaults.
    (step,) = [step["run"] for step in JOBS["canary"]["steps"] if "cloud-images" in step.get("run", "")]
    assert "source=lib/claude_vm/fleet/registry.py" in step
    source = (REPO / "lib" / "claude_vm" / "fleet" / "registry.py").read_text()
    image = re.findall(r'"https://cloud-images\.ubuntu\.com/[^"]+\.img"', source)
    sums = re.findall(r'"sha256:https://cloud-images\.ubuntu\.com/[^"]+/SHA256SUMS"', source)
    assert [each.strip('"') for each in image] == [registry.row("proxmox_template_image_url").default]
    assert [each.strip('"') for each in sums] == [registry.row("proxmox_template_image_checksum").default]


def _defined(tree: ast.Module) -> set[str]:
    """The names a module binds at its top level: its functions, classes, assignments and imports."""
    found: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            found.add(node.name)
        elif isinstance(node, ast.Import | ast.ImportFrom):
            found |= {(alias.asname or alias.name).partition(".")[0] for alias in node.names}
        elif isinstance(node, ast.Assign | ast.AnnAssign):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            found |= {each.id for target in targets for each in ast.walk(target) if isinstance(each, ast.Name)}
    return found


def test_the_on_scenario_reads_only_names_the_controller_scenario_s_driver_defines():
    # Review 722's L8: molecule/on/driver.py loads molecule/controller/driver.py and reads its names, so a change there
    # that drops or renames one is caught here, before the on scenario runs (testing.md §11.3 says on runs that file).
    read = ast.parse((REPO / "molecule" / "on" / "driver.py").read_text())
    taken = {
        node.attr
        for node in ast.walk(read)
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "controller"
    }
    defined = _defined(ast.parse((REPO / "molecule" / "controller" / "driver.py").read_text()))
    assert len(taken) > 20 and taken <= defined, sorted(taken - defined)


def test_the_on_scenario_s_containers_leave_no_volume_behind():
    # Review 722's L7: the docker driver's destroy keeps a container's anonymous volumes unless keep_volumes is false.
    platforms = yaml.safe_load((REPO / "molecule" / "on" / "molecule.yml").read_text())["platforms"]
    assert len(platforms) == 5 and all(each.get("keep_volumes") is False for each in platforms)
