"""tests/unit/conftest.py's --shard, as CI splits the unit tests (docs/architecture/ci.md): N shards that between them
run every test exactly once, the tests that share a fixture's run in one of them; and xdist's loadgroup, which keeps
them on one worker.

Each look is a collection of the suite in a pytest of its own, as each CI shard collects it.
"""

from __future__ import annotations

import ast
import os
import re
import subprocess
from pathlib import Path

import pytest
from conftest import shard_owners
from harness import pytest_command
from hypothesis import given
from hypothesis import strategies as st

REPO = Path(__file__).resolve().parents[2]


# Made once for the module: its tests read the three shards of 3, each a collection of the whole suite. Every test
# takes everything, which makes them one xdist group (conftest.py), so they share one worker and this cache.
_COLLECTED: dict[tuple[str, ...], list[str]] = {}


def _collected(tmp_path: Path, *args: str) -> list[str]:
    """The node IDs a run of tests/unit with args would run, collected once, the first time by a pytest started in
    tmp_path, the test's own."""
    if args not in _COLLECTED:
        # Nothing of this run's own pytest, an xdist worker's included.
        env = {name: value for name, value in os.environ.items() if not name.startswith("PYTEST")}
        result = subprocess.run(
            pytest_command(tmp_path, "-o", "addopts=", "--collect-only", "-q", "tests/unit", *args),
            cwd=REPO,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        _COLLECTED[args] = [line for line in result.stdout.splitlines() if "::" in line]
    return _COLLECTED[args]


@pytest.fixture(scope="module")
def everything(tmp_path_factory) -> list[str]:
    return _collected(tmp_path_factory.mktemp("everything"))


@pytest.mark.parametrize("count", [3])
def test_the_shards_run_every_test_exactly_once(everything, count, tmp_path) -> None:
    shards = [_collected(tmp_path, "--shard", f"{index}/{count}") for index in range(1, count + 1)]
    assert all(shards), [len(shard) for shard in shards]
    ran = [test for shard in shards for test in shard]
    assert sorted(ran) == sorted(everything)


@given(
    st.dictionaries(st.text(min_size=1, max_size=8), st.floats(min_value=0, max_value=1000), max_size=40),
    st.integers(min_value=1, max_value=8),
)
def test_every_unit_has_exactly_one_shard_and_no_shard_holds_a_unit_s_weight_more_than_another(weight, count) -> None:
    """conftest's shard function, as --shard I/N splits the units: each unit one owner among the N, and the shards'
    loads, balanced, within the heaviest unit's weight of each other, so that no shard is left a minute's work alone."""
    owner = shard_owners(weight, count)
    assert set(owner) == set(weight) and set(owner.values()) <= set(range(count))
    loads = [sum(weight[key] for key in owner if owner[key] == slot) for slot in range(count)]
    assert max(loads) - min(loads) <= max(weight.values(), default=0.0) + 1e-6, loads


def test_every_test_of_the_engine_s_files_is_marked_engine_and_no_other(everything, tmp_path) -> None:
    # As just test engine and CI's engine job select them, -m engine: tests/unit/test_aw_*.py and test_control_*.py.
    # A collection of the whole suite of its own, so that a run of one shard or one file holds it whole all the same.
    engine = _collected(tmp_path, "-m", "engine")
    assert engine and sorted(engine) == sorted(
        test for test in everything if test.startswith(("tests/unit/test_aw_", "tests/unit/test_control_"))
    )


def _taking(module: str, fixture: str) -> set[str]:
    """The test functions of module that ask for fixture by argument."""
    tree = ast.parse((REPO / "tests" / "unit" / module).read_text())
    tests = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")]
    return {node.name for node in tests if fixture in [argument.arg for argument in node.args.args]}


@pytest.mark.parametrize(
    ("module", "fixture"),
    [("test_cloud_init_wait.py", "waited"), ("test_ci.py", "tagged"), ("test_aw_session_notes.py", "notes")],
)
def test_the_tests_that_share_a_fixture_are_never_split(everything, module, fixture, tmp_path) -> None:
    shards = [_collected(tmp_path, "--shard", f"{index}/3") for index in range(1, 4)]
    names = _taking(module, fixture)
    assert names, (module, fixture)
    holding = [
        index
        for index, shard in enumerate(shards, 1)
        if any(f"/{module}::" in test and test.split("::")[1].split("[")[0] in names for test in shard)
    ]
    assert len(holding) == 1, (module, fixture, holding)


def _module_fixtures(tree: ast.Module) -> set[str]:
    def module_scoped(decorator: ast.expr) -> bool:
        keywords = decorator.keywords if isinstance(decorator, ast.Call) else []
        return any(keyword.arg == "scope" and getattr(keyword.value, "value", None) == "module" for keyword in keywords)

    functions = [node for node in tree.body if isinstance(node, ast.FunctionDef)]
    return {node.name for node in functions if any(module_scoped(decorator) for decorator in node.decorator_list)}


def test_every_fixture_made_on_each_worker_is_a_module_fixture_of_its_own_module() -> None:
    # conftest.py looks EACH_WORKER's names up and never checks them: a name that is no module-scoped fixture of its
    # module would hold nothing apart, and say so nowhere.
    declared = {}
    for path in sorted((REPO / "tests" / "unit").glob("test_*.py")):
        tree = ast.parse(path.read_text())
        for node in tree.body:
            names = [getattr(target, "id", "") for target in node.targets] if isinstance(node, ast.Assign) else []
            if names == ["EACH_WORKER"]:
                declared[path.name] = (ast.literal_eval(node.value), _module_fixtures(tree))
    assert set(declared) >= {"test_aw_claude_install.py", "test_aw_status_pool.py", "test_aw_code.py"}, sorted(declared)
    for module, (names, fixtures) in declared.items():
        assert names and names <= fixtures, (module, sorted(names - fixtures))


GROUPED = """
import pytest


@pytest.mark.xdist_group("pair")
def test_one():
    pass


@pytest.mark.xdist_group("pair")
def test_two():
    pass


@pytest.mark.xdist_group("pair")
def test_three():
    pass


@pytest.mark.xdist_group("pair")
def test_four():
    pass
"""


def test_xdist_puts_each_group_on_one_worker(tmp_path) -> None:
    # xdist 3.8.0 grouped by writing `@<group>` onto item._nodeid; pytest 9.2 reads nodeid from elsewhere, the write was
    # lost, and --dist loadgroup quietly became plain load: every worker made every module fixture again, and
    # 2.x's test_code_session.py's ran out its time. xdist 3.9.0 keeps the group off the id, so what holds is the
    # worker: four tests on two workers, which plain load would split. dependabot.yml holds pytest back while it fails.
    (tmp_path / "test_grouped.py").write_text(GROUPED)
    env = {name: value for name, value in os.environ.items() if not name.startswith("PYTEST")}
    result = subprocess.run(
        pytest_command(tmp_path, "-o", "addopts=", "-n", "2", "--dist", "loadgroup")
        + ["--color=no", "-v", "test_grouped.py"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    ran = re.findall(r"^\[(gw[0-9]+)\] \[ *[0-9]+%\] PASSED (\S+)", result.stdout, re.M)
    names = ["test_four", "test_one", "test_three", "test_two"]
    assert sorted(test for _, test in ran) == [f"test_grouped.py::{name}" for name in names], result.stdout
    assert len({worker for worker, _ in ran}) == 1, result.stdout
