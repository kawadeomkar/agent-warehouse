"""The type gate, `just lint types`: Pyrefly's strict preset over the new engine's code (toolchain.md, §13).

pyproject.toml's [tool.pyrefly] is its one configuration. Every file the comment rule calls new is held, from its first
commit, and the reused modules that pass, a list that only grows. EXEMPT, the files that failed when the gate came,
only shrinks: a file leaves it and the configuration in the change that makes it pass."""

from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path

import tomllib
from harness import repo_texts

REPO = Path(__file__).resolve().parents[2]
NEW = ("schema", "cli", "engine", "pve", "ssh", "vendors", "runs", "fleet", "guest", "control")
PROGRAMS = ("tools/aw", "tools/comments")
REUSED = (
    "lib/claude_vm/store.py",
    "lib/claude_vm/__init__.py",
    "lib/claude_vm/catalogue.py",
    "lib/claude_vm/wire.py",
    "lib/claude_vm/openpgp.py",
    "lib/claude_vm/proc.py",
    "lib/claude_vm/status",
    "lib/claude_vm/tui",
    "lib/claude_vm/sessions.py",
    "lib/claude_vm/claude_config.py",
    "lib/claude_vm/mcp",
    "lib/claude_vm/checks.py",
    "lib/claude_vm/hosts",
    "lib/claude_vm/trust.py",
    "lib/claude_vm/init.py",
    "lib/claude_vm/text.py",
    "lib/claude_vm/editors",
    "lib/claude_vm/desktop.py",
    "lib/claude_vm/vpn",
    "lib/claude_vm/golden.py",
    "lib/claude_vm/run/next_steps.py",
    "lib/claude_vm/route.py",
    "lib/claude_vm/proxmox.py",
    "lib/claude_vm/account.py",
)
HELD = (*(f"lib/claude_vm/{package}" for package in NEW), "lib/claude_vm/secret.py", *PROGRAMS, *REUSED)
KEYS = {
    "preset",
    "python-version",
    "search-path",
    "enabled-ignores",
    "use-ignore-files",
    "project-includes",
    "errors",
    "project-excludes",
}
EXEMPT: frozenset[str] = frozenset()


def _config() -> dict:
    return tomllib.loads((REPO / "pyproject.toml").read_text())["tool"]["pyrefly"]


def _failing(paths: list[str], *flags: str) -> set[str]:
    """The paths of those given in which the gate's configuration, its exemptions emptied, finds an error: under
    Pyrefly's flags given too."""
    pyrefly = Path(sys.executable).parent / "pyrefly"
    ran = subprocess.run(
        [str(pyrefly), "check", "--config", "pyproject.toml", "--python-interpreter-path", sys.executable, *flags]
        + ["--project-excludes", "**/__pycache__/**", "--output-format", "json", *paths],
        cwd=REPO,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    assert ran.returncode in (0, 1), ran.stderr
    return {error["path"] for error in json.loads(ran.stdout)["errors"]}


def _covered() -> set[str]:
    """The files Pyrefly reads under the gate's configuration, as its own dump-config lists them."""
    pyrefly = Path(sys.executable).parent / "pyrefly"
    ran = subprocess.run(
        [str(pyrefly), "dump-config", "--config", "pyproject.toml", "--python-interpreter-path", sys.executable]
        + ["--max-files", "all"],
        cwd=REPO,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
        timeout=300,
    )
    assert ran.returncode == 0, ran.stdout
    lines = ran.stdout.splitlines()
    assert lines.count("  Covered files:") == 1, ran.stdout
    covered = []
    for line in lines[lines.index("  Covered files:") + 1 :]:
        if not line.startswith("    /"):
            break
        covered.append(Path(line.strip()).resolve().relative_to(REPO).as_posix())
    return set(covered)


def _comments_tool():
    spec = spec_from_loader("comments_tool", SourceFileLoader("comments_tool", str(REPO / "tools" / "comments")))
    assert spec and spec.loader
    tool = module_from_spec(spec)
    spec.loader.exec_module(tool)
    return tool


def test_the_gate_is_the_strict_preset_over_the_new_code_at_the_floor_s_python():
    """A key the test does not name (an errors table, a sub-config, permissive-ignores) loosens the preset unseen."""
    config = _config()
    assert set(config) == KEYS, set(config) ^ KEYS
    assert config["preset"] == "strict"
    assert config["python-version"] == "3.13"
    assert config["search-path"] == ["lib"]
    assert config["enabled-ignores"] == ["pyrefly"], "a type: ignore of any code would hide any finding"
    assert config["use-ignore-files"] is False, "a file .gitignore names would leave the gate unseen"
    assert tuple(config["project-includes"]) == HELD


def test_the_kinds_pyrefly_1_5_added_are_errors_or_off_by_name():
    """Each kind fixed everywhere is an error, so a finding of it fails the gate rather than warn unseen; the two off
    are off for the reasons pyproject.toml gives beside them (A59). A kind of the preset's own turned off, or another
    made a warning, loosens the gate: it is named here first."""
    assert _config()["errors"] == {
        "deprecated": "error",
        "implicit-import": "error",
        "redundant-cast": "error",
        "redundant-condition": "error",
        "unreachable-except-clause": "error",
        "unnecessary-type-conversion": False,
        "untyped-import": False,
    }


def test_the_reused_modules_that_pass_stay_held():
    """The reused modules that passed the preset when the gate came: a list that only grows, never exempted."""
    held = _config()["project-includes"]
    assert set(REUSED) <= set(held), set(REUSED) - set(held)
    assert not set(REUSED) & set(_config()["project-excludes"])
    assert {
        "lib/claude_vm/store.py",
        "lib/claude_vm/__init__.py",
        "lib/claude_vm/catalogue.py",
        "lib/claude_vm/wire.py",
        "lib/claude_vm/openpgp.py",
        "lib/claude_vm/proc.py",
        "lib/claude_vm/status",
        "lib/claude_vm/tui",
        "lib/claude_vm/sessions.py",
        "lib/claude_vm/claude_config.py",
        "lib/claude_vm/mcp",
        "lib/claude_vm/checks.py",
        "lib/claude_vm/hosts",
        "lib/claude_vm/trust.py",
        "lib/claude_vm/init.py",
        "lib/claude_vm/text.py",
        "lib/claude_vm/editors",
        "lib/claude_vm/desktop.py",
        "lib/claude_vm/vpn",
        "lib/claude_vm/golden.py",
        "lib/claude_vm/run/next_steps.py",
        "lib/claude_vm/route.py",
        "lib/claude_vm/proxmox.py",
        "lib/claude_vm/account.py",
    } <= set(REUSED)


def test_every_file_the_comment_rule_calls_new_is_one_pyrefly_reads():
    """The comment rule's is_new and is_read are the one word on which files are the new engine's Python, a file before
    its first commit too. Pyrefly skips a file an ignore file names, and one with no .py that a folder holds, so which
    files it reads is asked of it, never matched against a pattern; a held file with no .py is an include of its own."""
    tool = _comments_tool()
    texts = [(path.relative_to(REPO).as_posix(), text) for path, text in repo_texts(untracked=True)]
    new = sorted(path for path, text in texts if tool.is_new(path) and tool.is_read(path, text))
    assert "tools/comments" in new and "lib/claude_vm/schema/words.py" in new, new
    held = _config()["project-includes"]
    bare = [path for path in new if not path.endswith(".py") and path not in held]
    assert not bare, f"a held file with no .py is named in [tool.pyrefly]'s project-includes: {bare}"
    covered = _covered()
    assert "tools/aw" in covered and "lib/claude_vm/store.py" in covered, sorted(covered)
    left = [path for path in new if path not in covered and path not in EXEMPT]
    assert not left, f"files of the new engine Pyrefly does not read: {left}"


def test_the_new_code_s_packages_are_every_package_the_gate_holds():
    """A package of the new engine's that the gate leaves out is code no type is checked in."""
    on_disk = {path.parent.name for path in (REPO / "lib" / "claude_vm").glob("*/__init__.py")}
    assert set(NEW) <= on_disk, set(NEW) - on_disk
    tree = ast.parse((REPO / "tools" / "comments").read_text())
    (said,) = [
        ast.literal_eval(node.value)
        for node in tree.body
        if isinstance(node, ast.Assign) and [getattr(target, "id", "") for target in node.targets] == ["NEW"]
    ]
    assert said == NEW, "the comment rule's new code and the type gate's are one list"


def test_the_exemptions_are_exempt_and_every_one_still_exists():
    """A path leaves both lists in one change, so a return to the configuration alone fails here."""
    exempt = _config()["project-excludes"]
    assert exempt == sorted(set(exempt)), "the exemptions are sorted, each once"
    added = set(exempt) - EXEMPT
    assert not added, f"a file is held from its first commit: fix it rather than exempt it: {sorted(added)}"
    taken = EXEMPT - set(exempt)
    assert not taken, f"a file off [tool.pyrefly]'s project-excludes leaves EXEMPT in the same change: {sorted(taken)}"
    gone = [path for path in exempt if not (REPO / path).is_file()]
    assert not gone, f"take a file that no longer exists off [tool.pyrefly]'s project-excludes: {gone}"


def test_the_helper_s_held_files_pass_the_preset_at_the_machine_s_python_3_10():
    """The helper runs on the machine's Python 3.10 (§16.10), and the gate reads it at 3.13: a later Python's name,
    read inside a function no floor test runs, passes both, and fails here."""
    helper = sorted(path.relative_to(REPO).as_posix() for path in (REPO / "lib/claude_vm/guest/helper").glob("*.py"))
    held = [path for path in helper if path not in EXEMPT]
    assert "lib/claude_vm/guest/helper/clones.py" in held
    failing = sorted(_failing(held, "--python-version", "3.10"))
    assert not failing, f"these use what Python 3.10 has not: {failing}"


def test_no_held_file_is_switched_off_whole():
    """Pyrefly reads no file under its ignore-errors, no function under the decorator, no finding of a line whose ignore
    names no error, and no code kept from a type checker (not TYPE_CHECKING, or the else of one). An ignore that names
    its error stays: it hides that one error on its line, and the preset fails one that hides nothing."""
    off = re.compile(r"no_type_check|pyrefly:\s*ignore(?!\[)")
    held = [(path.relative_to(REPO), text) for path, text in repo_texts(*HELD, untracked=True)]
    assert {"store.py", "live_region.py", "aw"} <= {path.name for path, _ in held}
    hidden = [f"{path}: {found[0]}" for path, text in held if (found := off.search(text))]
    hidden += [
        f"{path}:{node.lineno}: code no type checker reads"
        for path, text in held
        if "TYPE_CHECKING" in text
        for node in ast.walk(ast.parse(text))
        if isinstance(node, ast.If) and "TYPE_CHECKING" in ast.unparse(node.test)
        if node.orelse or not isinstance(node.test, ast.Name | ast.Attribute)
    ]
    assert not hidden, f"fix the finding, or ignore it by its name on its line: {hidden}"


def test_each_step_of_layer_2_is_gathered_through_held():
    """A list of steps is one of AnyStep, which any step meets: only step.held works out a step's own state (§16.10),
    so a step put into a list without it is a step whose probe and apply nothing holds to one state."""
    texts = [(path, text) for path, text in repo_texts("lib/claude_vm/*.py", untracked=True)]
    steps = {
        node.name
        for path, text in texts
        if path.parent.name == "layer2" and path.name != "step.py"
        for node in ast.parse(text).body
        if isinstance(node, ast.ClassDef)
        and {"probe", "apply", "difference"} <= {getattr(each, "name", "") for each in node.body}
    }
    assert {"ClaudeInstall", "VpnJoin"} <= steps, steps
    loose, gathered = [], set()
    for path, text in texts:
        if not any(f"{name}(" in text for name in steps):
            continue
        calls = [node for node in ast.walk(ast.parse(text)) if isinstance(node, ast.Call)]
        named = [(getattr(call.func, "attr", None) or getattr(call.func, "id", None), call) for call in calls]
        through = {id(each) for name, call in named if name == "held" for each in call.args}
        made = [(name, call) for name, call in named if name in steps]
        gathered |= {name for name, call in made if id(call) in through}
        loose += [f"{path.relative_to(REPO)}:{call.lineno}" for _, call in made if id(call) not in through]
    assert not loose, f"gather each step through step.held: {loose}"
    assert gathered == steps, steps - gathered


STEP = """from claude_vm.guest.layer2 import step


class Probe:
    name = "probe"
    part = "common"

    async def probe(self, ctx: step.Context) -> str:
        return ctx.machine

    async def apply(self, ctx: step.Context, state: {state}) -> bool:
        return bool(state)

    def difference(self, state: str) -> step.Difference | None:
        return None


step.held(Probe())
"""


def test_a_step_whose_probe_and_apply_disagree_fails_the_preset(tmp_path):
    for name, state in (("agrees", "str"), ("disagrees", "int")):
        (tmp_path / f"{name}.py").write_text(STEP.format(state=state))
    failing = _failing([str(tmp_path / "agrees.py"), str(tmp_path / "disagrees.py")])
    assert {Path(path).name for path in failing} == {"disagrees.py"}


def test_every_exempted_file_still_fails_the_preset():
    exempt = _config()["project-excludes"]
    passing = sorted(set(exempt) - _failing(exempt))
    assert not passing, f"these pass the preset now: take them off [tool.pyrefly]'s project-excludes: {passing}"
