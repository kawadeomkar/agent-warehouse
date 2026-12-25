"""The justfile's guards must keep working, or a regression ships green.

Every recipe is a bash script with no dependencies, which refuses a run
started in another checkout, checks its own arguments, then what it needs,
and only then does its work (justfile, header). Nothing but `just` itself
exercises that, so these tests run the real `just` - the one on PATH, at least
the version the justfile pins - against stand-ins: BIN points at a directory of
tools that only record their arguments, VAULT_FILE at a stub that only looks
encrypted, LOG_DIR into tmp_path. Nothing could reach a real ansible-playbook
even if a guard regressed.

- just holds each argument to its [arg] pattern before anything runs, so a
  quote, a space, a shell metacharacter or a newline never reaches a script.
- The names reach Ansible as one JSON extra-var. `-e vm_name=...` splits on
  whitespace and once silently provisioned half a fleet.
- The rules - --tags beside names, --check with --only, a stage as a VM name
  - are the first lines of each script, said before any check or tool, and
  nothing can switch them off: there is no dependency for JUST_NO_DEPS to skip.

On macOS the recipes run under /bin/bash, 3.2, so what passes here passes for
anyone without a newer bash; CI's Ubuntu runs them under bash 5.
"""

from __future__ import annotations

import atexit
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import time
from pathlib import Path

import pytest
import tomllib
import yaml
from harness import GIT_ENV, _version, just_settings
from harness import just_json as _json
from harness import public_recipes as _public

REPO = Path(__file__).resolve().parents[2]
JUSTFILE = REPO / "justfile"
JUST = shutil.which("just")
NOT_MATCHED = "does not match pattern"


def _pinned() -> str:
    return re.search(r"(?m)^just_pin := '([0-9.]+)'$", JUSTFILE.read_text()).group(1)


if JUST is None:
    pytest.fail(f"no just on PATH: install just {_pinned()} or later (docs/getting-started/requirements.md)")
_found = subprocess.run([JUST, "--version"], capture_output=True, text=True, check=True).stdout.split()[1]
if _version(_found) < _version(_pinned()):
    pytest.fail(f"just {_found} is older than the {_pinned()} the justfile takes: install a newer one")


def _bash_dir() -> str | None:
    """On macOS, a directory whose bash is /bin/bash, 3.2, put first on every run's PATH."""
    if sys.platform != "darwin" or not Path("/bin/bash").exists():
        return None
    global _BASH_DIR
    if "_BASH_DIR" not in globals():
        _BASH_DIR = tempfile.mkdtemp(prefix="just-bash-")
        os.symlink("/bin/bash", os.path.join(_BASH_DIR, "bash"))
        atexit.register(shutil.rmtree, _BASH_DIR, ignore_errors=True)
    return _BASH_DIR


def _env(extra: dict[str, str] | None = None) -> dict[str, str]:
    # A clean environment: a developer's own VM_NAME, TAGS or JUST_NO_DEPS never
    # reaches a run, and the locale is fixed. extra adds to it.
    path = os.environ["PATH"]
    if _bash_dir():
        path = f"{_bash_dir()}{os.pathsep}{path}"
    return {"PATH": path, "HOME": os.environ.get("HOME", "/"), "LANG": "en_US.UTF-8"} | (extra or {})


def _merged(settings) -> list[str]:
    """NAME=value settings, a later one for the same name replacing an earlier one."""
    merged: dict[str, str] = {}
    for setting in settings:
        merged[setting.split("=", 1)[0]] = setting
    return list(merged.values())


def _just(*args: str, settings=(), env=None, stdin=subprocess.DEVNULL, cwd=REPO) -> subprocess.CompletedProcess[str]:
    """just with its settings (NAME=value, before the task) and then the task's arguments; nowhere just was started
    (STARTED_IN=) unless one of them names it. Options lead the arguments, each one word (--justfile=<path>), since
    just takes them only before a setting."""
    options = []
    for arg in args:
        if not arg.startswith("-"):
            break
        options.append(arg)
    given = _merged(["STARTED_IN=", *settings])
    return subprocess.run(
        [JUST, *options, *given, *args[len(options) :]],
        cwd=cwd,
        env=_env(env),
        stdin=stdin,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )


def _output(result: subprocess.CompletedProcess[str]) -> str:
    return result.stdout + result.stderr


def _stand_in(bin_dir: Path, name: str, body: str = "", rc: int = 0) -> Path:
    """A tool in bin_dir that appends its arguments, one per line and then --end--, to <tmp>/<name>.args, and its
    name to <tmp>/order; then runs body and exits rc. Returns the record."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    record = bin_dir.parent / f"{name}.args"
    order = bin_dir.parent / "order"
    tool = bin_dir / name
    tool.write_text(
        "#!/bin/sh\n"
        f'{{ for arg in "$@"; do printf "%s\\n" "$arg"; done; echo --end--; }} >> "{record}"\n'
        f'echo "{name}" >> "{order}"\n'
        f"{body}\n"
        f"exit {rc}\n"
    )
    tool.chmod(0o755)
    return record


def _runs(tmp_path: Path, name: str) -> list[list[str]]:
    """Each run of a stand-in, its arguments as a list."""
    record = tmp_path / f"{name}.args"
    text = record.read_text() if record.exists() else ""
    return [run.splitlines() for run in text.split("--end--\n")[:-1]]


def _vagrant(tmp_path: Path, *args: str, body: str = "", settings=(), env=None, galaxy_rc: int = 0):
    """just vagrant with its words, nothing it starts real: a vagrant first on PATH that records its arguments and runs
    body, the environment's tools in tmp_path/bin (an ansible-galaxy whose offline check ends with galaxy_rc), its
    logs in tmp_path/logs."""
    _stand_in(tmp_path / "stand-ins", "vagrant", body)
    _stand_in(tmp_path / "bin", "ansible-galaxy", rc=galaxy_rc)
    given = [f"BIN={tmp_path / 'bin'}", f"LOG_DIR={tmp_path / 'logs'}", *settings]
    return _just(
        "vagrant", *args, settings=given, env={"PATH": f"{tmp_path / 'stand-ins'}:{_env()['PATH']}", **(env or {})}
    )


def _harmless(tmp_path: Path) -> tuple[list[str], list[str]]:
    """A task that reads nothing of the checkout's and changes nothing outside tmp_path - just clean logs, its log
    folder the test's own - as (its words, its settings)."""
    return ["clean", "logs"], [f"LOG_DIR={tmp_path / 'logs'}"]


def _evaluate(name: str) -> str:
    return subprocess.run([JUST, "--evaluate", name], cwd=REPO, capture_output=True, text=True, check=True).stdout


# ---------------------------------------------------------------- the justfile itself ----


def test_the_pinned_version_is_one_version() -> None:
    # set minimum-version can only be a literal, so the pin is written three times.
    text = JUSTFILE.read_text()
    minimum = re.search(r"(?m)^set minimum-version := '([0-9.]+)'$", text).group(1)
    action = yaml.safe_load((REPO / ".github" / "actions" / "setup" / "action.yml").read_text())
    ci = next(
        str(step["env"]["JUST_VERSION"]) for step in action["runs"]["steps"] if "JUST_VERSION" in step.get("env", {})
    )
    assert minimum == _pinned() == ci, (minimum, _pinned(), ci)


SETUP = REPO / ".github" / "actions" / "setup" / "action.yml"
# What the setup action pins of just's release: each system's archive, by the variable that holds its SHA256.
JUST_ARCHIVES = {"JUST_SHA256": "x86_64-unknown-linux-musl", "JUST_SHA256_MACOS": "aarch64-apple-darwin"}


def _just_step() -> dict:
    """The setup action's step that installs just: the one that names its version."""
    action = yaml.safe_load(SETUP.read_text())
    (step,) = [step for step in action["runs"]["steps"] if "JUST_VERSION" in step.get("env", {})]
    return step


def test_every_sha256_of_the_setup_action_is_beside_the_one_just_version() -> None:
    # Each system's archive has its SHA256 in the one step whose JUST_VERSION the test above holds to the justfile's
    # pin: a SHA256 anywhere else in the action, or an older version's left under another name, would be one no bump
    # of the version moves. Which variable is which system's, the runs below hold.
    step = _just_step()
    assert str(step["env"]["JUST_VERSION"]) == _pinned()
    pins = {name: value for name, value in step["env"].items() if name.startswith("JUST_SHA256")}
    assert set(pins) == set(JUST_ARCHIVES), pins
    assert all(re.fullmatch(r"[0-9a-f]{64}", value) for value in pins.values()), pins
    assert len(set(pins.values())) == len(pins), pins
    assert set(re.findall(r"\b[0-9a-f]{64}\b", SETUP.read_text())) == set(pins.values())


# The archive the stand-in curl writes, and a SHA256 of something else.
ARCHIVE = hashlib.sha256(b"an archive of the test's own\n").hexdigest()
OTHER = hashlib.sha256(b"another archive\n").hexdigest()
# The sha256sum each runner has - macOS 26's Apple one in /sbin, which passes a line it cannot read with exit 0 - is
# asked nothing by the step, which compares shasum's digest itself: a stand-in that records its words and does nothing
# else, first on both runners' PATH, so that any call of it shows in the calls each test holds the step to.
RECORDED_SHA256SUM = '#!/bin/sh\nprintf "sha256sum %s\\n" "$*" >> "$CALLS"\n'


def _checker_recording(name: str, real: str) -> str:
    """A stand-in that records its words and runs this machine's program."""
    return f'#!/bin/sh\nprintf "{name} %s\\n" "$*" >> "$CALLS"\nexec {real} "$@"\n'


def _pins(right: str, value: str) -> dict[str, str]:
    """The setup action's pins: the variable right holds value, every other the SHA256 of something else."""
    return {name: value if name == right else OTHER for name in JUST_ARCHIVES}


def _install_just(
    tmp_path: Path, system: str, arch: str, pins: dict[str, str]
) -> tuple[subprocess.CompletedProcess, list[str]]:
    """The setup action's just step as GitHub runs a composite step's (bash, -e and pipefail) on a runner of that system
    and arch, its JUST_SHA256* variables the pins given. On PATH nothing but a stand-in curl that writes an archive of
    the test's own and records the URL, a stand-in tar that records its words, mkdir, and the two checkers the runner
    has, each recording its words: this machine's shasum, and a sha256sum that does nothing else (RECORDED_SHA256SUM).
    The run, and the calls the stand-ins recorded."""
    bin_dir, calls = tmp_path / "bin", tmp_path / "calls"
    bin_dir.mkdir()
    (bin_dir / "curl").write_text(
        '#!/bin/sh\nout=\nwhile [ "$#" -gt 1 ]; do [ "$1" = -o ] && out=$2; shift; done\n'
        'printf "curl %s\\n" "$1" >> "$CALLS"\nprintf "an archive of the test\'s own\\n" > "$out"\n'
    )
    (bin_dir / "tar").write_text('#!/bin/sh\nprintf "tar %s\\n" "$*" >> "$CALLS"\n')
    shasum = shutil.which("shasum")
    (bin_dir / "shasum").write_text(_checker_recording("shasum", shasum))
    (bin_dir / "sha256sum").write_text(RECORDED_SHA256SUM)
    for tool in bin_dir.iterdir():
        tool.chmod(0o755)
    (bin_dir / "mkdir").symlink_to(shutil.which("mkdir"))
    step = _just_step()
    env = {
        "PATH": str(bin_dir),
        "CALLS": str(calls),
        "RUNNER_OS": system,
        "RUNNER_ARCH": arch,
        "RUNNER_TEMP": str(tmp_path / "temp"),
        "GITHUB_PATH": str(tmp_path / "github-path"),
        "JUST_VERSION": str(step["env"]["JUST_VERSION"]),
        **pins,
    }
    run = subprocess.run(
        ["/bin/bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    return run, calls.read_text().splitlines() if calls.exists() else []


def _archive_refused(archive: str, pin: str) -> str:
    """What the step says of an archive whose SHA256 is not its pin."""
    return (
        f"::error::the SHA256 of {archive} is {ARCHIVE}, where its pin is '{pin}' (.github/actions/setup/action.yml)\n"
    )


NEEDS_SHASUM = pytest.mark.skipif(shutil.which("shasum") is None, reason="this machine has no shasum")
# Each hosted runner, with the variable that pins its archive's SHA256.
RUNNERS = [
    pytest.param("Linux", "X64", "JUST_SHA256", id="linux"),
    pytest.param("macOS", "ARM64", "JUST_SHA256_MACOS", id="macos"),
]


@NEEDS_SHASUM
@pytest.mark.parametrize(("system", "arch", "pin"), RUNNERS)
def test_the_setup_action_installs_the_just_archive_of_the_runner_s_system_held_to_its_own_sha256(
    tmp_path, system, arch, pin
) -> None:
    version = str(_just_step()["env"]["JUST_VERSION"])
    archive = f"just-{version}-{JUST_ARCHIVES[pin]}.tar.gz"
    run, calls = _install_just(tmp_path, system, arch, _pins(pin, ARCHIVE))
    assert run.returncode == 0, (run.stdout, run.stderr)
    folder = tmp_path / "temp" / "just"
    # The digest is shasum's of the archive on its standard input, on both runners: never the sha256sum each has.
    assert calls == [
        f"curl https://github.com/casey/just/releases/download/{version}/{archive}",
        "shasum -a 256",
        f"tar -xzf {folder / archive} -C {folder} just",
    ]
    assert (tmp_path / "github-path").read_text() == f"{folder}\n"


@NEEDS_SHASUM
@pytest.mark.parametrize(("system", "arch", "pin"), RUNNERS)
def test_an_archive_that_is_not_the_one_its_system_s_sha256_names_is_never_unpacked(
    tmp_path, system, arch, pin
) -> None:
    # The archive is the other system's pin's: each system is held to its own.
    (elsewhere,) = set(JUST_ARCHIVES) - {pin}
    archive = f"just-{_just_step()['env']['JUST_VERSION']}-{JUST_ARCHIVES[pin]}.tar.gz"
    run, calls = _install_just(tmp_path, system, arch, _pins(elsewhere, ARCHIVE))
    assert run.returncode == 1, (run.stdout, run.stderr)
    assert run.stdout == _archive_refused(archive, OTHER)
    assert [call.split()[0] for call in calls] == ["curl", "shasum"], calls
    assert not (tmp_path / "github-path").exists()


@NEEDS_SHASUM
@pytest.mark.parametrize(("system", "arch", "pin"), RUNNERS)
@pytest.mark.parametrize("malformed", ["", ARCHIVE[:-1]], ids=["empty", "a-digit-short"])
def test_a_pin_that_is_no_sha256_is_refused_on_each_runner_whatever_its_sha256sum_passes(
    tmp_path, system, arch, pin, malformed
) -> None:
    # macOS's own sha256sum, first on that runner's PATH, passes a line with either pin and exits 0: the step asks it
    # nothing and compares the digest itself, so each is refused as a wrong one is, on both runners, and tar never runs.
    archive = f"just-{_just_step()['env']['JUST_VERSION']}-{JUST_ARCHIVES[pin]}.tar.gz"
    run, calls = _install_just(tmp_path, system, arch, _pins(pin, malformed))
    assert run.returncode == 1, (run.stdout, run.stderr)
    assert run.stdout == _archive_refused(archive, malformed)
    assert [call.split()[0] for call in calls] == ["curl", "shasum"], calls
    assert not (tmp_path / "github-path").exists()


@NEEDS_SHASUM
@pytest.mark.parametrize(("system", "arch"), [("Linux", "ARM64"), ("macOS", "X64"), ("Windows", "X64")])
def test_a_runner_with_no_just_archive_pinned_fails_before_anything_is_downloaded(tmp_path, system, arch) -> None:
    run, calls = _install_just(tmp_path, system, arch, dict.fromkeys(JUST_ARCHIVES, ARCHIVE))
    assert run.returncode == 1, (run.stdout, run.stderr)
    said = f"::error::no just archive is pinned for {system} on {arch} (.github/actions/setup/action.yml)\n"
    assert run.stdout == said
    assert calls == []


def _floor() -> tuple[int, int]:
    """pyproject.toml's requires-python, the oldest Python the project takes, as (major, minor)."""
    requires = tomllib.loads((REPO / "pyproject.toml").read_text())["project"]["requires-python"]
    floor = re.fullmatch(r">=([0-9]+)\.([0-9]+)", requires)
    assert floor, requires
    return int(floor[1]), int(floor[2])


def test_the_managed_python_is_one_version() -> None:
    # The Python the checkout's own environment is made on, written twice: the launcher's, which aw install and aw's
    # first use make it with (just install is aw install's), and CI's, the setup action's default.
    launcher = re.search(r"(?m)^managed_python=([0-9.]+)$", (REPO / "aw").read_text())
    action = yaml.safe_load((REPO / ".github" / "actions" / "setup" / "action.yml").read_text())
    ci = str(action["inputs"]["python-version"]["default"])
    assert "managed_python" not in JUSTFILE.read_text()
    assert launcher and launcher[1] == ci, (launcher, ci)
    assert tuple(int(part) for part in ci.split(".")) >= _floor()


def test_the_floor_is_one_version() -> None:
    # requires-python, which uv holds the lock to, is what ruff checks lib/ against and what the sentences say:
    # just install's refusal and tools/env-run's way to make a virtualenv.
    major, minor = _floor()
    ruff = tomllib.loads((REPO / "pyproject.toml").read_text())["tool"]["ruff"]
    assert ruff["per-file-target-version"]["lib/**"] == f"py{major}{minor}"
    # The justfile refuses no Python itself: install's floor is aw install's since the flip (K14).
    assert "needs Python" not in JUSTFILE.read_text()
    assert f"make one of Python {major}.{minor} or later" in (REPO / "tools" / "env-run").read_text()
    assert (REPO / "tools" / "env-run").read_text().count(f"needs Python {major}.{minor} or later") == 1


def _pinned_core() -> str:
    """The ansible-core minor pyproject.toml pins, as "2.22"."""
    dependencies = tomllib.loads((REPO / "pyproject.toml").read_text())["project"]["dependencies"]
    pins = [re.fullmatch(r"ansible-core==([0-9]+\.[0-9]+)\.[0-9]+", line) for line in dependencies]
    found = [pin[1] for pin in pins if pin]
    assert len(found) == 1, dependencies
    return found[0]


def test_ansible_core_is_pinned_to_the_2_22_that_claude_md_s_layer_1_rules_are_written_for() -> None:
    # guest.md's "Inside layer 1" says what 2.22 does (a non-boolean conditional is fatal, a registered secret is
    # masked): a new minor is read against those groups, and they are changed with this line.
    assert _pinned_core() == "2.22"


def test_the_floor_s_reason_names_the_pinned_ansible_core() -> None:
    # ansible-core's own requires-python is the floor's second reason, so each refusal names the minor pinned:
    # tools/env-run's, the launcher's and the program's, and pyproject.toml's comment over requires-python.
    reason = f"as its program aw and ansible-core {_pinned_core()} do"
    for refusing in (REPO / "tools" / "env-run", REPO / "aw", REPO / "tools" / "aw"):
        assert refusing.read_text().count(reason) == 1, refusing
    assert f"the program aw and ansible-core {_pinned_core()} need Python" in (REPO / "pyproject.toml").read_text()


def test_ruff_says_a_helper_defined_twice_in_a_module(tmp_path: Path) -> None:
    # A test file's two _recording helpers, the later replacing the earlier for the whole module, failed 133 recipe
    # tests: F811 says it only where pyproject.toml keeps no name but _ as one left unused on purpose.
    module = tmp_path / "test_twice.py"
    module.write_text(
        "def _recording():\n    return 1\n\n\ndef test_one():\n    assert _recording()\n\n\n"
        "def _recording():\n    return 2\n\n\nfor _ in range(2):\n    pass\n"
    )
    ruff = Path(sys.executable).parent / "ruff"
    config = ["--config", str(REPO / "pyproject.toml"), "--no-cache", "--output-format", "concise"]
    result = subprocess.run(
        [str(ruff), "check", *config, "--select", "F811,B007", str(module)], capture_output=True, text=True
    )
    assert result.returncode == 1, result.stdout + result.stderr
    found = [line.split(": ", 1)[1] for line in result.stdout.splitlines() if line.startswith(str(module))]
    assert found == ["F811 Redefinition of unused `_recording` from line 1: `_recording` redefined here"], found


def test_no_recipe_has_a_dependency() -> None:
    # JUST_NO_DEPS or --no-deps would skip one: every check is a line of the script.
    assert {name: recipe["dependencies"] for name, recipe in _json()["recipes"].items() if recipe["dependencies"]} == {}


def test_no_assignment_starts_a_program() -> None:
    # just evaluates what a recipe uses before any of its lines runs, so a backtick or a shell() would start
    # before a refusal - and a Python would, before env-check could say it is no virtualenv's.
    text = JUSTFILE.read_text()
    assert "`" not in re.sub(r"(?m)#.*$", "", text).replace("``", "")
    assert not re.search(r"\bshell\(", text)


def test_nothing_unstable_and_no_dotenv() -> None:
    settings = _json()["settings"]
    assert not settings["unstable"]
    # A .env in the checkout is the developer's own.
    assert not settings["dotenv_load"]


def test_every_public_recipe_says_what_it_does_and_every_option_what_it_is() -> None:
    for name, recipe in _public().items():
        # A comment above a recipe becomes its doc by its last line only, so the doc is an attribute.
        assert any("doc" in attribute for attribute in recipe["attributes"]), name
        assert name == "help" or any("group" in attribute for attribute in recipe["attributes"]), name
        for parameter in recipe["parameters"]:
            assert parameter["help"], (name, parameter["name"])


def test_every_parameter_but_a_flag_has_a_literal_pattern() -> None:
    # A pattern that named an assignment could be loosened by overriding it on the command line.
    for name, recipe in _public().items():
        for parameter in recipe["parameters"]:
            if parameter["value"] is None:
                assert parameter["pattern"], (name, parameter["name"])
    assert not re.search(r"pattern=[^'\"]", JUSTFILE.read_text())


def test_no_parameter_shares_its_name_with_an_assignment() -> None:
    # Inside the recipe, just lets the parameter hide the assignment, silently.
    data = _json()
    assignments = set(data["assignments"])
    assert [
        (name, p["name"])
        for name, recipe in data["recipes"].items()
        for p in recipe["parameters"]
        if p["name"] in assignments
    ] == []


def test_self_passes_on_every_setting() -> None:
    # A task that runs another (test lints) runs it through self, which would otherwise drop the command line's BIN= and
    # the rest.
    settings = just_settings() | {"stamp", "live_run"}
    passed = set(re.findall(r" ([A-Za-z_]+)=", _evaluate("self")))
    assert passed == settings, (passed, settings)


# The justfile is as just --fmt leaves it: just lint's just part, which checks it with the pinned just alone.


# ---------------------------------------------------------------- the checks ----


def test_the_collections_check_asks_galaxy_offline_whether_the_pins_are_installed(tmp_path: Path) -> None:
    result = _vagrant(tmp_path)
    assert result.returncode == 0, _output(result)
    assert _runs(tmp_path, "ansible-galaxy") == [["collection", "install", "-r", "requirements.yml", "--offline"]]


@pytest.mark.parametrize(
    "args",
    [
        ["test", "unit"],
        ["lint"],
        ["lint", "syntax"],
        ["lint", "ansible"],
        ["lint", "hooks", "--all-hooks"],
        ["vagrant"],
    ],
)
def test_every_recipe_that_runs_ansible_stops_at_collections_that_are_not_the_pins(tmp_path: Path, args) -> None:
    # lint's syntax part failed on a module it could not resolve, never naming just install, once the collections
    # moved into each checkout's own folder.
    settings = _linters(tmp_path, galaxy_rc=1)
    _stand_in(tmp_path / "bin", "pytest")
    _stand_in(tmp_path / "stand-ins", "vagrant")
    result = _just(*args, settings=settings, env={"PATH": f"{tmp_path / 'stand-ins'}:{_env()['PATH']}"})
    assert result.returncode != 0
    assert "are not the ones requirements.yml pins. Run: just install" in _output(result)
    for tool in ("ansible-playbook", "ansible-lint", "pre-commit", "pytest"):
        assert _runs(tmp_path, tool) == [], tool
    assert _runs(tmp_path, "vagrant") == []


@pytest.mark.parametrize(
    "args",
    [
        ["lint", "yaml"],
        ["lint", "python"],
        ["lint", "types"],
        ["lint", "comments"],
        ["lint", "lock"],
        ["lint", "hooks"],
    ],
)
def test_lint_s_parts_that_load_no_playbook_need_no_collections(tmp_path: Path, args) -> None:
    result = _just(*args, settings=_linters(tmp_path, galaxy_rc=1))
    assert result.returncode == 0, _output(result)
    assert _runs(tmp_path, "ansible-galaxy") == []


def test_a_recipe_without_the_tools_says_just_install(tmp_path: Path) -> None:
    result = _vagrant(tmp_path, settings=[f"BIN={tmp_path / 'empty'}"])
    assert result.returncode != 0 and _runs(tmp_path, "vagrant") == []
    assert f"no ansible-galaxy in [{tmp_path / 'empty'}]" in _output(result)
    assert "Run: just install" in _output(result)


def test_the_checks_hold_with_dependencies_switched_off(tmp_path: Path) -> None:
    result = _vagrant(tmp_path, "destroy", "destroy", env={"JUST_NO_DEPS": "true"})
    assert result.returncode != 0 and _runs(tmp_path, "vagrant") == []
    assert "just vagrant takes one part, destroy" in _output(result)


def test_the_roles_with_a_scenario_are_the_parts_the_system_play_tags() -> None:
    play = (REPO / "playbooks" / "system.yml").read_text()
    used = set(re.findall(r"tags: \[(\w+)\]", play)) - {"always"}
    assert used == set(_evaluate("scenario_roles").split())


# ---------------------------------------------------------------- where just was started ----


def test_a_run_from_a_subdirectory_of_the_checkout_runs(tmp_path: Path) -> None:
    words, settings = _harmless(tmp_path)
    result = _just(*words, settings=settings, cwd=REPO / "roles")
    assert result.returncode == 0, _output(result)


def test_a_run_from_another_repository_outside_the_checkout_runs(tmp_path: Path) -> None:
    # It reached this justfile by name (--justfile, an alias), which is deliberate: just's own search upward could
    # never have found it from there.
    other = tmp_path / "other"
    other.mkdir()
    subprocess.run(["git", "init", "-q", str(other)], check=True, env=_git_env())
    words, settings = _harmless(tmp_path)
    result = _just(f"--justfile={JUSTFILE}", *settings, *words, cwd=other)
    assert result.returncode == 0, _output(result)


def _git_env() -> dict[str, str]:
    """git with no config of the developer's: their own (an init.defaultBranch, a hook) changes what it makes."""
    return _env({"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"})


def _outer_with_a_nested_worktree(tmp_path: Path) -> tuple[Path, Path]:
    """A scratch checkout and a worktree of it under .claude/worktrees/, as this checkout's own are: what just's
    search upward reaches from inside, where the justfile it finds is the outer one's."""
    outer = tmp_path / "outer"
    outer.mkdir()
    env = _git_env()
    subprocess.run(["git", "init", "-q", str(outer)], check=True, env=env)
    identity = ["-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(["git", "-C", str(outer), *identity, "commit", "-q", "--allow-empty", "-mx"], check=True, env=env)
    nested = outer / ".claude" / "worktrees" / "older"
    subprocess.run(["git", "-C", str(outer), "worktree", "add", "-q", str(nested)], check=True, env=env)
    return outer, nested


def _check_in(checkout: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """The real tools/check, run with a scratch checkout as "this checkout": it takes that from where it runs."""
    return subprocess.run(
        [str(REPO / "tools" / "check"), *args],
        cwd=checkout,
        env=_git_env(),
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def test_a_run_from_a_worktree_inside_the_checkout_s_folder_is_refused(tmp_path: Path) -> None:
    # As a make-era worktree under .claude/worktrees/ would be: just finds the outer justfile above it.
    outer, nested = _outer_with_a_nested_worktree(tmp_path)
    for start in (nested, nested / "sub"):
        start.mkdir(exist_ok=True)
        result = _check_in(outer, "checkout", str(start))
        assert result.returncode != 0, result.stdout
        assert f"in the checkout {nested.resolve()}, which has no justfile of its own" in result.stderr, result.stderr


def test_a_nested_worktree_typed_in_another_case_is_refused(tmp_path: Path) -> None:
    # The shell's pwd keeps the case a folder was typed in, which macOS's file system ignores: by name, the nested
    # worktree would read as outside the checkout. Folders are compared by identity.
    outer, nested = _outer_with_a_nested_worktree(tmp_path)
    variant = nested.with_name(nested.name.swapcase())
    if not variant.exists():
        pytest.skip("this file system tells a folder's name from its other case")
    result = _check_in(outer, "checkout", str(variant))
    assert result.returncode != 0, result.stdout
    assert "which has no justfile of its own" in result.stderr


def test_a_nested_worktree_reached_through_a_link_from_outside_is_refused(tmp_path: Path) -> None:
    outer, nested = _outer_with_a_nested_worktree(tmp_path)
    link = tmp_path / "link"
    link.symlink_to(nested)
    result = _check_in(outer, "checkout", str(link))
    assert result.returncode != 0, result.stdout
    assert "which has no justfile of its own" in result.stderr


def test_a_start_that_cannot_be_read_is_refused(tmp_path: Path) -> None:
    outer, _ = _outer_with_a_nested_worktree(tmp_path)
    gone = tmp_path / "gone"
    result = _check_in(outer, "checkout", str(gone))
    assert result.returncode != 0
    assert f"just was started in {gone}, which cannot be read" in result.stderr


def test_where_just_was_started_is_one_word(tmp_path: Path) -> None:
    outer, nested = _outer_with_a_nested_worktree(tmp_path)
    (outer / "sub").mkdir()
    other = tmp_path / "other"
    other.mkdir()
    subprocess.run(["git", "init", "-q", str(other)], check=True, env=_git_env())
    plain = tmp_path / "plain"
    plain.mkdir()
    for start, word in [
        (outer, "this"),
        (outer / "sub", "this"),
        (nested, "inside"),
        (other, "elsewhere"),
        (plain, "none"),
    ]:
        result = _check_in(outer, "started", str(start))
        assert (result.returncode, result.stdout) == (0, f"{word}\n"), (start, result.stderr)
    # None given (the MCP server's STARTED_IN=): no source.
    assert _check_in(outer, "started", "").stdout == "none\n"


def test_a_run_from_the_checkout_spelt_in_another_case_runs(tmp_path: Path) -> None:
    # A shell keeps a directory as it was typed (cd /users/...), which macOS's file system takes in any
    # case, while git spells the checkout as the disk does: the shell's pwd against git's refused this.
    variant = REPO.with_name(REPO.name.swapcase())
    if variant == REPO or not variant.exists() or not variant.samefile(REPO):
        pytest.skip("this file system tells the checkout's name from its other case")
    words, settings = _harmless(tmp_path)
    result = _just(*words, settings=settings, env={"PWD": str(variant)}, cwd=variant)
    assert result.returncode == 0, _output(result)


def test_a_copy_with_no_git_of_its_own_inside_another_work_tree_runs(tmp_path: Path) -> None:
    # A release archive unpacked in a home directory that is a git repository: git takes the copy for that
    # tree's, from where just was started and from the justfile's directory alike.
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True, env=_env())
    copy = tmp_path / "agent-warehouse"
    copy.mkdir()
    result = subprocess.run(
        [str(REPO / "tools" / "check"), "checkout", str(copy)],
        cwd=copy,
        env=_env(),
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


# ---------------------------------------------------------------- help ----


# The repository's own tasks, since the flip (K14): the product's verbs are aw's (lib/claude_vm/schema/words.py).
TASKS = {"install", "lint", "test", "formal", "docs", "vagrant", "clean"}


def test_just_with_no_word_lists_the_repository_s_tasks_alone_and_names_aw() -> None:
    listed = _just()
    assert listed.returncode == 0, _output(listed)
    assert set(_public()) == TASKS and set(_json()["recipes"]) == TASKS | {"help"}
    names = {line.split()[0] for line in listed.stdout.splitlines() if line.startswith("    ") and "[" not in line[:5]}
    assert names == TASKS, names
    assert listed.stdout.rstrip().endswith(
        "These are the repository's own tasks. The product's command is aw: ./aw help lists its verbs."
    ), listed.stdout


# What a task's body may still name of the old engine, and why: each a developer's check of today's playbooks, which go
# with them (cards K24 to K29). No task runs a product verb's tool.
OLD_ENGINE = {
    "lint": ("ansible-playbook", '\\"$1/ansible-playbook\\" --syntax-check'),
    "vagrant": ("ansible-playbook", 'export ANSIBLE_PLAYBOOK=\\"$bin/ansible-playbook\\"'),
}


def test_no_task_runs_a_playbook_or_a_product_verb_s_tool_but_lint_s_syntax_part_and_vagrant() -> None:
    bodies = {name: json.dumps(recipe["body"]) for name, recipe in _json()["recipes"].items()}
    for name, body in bodies.items():
        # Every tool a task names is one the checkout has: 2.x's settings, host and status tools went with K27.
        for tool in re.findall(r"tools/[\w-]+(?:\.py)?", body):
            assert (REPO / tool).is_file(), (name, tool)
    assert {name for name, body in bodies.items() if "ansible-playbook" in body} == set(OLD_ENGINE)
    for name, (tool, allowed) in OLD_ENGINE.items():
        assert bodies[name].count(tool) == bodies[name].count(allowed) > 0, (name, bodies[name])


def test_help_names_each_task_s_options(tmp_path: Path) -> None:
    for name, recipe in _public().items():
        usage = _just("help", name)
        assert usage.returncode == 0, _output(usage)
        for parameter in recipe["parameters"]:
            if parameter["long"]:
                assert f"--{parameter['long']}" in usage.stdout, (name, parameter["long"])


def test_every_word_a_recipe_takes_is_a_star_parameter() -> None:
    # One with a default lists as help RECIPE='', make's spelling, which just refuses after the recipe, and
    # leaves the word after it to run as a second recipe: just help deploy test ran every test.
    for name, recipe in _public().items():
        for parameter in recipe["parameters"]:
            if not parameter["long"] and not parameter["short"]:
                assert parameter["kind"] == "star", (name, parameter["name"])
    listed = [line.split("#")[0] for line in _just().stdout.splitlines() if line.startswith("    ")]
    assert listed and not [line for line in listed if "=" in line], listed


# Each recipe whose word is named in the singular, and a word it takes.
ONE_WORD = {
    "help": "lint",
    "docs": "build",
    "vagrant": "destroy",
    "clean": "logs",
}


def test_a_word_named_in_the_singular_is_one_word() -> None:
    assert ONE_WORD.keys() == {
        name
        for name, recipe in _json()["recipes"].items()
        for parameter in recipe["parameters"]
        if parameter["kind"] == "star" and not parameter["name"].endswith("S") and parameter["name"] != "EXTRA"
    }


@pytest.mark.parametrize("second", ["same", "logs"])
@pytest.mark.parametrize("recipe", sorted(ONE_WORD))
def test_a_second_word_is_refused_and_never_runs_as_a_recipe(tmp_path: Path, recipe: str, second: str) -> None:
    # clean logs says so where there are none: had logs run as a second task, it would say it.
    stand_ins = tmp_path / "stand-ins"
    _stand_in(stand_ins, "vagrant")
    _stand_in(tmp_path / "bin", "zensical")
    word = ONE_WORD[recipe]
    result = _just(
        recipe,
        word,
        word if second == "same" else second,
        settings=[f"BIN={tmp_path / 'bin'}", f"LOG_DIR={tmp_path / 'logs'}"],
        env={"PATH": f"{stand_ins}:{_env()['PATH']}"},
    )
    output = _output(result)
    assert result.returncode != 0, output
    assert " one " in output or NOT_MATCHED in output, output
    assert "No run logs in" not in output and not (tmp_path / "order").exists(), output


# ---------------------------------------------------------------- run logs ----


LOGGED = 'echo "stub ANSIBLE_LOG_PATH=[${ANSIBLE_LOG_PATH:-}]"'


def _stub_log_path(output: str) -> str:
    match = re.search(r"stub ANSIBLE_LOG_PATH=\[(.*)\]", output)
    assert match, output
    return match.group(1)


def test_a_task_logs_its_run_to_its_own_file(tmp_path: Path) -> None:
    # The one task run-logged keeps a log of, vagrant's: lint's and test's are drawn in parts by tools/live.
    result = _vagrant(tmp_path, body=LOGGED)
    output = _output(result)
    assert result.returncode == 0, output
    path = _stub_log_path(output)
    assert re.fullmatch(rf"{re.escape(str(tmp_path / 'logs'))}/\d{{8}}-\d{{6}}-vagrant\.log", path), path
    assert f"Logging this run to {path}" in output
    assert oct((tmp_path / "logs").stat().st_mode & 0o777) == "0o700"


def test_an_empty_log_dir_turns_logging_off(tmp_path: Path) -> None:
    result = _vagrant(tmp_path, body=LOGGED, settings=["LOG_DIR="])
    assert result.returncode == 0, _output(result)
    assert _stub_log_path(_output(result)) == ""
    assert "Logging this run" not in _output(result)


def test_an_ansible_log_path_of_your_own_is_kept(tmp_path: Path) -> None:
    mine = tmp_path / "elsewhere" / "ansible.log"
    result = _vagrant(tmp_path, body=LOGGED, env={"ANSIBLE_LOG_PATH": str(mine)})
    assert result.returncode == 0, _output(result)
    assert _stub_log_path(_output(result)) == str(mine)


def test_a_log_dir_exported_or_given_is_the_one_used(tmp_path: Path) -> None:
    _stand_in(tmp_path / "stand-ins", "vagrant", LOGGED)
    _stand_in(tmp_path / "bin", "ansible-galaxy")
    exported = _just(
        "vagrant",
        settings=[f"BIN={tmp_path / 'bin'}"],
        env={"LOG_DIR": str(tmp_path / "exported"), "PATH": f"{tmp_path / 'stand-ins'}:{_env()['PATH']}"},
    )
    assert _stub_log_path(_output(exported)).startswith(str(tmp_path / "exported") + "/")


def test_old_run_logs_are_pruned_and_nothing_else_is(tmp_path: Path) -> None:
    logs = tmp_path / "logs"
    logs.mkdir()
    old, recent, notes = logs / "20260101-000000-deploy.log", logs / "20261001-000000-status.log", logs / "notes.log"
    for path in (old, recent, notes):
        path.write_text("x")
    month_ago = time.time() - 30 * 86400
    for path in (old, notes):
        os.utime(path, (month_ago, month_ago))
    result = _vagrant(tmp_path, body=LOGGED)
    assert result.returncode == 0, _output(result)
    assert not old.exists() and recent.exists()
    # Not named the way run-logged names its logs, so not its to delete.
    assert notes.exists()


def test_a_retention_that_is_not_a_number_prunes_nothing(tmp_path: Path) -> None:
    logs = tmp_path / "logs"
    logs.mkdir()
    old = logs / "20260101-000000-deploy.log"
    old.write_text("x")
    month_ago = time.time() - 30 * 86400
    os.utime(old, (month_ago, month_ago))
    result = _vagrant(tmp_path, body=LOGGED, settings=["LOG_RETENTION_DAYS=14;rm"])
    assert result.returncode == 0, _output(result)
    assert "LOG_RETENTION_DAYS must be a number of days" in _output(result)
    assert old.exists()


def test_clean_logs_deletes_only_run_logs(tmp_path: Path) -> None:
    logs = tmp_path / "logs"
    assert "No run logs in" in _just("clean", "logs", settings=[f"LOG_DIR={logs}"]).stdout
    logs.mkdir()
    run_log, notes = logs / "20261007-203015-vagrant.log", logs / "notes.txt"
    run_log.write_text("x")
    notes.write_text("x")
    cleaned = _just("clean", "logs", settings=[f"LOG_DIR={logs}"])
    assert cleaned.returncode == 0, _output(cleaned)
    assert "Deleted 1 run log(s)" in cleaned.stdout
    assert not run_log.exists() and notes.exists()


def test_clean_never_touches_the_python_environment() -> None:
    # Never one of yours; this checkout's own only as just clean env, the folder tools/env-run names. The environment's
    # Python runs the state folder's part, and nothing removes what it is in.
    body = json.dumps(_json()["recipes"]["clean"]["body"])
    text = (REPO / "justfile").read_text()
    recipe = text[text.index("\nclean *PART:") :].split("\n\n")[0]
    removed = re.findall(r"\brm -[a-z]+ (.+)", recipe)
    assert removed == [
        '"$legacy"',
        '"$data"',
        '"$@"',
        ".cache .pytest_cache .ruff_cache .ansible .molecule site",
        "{} +",
    ]
    assert ".venv" not in body and "find . -name .aw -prune -o -name __pycache__" in recipe
    assert '"$bin/python" -I tools/clean_state.py' in recipe
    assert 'rm -rf \\"$data\\"' in body and "tools/env-run --data" in body and "*/agent-warehouse/checkouts/?*" in body
    # And the same folder by its name through 1.x, which a checkout not installed again since may still have.
    assert 'rm -rf \\"$legacy\\"' in body and "tools/env-run --legacy-data" in body
    assert "*/claude-on-proxmox/checkouts/?*" in body


# A stand-in run in a process of its own, for a state folder: "fleet" holds the fleet's lock exclusively, as one write
# of a verb does, and says "held", or "refused" where another holds it; "lives" makes a job whose own lock it holds, as
# a run that lives does, and "ended" one it lets go at its end, as a run that ended leaves it, each saying its ID. The
# two that hold wait for their stdin to close.
HOLDER = """
import sys
from pathlib import Path
from claude_vm.runs import job as jobs, locks
kind, state = sys.argv[1], Path(sys.argv[2])
if kind == "fleet":
    try:
        with locks.exclusive(state, "aw host other"):
            print("held", flush=True)
            sys.stdin.read()
    except locks.Held:
        print("refused", flush=True)
        sys.exit(3)
else:
    made = jobs.create(state / "jobs", "deploy", "aw deploy alpha --check", None, [], {"kind": "terminal"}, True)
    print(made.id, flush=True)
    if kind == "lives":
        sys.stdin.read()
"""


def _holder(kind: str, state: Path) -> tuple[subprocess.Popen[str], str]:
    """HOLDER started for kind over state, and what it said first."""
    process = subprocess.Popen(
        [sys.executable, "-c", HOLDER, kind, str(state)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        env=_env({"PYTHONPATH": str(REPO / "lib")}),
    )
    assert process.stdout is not None
    return process, process.stdout.readline().strip()


def _let_go(process: subprocess.Popen[str]) -> int:
    """Its stdin closed, and its exit once it ends."""
    assert process.stdin is not None and process.stdout is not None
    process.stdin.close()
    returncode = process.wait(timeout=30)
    process.stdout.close()
    return returncode


def _checkout_of_its_own(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    """A checkout the test makes, git's, with the justfile, the tools clean runs and lib/ (a link to this one's), and
    an environment whose home, configuration, state and data folders are the test's own: the checkout and it."""
    checkout = tmp_path / "checkout"
    (checkout / "tools").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(checkout)], check=True, env=_git_env())
    shutil.copy2(JUSTFILE, checkout / "justfile")
    for tool in ("check", "env-run", "clean_state.py"):
        shutil.copy2(REPO / "tools" / tool, checkout / "tools" / tool)
    (checkout / "lib").symlink_to(REPO / "lib")
    folders = {"HOME": "home", "XDG_CONFIG_HOME": "config", "XDG_STATE_HOME": "state", "XDG_DATA_HOME": "data"}
    for folder in folders.values():
        (tmp_path / folder).mkdir()
    return checkout, {name: str(tmp_path / folder) for name, folder in folders.items()}


def _written(path: Path, text: str = "x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def test_clean_removes_what_can_be_made_again_and_never_the_key_files_client_yml_or_the_fleet(tmp_path: Path) -> None:
    """The ruling V2-2: the key file is neither published nor disposable, and no cleanup removes it, nor client.yml or
    the fleet's folder, which cannot be made again. Under the fleet's lock, so a run that holds it refuses the whole of
    clean; and the lock files kept as they are, the same files, since a lock file unlinked under its holder lets a
    second run take its lock beside the first (§16.8)."""
    checkout, env = _checkout_of_its_own(tmp_path)
    aw, data = checkout / ".aw", tmp_path / "data" / "agent-warehouse"
    state = aw / "state"
    _written(aw / "fleet" / "settings.yml", "vm_cores: 4\n")
    _written(aw / "fleet" / "hosts" / "pve" / "host.yml", "address: pve.example\n")
    # In the fleet's folder, where a pattern for the caches would reach it.
    _written(aw / "fleet" / "__pycache__" / "kept.pyc")
    keys = [
        _written(aw / "client.yml", "current_host: pve\n"),
        _written(aw / "vault-key", "AGE-SECRET-KEY-1CHECKOUT\n"),
        _written(data / "vault-key", "AGE-SECRET-KEY-1INSTALLED\n"),
        # Another checkout's fleet, as a worktree's .aw lies below the main checkout's top.
        _written(checkout / "worktree" / ".aw" / "fleet" / "__pycache__" / "kept.pyc"),
    ]

    def kept() -> dict[str, bytes]:
        files = [path for path in sorted((aw / "fleet").rglob("*")) if path.is_file()]
        return {str(path): path.read_bytes() for path in [*files, *keys]}

    before = kept()
    found = subprocess.run(
        [checkout / "tools" / "env-run", "--data"], cwd=checkout, env=_env(env), capture_output=True, text=True
    )
    own = _written(Path(found.stdout.strip()) / "venv" / "bin" / "python").parents[2]
    status = _written(state / "status" / "pve")
    caches = [_written(checkout / name / "x") for name in (".cache", ".pytest_cache", "site")]
    caches.append(_written(checkout / "lib-like" / "__pycache__" / "x.pyc"))
    settings = [f"BIN={Path(sys.executable).parent}", f"LOG_DIR={tmp_path / 'logs'}"]

    fleet, said = _holder("fleet", state)
    try:
        assert said == "held"
        refused = _just("clean", settings=settings, env=env, cwd=checkout)
    finally:
        assert _let_go(fleet) == 0
    assert refused.returncode == 1, _output(refused)
    assert "error: the fleet's state folder is left as it is:" in refused.stderr
    assert status.exists() and all(cache.exists() for cache in caches)

    ended, ended_id = _holder("ended", state)
    assert _let_go(ended) == 0
    # Past clean's floor, as a job that ended a while ago is (prune.FLOOR).
    then = time.time() - 120
    os.utime(state / "jobs" / ended_id, (then, then))
    lives, lives_id = _holder("lives", state)
    try:
        locks = {path.name: path.stat().st_ino for path in (state / "locks").iterdir()}
        assert "fleet" in locks
        cleaned = _just("clean", settings=settings, env=env, cwd=checkout)
        assert cleaned.returncode == 0, _output(cleaned)
        assert sorted(path.name for path in (state / "jobs").iterdir()) == [lives_id] != [ended_id]
        assert not status.parent.exists() and not any(cache.exists() for cache in caches)
        assert {path.name: path.stat().st_ino for path in (state / "locks").iterdir()} == locks
        assert kept() == before
        for part in ("logs", "env"):
            again = _just("clean", part, settings=settings, env=env, cwd=checkout)
            assert again.returncode == 0, _output(again)
            assert kept() == before, part
        assert not own.exists() and (state / "jobs" / lives_id).is_dir()
    finally:
        assert _let_go(lives) == 0
    # With no Python environment, as just clean env leaves it: the rest cleaned, and the state folder said left.
    plain = tmp_path / "plain"
    plain.mkdir()
    _not_a_virtualenv(plain)
    status, cache = _written(state / "status" / "pve"), _written(checkout / ".cache" / "x")
    without = {**env, "PATH": f"{plain}{os.pathsep}{_env()['PATH']}"}
    bare = _just("clean", settings=settings[1:], env=without, cwd=checkout)
    assert bare.returncode == 0, _output(bare)
    assert "warning: no Python environment yet, so the fleet's state folder is left as it is" in bare.stderr
    assert status.exists() and not cache.exists() and kept() == before


def test_a_run_started_while_clean_removes_the_jobs_is_refused(tmp_path: Path, monkeypatch) -> None:
    from claude_vm.runs import prune

    checkout, env = _checkout_of_its_own(tmp_path)
    state = checkout / ".aw" / "state"
    _written(state / "status" / "pve")
    tried = []
    removing = prune._jobs

    def during(*args) -> None:
        tried.append(_holder("fleet", state))
        removing(*args)

    monkeypatch.setattr(prune, "_jobs", during)
    cleaned = prune.clean(checkout, "just clean", environ=env)
    ((refused, said),) = tried
    assert (said, _let_go(refused)) == ("refused", 3)
    assert cleaned.directories == [state / "status"] and not (state / "status").exists()
    after, said = _holder("fleet", state)
    assert (said, _let_go(after)) == ("held", 0)


def _tree(folder: Path) -> dict[str, bytes | None]:
    """Every path below folder, by its path from folder: a file's bytes, None for a folder or a link."""
    return {
        str(path.relative_to(folder)): path.read_bytes() if path.is_file() and not path.is_symlink() else None
        for path in sorted(folder.rglob("*"))
    }


# Each case of a state folder clean meets, by what is linked into the fleet's folder or how lately a job was made: the
# exit, the first line said, and the jobs left (None: none of the state folder's own). A link at or below .aw/state is
# never walked (review 429's M1), and a free job's folder made a moment ago, as another run's create makes one before
# its lock, is kept (M2).
OLD, NEW = "0123456789abcdef", "fedcba9876543210"
CLEAN_CASES = {
    "jobs": (0, "warning: the jobs folder", None),
    "state": (0, "warning: the state folder", None),
    "locks": (1, "error: the fleet's state folder is left as it is:", [OLD, NEW]),
    "made a moment ago": (0, "", [NEW]),
}


@pytest.mark.parametrize("case", list(CLEAN_CASES))
def test_clean_walks_no_link_below_the_state_folder_and_keeps_a_job_made_a_moment_ago(
    tmp_path: Path, monkeypatch, capsys, case: str
) -> None:
    """In this process, by tools/clean_state.py's main over a checkout of the test's own (a justfile and a .git): the
    fleet's folder, where a link leads, kept byte for byte with its folders named as a job's ID and older than the
    floor; a free job of the state folder's own made a moment ago kept, one past the floor removed; one line said."""
    from claude_vm.fleet import paths

    spec = importlib.util.spec_from_file_location("clean_state", REPO / "tools" / "clean_state.py")
    assert spec is not None and spec.loader is not None
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    checkout = tmp_path / "checkout"
    (checkout / ".git").mkdir(parents=True)
    (checkout / "justfile").write_text("")
    monkeypatch.setattr(tool, "ROOT", checkout)
    monkeypatch.delenv(paths.VARIABLE, raising=False)
    for name in ("HOME", "XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_DATA_HOME"):
        monkeypatch.setenv(name, str(tmp_path / name.lower()))
    then = time.time() - 120
    fleet, state = checkout / ".aw" / "fleet", checkout / ".aw" / "state"
    for folder in (fleet, fleet / "jobs", fleet / "status"):
        _written(folder / OLD / "host.yml", "address: pve.example\n")
        os.utime(folder / OLD, (then, then))
    if case == "state":
        state.symlink_to(fleet, target_is_directory=True)
    else:
        _written(state / "status" / "pve")
    if case == "jobs":
        (state / "jobs").symlink_to(fleet, target_is_directory=True)
    elif case != "state":
        for job in (OLD, NEW):
            _written(state / "jobs" / job / "x")
        os.utime(state / "jobs" / OLD, (then, then))
    if case == "locks":
        (state / "locks").symlink_to(fleet, target_is_directory=True)
    before = _tree(fleet)
    returncode, first, left = CLEAN_CASES[case]
    assert tool.main() == returncode
    said = capsys.readouterr().err
    assert _tree(fleet) == before
    assert said.startswith(first) and said.count("\n") == (1 if first else 0), said
    if left is not None:
        assert sorted(path.name for path in (state / "jobs").iterdir()) == left
    if case != "state":
        assert (state / "status").exists() == (case == "locks")


# ---------------------------------------------------------------- install ----
# aw install, the launcher's install_env (test_aw_install_checkout.py holds it), then the collections into the
# checkout's own folder; --lock aw install --lock alone.


def _aw(tmp_path: Path, rc: int = 0) -> Path:
    """An aw that records its words (_runs(tmp_path, "aw")), the folder it was started in and the PYTHON and UV it was
    handed, then ends with rc."""
    _stand_in(
        tmp_path / "aw-bin",
        "aw",
        f'printf "%s|%s|%s\\n" "$(pwd -P)" "${{PYTHON:-}}" "${{UV:-}}" >> "{tmp_path / "aw-seen"}"',
        rc=rc,
    )
    return tmp_path / "aw-bin" / "aw"


# The offline check first, then the install: an ansible-galaxy that finds a collection not at its pin offline.
NOT_THE_PINS = 'case "$*" in *--offline*) exit 1 ;; esac'
OFFLINE_CHECK = ["collection", "install", "-r", "requirements.yml", "--offline"]


def test_install_runs_aw_install_once_then_installs_the_collections(tmp_path: Path) -> None:
    aw = _aw(tmp_path)
    _stand_in(tmp_path / "bin", "ansible-galaxy", NOT_THE_PINS)
    started = tmp_path / "started"
    started.mkdir()
    settings = [
        f"AW={aw}",
        f"PYTHON={sys.executable}",
        "UV=uv-of-yours",
        f"BIN={tmp_path / 'bin'}",
        f"STARTED_IN={started}",
    ]
    result = _just("install", settings=settings)
    assert result.returncode == 0, _output(result)
    # Once, with install's words alone, from where just was started, handed the command line's PYTHON and UV.
    assert _runs(tmp_path, "aw") == [["install"]]
    assert (tmp_path / "aw-seen").read_text() == f"{started.resolve()}|{sys.executable}|uv-of-yours\n"
    # Then the collections into this checkout's own folder for them, with ansible-galaxy's response cache off: it
    # turns one failed request to Galaxy into a failed install (test_galaxy_install.py).
    collections = _env_run("--collections", python=sys.executable).stdout.strip()
    assert _runs(tmp_path, "ansible-galaxy") == [
        OFFLINE_CHECK,
        ["collection", "install", "-r", "requirements.yml", "-p", collections, "--no-cache"],
    ]
    assert (tmp_path / "order").read_text().split() == ["aw", "ansible-galaxy", "ansible-galaxy"]


def test_install_stops_where_aw_install_fails(tmp_path: Path) -> None:
    aw = _aw(tmp_path, rc=3)
    _stand_in(tmp_path / "bin", "ansible-galaxy", NOT_THE_PINS)
    result = _just("install", settings=[f"AW={aw}", f"PYTHON={sys.executable}", f"BIN={tmp_path / 'bin'}"])
    assert result.returncode != 0
    assert _runs(tmp_path, "aw") == [["install"]] and _runs(tmp_path, "ansible-galaxy") == []


def test_install_says_collections_already_at_their_pins_without_ansible_galaxy_s_advice(tmp_path: Path) -> None:
    # ansible-galaxy's "Nothing to do" for them advises its own --force, which just install refuses as an option it
    # does not have: the offline check says so instead, and ansible-galaxy never installs.
    advice = 'case "$*" in *--offline*) ;; *) echo "consider using --force" ;; esac'
    _stand_in(tmp_path / "bin", "ansible-galaxy", advice)
    settings = [f"AW={_aw(tmp_path)}", f"PYTHON={sys.executable}", f"BIN={tmp_path / 'bin'}"]
    result = _just("install", settings=settings)
    assert result.returncode == 0, _output(result)
    assert "The Galaxy collections are already the ones requirements.yml pins: nothing to install." in result.stdout
    assert "--force" not in _output(result)
    assert _runs(tmp_path, "ansible-galaxy") == [OFFLINE_CHECK]


def test_install_lock_reaches_uv_lock_through_aw_install_alone(tmp_path: Path) -> None:
    # The real launcher, in a checkout of the test's own (aw_kit.run_launcher's rule: this one never installs), with a
    # uv that records its words: uv lock once, no sync, and no collection.
    checkout = tmp_path / "checkout"
    (checkout / "tools").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(checkout)], check=True, env=_git_env())
    shutil.copy2(REPO / "aw", checkout / "aw")
    (checkout / "tools" / "aw").write_text(
        "#!/usr/bin/env python3\nraise SystemExit('install --lock runs no program')\n"
    )
    (checkout / "justfile").write_text("# a justfile above, which aw never runs\n")
    for tool in ("env-run", "check", "git-hook", "stale_scripts.py", "bytecode.py"):
        shutil.copy2(REPO / "tools" / tool, checkout / "tools" / tool)
    shutil.copy2(REPO / "uv.lock", checkout / "uv.lock")
    _stand_in(tmp_path / "uv-bin", "uv")
    uv = tmp_path / "uv-bin" / "uv"
    _stand_in(tmp_path / "bin", "ansible-galaxy", NOT_THE_PINS)
    settings = [f"AW={checkout / 'aw'}", f"PYTHON={sys.executable}", f"UV={uv}", f"BIN={tmp_path / 'bin'}"]
    result = _just("install", "--lock", settings=settings, env={"GIT_CONFIG_GLOBAL": os.devnull})
    assert result.returncode == 0, _output(result)
    runs = _runs(tmp_path, "uv")
    assert [run[0] for run in runs] == ["lock"], runs
    assert _runs(tmp_path, "ansible-galaxy") == []
    assert not (checkout / ".git" / "hooks" / "pre-commit").exists()


def _not_a_virtualenv(tmp_path: Path) -> Path:
    python = tmp_path / "python3"
    python.write_text("#!/bin/sh\nexit 1\n")
    python.chmod(0o755)
    return python


def _python_reporting(tmp_path: Path, version: str, name: str = "python") -> Path:
    """A Python that says it is `version` when asked as a person asks one (`python --version`), and is the tests' own,
    a virtualenv's, for anything else."""
    python = tmp_path / f"reports-{version}" / name
    python.parent.mkdir()
    python.write_text(
        "#!/bin/sh\n"
        f'if [ "$#" -eq 1 ] && [ "$1" = --version ]; then echo "Python {version}"; exit 0; fi\n'
        f'exec "{sys.executable}" "$@"\n'
    )
    python.chmod(0o755)
    return python


# The floor, requires-python: the versions the refusal's cases take are read from it, so the case that applies the
# floor is held to it as its sentence is.
MAJOR, MINOR = _floor()
FLOOR = f"{MAJOR}.{MINOR}"
BELOW = [f"{MAJOR}.{MINOR - 1}.7", "3.10.14", "3.9.6"]
AT_OR_ABOVE = [f"{FLOOR}.0", f"{MAJOR}.{MINOR + 1}.2", f"{MAJOR}.{MINOR + 2}.1"]
# The floor's sentence: Python 3.13, which the program aw and the pinned ansible-core need, and the two ways out.
BELOW_THE_FLOOR = (
    "error: [{named}] is Python {version}, and this project needs Python " + FLOOR + " or later, as its program aw"
    " and ansible-core " + _pinned_core() + " do: make a virtualenv of Python " + FLOOR + " or later and activate it"
    " or name it with PYTHON, or bring none - PYTHON unset and python3 no virtualenv's - and just install makes this"
    " checkout's own with uv."
)


@pytest.mark.parametrize(
    "args",
    [["lint", "yaml"], ["docs"], ["test", "unit"]],
)
def test_every_recipe_that_runs_a_tool_refuses_a_python_that_is_no_virtualenv(tmp_path: Path, args) -> None:
    # Its scripts directory would be /usr/local/bin or the like, where a system-wide Ansible lives.
    python = _not_a_virtualenv(tmp_path)
    result = _just(*args, settings=[f"PYTHON={python}", f"LOG_DIR={tmp_path / 'logs'}"])
    assert result.returncode != 0
    assert f"error: [{python}] is not the Python of a virtualenv, and this project runs its tools only from" in _output(
        result
    )


def test_recipes_run_the_tools_of_python_s_environment(tmp_path: Path) -> None:
    # A Python whose environment's scripts are stand-ins: what env-run --bin asks it is where the tools come from.
    _stand_in(tmp_path / "env" / "bin", "ansible-galaxy")
    (tmp_path / "env" / "bin" / "python").symlink_to(sys.executable)
    python = tmp_path / "python3"
    python.write_text(f'#!/bin/sh\necho "{tmp_path / "env" / "bin"}"\n')
    python.chmod(0o755)
    _stand_in(tmp_path / "stand-ins", "vagrant", f'printf %s "$ANSIBLE_PLAYBOOK" > "{tmp_path / "seen"}"')
    result = _just(
        "vagrant",
        settings=[f"PYTHON={python}", f"LOG_DIR={tmp_path / 'logs'}"],
        env={"PATH": f"{tmp_path / 'stand-ins'}:{_env()['PATH']}"},
    )
    assert result.returncode == 0, _output(result)
    assert (tmp_path / "seen").read_text() == f"{tmp_path / 'env' / 'bin'}/ansible-playbook"


def test_a_bin_in_the_environment_is_not_the_tools(tmp_path: Path) -> None:
    _stand_in(tmp_path / "bin", "ansible-galaxy")
    _stand_in(tmp_path / "stand-ins", "vagrant")
    python = _not_a_virtualenv(tmp_path)
    result = _just(
        "vagrant",
        settings=[f"PYTHON={python}"],
        env={"BIN": str(tmp_path / "bin"), "PATH": f"{tmp_path / 'stand-ins'}:{_env()['PATH']}"},
    )
    assert result.returncode != 0 and _runs(tmp_path, "vagrant") == []


def test_help_and_a_refusal_start_no_python(tmp_path: Path) -> None:
    ran = tmp_path / "ran"
    python = tmp_path / "python3"
    python.write_text(f'#!/bin/sh\ntouch "{ran}"\n')
    python.chmod(0o755)
    assert _just(settings=[f"PYTHON={python}"]).returncode == 0
    assert _just("help", "lint", settings=[f"PYTHON={python}"]).returncode == 0
    assert _just("vagrant", "destroy", "destroy", settings=[f"PYTHON={python}"]).returncode != 0
    assert _just("clean", "logs", "env", settings=[f"PYTHON={python}"]).returncode != 0
    assert _just("test", "--short", "unit", settings=[f"PYTHON={python}"]).returncode != 0
    assert _just("lint", "bogus", settings=[f"PYTHON={python}"]).returncode != 0
    assert not ran.exists()


def test_a_commit_runs_the_hooks_from_the_environment_of_the_checkout_it_is_made_in(tmp_path: Path) -> None:
    # As git runs it, in a clone and in a worktree of it, through the pinned pre-commit's hook-impl: each commit from
    # the top of its own checkout, whose tools/env-run finds its environment.
    clone, worktree, seen = tmp_path / "clone", tmp_path / "worktree", tmp_path / "seen"
    (clone / "tools").mkdir(parents=True)
    shutil.copy(ENV_RUN, clone / "tools" / "env-run")
    (clone / ".pre-commit-config.yaml").write_text(
        "repos:\n- repo: local\n  hooks:\n  - id: where\n    name: where\n    language: system\n"
        f"    entry: sh -c 'pwd -P >> {seen}'\n    always_run: true\n    pass_filenames: false\n"
    )
    env = _env(
        {
            "PYTHON": sys.executable,
            "PRE_COMMIT_HOME": str(tmp_path / "pre-commit-home"),
            **GIT_ENV,
        }
    )

    def git(*args: str, cwd: Path = clone) -> None:
        result = subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True, timeout=120)
        assert result.returncode == 0, result.stdout + result.stderr

    git("init", "--quiet")
    (clone / ".git" / "hooks").mkdir(exist_ok=True)
    shutil.copy(HOOK, clone / ".git" / "hooks" / "pre-commit")
    git("add", ".")
    git("commit", "--quiet", "-m", "first")
    git("worktree", "add", "--quiet", str(worktree))
    (worktree / "file").write_text("x\n")
    git("add", "file", cwd=worktree)
    git("commit", "--quiet", "-m", "second", cwd=worktree)
    assert seen.read_text().split() == [str(clone.resolve()), str(worktree.resolve())]


# ---------------------------------------------------------------- tools/env-run ----
# The scripts directory of the tests' own environment, which tools/env-run --bin names for it.
ENVIRONMENT = sysconfig.get_path("scripts")
ENV_RUN = REPO / "tools" / "env-run"
HOOK = REPO / "tools" / "git-hook"


def _env_run(*args: str, python: str) -> subprocess.CompletedProcess[str]:
    env = {"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", "/"), "PYTHON": python}
    return subprocess.run([str(ENV_RUN), *args], env=env, capture_output=True, text=True, check=False, timeout=60)


def test_ansible_playbook_starts_without_cryptography_s_dsa_warning() -> None:
    """cryptography 51 warns as ansible-core 2.22's _ssh_agent imports DSA, on every start of ansible-playbook and in
    ansible-lint, which records every warning whatever a filter says: pyproject.toml holds cryptography at 50.0.2 until
    a release of either takes the warning away, and a bump before then fails here."""
    checked = subprocess.run(
        [str(ENV_RUN), "ansible-playbook", "--syntax-check", "playbooks/generalize.yml"],
        cwd=REPO,
        env=_env({"PYTHON": sys.executable}),
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert checked.returncode == 0, _output(checked)
    assert "DSA is deprecated" not in checked.stdout + checked.stderr, _output(checked)


def test_env_run_runs_a_tool_of_python_s_environment() -> None:
    result = _env_run("python", "-c", "import sys; print(sys.prefix)", python=sys.executable)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == sys.prefix


def test_env_run_bin_prints_the_environment_s_scripts_directory() -> None:
    result = _env_run("--bin", python=sys.executable)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == ENVIRONMENT


@pytest.mark.parametrize("args", [["yamllint", "--version"], ["--bin"]])
def test_env_run_refuses_a_python_that_is_no_virtualenv(tmp_path: Path, args: list[str]) -> None:
    python = _not_a_virtualenv(tmp_path)
    result = _env_run(*args, python=str(python))
    assert result.returncode != 0 and result.stdout == ""
    assert f"error: [{python}] is not the Python of a virtualenv" in result.stderr


@pytest.mark.parametrize("version", BELOW)
@pytest.mark.parametrize("given", ["PYTHON", "python3"])
@pytest.mark.parametrize("args", [["--bin"], ["python", "-c", "print('ran')"]], ids=["--bin", "a tool"])
def test_env_run_refuses_a_virtualenv_below_the_floor_in_just_install_s_sentence(
    tmp_path: Path, version: str, given: str, args: list[str]
) -> None:
    """X48's P12: --bin and a tool's run took a 3.12 virtualenv, so a hook or a recipe from a shell where one is active
    ran its tools. Both refuse it in just install's sentence, and run nothing; --which only names it, for just install
    and the launcher, which refuse it themselves."""
    python = _python_reporting(tmp_path, version, "python" if given == "PYTHON" else "python3")
    env = {"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", "/"), "PYTHON": str(python)}
    if given == "python3":
        env.update(PATH=f"{python.parent}{os.pathsep}{os.environ['PATH']}", PYTHON="")
    named = python if given == "PYTHON" else "python3"
    result = _env_run_in(env, *args)
    assert (result.returncode, result.stdout) == (1, "")
    assert result.stderr == BELOW_THE_FLOOR.format(named=named, version=version) + "\n"
    which = _env_run_in(env, "--which")
    assert (which.returncode, which.stdout) == (0, f"own {named}\n")


@pytest.mark.parametrize("version", AT_OR_ABOVE)
def test_env_run_takes_a_virtualenv_at_or_above_the_floor(tmp_path: Path, version: str) -> None:
    python = _python_reporting(tmp_path, version)
    result = _env_run("python", "-c", "import sys; print(sys.prefix)", python=str(python))
    assert (result.returncode, result.stdout.strip(), result.stderr) == (0, sys.prefix, "")
    assert _env_run("--bin", python=str(python)).stdout.strip() == ENVIRONMENT


def test_env_run_s_way_out_makes_a_virtualenv_the_floor_takes(tmp_path: Path) -> None:
    # python3 -m venv makes one of whatever python3 is: 3.12 on Ubuntu 24.04, 3.9 from macOS's own, which the floor
    # then refuses. uv makes one of the floor's Python, and first-deploy.md gives the same line.
    way_out = f"uv venv --python {FLOOR} ~/.virtualenvs/agent-warehouse"
    result = _env_run("--bin", python=str(_not_a_virtualenv(tmp_path)))
    assert result.returncode != 0
    assert f"  {way_out}" in result.stderr.splitlines(), result.stderr
    assert f"(`{way_out}`)" in (REPO / "docs" / "getting-started" / "first-deploy.md").read_text()


def test_env_run_names_a_tool_the_environment_lacks() -> None:
    result = _env_run("no-such-tool", python=sys.executable)
    assert result.returncode != 0
    assert f"error: no no-such-tool in [{ENVIRONMENT}]. Run: just install" in result.stderr


def _no_virtualenv(tmp_path: Path) -> dict[str, str]:
    """An environment where python3 is no virtualenv and PYTHON is unset, with a data folder of the test's own."""
    stand_in = tmp_path / "plain"
    stand_in.mkdir(exist_ok=True)
    _not_a_virtualenv(stand_in)
    return {
        "PATH": f"{stand_in}{os.pathsep}{os.environ['PATH']}",
        "HOME": os.environ.get("HOME", "/"),
        "XDG_DATA_HOME": str(tmp_path / "data"),
    }


def _env_run_in(env: dict[str, str], *args: str, env_run: Path = ENV_RUN) -> subprocess.CompletedProcess[str]:
    return subprocess.run([str(env_run), *args], env=env, capture_output=True, text=True, check=False, timeout=60)


def _checksum(path: Path) -> str:
    return subprocess.run(["cksum"], input=str(path), capture_output=True, text=True, check=True).stdout.split()[0]


def test_env_run_keeps_one_folder_per_checkout_outside_it(tmp_path: Path) -> None:
    # Named for the checkout and told apart by its path: a worktree or a second clone shares nothing with another.
    env = _no_virtualenv(tmp_path)
    data = _env_run_in(env, "--data").stdout.strip()
    assert data == f"{tmp_path}/data/agent-warehouse/checkouts/{REPO.name}-{_checksum(REPO)}", data
    assert not data.startswith(str(REPO))
    assert _env_run_in(env, "--collections").stdout.strip() == f"{data}/collections"
    # Its name through 1.x, which just install moves it from.
    legacy = _env_run_in(env, "--legacy-data").stdout.strip()
    assert legacy == f"{tmp_path}/data/claude-on-proxmox/checkouts/{REPO.name}-{_checksum(REPO)}", legacy
    other = tmp_path / "other" / REPO.name
    (other / "tools").mkdir(parents=True)
    shutil.copy(ENV_RUN, other / "tools" / "env-run")
    assert _env_run_in(env, "--data", env_run=other / "tools" / "env-run").stdout.strip() != data


@pytest.mark.parametrize("cdpath", ["said", "another"])
def test_env_run_finds_its_own_checkout_whatever_cdpath_says(tmp_path: Path, cdpath: str) -> None:
    # just and the hooks run tools/env-run by a relative path, which cd looks up in an exported CDPATH: found there,
    # cd says the folder into the checkout's path, or goes to another folder's tools/.
    another = tmp_path / "another"
    (another / "tools").mkdir(parents=True)
    env = _no_virtualenv(tmp_path)
    data = _env_run_in(env, "--data").stdout.strip()
    env["CDPATH"] = f".{os.pathsep}{tmp_path / 'none'}" if cdpath == "said" else str(another)
    result = subprocess.run(
        ["tools/env-run", "--data"], cwd=REPO, env=env, capture_output=True, text=True, check=False, timeout=60
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == f"{data}\n"


def test_env_run_without_a_virtualenv_uses_this_checkout_s_own(tmp_path: Path) -> None:
    env = _no_virtualenv(tmp_path)
    venv = Path(_env_run_in(env, "--data").stdout.strip()) / "venv"
    assert _env_run_in(env, "--which").stdout.strip() == f"managed {venv}/bin/python"
    missing = _env_run_in(env, "--bin")
    assert missing.returncode != 0 and missing.stdout == ""
    assert "error: this checkout has no Python environment yet. Run: just install" in missing.stderr
    (venv / "bin").mkdir(parents=True)
    (venv / "bin" / "python").symlink_to(sys.executable)
    assert _env_run_in(env, "--bin").stdout.strip() == f"{venv}/bin"


def _virtualenv_first(tmp_path: Path) -> dict[str, str]:
    """An environment where python3 is a virtualenv's (the one running the tests, first on PATH) and PYTHON is unset,
    with a data folder of the test's own: as in another project's folder with its virtualenv active."""
    return {
        "PATH": f"{ENVIRONMENT}{os.pathsep}{os.environ['PATH']}",
        "HOME": os.environ.get("HOME", "/"),
        "XDG_DATA_HOME": str(tmp_path / "data"),
    }


def test_env_run_started_in_another_repository_never_takes_the_virtualenv_on_path(tmp_path: Path) -> None:
    # That virtualenv is the other project's: just install would put Ansible into it.
    env = _virtualenv_first(tmp_path)
    managed = Path(_env_run_in(env, "--data").stdout.strip()) / "venv" / "bin" / "python"
    assert _env_run_in(env, "--which").stdout.strip() == "own python3"
    assert _env_run_in(env, "--started=this", "--which").stdout.strip() == "own python3"
    assert _env_run_in(env, "--started=none", "--which").stdout.strip() == "own python3"
    assert _env_run_in(env, "--started=elsewhere", "--which").stdout.strip() == f"managed {managed}"
    missing = _env_run_in(env, "--started=elsewhere", "--bin")
    assert missing.returncode != 0 and missing.stdout == ""
    assert "just was started in another repository, so the virtualenv on PATH" in missing.stderr
    # PYTHON wins in both.
    env["PYTHON"] = sys.executable
    for started in ("this", "elsewhere"):
        said = _env_run_in(env, f"--started={started}", "--which").stdout.strip()
        assert said == f"own {sys.executable}", said


def test_where_just_was_started_is_the_folder_it_was_started_in_unless_the_command_line_names_another(
    tmp_path: Path,
) -> None:
    said = subprocess.run(
        [JUST, "--justfile", str(JUSTFILE), "--evaluate", "STARTED_IN"],
        cwd=tmp_path,
        env=_env(),
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert Path(said).resolve() == tmp_path.resolve(), said


def test_a_recipe_run_inside_another_is_handed_where_just_was_started() -> None:
    # test runs lint as a task of its own ({{ self }}), started in this checkout: STARTED_IN keeps where the person was,
    # so that one too never takes the virtualenv on PATH there.
    self_line = _evaluate("self")
    assert " STARTED_IN=" in self_line, self_line


def test_env_run_prefers_a_virtualenv_of_the_user_s() -> None:
    # PYTHON, or python3 when it is a virtualenv - as before this checkout had an environment of its own.
    assert _env_run("--which", python=sys.executable).stdout.strip() == f"own {sys.executable}"


def test_env_run_points_every_tool_at_this_checkout_s_collections() -> None:
    printed = _env_run(
        "python", "-c", "import os; print(os.environ['ANSIBLE_COLLECTIONS_PATH'])", python=sys.executable
    )
    assert printed.returncode == 0, printed.stderr
    assert printed.stdout.strip() == _env_run("--collections", python=sys.executable).stdout.strip()


def test_every_recipe_points_ansible_at_this_checkout_s_collections(tmp_path: Path) -> None:
    seen = tmp_path / "collections"
    result = _vagrant(tmp_path, body=f'printf %s "$ANSIBLE_COLLECTIONS_PATH" > "{seen}"')
    assert result.returncode == 0, _output(result)
    assert seen.read_text() == _env_run("--collections", python=sys.executable).stdout.strip()


def test_clean_env_deletes_this_checkout_s_own_folder_and_nothing_else(tmp_path: Path) -> None:
    env = _no_virtualenv(tmp_path)
    data = Path(_env_run_in(env, "--data").stdout.strip())
    (data / "venv" / "bin").mkdir(parents=True)
    (data / "collections").mkdir()
    neighbour = data.parent / "another-checkout-1"
    neighbour.mkdir()
    cleaned = _just("clean", "env", env=env)
    assert cleaned.returncode == 0, _output(cleaned)
    assert f"Deleted this checkout's own environment, collections and TLA+ tools, {data}" in cleaned.stdout
    assert not data.exists() and neighbour.exists()
    again = _just("clean", "env", env=env)
    assert again.returncode == 0 and f"This checkout has no environment of its own, in {data}" in again.stdout
    # And its folder by its name through 1.x, if a checkout not installed again since left one.
    legacy = Path(_env_run_in(env, "--legacy-data").stdout.strip())
    (legacy / "collections").mkdir(parents=True)
    cleaned = _just("clean", "env", env=env)
    assert cleaned.returncode == 0 and f"by its name through 1.x, {legacy}" in cleaned.stdout and not legacy.exists()


def test_every_local_hook_runs_through_env_run() -> None:
    config = yaml.safe_load((REPO / ".pre-commit-config.yaml").read_text())
    local = [hook for repo in config["repos"] if repo["repo"] == "local" for hook in repo["hooks"]]
    assert local
    assert all(hook["entry"].startswith("tools/env-run ") for hook in local), [hook["entry"] for hook in local]


@pytest.mark.parametrize("helper", ["env-run", "check", "run-logged", "git-hook"])
def test_the_helpers_are_executable(helper: str) -> None:
    assert os.access(REPO / "tools" / helper, os.X_OK)


# ---------------------------------------------------------------- vagrant, lint, test, docs ----


def test_the_vagrantfile_never_falls_back_to_path_s_ansible_playbook() -> None:
    text = (REPO / "Vagrantfile").read_text()
    assert 'ENV.fetch("ANSIBLE_PLAYBOOK") do' in text
    # The environment tools/env-run finds, and its checkout's collections.
    assert "`tools/env-run --bin 2>/dev/null`" in text and "`tools/env-run --collections`" in text
    assert 'ENV.fetch("ANSIBLE_PLAYBOOK", "ansible-playbook")' not in text


def test_the_vagrantfile_provisions_the_system_play_through_an_inventory_of_the_engine_s_form() -> None:
    # The system play reads its inventory back as JSON and holds every connection variable in effect to it, so Vagrant's
    # own INI inventory is replaced by one of the forwarded port it pins and Vagrant's key, and nothing else of the
    # connection is passed beside it (an extra variable would fail the play's check). The one play it provisions.
    text = (REPO / "Vagrantfile").read_text()
    assert re.findall(r'ansible\.playbook = "([^"]+)"', text) == ["playbooks/system.yml"]
    assert "ansible.inventory_path = INVENTORY" in text and "ansible.groups" not in text
    forward = r'config\.vm\.network "forwarded_port", id: "ssh", guest: 22, host: SSH_PORT, host_ip: "127\.0\.0\.1"'
    assert re.search(rf"^\s*{forward}, auto_correct: false$", text, flags=re.M)
    connection = set(re.findall(r'^\s*"(ansible_\w+)" =>', text, flags=re.M))
    assert connection == {"ansible_host", "ansible_port", "ansible_user", "ansible_ssh_private_key_file"}, connection
    start = text.index("ansible.extra_vars = {")
    extra = text[start : text.index("\n    }", start)]
    assert not re.search(r"\bansible_\w+\s*:", extra), extra


def test_the_vagrant_vm_gets_no_share_of_the_checkout_and_a_pinned_box() -> None:
    text = (REPO / "Vagrantfile").read_text()
    # Vagrant's default share would hand the VM .vault_pass and the vault, read-write.
    assert re.search(r'^\s*config\.vm\.synced_folder "\.", "/vagrant", disabled: true$', text, flags=re.M)
    assert re.search(r'^\s*config\.vm\.box_version = "[0-9]+\.[0-9]+\.[0-9]+"$', text, flags=re.M)
    # Nothing of the developer's is read (review 429's low 11): the placeholder key, unless SSH_PUBLIC_KEY is set.
    assert 'SSH_PUBLIC_KEY = ENV.fetch("SSH_PUBLIC_KEY", "ssh-ed25519 ' in text
    assert not re.search(r"~/|\.ssh|File\.read|expand_path|Dir\.home|ENV\[.HOME", text)


@pytest.mark.parametrize(("args", "command"), [([], ["up", "--provision"]), (["destroy"], ["destroy", "-f"])])
def test_vagrant_brings_the_vm_up_with_the_environment_s_ansible_playbook_or_destroys_it(
    tmp_path: Path, args, command
) -> None:
    stand_ins = tmp_path / "stand-ins"
    _stand_in(stand_ins, "vagrant", f'echo "$ANSIBLE_PLAYBOOK|${{ANSIBLE_LOG_PATH:-}}" > "{tmp_path / "seen"}"')
    _stand_in(tmp_path / "env" / "bin", "ansible-galaxy")
    result = _just(
        "vagrant",
        *args,
        settings=[f"BIN={tmp_path / 'env' / 'bin'}", f"LOG_DIR={tmp_path / 'logs'}"],
        env={"PATH": f"{stand_ins}:{_env()['PATH']}"},
    )
    assert result.returncode == 0, _output(result)
    assert _runs(tmp_path, "vagrant") == [command]
    playbook, log = (tmp_path / "seen").read_text().strip().split("|")
    if not args:
        assert playbook == f"{tmp_path / 'env' / 'bin'}/ansible-playbook"
        assert re.search(r"/logs/\d{8}-\d{6}-vagrant\.log$", log), log
    else:
        assert log == ""


LINTERS = {
    "lock": ("uv", ["lock", "--check"]),
    "yaml": ("yamllint", ["--strict", "."]),
    "ansible": ("ansible-lint", []),
    "python": ("ruff", ["format", "--check", "."]),
    "types": ("pyrefly", ["check"]),
    "comments": ("python", ["-I", "tools/comments"]),
    "syntax": ("ansible-playbook", ["--syntax-check", "playbooks/system.yml"]),
    "hooks": ("pre-commit", ["run", "--all-files"]),
}


def _linters(tmp_path: Path, galaxy_rc: int = 0) -> list[str]:
    for tool in ("yamllint", "ansible-lint", "ruff", "pyrefly", "ansible-playbook", "pre-commit"):
        _stand_in(tmp_path / "bin", tool, f'[ "{tool}" != pre-commit ] || printf "%s" "$SKIP" > "{tmp_path / "skip"}"')
    # tools/check collections, before the parts that load the playbooks.
    _stand_in(tmp_path / "bin", "ansible-galaxy", rc=galaxy_rc)
    _stand_in(tmp_path / "uv-bin", "uv")
    # The environment's Python, which runs tools/live in front of every check: a stand-in for tools/comments alone,
    # recording its arguments and failing where comments-fails is, since the tool would read the checkout's own files.
    python = tmp_path / "bin" / "python"
    if not python.exists():
        record, fails = tmp_path / "python.args", tmp_path / "comments-fails"
        python.write_text(
            '#!/bin/sh\nif [ "${2:-}" = tools/comments ]; then\n'
            f'  {{ for arg in "$@"; do printf "%s\\n" "$arg"; done; echo --end--; }} >> "{record}"\n'
            f'  [ ! -e "{fails}" ]; exit\n'
            f'fi\nexec "{sys.executable}" "$@"\n'
        )
        python.chmod(0o755)
    return [
        f"BIN={tmp_path / 'bin'}",
        f"UV={tmp_path / 'uv-bin' / 'uv'}",
        f"LOG_DIR={tmp_path / 'logs'}",
        f"LIVE_DIR={tmp_path / 'live'}",
    ]


@pytest.mark.parametrize("part", ["", *LINTERS])
def test_lint_runs_every_linter_or_the_one_named(tmp_path: Path, part: str) -> None:
    result = _just("lint", *([part] if part else []), settings=_linters(tmp_path))
    assert result.returncode == 0, _output(result)
    for name, (tool, args) in LINTERS.items():
        ran = any(run[: len(args)] == args for run in _runs(tmp_path, tool))
        assert ran == (not part or name == part), (name, _runs(tmp_path, tool))


def test_lint_takes_several_parts(tmp_path: Path) -> None:
    result = _just("lint", "yaml", "python", settings=_linters(tmp_path))
    assert result.returncode == 0, _output(result)
    assert _runs(tmp_path, "yamllint") and _runs(tmp_path, "ruff") and not _runs(tmp_path, "ansible-lint")


# Every call a lint part makes, by its tool and its first argument: ruff is called twice.
LINT_CALLS = [
    ("lock", "uv", "lock"),
    ("yaml", "yamllint", "--strict"),
    ("ansible", "ansible-lint", ""),
    ("python", "ruff", "check"),
    ("python", "ruff", "format"),
    ("types", "pyrefly", "check"),
    ("syntax", "ansible-playbook", "--syntax-check"),
    ("hooks", "pre-commit", "run"),
]


@pytest.mark.parametrize("named", [True, False], ids=["named", "every-part"])
@pytest.mark.parametrize(("part", "tool", "first"), LINT_CALLS, ids=[f"{t}-{f}".strip("-") for _, t, f in LINT_CALLS])
def test_a_linter_that_fails_fails_lint(tmp_path: Path, part: str, tool: str, first: str, named: bool) -> None:
    # bash -e ends nothing at a command left of && or ||: ruff check failing
    # there once left just lint, just test and CI green.
    settings = _linters(tmp_path)
    fails = f'[ "${{1:-}}" != "{first}" ] || exit 1' if first else "exit 1"
    _stand_in(tmp_path / ("uv-bin" if tool == "uv" else "bin"), tool, fails)
    result = _just("lint", *([part] if named else []), settings=settings)
    assert result.returncode != 0, _output(result)
    assert any(run[:1] == ([first] if first else []) for run in _runs(tmp_path, tool)), _runs(tmp_path, tool)


def test_lint_s_types_part_is_pyrefly_on_pyproject_s_config_with_the_environment_s_python(tmp_path: Path) -> None:
    # The checker reads [tool.pyrefly] as the gate's one configuration, and the packages it resolves are the
    # environment's, never a python3 on PATH that is no virtualenv of the project's.
    result = _just("lint", "types", settings=_linters(tmp_path))
    assert result.returncode == 0, _output(result)
    assert _runs(tmp_path, "pyrefly") == [
        ["check", "--config", "pyproject.toml", "--python-interpreter-path", f"{tmp_path / 'bin'}/python"]
    ]
    assert _runs(tmp_path, "ruff") == []


@pytest.mark.parametrize("named", [True, False], ids=["named", "every-part"])
def test_lint_s_comments_part_is_tools_comments_and_a_finding_fails_lint(tmp_path: Path, named: bool) -> None:
    settings = _linters(tmp_path)
    (tmp_path / "comments-fails").touch()
    result = _just("lint", *(["comments"] if named else []), settings=settings)
    assert result.returncode != 0, _output(result)
    assert _runs(tmp_path, "python") == [["-I", "tools/comments"]]


@pytest.mark.parametrize(
    ("given", "env", "skip"),
    [
        ([], {}, "yamllint,ansible-lint,ruff-check,ruff-format,comments,gitleaks"),
        (["--all-hooks"], {}, ""),
        ([], {"SKIP": "gitleaks"}, "yamllint,ansible-lint,ruff-check,ruff-format,comments,gitleaks"),
    ],
)
def test_lint_s_hooks_skip_what_lint_runs_itself(tmp_path: Path, given, env, skip) -> None:
    # A SKIP exported in the shell, for the hooks of another project, is not lint's.
    result = _just("lint", "hooks", *given, settings=_linters(tmp_path), env=env)
    assert result.returncode == 0, _output(result)
    assert (tmp_path / "skip").read_text() == skip


def _testing(tmp_path: Path) -> list[str]:
    settings = _linters(tmp_path)
    _stand_in(tmp_path / "bin", "pytest")
    _stand_in(tmp_path / "bin", "molecule", f'pwd >> "{tmp_path / "molecule-dirs"}"')
    return settings


def _molecule(tmp_path: Path) -> dict[str, list]:
    dirs = (tmp_path / "molecule-dirs").read_text().split() if (tmp_path / "molecule-dirs").exists() else []
    runs = _runs(tmp_path, "molecule")
    return {
        "role": [Path(d).name for d, run in zip(dirs, runs, strict=True) if run == ["test"]],
        "system": [run for run in runs if run == ["test", "-s", "system"]],
        "marker": [run for run in runs if run == ["test", "-s", "marker"]],
        "keeper": [run for run in runs if run == ["test", "-s", "keeper"]],
        "account": [run for run in runs if run == ["test", "-s", "account"]],
        "job": [run for run in runs if run == ["test", "-s", "job"]],
        "controller": [run for run in runs if run == ["test", "-s", "controller"]],
        "on": [run for run in runs if run == ["test", "-s", "on"]],
    }


@pytest.mark.parametrize(
    ("args", "runs"),
    [
        ([], ["lint", "unit", "role", "system"]),
        (["unit"], ["unit"]),
        (["molecule"], ["role", "system"]),
        (["role"], ["role"]),
        (["system"], ["system"]),
        (["unit", "system"], ["unit", "system"]),
        (["--role", "common"], ["role"]),
    ],
)
def test_test_runs_lint_and_every_test_or_the_parts_named(tmp_path: Path, args: list[str], runs: list[str]) -> None:
    result = _just("test", *args, settings=_testing(tmp_path))
    assert result.returncode == 0, _output(result)
    # Lint runs through self, with this run's BIN: its stand-in yamllint ran, never the real one.
    assert bool(_runs(tmp_path, "yamllint")) == ("lint" in runs)
    assert bool(_runs(tmp_path, "pytest")) == ("unit" in runs)
    molecule = _molecule(tmp_path)
    for part in ("role", "system"):
        assert bool(molecule[part]) == (part in runs), (part, molecule)


@pytest.mark.parametrize(
    ("args", "tool"),
    [
        ([], "yamllint"),
        (["unit"], "pytest"),
        (["role"], "molecule"),
        (["engine"], "pytest"),
        (["system"], "molecule"),
    ],
    ids=["lint", "unit", "role", "engine", "system"],
)
def test_a_part_that_fails_fails_test(tmp_path: Path, args: list[str], tool: str) -> None:
    settings = _testing(tmp_path)
    _stand_in(tmp_path / "bin", tool, rc=1)
    result = _just("test", *args, settings=settings)
    assert result.returncode != 0, _output(result)
    # The first failure ends the run: nothing after it starts.
    assert len(_runs(tmp_path, tool)) == 1, _runs(tmp_path, tool)


# The marker scenario (card J5): in every Molecule scenario's run, never in another part's, and alone by its own (the
# gate's run lists it among its stages: test_test_live.py).
@pytest.mark.parametrize(("args", "marker"), [(["molecule"], True), (["system"], False), (["marker"], True)])
def test_test_runs_the_marker_scenario_in_molecule_and_alone(tmp_path: Path, args: list[str], marker: bool) -> None:
    result = _just("test", *args, settings=_testing(tmp_path))
    assert result.returncode == 0, _output(result)
    molecule = _molecule(tmp_path)
    assert bool(molecule["marker"]) == marker, molecule
    if args == ["marker"]:
        assert [part for part, runs in molecule.items() if runs] == ["marker"], molecule


# The keeper scenario (card F26, the add-on's): as the marker's, in every Molecule scenario's run, never in another
# part's, and alone by its own (the gate's run lists it among its stages: test_test_live.py).
@pytest.mark.parametrize(("args", "keeper"), [(["molecule"], True), (["marker"], False), (["keeper"], True)])
def test_test_runs_the_keeper_scenario_in_molecule_and_alone(tmp_path: Path, args: list[str], keeper: bool) -> None:
    result = _just("test", *args, settings=_testing(tmp_path))
    assert result.returncode == 0, _output(result)
    molecule = _molecule(tmp_path)
    assert bool(molecule["keeper"]) == keeper, molecule
    if args == ["keeper"]:
        assert [part for part, runs in molecule.items() if runs] == ["keeper"], molecule


# The job scenario (card L13, the add-on's): as the marker's, in every Molecule scenario's run, never in another part's,
# and alone by its own (the gate's run lists it among its stages: test_test_live.py).
@pytest.mark.parametrize(("args", "job"), [(["molecule"], True), (["marker"], False), (["job"], True)])
def test_test_runs_the_job_scenario_in_molecule_and_alone(tmp_path: Path, args: list[str], job: bool) -> None:
    result = _just("test", *args, settings=_testing(tmp_path))
    assert result.returncode == 0, _output(result)
    molecule = _molecule(tmp_path)
    assert bool(molecule["job"]) == job, molecule
    if args == ["job"]:
        assert [part for part, runs in molecule.items() if runs] == ["job"], molecule


# The controller scenario (card L17, the add-on's): as the job's.
@pytest.mark.parametrize(("args", "ran"), [(["molecule"], True), (["job"], False), (["controller"], True)])
def test_test_runs_the_controller_scenario_in_molecule_and_alone(tmp_path: Path, args: list[str], ran: bool) -> None:
    result = _just("test", *args, settings=_testing(tmp_path))
    assert result.returncode == 0, _output(result)
    molecule = _molecule(tmp_path)
    assert bool(molecule["controller"]) == ran, molecule
    if args == ["controller"]:
        assert [part for part, runs in molecule.items() if runs] == ["controller"], molecule


# control --on's scenario (card L20i, the add-on's): as the job's.
@pytest.mark.parametrize(("args", "ran"), [(["molecule"], True), (["controller"], False), (["on"], True)])
def test_test_runs_the_on_scenario_in_molecule_and_alone(tmp_path: Path, args: list[str], ran: bool) -> None:
    result = _just("test", *args, settings=_testing(tmp_path))
    assert result.returncode == 0, _output(result)
    molecule = _molecule(tmp_path)
    assert bool(molecule["on"]) == ran, molecule
    if args == ["on"]:
        assert [part for part, runs in molecule.items() if runs] == ["on"], molecule


# The automation account's scenario (card L20d, the add-on's): as the job's.
@pytest.mark.parametrize(("args", "ran"), [(["molecule"], True), (["keeper"], False), (["account"], True)])
def test_test_runs_the_account_scenario_in_molecule_and_alone(tmp_path: Path, args: list[str], ran: bool) -> None:
    result = _just("test", *args, settings=_testing(tmp_path))
    assert result.returncode == 0, _output(result)
    molecule = _molecule(tmp_path)
    assert bool(molecule["account"]) == ran, molecule
    if args == ["account"]:
        assert [part for part, runs in molecule.items() if runs] == ["account"], molecule


def test_every_role_scenario_runs_one_after_another(tmp_path: Path) -> None:
    result = _just("test", "role", settings=_testing(tmp_path))
    assert result.returncode == 0, _output(result)
    assert _molecule(tmp_path)["role"] == _evaluate("scenario_roles").split()


@pytest.mark.parametrize(("roles", "expect"), [("common", ["common"]), ("common,tailscale", ["common", "tailscale"])])
def test_role_narrows_the_role_scenarios(tmp_path: Path, roles: str, expect: list[str]) -> None:
    result = _just("test", "--role", roles, settings=_testing(tmp_path))
    assert result.returncode == 0, _output(result)
    assert _molecule(tmp_path)["role"] == expect
    # Passed through, each scenario says which role it is before it runs.
    said = [line for line in result.stdout.splitlines() if line.startswith("===== molecule:")]
    assert said == [f"===== molecule: {role}" for role in expect], _output(result)


def _lanes(tmp_path: Path, fail: str = "") -> list[str]:
    """_testing, with a molecule that says one line per run - its folder, its arguments, whether the run's log reached
    it - as lanes side by side write: one short write each. Fails in the folder named fail."""
    settings = _testing(tmp_path)
    record = tmp_path / "lanes"
    _stand_in(
        tmp_path / "bin",
        "molecule",
        f'echo "$(basename "$PWD") $* log=${{ANSIBLE_LOG_PATH:-}} color=${{NO_COLOR:-}}" >> "{record}"\n'
        'echo "molecule ran in $(basename "$PWD")"\n'
        f'[ "$(basename "$PWD")" != "{fail}" ] || {{ echo "it broke here"; exit 3; }}',
    )
    return settings


def _lanes_ran(tmp_path: Path) -> dict[str, str]:
    """Each scenario the lanes ran, by its name, and what its molecule said of its run."""
    lines = (tmp_path / "lanes").read_text().splitlines() if (tmp_path / "lanes").exists() else []
    ran = {}
    for line in lines:
        folder, rest = line.split(" ", 1)
        ran[rest.split(" ")[2] if rest.startswith("test -s ") else folder] = rest
    return ran


def test_molecule_order_names_every_scenario_once() -> None:
    order = _evaluate("molecule_order").split()
    scenarios = [
        *_evaluate("scenario_roles").split(),
        "system",
        "marker",
        "keeper",
        "account",
        "job",
        "controller",
        "on",
    ]
    assert sorted(order) == sorted(scenarios), order
    assert order[:2] == ["system", "marker"], order


def test_jobs_runs_the_scenarios_side_by_side_each_in_a_log_of_its_own(tmp_path: Path) -> None:
    result = _just("test", "molecule", "--jobs", "3", settings=[*_lanes(tmp_path), "stamp=20261106-120000"])
    assert result.returncode == 0, _output(result)
    scenarios = [
        *_evaluate("scenario_roles").split(),
        "system",
        "marker",
        "keeper",
        "account",
        "job",
        "controller",
        "on",
    ]
    ran = _lanes_ran(tmp_path)
    assert sorted(ran) == sorted(scenarios), ran
    # Each with neither the run's log nor colour: every scenario's Ansible would write into that one file.
    assert all("log= color=1" in said for said in ran.values()), ran
    assert ran["system"].startswith("test -s system") and ran["common"].startswith("test log=")
    said = _output(result)
    assert f"{len(scenarios)} Molecule scenarios, 3 at a time" in said and f"{len(scenarios)} scenarios passed" in said
    for scenario in scenarios:
        assert re.search(rf"^{scenario} passed in \d+ s$", said, flags=re.M), (scenario, said)
        log = tmp_path / "logs" / f"20261106-120000-test-{scenario}.log"
        own = ("system", "marker", "keeper", "account", "job", "controller", "on")
        folder = scenario if scenario not in own else REPO.name
        assert log.read_text() == f"molecule ran in {folder}\n", scenario
    # Never one after another as well.
    assert "===== molecule:" not in said


def test_a_scenario_that_fails_beside_the_others_fails_the_run_and_says_where_its_log_is(tmp_path: Path) -> None:
    result = _just("test", "role", "--jobs", "2", settings=[*_lanes(tmp_path, fail="common"), "stamp=20261106-120000"])
    assert result.returncode != 0, _output(result)
    said = _output(result)
    # Every scenario ran, the one that failed among them, and it is said with its log and how its output ended.
    roles = _evaluate("scenario_roles").split()
    assert sorted(_lanes_ran(tmp_path)) == sorted(roles)
    log = tmp_path / "logs" / "20261106-120000-test-common.log"
    assert re.search(rf"^common failed \(exit 3\) after \d+ s; its log: {re.escape(str(log))}$", said, flags=re.M), said
    assert "    it broke here" in said and f"common failed, {len(roles)} of {len(roles)} ran" in said, said


@pytest.mark.parametrize(
    "args",
    [["molecule", "--jobs", "1"], ["--role", "common", "--jobs", "4"]],
    ids=["one at a time", "one scenario"],
)
def test_jobs_of_one_or_for_one_scenario_runs_them_as_before(tmp_path: Path, args: list[str]) -> None:
    result = _just("test", *args, settings=_testing(tmp_path))
    assert result.returncode == 0, _output(result)
    assert "Molecule scenarios," not in _output(result)
    assert "===== molecule:" in _output(result)


@pytest.mark.parametrize(
    ("args", "expect"),
    [
        # The unit tests on a worker per CPU: pytest-xdist's loadgroup, so that conftest.py keeps each module that
        # shares a fixture on one worker; the project's plugin first, which reports each test to the drawn run and
        # does nothing without one.
        (["unit"], ["-p", "live_pytest", "tests/unit", "-n", "auto", "--dist", "loadgroup"]),
        (
            ["unit", "--shard", "2/3"],
            ["-p", "live_pytest", "tests/unit", "-n", "auto", "--dist", "loadgroup", "--shard", "2/3"],
        ),
        # On its own it means the unit part, as --role means the role part.
        (
            ["--shard", "1/2"],
            ["-p", "live_pytest", "tests/unit", "-n", "auto", "--dist", "loadgroup", "--shard", "1/2"],
        ),
    ],
)
def test_unit_runs_the_unit_tests_or_one_shard_of_them_and_nothing_else(tmp_path: Path, args, expect) -> None:
    # pytest is given tests/unit, so that the conftest.py there, which adds --shard, is read before the options:
    # a bare pytest --shard is refused as an option it does not know, never run as the whole suite.
    result = _just("test", *args, settings=_testing(tmp_path))
    assert result.returncode == 0, _output(result)
    assert _runs(tmp_path, "pytest") == [expect]
    assert not _runs(tmp_path, "yamllint") and not _runs(tmp_path, "molecule")


UNIT = ["-p", "live_pytest", "tests/unit", "-n", "auto", "--dist", "loadgroup"]
# The new engine's tests alone, those tests/unit/conftest.py marks engine: tests/unit named, as the unit part names it,
# and pytest-xdist's loadgroup kept, so that a fixture's run is still made once.
ENGINE = ["-p", "live_pytest", "tests/unit", "-m", "engine", "-n", "auto", "--dist", "loadgroup"]


@pytest.mark.parametrize(
    ("args", "expect"),
    [
        (["engine"], [ENGINE]),
        (["unit", "engine"], [UNIT, ENGINE]),
        # One shard of them, as CI's engine job runs its halves.
        (["engine", "--shard", "2/2"], [[*ENGINE, "--shard", "2/2"]]),
    ],
)
def test_engine_runs_the_new_engine_s_tests_alone_and_nothing_else(tmp_path: Path, args, expect) -> None:
    result = _just("test", *args, settings=_testing(tmp_path))
    assert result.returncode == 0, _output(result)
    assert _runs(tmp_path, "pytest") == expect
    assert not _runs(tmp_path, "yamllint") and not _runs(tmp_path, "molecule")


def test_the_gate_runs_the_new_engine_s_tests_once_in_the_unit_part(tmp_path: Path) -> None:
    # Every test of tests/unit, the engine's among them: never a second time as a part of their own.
    result = _just("test", settings=_testing(tmp_path))
    assert result.returncode == 0, _output(result)
    assert _runs(tmp_path, "pytest") == [UNIT]


# The short set's one run, after lint: the engine's tests and the others that read the tree (conftest.py's TREE), on
# the unit part's workers and groups.
SHORT = ["-p", "live_pytest", "tests/unit", "-m", "engine or tree", "-n", "auto", "--dist", "loadgroup"]


def _branches(tmp_path: Path) -> dict[str, str]:
    """A repository of the two branches the short set compares, as a card's worktree has them: main, with a file of
    today's, CLAUDE.md, an area's rules, a page, the pages' navigation and a test of today's; base-first, which adds a
    module of the new engine; and the card's branch from base-first's tip, checked out. The environment that points git
    at it (GIT_DIR, GIT_WORK_TREE), so a recipe run reads it and never this checkout."""
    work = tmp_path / "repo"
    env = {**GIT_ENV, "GIT_DIR": str(work / ".git"), "GIT_WORK_TREE": str(work)}
    for name in (
        "justfile",
        "CLAUDE.md",
        ".claude/rules/x.md",
        "docs/README.md",
        "zensical.toml",
        "tests/unit/test_today.py",
    ):
        (work / name).parent.mkdir(parents=True, exist_ok=True)
        (work / name).write_text(f"{name}, as main has it\n")
    _git(work, env, "init", "-q", "-b", "main")
    _git(work, env, "add", "-A")
    _git(work, env, "commit", "-q", "-m", "main")
    _git(work, env, "checkout", "-q", "-b", "base-first")
    (work / "lib").mkdir()
    (work / "lib" / "engine.py").write_text("the new engine's\n")
    _git(work, env, "add", "-A")
    _git(work, env, "commit", "-q", "-m", "base-first")
    _git(work, env, "checkout", "-q", "-b", "feat/card")
    return env


def _git(work: Path, env: dict[str, str], *args: str) -> None:
    run = subprocess.run(["git", *args], cwd=work, env=_env(env), capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stdout + run.stderr


def _short_check(tmp_path: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """tools/check short, as just test --short runs it: base-first against main, in the repository env points at."""
    return subprocess.run(
        [str(REPO / "tools" / "check"), "short", "base-first", "main"],
        cwd=tmp_path / "repo",
        env=_env(env),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def _change(work: Path, env: dict[str, str], change: str) -> None:
    """One change of the card's branch: written and not committed, or committed on it, as each case says."""
    if change == "nothing":
        return
    if change == "an edit of base-first's own":
        (work / "lib" / "engine.py").write_text("changed\n")
    elif change == "a new module":
        (work / "lib" / "more.py").write_text("new\n")
    elif change == "a new engine test":
        (work / "tests" / "unit" / "test_aw_more.py").write_text("new\n")
    elif change == "a new test of the add-on's":
        (work / "tests" / "unit" / "test_control_more.py").write_text("new\n")
    elif change == "CLAUDE.md and the pages":
        (work / "CLAUDE.md").write_text("changed\n")
        (work / "docs" / "README.md").write_text("changed\n")
        (work / "docs" / "new.md").write_text("new\n")
    elif change == "an area's rules, and a new one":
        (work / ".claude" / "rules" / "x.md").write_text("changed\n")
        (work / ".claude" / "rules" / "y.md").write_text("new\n")
    elif change == "a new page and its line in the navigation":
        (work / "docs" / "new.md").write_text("new\n")
        (work / "zensical.toml").write_text("changed\n")
    elif change == "the system layer's own Ansible":
        # The new engine's Ansible is under lib/claude_vm/guest/ansible/, whose folders are named as today's are.
        for name in ("playbooks/layer.yml", "roles/layer/tasks/main.yml"):
            (work / "lib" / "claude_vm" / "guest" / "ansible" / name).parent.mkdir(parents=True, exist_ok=True)
            (work / "lib" / "claude_vm" / "guest" / "ansible" / name).write_text("new\n")
    elif change == "new engine tests whose names git quotes":
        # A newline in a name makes no second path.
        (work / "tests" / "unit" / 'test_aw_q"x.py').write_text("new\n")
        (work / "tests" / "unit" / "test_aw_n\nl.py").write_text("new\n")
    elif change == "a file of main's, not committed":
        (work / "justfile").write_text("changed\n")
    elif change == "a file of main's, committed":
        (work / "justfile").write_text("changed\n")
        _git(work, env, "commit", "-q", "-am", "the card")
    elif change == "a file of main's, deleted":
        _git(work, env, "rm", "-q", "justfile")
        _git(work, env, "commit", "-q", "-m", "the card")
    elif change == "a file of main's, renamed":
        _git(work, env, "mv", "justfile", "lib/justfile")
        _git(work, env, "commit", "-q", "-m", "the card")
    elif change == "a file of main's, its mode":
        (work / "justfile").chmod(0o755)
    elif change == "a test of today's":
        (work / "tests" / "unit" / "test_today.py").write_text("changed\n")
    elif change == "a new test of today's kind":
        (work / "tests" / "unit" / "test_more.py").write_text("new\n")
    elif change == "a new test of today's kind, in a folder":
        (work / "tests" / "unit" / "units").mkdir()
        (work / "tests" / "unit" / "units" / "test_more.py").write_text("new\n")
    elif change == "a new test of today's kind, named as pytest also takes one":
        (work / "tests" / "unit" / "more_test.py").write_text("new\n")
    elif change == "a new helper of the tests":
        (work / "tests" / "unit" / "aw_more.py").write_text("new\n")
    else:
        raise AssertionError(change)


@pytest.mark.parametrize(
    ("change", "count"),
    [
        ("nothing", 0),
        ("an edit of base-first's own", 1),
        ("a new module", 1),
        ("a new engine test", 1),
        # The only case of the add-on's form: tools/check refusing test_control_*.py, which -m engine runs.
        ("a new test of the add-on's", 1),
        ("a new helper of the tests", 1),
        ("CLAUDE.md and the pages", 3),
        ("an area's rules, and a new one", 2),
        ("a new page and its line in the navigation", 2),
        ("the system layer's own Ansible", 2),
        ("new engine tests whose names git quotes", 2),
    ],
)
def test_the_short_set_takes_a_change_that_touches_no_file_of_main_s_but_claude_md_and_the_pages(
    tmp_path: Path, change: str, count: int
) -> None:
    env = _branches(tmp_path)
    _change(tmp_path / "repo", env, change)
    check = _short_check(tmp_path, env)
    assert check.returncode == 0, check.stdout + check.stderr
    assert check.stdout == (
        f"just test --short: {count} of the tree's paths differ from base-first's tip, none of them main's but"
        " CLAUDE.md, .claude/rules/, docs/ and zensical.toml\n"
    )


MAIN_HAS = "which main has"
NOT_RUN = (
    "a test the short set does not run: a test of the new engine is a file tests/unit/test_aw_*.py or test_control_*.py"
)


@pytest.mark.parametrize(
    ("change", "named"),
    [
        ("a file of main's, not committed", [f"justfile, {MAIN_HAS}"]),
        ("a file of main's, committed", [f"justfile, {MAIN_HAS}"]),
        ("a file of main's, deleted", [f"justfile, {MAIN_HAS}"]),
        # Its old name: --no-renames shows a rename as the file taken away from where main has it.
        ("a file of main's, renamed", [f"justfile, {MAIN_HAS}"]),
        ("a file of main's, its mode", [f"justfile, {MAIN_HAS}"]),
        ("a test of today's", [f"tests/unit/test_today.py, {MAIN_HAS}"]),
        ("a new test of today's kind", [f"tests/unit/test_more.py, {NOT_RUN}"]),
        ("a new test of today's kind, in a folder", [f"tests/unit/units/test_more.py, {NOT_RUN}"]),
        # pytest's other name for a test file (its python_files: test_*.py and *_test.py).
        ("a new test of today's kind, named as pytest also takes one", [f"tests/unit/more_test.py, {NOT_RUN}"]),
    ],
)
def test_the_short_set_refuses_a_change_to_a_file_of_main_s_naming_it(tmp_path: Path, change: str, named) -> None:
    env = _branches(tmp_path)
    _change(tmp_path / "repo", env, change)
    check = _short_check(tmp_path, env)
    assert check.returncode == 1, check.stdout + check.stderr
    lines = check.stderr.splitlines()
    assert lines[0] == (
        "error: just test --short is for a change that touches no file of main's but CLAUDE.md, .claude/rules/, docs/"
        " and zensical.toml, and the tree here differs from base-first's tip in:"
    )
    assert lines[1:-1] == [f"  {line}" for line in named], check.stderr
    assert lines[-1].startswith("Run the whole set: just lint, just test unit"), check.stderr
    assert check.stdout == ""


def test_the_short_set_names_every_file_of_main_s_a_change_touches(tmp_path: Path) -> None:
    env = _branches(tmp_path)
    work = tmp_path / "repo"
    for change in ("a file of main's, committed", "a test of today's", "a new module", "a new test of today's kind"):
        _change(work, env, change)
    check = _short_check(tmp_path, env)
    assert check.returncode == 1, check.stdout + check.stderr
    assert check.stderr.splitlines()[1:-1] == [
        f"  justfile, {MAIN_HAS}",
        f"  tests/unit/test_more.py, {NOT_RUN}",
        f"  tests/unit/test_today.py, {MAIN_HAS}",
    ]


# A new file in a folder Ansible reads whole, which the guards of that folder would read, none of them in
# the short set: review 18's three plants (a playbook's task file, a helper of playbooks/files/, a role's task file),
# then one in each other such folder.
NEW_IN_ANSIBLE_S = "new in a folder Ansible reads whole, whose guards the short set does not run"


@pytest.mark.parametrize(
    "path",
    [
        "playbooks/tasks/aw_probe.yml",
        "playbooks/files/aw-probe.txt",
        "roles/tailscale/tasks/aw_probe.yml",
        "roles/common/molecule/default/aw_probe.yml",
        "callback_plugins/aw_probe.py",
        "inventory/group_vars/all/aw_probe.yml",
        "molecule/system/aw_probe.yml",
        "tests/molecule/aw_probe.py",
    ],
)
@pytest.mark.parametrize("committed", [False, True], ids=["not-committed", "committed"])
def test_the_short_set_refuses_a_new_file_in_a_folder_today_s_product_reads_whole(
    tmp_path: Path, path: str, committed: bool
) -> None:
    env = _branches(tmp_path)
    work = tmp_path / "repo"
    (work / path).parent.mkdir(parents=True, exist_ok=True)
    (work / path).write_text("new\n")
    if committed:
        _git(work, env, "add", "-A")
        _git(work, env, "commit", "-q", "-m", "the card")
    check = _short_check(tmp_path, env)
    assert check.returncode == 1, check.stdout + check.stderr
    assert check.stderr.splitlines()[1:-1] == [f"  {path}, {NEW_IN_ANSIBLE_S}"], check.stderr
    assert check.stdout == ""


# Names git writes quoted where it is not given -z: a newline, a tab, a double quote or a backslash in them. Each is
# refused all the same, a control character said as ?.
QUOTED = [
    ("tests/unit/test_n\nl.py", f"tests/unit/test_n?l.py, {NOT_RUN}"),
    ("tests/unit/test_t\tx.py", f"tests/unit/test_t?x.py, {NOT_RUN}"),
    ('tests/unit/test_q"x.py', f'tests/unit/test_q"x.py, {NOT_RUN}'),
    ("tests/unit/test_b\\x.py", f"tests/unit/test_b\\x.py, {NOT_RUN}"),
    ("playbooks/tasks/aw\nprobe.yml", f"playbooks/tasks/aw?probe.yml, {NEW_IN_ANSIBLE_S}"),
]


@pytest.mark.parametrize(("path", "named"), QUOTED, ids=["newline", "tab", "quote", "backslash", "in-a-folder"])
def test_the_short_set_refuses_a_name_git_would_quote_all_the_same(tmp_path: Path, path: str, named: str) -> None:
    env = _branches(tmp_path)
    work = tmp_path / "repo"
    (work / path).parent.mkdir(parents=True, exist_ok=True)
    (work / path).write_text("new\n")
    check = _short_check(tmp_path, env)
    assert check.returncode == 1, check.stdout + check.stderr
    assert check.stderr.splitlines()[1:-1] == [f"  {named}"], check.stderr


def test_the_short_set_names_every_name_git_would_quote_on_a_line_of_its_own(tmp_path: Path) -> None:
    # Committed, each is one name of the branch's change, a newline in it no second.
    env = _branches(tmp_path)
    work = tmp_path / "repo"
    for path, _ in QUOTED:
        (work / path).parent.mkdir(parents=True, exist_ok=True)
        (work / path).write_text("new\n")
    _git(work, env, "add", "-A")
    _git(work, env, "commit", "-q", "-m", "the card")
    check = _short_check(tmp_path, env)
    assert check.returncode == 1, check.stdout + check.stderr
    assert check.stderr.splitlines()[1:-1] == sorted(f"  {named}" for _, named in QUOTED), check.stderr


@pytest.mark.parametrize("verb", ["ls-tree", "diff", "ls-files"])
def test_the_short_set_refuses_where_git_fails_to_list_the_names(tmp_path: Path, verb: str) -> None:
    # Each list of names is read through a pipe, whose status is the last command's: a git that fails there is a
    # refusal all the same, never a list taken as empty.
    env = _branches(tmp_path)
    _change(tmp_path / "repo", env, "a new module")
    real = shutil.which("git")
    assert real
    bin_dir = tmp_path / "git-bin"
    bin_dir.mkdir()
    (bin_dir / "git").write_text(
        "#!/bin/sh\n"
        f'case " $* " in *" {verb} "*) echo "fatal: {verb} failed" >&2; exit 128 ;; esac\n'
        f'exec "{real}" "$@"\n'
    )
    (bin_dir / "git").chmod(0o755)
    check = _short_check(tmp_path, {**env, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"})
    assert check.returncode == 1, check.stdout + check.stderr
    assert check.stderr == (
        f"fatal: {verb} failed\nerror: just test --short reads the change with git, and git failed\n"
    ), check.stderr
    assert check.stdout == ""


@pytest.mark.parametrize("missing", ["base-first", "main"])
def test_the_short_set_refuses_where_a_branch_it_compares_is_not_there(tmp_path: Path, missing: str) -> None:
    # As on a machine sent a worktree's files over a checkout of main's, with no base-first: a refusal, never a
    # pass, which a change it could not read would otherwise be.
    env = _branches(tmp_path)
    work = tmp_path / "repo"
    _git(work, env, "checkout", "-q", "--detach")
    _git(work, env, "branch", "-q", "-D", missing)
    check = _short_check(tmp_path, env)
    assert check.returncode == 1, check.stdout + check.stderr
    assert check.stderr == (
        "error: just test --short compares the tree with the branches base-first and main, and this repository has no"
        f" branch {missing}: fetch it first\n"
    )


def test_the_short_set_refuses_outside_a_git_work_tree(tmp_path: Path) -> None:
    (tmp_path / "repo").mkdir()
    check = _short_check(tmp_path, {"GIT_CEILING_DIRECTORIES": str(tmp_path)})
    assert check.returncode == 1, check.stdout + check.stderr
    assert check.stderr.endswith("error: just test --short reads the change with git, and this is no git work tree\n")


def test_short_lints_then_runs_the_engine_s_tests_and_today_s_that_read_the_tree_once(tmp_path: Path) -> None:
    env = _branches(tmp_path)
    _change(tmp_path / "repo", env, "a new module")
    result = _just("test", "--short", settings=_testing(tmp_path), env=env)
    assert result.returncode == 0, _output(result)
    assert "just test --short: 1 of the tree's paths differ from base-first's tip" in _output(result)
    order = (tmp_path / "order").read_text().split()
    assert order.index("yamllint") < order.index("pytest"), order
    assert _runs(tmp_path, "pytest") == [SHORT]
    assert not _runs(tmp_path, "molecule")


def test_short_refuses_a_change_to_a_file_of_main_s_before_anything_runs(tmp_path: Path) -> None:
    env = _branches(tmp_path)
    _change(tmp_path / "repo", env, "a file of main's, committed")
    result = _just("test", "--short", settings=_testing(tmp_path), env=env)
    assert result.returncode == 1, _output(result)
    assert f"  justfile, {MAIN_HAS}\n" in result.stderr
    assert not (tmp_path / "order").exists()


@pytest.mark.parametrize("tool", ["yamllint", "pytest"])
def test_a_part_of_the_short_set_that_fails_fails_it(tmp_path: Path, tool: str) -> None:
    env = _branches(tmp_path)
    settings = _testing(tmp_path)
    _stand_in(tmp_path / "bin", tool, rc=1)
    result = _just("test", "--short", settings=settings, env=env)
    assert result.returncode != 0, _output(result)
    assert len(_runs(tmp_path, tool)) == 1, _runs(tmp_path, tool)
    # Lint first: a lint that fails ends the run before the tests start.
    assert bool(_runs(tmp_path, "pytest")) == (tool == "pytest")


@pytest.mark.parametrize(
    ("args", "error"),
    [
        (["--role", "bogus"], "--role may name only common, vscode_server"),
        (["--role", "../x"], NOT_MATCHED),
        (
            ["--role", "common", "unit"],
            "--role narrows the role scenarios, which unit does not run: just test --role common",
        ),
        (["unit", "--shard", "0/3"], NOT_MATCHED),
        (["unit", "--shard", "2"], NOT_MATCHED),
        (["unit", "--shard", "1/3/4"], NOT_MATCHED),
        (["unit", "--shard", "4/3"], "--shard takes I/N with I no more than N (got: [4/3])"),
        (["role", "--shard", "1/2"], "--shard splits the unit tests, which role is not: just test unit --shard 1/2"),
        (["--role", "common", "--shard", "1/2"], "--shard splits the unit tests and --role narrows the role scenarios"),
        (["unit", "--jobs", "2"], "--jobs runs Molecule scenarios side by side, and unit has none: just test molecule"),
        (["--shard", "1/2", "--jobs", "2"], "--jobs runs Molecule scenarios side by side, and unit has none"),
        (["molecule", "--jobs", "0"], NOT_MATCHED),
        (["molecule", "--jobs", "12"], NOT_MATCHED),
        (["engine", "--shard", "3/2"], "--shard takes I/N with I no more than N (got: [3/2])"),
        (["engine", "role", "--shard", "1/2"], "--shard splits the unit tests, which role is not: just test unit"),
        (
            ["--role", "common", "engine"],
            "--role narrows the role scenarios, which engine does not run: just test --role common",
        ),
        (["engine", "--jobs", "2"], "--jobs runs Molecule scenarios side by side, and unit has none"),
        # The short set is a set of its own, refused beside anything else before the branch is read.
        (["--short", "unit"], "--short is a set of its own, with no part or other option: just test --short"),
        (["--short", "engine"], "--short is a set of its own, with no part or other option: just test --short"),
        (["--short", "--role", "common"], "--short is a set of its own, with no part or other option"),
        (["--short", "--shard", "1/2"], "--short is a set of its own, with no part or other option"),
        (["--short", "--jobs", "2"], "--short is a set of its own, with no part or other option"),
        (["bogus"], NOT_MATCHED),
    ],
)
def test_test_s_options_are_checked_before_anything_runs(tmp_path: Path, args: list[str], error: str) -> None:
    result = _just("test", *args, settings=_testing(tmp_path))
    assert result.returncode != 0
    assert error in _output(result)
    assert not (tmp_path / "order").exists()


@pytest.mark.parametrize(
    ("args", "tool", "expect"),
    [
        ([], "python", ["tools/docs.py"]),
        (["serve"], "zensical", ["serve", "-a", "127.0.0.1:8000"]),
        (["build"], "zensical", ["build", "--strict", "--clean"]),
    ],
)
def test_docs_regenerates_the_pages_or_serves_or_builds_the_site(tmp_path: Path, args, tool, expect) -> None:
    _stand_in(tmp_path / "bin", tool)
    result = _just("docs", *args, settings=[f"BIN={tmp_path / 'bin'}"])
    assert result.returncode == 0, _output(result)
    assert _runs(tmp_path, tool) == [expect]


# ---------------------------------------------------------------- live ----


def _live_recorded(tmp_path: Path, *args: str) -> tuple[list[list[str]], list[str]]:
    """just lint with a python that records what tools/live is asked and what it is handed in its environment: the
    title and the state's path."""
    settings = _linters(tmp_path)
    (tmp_path / "bin" / "python").unlink()
    seen = tmp_path / "live-env"
    said = "${AGENT_WAREHOUSE_LIVE-unset}|${AGENT_WAREHOUSE_LIVE_STATE-unset}"
    _stand_in(tmp_path / "bin", "python", f'echo "{said}" >> "{seen}"')
    result = _just(*args, settings=settings)
    assert result.returncode == 0, _output(result)
    return [run[1:] for run in _runs(tmp_path, "python")], seen.read_text().splitlines()


def test_lint_on_its_own_is_a_run_in_parts_whose_trap_says_its_end(tmp_path: Path) -> None:
    runs, env = _live_recorded(tmp_path, "lint", "yaml", "python")
    # Each check behind tools/live, its step and the steps the run will run; the trap's end last, with the status.
    asked = [run[run.index("run") :][:4] for run in runs[:-1]]
    assert asked == [["run", "lint", "--step", "yaml"]] + [["run", "lint", "--step", "python"]] * 2, runs
    assert all(run[run.index("--plan") + 1] == " yaml python" for run in runs[:-1]), runs
    assert runs[-1][-2:] == ["end", "0"], runs
    state = re.fullmatch(
        rf"lint yaml python\|{re.escape(str(tmp_path / 'live'))}/\d{{8}}-\d{{6}}-lint-\d+\.json", env[0]
    )
    assert state and len(set(env)) == 1, env


def test_lint_as_a_stage_of_another_run_draws_into_it_and_says_no_end_of_its_own(tmp_path: Path) -> None:
    runs, env = _live_recorded(tmp_path, "live_run=test", "lint", "yaml")
    assert [run[-1] for run in runs if "end" in run] == [], runs
    assert env == ["unset|unset"], "the parent's title and state, here none, never lint's own"
