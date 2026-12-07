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
  quote, a space, a shell metacharacter or a newline never reaches a script;
  the script checks what goes into JSON again (tools/check names, project).
  The one free-text value is what just settings --value writes, refused only
  for a control character: it reaches the script as a positional argument
  and is run by nothing (a test passes it $(...) and backticks), and
  tools/settings holds it to the setting's type.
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
import contextlib
import hashlib
import json
import os
import pty
import re
import shutil
import signal
import stat
import subprocess
import sys
import sysconfig
import tempfile
import time
from pathlib import Path

import pytest
import tomllib
import yaml
from harness import GIT_ENV, _default_signals, _version, just_settings, load_module
from harness import just_json as _json
from harness import public_recipes as _public

from claude_vm import wiring

REPO = Path(__file__).resolve().parents[2]
JUSTFILE = REPO / "justfile"
JUST = shutil.which("just")
VAULT_HEADER = "$ANSIBLE_VAULT;1.1;AES256\n"
# The recipes that run a playbook, and the one each runs without options.
PLAYBOOK_RECIPES = {
    "deploy": "deploy.yml",
    "code": "playbooks/code.yml",
    "login": "playbooks/login.yml",
    "destroy": "playbooks/destroy.yml",
}
NAMES_PATTERN = "[A-Za-z0-9][A-Za-z0-9._,-]*"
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


def _hooks_dir() -> str:
    """A folder of this module's own for the git hook, which every run puts there unless a setting names another: just
    init would otherwise replace the one in git's hooks folder, which this checkout shares with every worktree."""
    global _HOOKS_DIR
    if "_HOOKS_DIR" not in globals():
        _HOOKS_DIR = tempfile.mkdtemp(prefix="just-hooks-")
        atexit.register(shutil.rmtree, _HOOKS_DIR, ignore_errors=True)
    return _HOOKS_DIR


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
    """just with its settings (NAME=value, before the recipe) and then the recipe's arguments; GIT_HOOK in a folder
    of the module's own (_hooks_dir), no run lock (RUN_LOCK=) and nowhere just was started (STARTED_IN=), unless one of
    them names it: tests running deploy at once on several workers would otherwise take turns, or refuse, in this
    checkout's .cache (test_run_lock.py holds the lock), and a run with --project would name the developer's checkout
    as the repository to carry. Options lead the arguments, each one word (--justfile=<path>), since just takes them
    only before a setting."""
    options = []
    for arg in args:
        if not arg.startswith("-"):
            break
        options.append(arg)
    given = _merged(["RUN_LOCK=", f"GIT_HOOK={_hooks_dir()}/pre-commit", "STARTED_IN=", *settings])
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


def _vault(tmp_path: Path, content: str = VAULT_HEADER) -> Path:
    tmp_path.mkdir(parents=True, exist_ok=True)
    vault = tmp_path / "vault.yml"
    vault.write_text(content)
    return vault


def _settings_files(tmp_path: Path) -> str:
    """Where tools/check settings looks for a renamed setting: the test's own files, never the checkout's."""
    return f"SETTINGS_FILES={tmp_path / 'hosts.yml'} {tmp_path / 'local.yml'}"


def _python(tmp_path: Path) -> None:
    """The environment's Python, which tools/check settings reads YAML with, and which runs just status's engine: that
    alone a stand-in, recording its arguments and exiting with what status-rc says, since the tool in the checkout would
    read the developer's real settings and write in their .cache."""
    python = tmp_path / "bin" / "python"
    python.parent.mkdir(parents=True, exist_ok=True)
    if python.exists():
        return
    record = tmp_path / "python.args"
    python.write_text(
        '#!/bin/sh\nif [ "$1" = tools/status ]; then\n'
        f'  {{ for arg in "$@"; do printf "%s\\n" "$arg"; done; echo --end--; }} >> "{record}"\n'
        '  echo "stub ANSIBLE_LOG_PATH=[$ANSIBLE_LOG_PATH]"\n'
        f'  exit "$(cat "{tmp_path / "status-rc"}" 2>/dev/null || echo 0)"\n'
        f'fi\nexec "{sys.executable}" "$@"\n'
    )
    python.chmod(0o755)


def _safe(tmp_path: Path, galaxy_rc: int = 0) -> list[str]:
    """A run nothing can harm: tools with no ansible-playbook among them, a vault stub, logs in tmp_path."""
    _stand_in(tmp_path / "bin", "ansible-galaxy", rc=galaxy_rc)
    _python(tmp_path)
    return [
        f"BIN={tmp_path / 'bin'}",
        f"VAULT_FILE={_vault(tmp_path)}",
        _settings_files(tmp_path),
        f"LOG_DIR={tmp_path / 'logs'}",
        f"STATUS_DIR={tmp_path / 'status'}",
        f"LIVE_DIR={tmp_path / 'live'}",
        # The checkout's other hosts: none, whatever this checkout has, so every run is of the one host.
        f"HOSTS_DIR={tmp_path / 'hosts'}",
    ]


def _recording(tmp_path: Path, playbook_body: str = "") -> list[str]:
    """As _safe, with an ansible-playbook that records its arguments (_runs(tmp_path, "ansible-playbook"))."""
    _stand_in(tmp_path / "bin", "ansible-playbook", playbook_body)
    return _safe(tmp_path)


def _playbook(tmp_path: Path, *args: str, env=None, stdin=subprocess.DEVNULL) -> list[str]:
    """The arguments of the one ansible-playbook run of a recipe that succeeds."""
    result = _just(*args, settings=_recording(tmp_path), env=env, stdin=stdin)
    assert result.returncode == 0, _output(result)
    runs = _runs(tmp_path, "ansible-playbook")
    assert len(runs) == 1, runs
    return runs[0]


def _refused(tmp_path: Path, *args: str, settings=(), env=None) -> str:
    """The output of a run that is refused before any ansible-playbook."""
    result = _just(*args, settings=[*_recording(tmp_path), *settings], env=env)
    assert result.returncode != 0, _output(result)
    assert _runs(tmp_path, "ansible-playbook") == [], _runs(tmp_path, "ansible-playbook")
    return _output(result)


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
    # The Python the checkout's own environment is made on, written three times: the justfile's, which just install
    # makes it with; the launcher's, which aw makes it with on first use; and CI's, the setup action's default.
    justfile = re.search(r"(?m)^managed_python := '([0-9.]+)'$", JUSTFILE.read_text())
    launcher = re.search(r"(?m)^managed_python=([0-9.]+)$", (REPO / "aw").read_text())
    action = yaml.safe_load((REPO / ".github" / "actions" / "setup" / "action.yml").read_text())
    ci = str(action["inputs"]["python-version"]["default"])
    assert justfile and launcher and justfile[1] == launcher[1] == ci, (justfile, launcher, ci)
    assert tuple(int(part) for part in ci.split(".")) >= _floor()


def test_the_floor_is_one_version() -> None:
    # requires-python, which uv holds the lock to, is what ruff checks lib/ against and what the sentences say:
    # just install's refusal and tools/env-run's way to make a virtualenv.
    major, minor = _floor()
    ruff = tomllib.loads((REPO / "pyproject.toml").read_text())["tool"]["ruff"]
    assert ruff["per-file-target-version"]["lib/**"] == f"py{major}{minor}"
    assert JUSTFILE.read_text().count(f"needs Python {major}.{minor} or later") == 1
    assert f"make one of Python {major}.{minor} or later" in (REPO / "tools" / "env-run").read_text()
    assert (REPO / "tools" / "env-run").read_text().count(f"needs Python {major}.{minor} or later") == 1


def _pinned_core() -> str:
    """The ansible-core minor pyproject.toml pins, as "2.22"."""
    dependencies = tomllib.loads((REPO / "pyproject.toml").read_text())["project"]["dependencies"]
    pins = [re.fullmatch(r"ansible-core==([0-9]+\.[0-9]+)\.[0-9]+", line) for line in dependencies]
    found = [pin[1] for pin in pins if pin]
    assert len(found) == 1, dependencies
    return found[0]


def test_the_floor_s_reason_names_the_pinned_ansible_core() -> None:
    # ansible-core's own requires-python is the floor's second reason, so each refusal names the minor pinned: the
    # justfile's, the launcher's and the program's, and pyproject.toml's comment over requires-python.
    reason = f"as its program aw and ansible-core {_pinned_core()} do"
    for refusing in (JUSTFILE, REPO / "aw", REPO / "tools" / "aw"):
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


def test_every_recipe_whose_playbook_can_prompt_continues_past_a_ctrl_c_it_survives() -> None:
    # Ansible's pause takes Ctrl-C then C to go on, or A to end: without [continue], just ends the run for
    # the Ctrl-C itself (test_without_continue_just_ends_a_run_the_playbook_survived).
    continuing = {
        name for name, recipe in _public().items() if any("continue" in attribute for attribute in recipe["attributes"])
    }
    assert continuing == {"init", "deploy", "code", "login", "destroy"}


def test_every_parameter_but_a_flag_has_a_literal_pattern() -> None:
    # A pattern that named an assignment could be loosened by overriding it on the command line.
    for name, recipe in _public().items():
        for parameter in recipe["parameters"]:
            if parameter["value"] is None and (name, parameter["name"]) != ("init", "EXTRA"):
                assert parameter["pattern"], (name, parameter["name"])
    assert not re.search(r"pattern=[^'\"]", JUSTFILE.read_text())


def test_every_vm_recipe_holds_its_names_to_one_pattern() -> None:
    recipes = _public()
    for name in PLAYBOOK_RECIPES:
        # code opens one VM, so its word is named in the singular.
        names = next(p for p in recipes[name]["parameters"] if p["name"] == ("NAME" if name == "code" else "NAMES"))
        assert names["pattern"] == [NAMES_PATTERN] and names["kind"] == "star", (name, names)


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
    # A recipe that runs another (test lints, init installs) runs it through self, which would otherwise drop the
    # command line's BIN= and the rest.
    settings = just_settings() | {"stamp", "live_run", "nested_host"}
    passed = set(re.findall(r" ([A-Za-z_]+)=", _evaluate("self")))
    assert passed == settings, (passed, settings)


# The justfile is as just --fmt leaves it: just lint's just part, which checks it with the pinned just alone.


# ---------------------------------------------------------------- the checks ----


def test_the_vault_check_refuses_a_missing_vault_naming_just_init(tmp_path: Path) -> None:
    output = _refused(tmp_path, "status", settings=[f"VAULT_FILE={tmp_path / 'none.yml'}"])
    assert f"{tmp_path / 'none.yml'} missing. Run: just init" in output
    assert "not encrypted" not in output


def test_the_vault_check_refuses_a_plaintext_vault(tmp_path: Path) -> None:
    plain = tmp_path / "plain.yml"
    plain.write_text("vault_proxmox_api_token_secret: not-a-real-secret\n")
    output = _refused(tmp_path, "status", settings=[f"VAULT_FILE={plain}"])
    assert f"{plain} is not encrypted. Run: just vault" in output


def test_the_collections_check_asks_galaxy_offline_whether_the_pins_are_installed(tmp_path: Path) -> None:
    _playbook(tmp_path, "login")
    assert _runs(tmp_path, "ansible-galaxy") == [["collection", "install", "-r", "requirements.yml", "--offline"]]


@pytest.mark.parametrize(
    "args",
    [
        ["deploy"],
        ["code", "alpha"],
        ["login"],
        ["destroy"],
        ["test", "unit"],
        ["settings", "tailscale"],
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
    settings = [*_linters(tmp_path, galaxy_rc=1), *_safe(tmp_path, galaxy_rc=1)]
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
    result = _just(
        "login", settings=[f"BIN={tmp_path / 'empty'}", f"VAULT_FILE={_vault(tmp_path)}", _settings_files(tmp_path)]
    )
    assert result.returncode != 0
    assert f"no ansible-galaxy in [{tmp_path / 'empty'}]" in _output(result)
    assert "Run: just install" in _output(result)


def test_the_checks_hold_with_dependencies_switched_off(tmp_path: Path) -> None:
    output = _refused(tmp_path, "deploy", "--tags", "claude_code", env={"JUST_NO_DEPS": "true"})
    assert "--tags on its own configures the VMs named beside it" in output


# ---------------------------------------------------------------- where just was started ----


def test_a_run_from_a_subdirectory_of_the_checkout_runs(tmp_path: Path) -> None:
    result = _just("status", settings=_recording(tmp_path), cwd=REPO / "roles")
    assert result.returncode == 0, _output(result)


def test_a_run_from_another_repository_outside_the_checkout_runs(tmp_path: Path) -> None:
    # It reached this justfile by name (--justfile, an alias), which is deliberate: just's own search upward could
    # never have found it from there.
    other = tmp_path / "other"
    other.mkdir()
    subprocess.run(["git", "init", "-q", str(other)], check=True, env=_git_env())
    result = _just(f"--justfile={JUSTFILE}", *_recording(tmp_path), "status", cwd=other)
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
    result = _just("status", settings=_recording(tmp_path), env={"PWD": str(variant)}, cwd=variant)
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


# ---------------------------------------------------------------- VM names ----


NAME_WORDS = [
    (["alpha"], "alpha"),
    (["alpha", "beta"], "alpha,beta"),
    (["alpha,beta"], "alpha,beta"),
    (["a.b-c-d"], "a.b-c-d"),
]


@pytest.mark.parametrize(
    ("recipe", "words", "names"),
    # code opens one VM.
    [
        (recipe, words, names)
        for recipe in PLAYBOOK_RECIPES
        for words, names in NAME_WORDS
        if recipe != "code" or "," not in names
    ],
)
def test_every_vm_recipe_takes_the_names_after_it_as_one_json_extra_var(
    tmp_path: Path, recipe: str, words, names
) -> None:
    run = _playbook(tmp_path, recipe, *words)
    assert run[run.index(f'{{"vm_name": "{names}"}}') - 1] == "-e", run
    assert run[-1] == PLAYBOOK_RECIPES[recipe], run


@pytest.mark.parametrize("recipe", [name for name in PLAYBOOK_RECIPES if name != "code"])
def test_a_vm_recipe_without_names_passes_no_vm_name_at_all(tmp_path: Path, recipe: str) -> None:
    assert not any("vm_name" in arg for arg in _playbook(tmp_path, recipe))


BAD_NAMES = {
    "space": "a b",
    "single-quote": "a'b",
    "double-quote": 'a"b',
    "semicolon": "a;b",
    "command-substitution": "$(x)",
    "interpolation": "{{x}}",
    "backtick": "a`b",
    "tab": "a\tb",
    "newline": "alpha\nbeta",
    "non-ascii": "ålpha",
    "percent": "a%",
    "colon": "a:b",
    "an-option": "-x",
    "from-a-dot": ".hidden",
}


# The VM recipes hold their names to one pattern (test_every_vm_recipe_holds_its_names_to_one_pattern): every word
# on one of them, and on each other one a word and a leading -, whose refusal says whether the recipe has options.
@pytest.mark.parametrize(
    ("recipe", "word"),
    [pytest.param("deploy", word, id=f"deploy-{name}") for name, word in BAD_NAMES.items()]
    + [
        pytest.param(recipe, BAD_NAMES[name], id=f"{recipe}-{name}")
        for recipe in PLAYBOOK_RECIPES
        if recipe != "deploy"
        for name in ("space", "an-option")
    ],
)
def test_a_name_outside_its_characters_is_refused_before_anything_runs(tmp_path: Path, recipe: str, word: str) -> None:
    output = _refused(tmp_path, recipe, word)
    # A recipe with options of its own takes a word that starts with - as one.
    assert NOT_MATCHED in output or (word.startswith("-") and "does not have option" in output), output


@pytest.mark.parametrize(
    "words",
    [["deploy"], ["code", "alpha", "--project"], ["code", "alpha", "--session"]],
    ids=["a-name", "a-project", "a-session"],
)
def test_a_value_is_never_run_as_code(tmp_path: Path, words: list[str]) -> None:
    ran = tmp_path / "ran"
    _refused(tmp_path, *words, f"$(touch {ran})")
    _refused(tmp_path, *words, f"`touch {ran}`")
    assert not ran.exists()


def test_the_names_check_holds_the_json_whatever_reaches_it() -> None:
    # The script's own check, behind the pattern: tools/check names.
    for name in ('a"b', "a b", "a\\b", "", "-x", ",a"):
        result = subprocess.run(
            [str(REPO / "tools" / "check"), "names", name], capture_output=True, text=True, check=False
        )
        assert result.returncode != 0 and "VM names start with a letter or a digit" in result.stderr, name
    assert subprocess.run([str(REPO / "tools" / "check"), "names", "alpha", "b-2.c-d,e"], check=False).returncode == 0


@pytest.mark.parametrize("recipe", ["deploy", "login", "destroy", "code"])
def test_an_underscore_in_a_vm_name_is_taken_as_a_hyphen_and_said(tmp_path: Path, recipe: str) -> None:
    # Proxmox names a VM as it does a host and refuses an underscore: duscope_1 would have failed at provisioning.
    result = _just(recipe, "duscope_1", *(["beta"] if recipe != "code" else []), settings=_recording(tmp_path))
    assert result.returncode == 0, _output(result)
    run = _runs(tmp_path, "ansible-playbook")[-1]
    names = "duscope-1" if recipe == "code" else "duscope-1,beta"
    assert json.dumps({"vm_name": names}) in run, run
    said = _output(result)
    assert "warning: Proxmox does not allow underscores in VM names, so duscope_1 was changed to duscope-1" in said
    assert "beta was changed" not in said


# ---------------------------------------------------------------- a stage where the names go ----


@contextlib.contextmanager
def _terminal_stdin(typed: bytes = b""):
    """A terminal of a run's own to read from: a pseudo-terminal's far end, with typed there before the run asks.
    Its output stays a pipe, which the tests read."""
    primary, secondary = pty.openpty()
    try:
        if typed:
            os.write(primary, typed)
        yield secondary
    finally:
        os.close(primary)
        os.close(secondary)


def _answered(tmp_path: Path, answer: str, *args: str) -> subprocess.CompletedProcess[str]:
    """A recipe run at a terminal of its own (a pseudo-terminal), with answer typed there before it asks."""
    with _terminal_stdin(answer.encode()) as stdin:
        return _just(*args, settings=_recording(tmp_path), stdin=stdin)


@pytest.mark.parametrize(
    "words",
    [["configure"], ["alpha", "template"], ["provision"], ["ssh-config"], ["alpha,check"], ["check", "provision"]],
)
def test_deploy_without_a_terminal_takes_a_stage_word_for_neither(tmp_path: Path, words: list[str]) -> None:
    # just deploy configure would otherwise create a VM named configure, and nobody is there to ask.
    output = _refused(tmp_path, "deploy", *words)
    assert "there is no terminal to ask which was meant" in output
    assert "or a VM so named beside one, as just deploy --only provision" in output


def test_deploy_asks_and_takes_a_stage_word_for_a_vm_name_when_that_was_meant(tmp_path: Path) -> None:
    result = _answered(tmp_path, "v\n", "deploy", "alpha", "configure")
    assert result.returncode == 0, _output(result)
    assert "configure is a stage of just deploy and also a name a VM could have. Did you mean" in result.stderr
    assert "s  the stage: just deploy --only configure alpha" in result.stderr
    assert "v  a VM named configure, created if there is none: just deploy alpha,configure" in result.stderr
    (run,) = _runs(tmp_path, "ansible-playbook")
    assert run[-1] == "deploy.yml" and '{"vm_name": "alpha,configure"}' in run, run


@pytest.mark.parametrize(
    ("words", "playbook", "names"),
    [
        (["configure"], "playbooks/configure.yml", None),
        (["alpha", "configure"], "playbooks/configure.yml", "alpha"),
        (["provision"], "playbooks/provision.yml", None),
        (["alpha,ssh-config"], "playbooks/ssh_config.yml", "alpha"),
    ],
)
def test_deploy_runs_the_stage_when_that_was_meant(tmp_path: Path, words: list[str], playbook: str, names) -> None:
    result = _answered(tmp_path, "s\n", "deploy", *words)
    assert result.returncode == 0, _output(result)
    (run,) = _runs(tmp_path, "ansible-playbook")
    assert run[-1] == playbook, run
    if names:
        assert json.dumps({"vm_name": names}) in run, run
    else:
        assert not [word for word in run if "vm_name" in word], run


def test_check_meant_as_the_stage_is_the_dry_run(tmp_path: Path) -> None:
    result = _answered(tmp_path, "s\n", "deploy", "check")
    assert result.returncode == 0, _output(result)
    assert "s  the stage: just deploy --check" in result.stderr
    (run,) = _runs(tmp_path, "ansible-playbook")
    assert run[-1] == "playbooks/configure.yml" and "--check" in run and "--diff" in run, run


@pytest.mark.parametrize("answer", ["\n", "x\n", ""])
def test_deploy_runs_nothing_unless_the_question_is_answered(tmp_path: Path, answer: str) -> None:
    # Enter, anything else, or the terminal closing: nothing runs, and no VM is created. Ctrl-D at the start of a
    # line is the end of input.
    result = _answered(tmp_path, answer or "\x04", "deploy", "configure")
    assert result.returncode != 0, _output(result)
    assert "Nothing was run." in result.stderr
    assert _runs(tmp_path, "ansible-playbook") == []


def test_two_stage_words_are_vm_names_or_nothing(tmp_path: Path) -> None:
    stage = _answered(tmp_path / "stage", "s\n", "deploy", "configure", "check")
    assert stage.returncode != 0 and "One stage runs at a time, given with --only: nothing was run." in stage.stderr
    assert "  s  " not in stage.stderr and _runs(tmp_path / "stage", "ansible-playbook") == []
    vms = _answered(tmp_path / "vms", "v\n", "deploy", "configure", "check")
    assert vms.returncode == 0, _output(vms)
    (run,) = _runs(tmp_path / "vms", "ansible-playbook")
    assert run[-1] == "deploy.yml" and '{"vm_name": "configure,check"}' in run, run


def test_the_stage_meant_still_meets_the_rules(tmp_path: Path) -> None:
    # As if typed: --start starts nothing under --only configure.
    result = _answered(tmp_path, "s\n", "deploy", "configure", "--start")
    assert result.returncode != 0 and "--start starts a VM the run would leave stopped" in result.stderr
    assert _runs(tmp_path, "ansible-playbook") == []


def test_a_stage_word_beside_a_stage_is_a_vm_name_without_a_question(tmp_path: Path) -> None:
    provision = _playbook(tmp_path / "provision", "deploy", "--only", "provision", "configure")
    assert provision[-1] == "playbooks/provision.yml" and '{"vm_name": "configure"}' in provision
    check = _playbook(tmp_path / "check", "deploy", "--check", "check")
    assert check[-1] == "playbooks/configure.yml" and '{"vm_name": "check"}' in check and "--check" in check


@pytest.mark.parametrize(
    ("words", "names"), [(["test"], "test"), (["alpha", "lint"], "alpha,lint"), (["docs,code"], "docs,code")]
)
def test_deploy_takes_a_vm_named_like_a_recipe(tmp_path: Path, words: list[str], names: str) -> None:
    # deploy takes every word after it as a VM name and just runs no second recipe, so test is a VM.
    run = _playbook(tmp_path, "deploy", *words)
    assert run[-1] == "deploy.yml" and json.dumps({"vm_name": names}) in run, run


def test_check_refused_as_a_name_points_at_the_dry_run_option(tmp_path: Path) -> None:
    output = _refused(tmp_path, "deploy", "check")
    assert "give a stage as just deploy --check," in output and "--only check" not in output


def test_code_opens_exactly_one_vm(tmp_path: Path) -> None:
    run = _playbook(tmp_path, "code", "alpha")
    assert '{"vm_name": "alpha"}' in run and run[-1] == "playbooks/code.yml"
    assert "code opens one VM: just code <name>" in _refused(tmp_path / "none", "code")
    assert "code opens one VM at a time, not [alpha beta]" in _refused(tmp_path / "two", "code", "alpha", "beta")
    assert "code opens one VM at a time, not [alpha list]" in _refused(tmp_path / "list", "code", "alpha", "list")
    assert "code opens one VM at a time" in _refused(tmp_path / "comma", "code", "alpha,beta")


# ---------------------------------------------------------------- deploy's stages, and login's sign-ins ----

DEPLOY_STAGES = {
    "template": "playbooks/template.yml",
    "provision": "playbooks/provision.yml",
    "configure": "playbooks/configure.yml",
    "ssh-config": "playbooks/ssh_config.yml",
}
SIGN_INS = {
    "claude": "playbooks/claude_login.yml",
    "github": "playbooks/github_login.yml",
    "tailscale": "playbooks/tailscale_login.yml",
}
# What a run with no terminal is given (no_tty_args): no page opened here, none of deploy's sign-ins, and no
# per-VM "sign in now?" question, whose empty answer would read as Enter.
OFF = '{"login_desktop":false,"deploy_sign_in":false,"claude_vm_login_terminal":false}'


@pytest.mark.parametrize(("stage", "playbook"), DEPLOY_STAGES.items())
def test_each_stage_of_deploy_runs_its_playbook(tmp_path: Path, stage: str, playbook: str) -> None:
    names = [] if stage == "template" else ["alpha", "beta"]
    run = _playbook(tmp_path, "deploy", "--only", stage, *names)
    assert run[-1] == playbook, run
    assert ('{"vm_name": "alpha,beta"}' in run) == (stage != "template"), run
    # Only the whole deploy runs sign-ins, so only it turns them off without a terminal.
    assert not any("login_desktop" in arg for arg in run), run
    assert "--check" not in run


def test_check_is_a_dry_run_of_configuration(tmp_path: Path) -> None:
    run = _playbook(tmp_path, "deploy", "alpha", "--check")
    assert run[-3:] == ["--check", "--diff", "playbooks/configure.yml"], run
    assert '{"vm_name": "alpha"}' in run


# just deploy alpha runs deploy.yml (test_every_vm_recipe_takes_the_names_after_it_as_one_json_extra_var), with the
# no-terminal switch (test_a_run_with_no_terminal_turns_the_desktop_steps_and_deploy_s_sign_ins_off).


@pytest.mark.parametrize(
    ("args", "title"),
    [
        (["deploy"], "deploy"),
        (["deploy", "alpha", "beta"], "deploy alpha beta"),
        (["deploy", "alpha", "--check"], "deploy --check alpha"),
        (["deploy", "--only", "configure"], "deploy --only configure"),
        (["deploy", "alpha", "--tags", "claude_code,tailscale"], "deploy --tags claude_code,tailscale alpha"),
        (["deploy", "alpha", "--start"], "deploy --start alpha"),
        (["login"], "login"),
        (["login", "alpha", "beta"], "login alpha beta"),
        (["login", "alpha", "--only", "github"], "login --only github alpha"),
        (["destroy"], "destroy"),
        (["destroy", "alpha", "beta"], "destroy alpha beta"),
        (["code", "alpha"], "code alpha"),
        (["code", "alpha", "--project", "demo"], "code --project demo alpha"),
        (["deploy", "alpha", "--project", "demo"], "deploy --project demo alpha"),
        (["code", "alpha", "--session", "0a608ad8-1b2c-4d3e-8f90-123456789abc"], "code alpha"),
    ],
)
def test_each_recipe_drawn_live_is_drawn_under_what_was_run(tmp_path: Path, args: list[str], title: str) -> None:
    # The live output's switch and its title (callback_plugins/agent_warehouse.py), as the playbook sees it.
    seen = tmp_path / "live"
    body = f'printf "%s\\n" "${{AGENT_WAREHOUSE_LIVE-unset}}" > "{seen}"'
    result = _just(*args, settings=_recording(tmp_path, body))
    assert result.returncode == 0, _output(result)
    assert seen.read_text() == f"{title}\n"


def test_an_option_may_come_before_or_after_the_names(tmp_path: Path) -> None:
    after = _playbook(tmp_path / "after", "deploy", "alpha", "--tags", "claude_code")
    before = _playbook(tmp_path / "before", "deploy", "--tags=claude_code", "alpha")
    short = _playbook(tmp_path / "short", "deploy", "-t", "claude_code", "alpha")
    assert after == before == short


@pytest.mark.parametrize(("only", "playbook"), [("", "playbooks/login.yml"), *SIGN_INS.items()])
def test_each_sign_in_runs_its_playbook_and_none_all_three(tmp_path: Path, only: str, playbook: str) -> None:
    run = _playbook(tmp_path, "login", "alpha", "beta", *(["--only", only] if only else []))
    assert run[-1] == playbook, run
    assert '{"vm_name": "alpha,beta"}' in run


@pytest.mark.parametrize(
    ("args", "error"),
    [
        pytest.param(["deploy", "--only", "bogus"], NOT_MATCHED, id="unknown-stage"),
        pytest.param(["deploy", "--only", "check"], NOT_MATCHED, id="check-is-a-flag"),
        pytest.param(["login", "--only", "configure"], NOT_MATCHED, id="another-recipe-s"),
        pytest.param(["deploy", "--type", "configure"], "does not have option `--type`", id="make-s-type"),
        pytest.param(["deploy", "--tags", "a", "--tags", "b"], "cannot be passed more than once", id="twice"),
        pytest.param(["test", "lint"], NOT_MATCHED, id="lint-is-its-own"),
        # status takes its sections from --only, each one it has, and no name starts with -.
        pytest.param(["status", "--only", "x"], NOT_MATCHED, id="status-section"),
        # destroy takes one option, --confirm, and no other.
        pytest.param(["destroy", "--project", "repo"], "does not have option `--project`", id="destroy"),
        pytest.param(["deploy", "alpha", "TAGS=claude_code"], NOT_MATCHED, id="make-s-spelling"),
    ],
)
def test_an_option_is_checked_before_anything_runs(tmp_path: Path, args: list[str], error: str) -> None:
    assert error in _refused(tmp_path, *args)


def test_a_setting_just_does_not_have_is_refused(tmp_path: Path) -> None:
    result = _just("TYPE=configure", "deploy", settings=_recording(tmp_path))
    assert result.returncode != 0 and "variable `TYPE` overridden on the command line but not present" in result.stderr


def test_template_takes_no_names(tmp_path: Path) -> None:
    assert "builds the template, which takes no VM names" in _refused(tmp_path, "deploy", "alpha", "--only", "template")


@pytest.mark.parametrize("stage", ["template", "provision", "ssh-config"])
def test_check_with_a_stage_is_refused(tmp_path: Path, stage: str) -> None:
    assert "--check is a dry run of configuration" in _refused(tmp_path, "deploy", "--check", "--only", stage)


# ---------------------------------------------------------------- --tags ----


def test_tags_beside_names_means_only_configure(tmp_path: Path) -> None:
    run = _playbook(tmp_path, "deploy", "alpha", "--tags", "claude_code,tailscale")
    assert run[-1] == "playbooks/configure.yml", run
    assert run[run.index("--tags") + 1] == "claude_code,tailscale"
    assert "--check" not in run


def test_tags_without_names_is_refused_and_the_fleet_takes_only_configure(tmp_path: Path) -> None:
    # A bare just deploy means the default VM, configuration without names every VM: an API key pushed with
    # just deploy --tags claude_code would otherwise reach them all.
    output = _refused(tmp_path / "refused", "deploy", "--tags", "claude_code")
    assert "--tags on its own configures the VMs named beside it: just deploy <name>... --tags claude_code" in output
    assert "just deploy --only configure --tags claude_code" in output
    fleet = _playbook(tmp_path / "fleet", "deploy", "--only", "configure", "--tags", "claude_code")
    assert not any("vm_name" in arg for arg in fleet) and "claude_code" in fleet


def test_tags_with_check_are_a_dry_run_of_those_roles(tmp_path: Path) -> None:
    run = _playbook(tmp_path, "deploy", "--check", "--tags", "github_projects")
    assert run[-3:] == ["--check", "--diff", "playbooks/configure.yml"], run
    assert run[run.index("--tags") + 1] == "github_projects"


@pytest.mark.parametrize("stage", ["template", "provision", "ssh-config"])
def test_tags_with_a_stage_that_has_none_are_refused(tmp_path: Path, stage: str) -> None:
    output = _refused(tmp_path, "deploy", "--only", stage, "--tags", "common")
    assert f"--tags narrows configuration, which --only {stage} does not run" in output


@pytest.mark.parametrize("tags", ["claude", "common,always", "common,,tailscale", ","])
def test_tags_may_name_only_the_roles(tmp_path: Path, tags: str) -> None:
    output = _refused(tmp_path, "deploy", "alpha", "--tags", tags)
    assert "--tags may name only" in output or "separated by single commas" in output


@pytest.mark.parametrize("tags", ["claude_code;rm -rf x", "$(touch x)", "--skip-tags=common", "Common"])
def test_tags_outside_their_characters_are_refused_by_the_pattern(tmp_path: Path, tags: str) -> None:
    assert NOT_MATCHED in _refused(tmp_path, "deploy", "alpha", f"--tags={tags}")


def test_the_tags_are_configure_s_own() -> None:
    configure = (REPO / "playbooks" / "configure.yml").read_text()
    used = set(re.findall(r"tags: \[(\w+)\]", configure)) - {"always"}
    assert used == set(_evaluate("configure_roles").split())


# ---------------------------------------------------------------- --start ----


@pytest.mark.parametrize(
    ("args", "playbook"), [([], "deploy.yml"), (["--only", "provision"], "playbooks/provision.yml")]
)
def test_start_starts_a_vm_the_run_would_leave_stopped(tmp_path: Path, args: list[str], playbook: str) -> None:
    run = _playbook(tmp_path, "deploy", "gamma", "--start", *args)
    assert run[run.index('{"proxmox_vm_start_existing": true}') - 1] == "-e" and run[-1] == playbook, run


@pytest.mark.parametrize(
    "args",
    [["--only", "configure"], ["--check"], ["--tags", "common"], ["--only", "template"], ["--only", "ssh-config"]],
)
def test_start_with_a_run_that_starts_nothing_is_refused(tmp_path: Path, args: list[str]) -> None:
    names = [] if "template" in args else ["gamma"]
    assert "--start starts a VM the run would leave stopped" in _refused(tmp_path, "deploy", *names, "--start", *args)


# ---------------------------------------------------------------- help ----


def test_just_lists_every_recipe_and_help_names_each_option(tmp_path: Path) -> None:
    listed = _just()
    assert listed.returncode == 0, _output(listed)
    for name in _public():
        assert re.search(rf"(?m)^\s+{re.escape(name)}\b", listed.stdout), name
    assert "Without names, deploy and destroy act on agent-warehouse-default" in listed.stdout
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
    "help": "deploy",
    "code": "alpha",
    "docs": "build",
    "vagrant": "destroy",
    "clean": "logs",
    "settings": "tailscale",
    "host": "nuc",
}


def test_a_word_named_in_the_singular_is_one_word() -> None:
    assert ONE_WORD.keys() == {
        name
        for name, recipe in _public().items()
        for parameter in recipe["parameters"]
        if parameter["kind"] == "star" and not parameter["name"].endswith("S") and parameter["name"] != "EXTRA"
    }


@pytest.mark.parametrize("second", ["same", "logs"])
@pytest.mark.parametrize("recipe", sorted(ONE_WORD))
def test_a_second_word_is_refused_and_never_runs_as_a_recipe(tmp_path: Path, recipe: str, second: str) -> None:
    # logs only reads: had it run as a second recipe, it would say there are none.
    stand_ins = tmp_path / "stand-ins"
    _stand_in(stand_ins, "vagrant")
    _stand_in(tmp_path / "bin", "zensical")
    word = ONE_WORD[recipe]
    result = _just(
        recipe,
        word,
        word if second == "same" else second,
        settings=_recording(tmp_path),
        env={"PATH": f"{stand_ins}:{_env()['PATH']}"},
    )
    output = _output(result)
    assert result.returncode != 0, output
    assert " one " in output or NOT_MATCHED in output, output
    assert "No run logs in" not in output and not (tmp_path / "order").exists(), output


# ---------------------------------------------------------------- run logs ----


def _logged(tmp_path: Path) -> list[str]:
    _stand_in(tmp_path / "bin", "ansible-playbook", 'echo "stub ANSIBLE_LOG_PATH=[$ANSIBLE_LOG_PATH]"')
    return _safe(tmp_path)


def _stub_log_path(output: str) -> str:
    match = re.search(r"stub ANSIBLE_LOG_PATH=\[(.*)\]", output)
    assert match, output
    return match.group(1)


@pytest.mark.parametrize(
    ("args", "name"),
    [
        (["status", "alpha"], "status"),
        (["deploy", "alpha"], "deploy"),
        (["deploy", "alpha", "--only", "configure"], "deploy-configure"),
        (["deploy", "alpha", "--tags", "claude_code"], "deploy-configure"),
        (["deploy", "alpha", "--check"], "deploy-check"),
        (["deploy", "--only", "template"], "deploy-template"),
        (["login", "alpha"], "login"),
        (["login", "alpha", "--only", "github"], "login-github"),
        (["destroy", "alpha"], "destroy"),
        (["code", "alpha"], "code"),
    ],
)
def test_a_recipe_logs_its_run_to_its_own_file(tmp_path: Path, args: list[str], name: str) -> None:
    result = _just(*args, settings=_logged(tmp_path))
    output = _output(result)
    assert result.returncode == 0, output
    path = _stub_log_path(output)
    assert re.fullmatch(rf"{re.escape(str(tmp_path / 'logs'))}/\d{{8}}-\d{{6}}-{re.escape(name)}\.log", path), path
    assert f"Logging this run to {path}" in output
    # Never the VM name: nothing a person typed becomes a file's name.
    assert "alpha" not in Path(path).name
    assert oct((tmp_path / "logs").stat().st_mode & 0o777) == "0o700"


def test_an_empty_log_dir_turns_logging_off(tmp_path: Path) -> None:
    result = _just("status", settings=[*_logged(tmp_path), "LOG_DIR="])
    assert result.returncode == 0, _output(result)
    assert _stub_log_path(_output(result)) == ""
    assert "Logging this run" not in _output(result)


def test_an_ansible_log_path_of_your_own_is_kept(tmp_path: Path) -> None:
    mine = tmp_path / "elsewhere" / "ansible.log"
    result = _just("status", settings=_logged(tmp_path), env={"ANSIBLE_LOG_PATH": str(mine)})
    assert result.returncode == 0, _output(result)
    assert _stub_log_path(_output(result)) == str(mine)


def test_a_log_dir_exported_or_given_is_the_one_used(tmp_path: Path) -> None:
    exported = _just(
        "status",
        settings=[s for s in _logged(tmp_path) if not s.startswith("LOG_DIR=")],
        env={"LOG_DIR": str(tmp_path / "exported")},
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
    result = _just("status", settings=_logged(tmp_path))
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
    result = _just("status", settings=[*_logged(tmp_path), "LOG_RETENTION_DAYS=14;rm"])
    assert result.returncode == 0, _output(result)
    assert "LOG_RETENTION_DAYS must be a number of days" in _output(result)
    assert old.exists()


def test_logs_lists_and_clean_logs_deletes_only_run_logs(tmp_path: Path) -> None:
    logs = tmp_path / "logs"
    assert "No run logs in" in _just("logs", settings=[f"LOG_DIR={logs}"]).stdout
    logs.mkdir()
    run_log, notes = logs / "20261007-203015-deploy.log", logs / "notes.txt"
    run_log.write_text("x")
    notes.write_text("x")
    assert _just("logs", settings=[f"LOG_DIR={logs}"]).stdout.strip() == str(run_log)
    assert _just("logs", env={"LOG_DIR": str(logs)}).stdout.strip() == str(run_log)
    cleaned = _just("clean", "logs", settings=[f"LOG_DIR={logs}"])
    assert cleaned.returncode == 0, _output(cleaned)
    assert "Deleted 1 run log(s)" in cleaned.stdout
    assert not run_log.exists() and notes.exists()


def test_clean_never_touches_the_python_environment() -> None:
    # Never one of yours; this checkout's own only as just clean env, the folder tools/env-run names.
    body = json.dumps(_json()["recipes"]["clean"]["body"])
    assert ".venv" not in body and "PYTHON" not in body and "bin" not in body
    assert 'rm -rf \\"$data\\"' in body and "tools/env-run --data" in body and "*/agent-warehouse/checkouts/?*" in body
    # And the same folder by its name through 1.x, which a checkout not installed again since may still have.
    assert 'rm -rf \\"$legacy\\"' in body and "tools/env-run --legacy-data" in body
    assert "*/claude-on-proxmox/checkouts/?*" in body


# ---------------------------------------------------------------- --project ----


@pytest.mark.parametrize(
    "value", ["discord-music-bot", "ParkBnb", "djangoTest", "omkar_kv", "site.github.io", "x", "a" * 100]
)
def test_code_passes_a_project_as_its_own_json_extra_var(tmp_path: Path, value: str) -> None:
    run = _playbook(tmp_path, "code", "alpha", "--project", value)
    assert run[run.index('{"vm_name": "alpha"}') + 1 : run.index('{"vm_name": "alpha"}') + 3] == [
        "-e",
        f'{{"vm_project": "{value}"}}',
    ], run


def test_code_without_its_options_passes_none_of_their_vars(tmp_path: Path) -> None:
    # Without --editor, the editor setting is the inventory's alone.
    run = _playbook(tmp_path, "code", "alpha")
    assert not [arg for arg in run if any(var in arg for var in ("vm_project", "vm_session", "vm_editor"))], run


@pytest.mark.parametrize(
    ("value", "error"),
    [
        pytest.param("../etc", NOT_MATCHED, id="parent-path"),
        pytest.param("org/repo", NOT_MATCHED, id="slash"),
        pytest.param("/etc", NOT_MATCHED, id="absolute"),
        pytest.param(".", "--project names one project folder, not [.]", id="dot"),
        pytest.param("..", "--project names one project folder, not [..]", id="dot-dot"),
        pytest.param("a b", NOT_MATCHED, id="space"),
        pytest.param('a"b', NOT_MATCHED, id="double-quote"),
        pytest.param("a,b", NOT_MATCHED, id="comma"),
        pytest.param("repo\nother", NOT_MATCHED, id="newline"),
        pytest.param("répo", NOT_MATCHED, id="non-ascii"),
        pytest.param("a" * 101, NOT_MATCHED, id="too-long"),
    ],
)
def test_code_refuses_a_bad_project_before_the_playbook(tmp_path: Path, value: str, error: str) -> None:
    assert error in _refused(tmp_path, "code", "alpha", "--project", value)


# ------------------------------------------------------------- deploy --project ----


def test_deploy_passes_a_project_as_its_own_json_extra_var(tmp_path: Path) -> None:
    # The window's folder, as just code --project's: deploy.yml hands it to code.yml.
    run = _playbook(tmp_path, "deploy", "alpha", "--project", "discord-music-bot")
    assert run[-1] == "deploy.yml", run
    assert run[run.index('{"vm_name": "alpha"}') + 1 : run.index('{"vm_name": "alpha"}') + 3] == [
        "-e",
        '{"vm_project": "discord-music-bot"}',
    ], run
    # A bare deploy is one VM, the default one.
    bare = _playbook(tmp_path / "bare", "deploy", "--project", "x")
    assert '{"vm_project": "x"}' in bare and bare[-1] == "deploy.yml", bare
    assert not [arg for arg in _playbook(tmp_path / "none", "deploy", "alpha") if "vm_project" in arg]


@pytest.mark.parametrize(
    ("args", "error"),
    [
        pytest.param(["alpha,beta"], "a deploy for several VMs opens none", id="several"),
        pytest.param(["alpha", "beta"], "a deploy for several VMs opens none", id="several-words"),
        pytest.param(["alpha", "--only", "configure"], "not beside --only, --check or --tags", id="only"),
        pytest.param(["--only", "provision"], "not beside --only, --check or --tags", id="only-provision"),
        pytest.param(["alpha", "--check"], "not beside --only, --check or --tags", id="check"),
        pytest.param(["alpha", "--tags", "claude_code"], "not beside --only, --check or --tags", id="tags"),
    ],
)
def test_deploy_refuses_a_project_where_no_window_opens(tmp_path: Path, args: list[str], error: str) -> None:
    assert error in _refused(tmp_path, "deploy", *args, "--project", "repo")


@pytest.mark.parametrize("value", ["../etc", "org/repo", "a b", "a" * 101])
def test_deploy_refuses_a_bad_project_before_the_playbook(tmp_path: Path, value: str) -> None:
    assert NOT_MATCHED in _refused(tmp_path, "deploy", "alpha", "--project", value)


def test_deploy_refuses_a_dot_project_as_code_does(tmp_path: Path) -> None:
    assert "--project names one project folder, not [..]" in _refused(tmp_path, "deploy", "alpha", "--project", "..")


# ------------------------------------------------------- the repository just was started in ----


def _started_in(tmp_path: Path, start: str, *args: str) -> list[str]:
    """The arguments of the one ansible-playbook run of a recipe given STARTED_IN."""
    result = _just(*args, settings=[*_recording(tmp_path), f"STARTED_IN={start}"])
    assert result.returncode == 0, _output(result)
    runs = _runs(tmp_path, "ansible-playbook")
    assert len(runs) == 1, runs
    return runs[0]


def _source(run: list[str]) -> dict | None:
    found = [json.loads(arg) for arg in run if arg.startswith('{"vm_repo_from"')]
    assert len(found) <= 1, run
    return found[0] if found else None


@pytest.mark.parametrize("recipe", ["code", "deploy"])
def test_with_project_the_folder_just_was_started_in_goes_to_the_playbook_as_json(tmp_path: Path, recipe: str) -> None:
    # Where a folder's name is free text, the environment's Python makes the JSON.
    other = tmp_path / 'a repo\'s "folder" $(id)'
    other.mkdir()
    subprocess.run(["git", "init", "-q", str(other)], check=True, env=_git_env())
    run = _started_in(tmp_path / "other", str(other), recipe, "alpha", "--project", "demo")
    assert _source(run) == {"vm_repo_from": str(other.resolve()), "vm_repo_elsewhere": True}, run
    # From this checkout: the same, and not elsewhere, so a mismatch is not said.
    run = _started_in(tmp_path / "this", str(REPO), recipe, "alpha", "--project", "demo")
    assert _source(run) == {"vm_repo_from": str(REPO.resolve()), "vm_repo_elsewhere": False}, run
    # A folder in no repository is no source, nor is a run without --project.
    plain = tmp_path / "plain"
    plain.mkdir()
    assert _source(_started_in(tmp_path / "plain-run", str(plain), recipe, "alpha", "--project", "demo")) is None
    assert _source(_started_in(tmp_path / "no-project", str(other), recipe, "alpha")) is None


def test_with_session_alone_code_hands_over_the_folder_just_was_started_in(tmp_path: Path) -> None:
    # --session's checkout is the project: the sync carries the session's repository from its own folder, as with
    # --project, so the session's work need not be pushed.
    other = tmp_path / "demo"
    other.mkdir()
    subprocess.run(["git", "init", "-q", str(other)], check=True, env=_git_env())
    session = "0a608ad8-1b2c-4d3e-8f90-123456789abc"
    run = _started_in(tmp_path / "run", str(other), "code", "alpha", "--session", session)
    assert _source(run) == {"vm_repo_from": str(other.resolve()), "vm_repo_elsewhere": True}, run


@pytest.mark.parametrize("recipe", ["code", "deploy"])
@pytest.mark.parametrize("brace", ["{{ 6 * 7 }}", "{% if 1 %}", "{# x #}"])
def test_a_start_folder_that_opens_a_template_is_refused_before_the_playbook(
    tmp_path: Path, recipe: str, brace: str
) -> None:
    # Ansible renders an extra var's text as a template: a folder so named would run what it says, a lookup's command
    # among it, with the vault's password at hand.
    folder = tmp_path / f"code/{brace}/app"
    folder.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(folder)], check=True, env=_git_env())
    output = _refused(tmp_path, recipe, "alpha", "--project", "demo", settings=[f"STARTED_IN={folder}"])
    assert "whose path holds {{, {% or {#, which Ansible would run as a template" in output, output


def test_no_source_unless_a_run_names_one(tmp_path: Path) -> None:
    # Every test's run is given STARTED_IN= (_just), so none hands the developer's checkout over.
    assert _source(_playbook(tmp_path, "code", "alpha", "--project", "demo")) is None


def test_a_relative_started_in_is_this_checkout_s(tmp_path: Path) -> None:
    run = _started_in(tmp_path, "roles", "code", "alpha", "--project", "demo")
    assert _source(run) == {"vm_repo_from": str((REPO / "roles").resolve()), "vm_repo_elsewhere": False}, run


# ----------------------------------------------------------------- --editor ----


def test_code_passes_an_editor_as_its_own_json_extra_var(tmp_path: Path) -> None:
    # For this run only: the editor setting is the inventory's, and --editor takes its place as vm_editor.
    run = _playbook(tmp_path, "code", "alpha", "--editor", "vscode")
    assert run[run.index('{"vm_name": "alpha"}') + 1 : run.index('{"vm_name": "alpha"}') + 3] == [
        "-e",
        '{"vm_editor": "vscode"}',
    ], run
    (tmp_path / "zed").mkdir()
    assert '{"vm_editor": "zed"}' in _playbook(tmp_path / "zed", "code", "alpha", "--editor", "zed")


@pytest.mark.parametrize("value", ["emacs", "VSCode", "vscode,zed", '"}', "$(x)", "-e"])
def test_code_refuses_an_editor_it_cannot_open_before_the_playbook(tmp_path: Path, value: str) -> None:
    assert NOT_MATCHED in _refused(tmp_path, "code", "alpha", "--editor", value)


# ---------------------------------------------------------------- --session ----

# One Claude Code session ID, lowercase hex in groups of 8-4-4-4-12, as Claude
# Code names a transcript. Only just code takes it.
SESSION_ID = "0a608ad8-1b2c-4d3e-8f90-123456789abc"
SESSION_ERROR = "--session is a Claude Code session ID"


def test_code_passes_a_session_as_its_own_json_extra_var(tmp_path: Path) -> None:
    run = _playbook(tmp_path, "code", "alpha", "--project", "repo", "--session", SESSION_ID)
    assert run[run.index('{"vm_name": "alpha"}') + 1 : run.index('{"vm_name": "alpha"}') + 5] == [
        "-e",
        '{"vm_project": "repo"}',
        "-e",
        f'{{"vm_session": "{SESSION_ID}"}}',
    ], run


BAD_SESSIONS = [
    pytest.param(SESSION_ID.upper(), id="uppercase"),
    pytest.param(SESSION_ID + "0", id="too-long"),
    pytest.param(SESSION_ID[:-1], id="too-short"),
    pytest.param(SESSION_ID.replace("-", ""), id="no-dashes"),
    pytest.param("../" + SESSION_ID, id="path"),
    pytest.param(SESSION_ID + "' -e 'x=1", id="quote"),
    pytest.param(SESSION_ID + '"}', id="json"),
    pytest.param("$(x)", id="command-substitution"),
    pytest.param(SESSION_ID + "\nother", id="newline"),
    pytest.param("-" * 36, id="dashes"),
]


@pytest.mark.parametrize("value", BAD_SESSIONS)
def test_code_refuses_a_bad_session_before_the_playbook(tmp_path: Path, value: str) -> None:
    assert NOT_MATCHED in _refused(tmp_path, "code", "alpha", "--session", value)


@pytest.mark.parametrize("value", BAD_SESSIONS)
def test_the_session_check_holds_the_json_whatever_reaches_it(value: str) -> None:
    # The script's own check, behind the pattern: tools/check session.
    result = subprocess.run(
        [str(REPO / "tools" / "check"), "session", value], capture_output=True, text=True, check=False
    )
    assert result.returncode != 0 and SESSION_ERROR in result.stderr, value


@pytest.mark.parametrize("value", [SESSION_ID, ""])
def test_the_session_check_takes_a_session_id_or_none(value: str) -> None:
    assert subprocess.run([str(REPO / "tools" / "check"), "session", value], check=False).returncode == 0


@pytest.mark.parametrize(
    ("recipe", "option", "value"),
    [
        pytest.param(recipe, option, value, id=f"{recipe}-{option[2:]}")
        for recipe in ("deploy", "login", "status", "destroy")
        for option, value in (("--project", "repo"), ("--session", SESSION_ID), ("--editor", "vscode"))
        # deploy's window opens one project too (test_deploy_passes_a_project_as_its_own_json_extra_var).
        if (recipe, option) != ("deploy", "--project")
    ],
)
def test_only_code_takes_its_options(tmp_path: Path, recipe: str, option: str, value: str) -> None:
    output = _refused(tmp_path, recipe, "alpha", option, value)
    assert f"does not have option `{option}`" in output or NOT_MATCHED in output


# ---------------------------------------------------------------- a terminal, or none ----

SIGNING_IN = [["deploy", "alpha"], ["login", "alpha"], *(["login", "alpha", "--only", only] for only in SIGN_INS)]


@pytest.mark.parametrize("args", SIGNING_IN)
def test_a_run_with_no_terminal_turns_the_desktop_steps_and_deploy_s_sign_ins_off(tmp_path: Path, args) -> None:
    run = _playbook(tmp_path, *args)
    assert run[run.index(OFF) - 1] == "-e", run


def test_destroy_confirm_answers_the_question_for_exactly_the_vms_named(tmp_path: Path) -> None:
    # The names as a set, hyphenated as the names given are: the MCP server passes them once the person confirmed.
    run = _playbook(tmp_path, "destroy", "--confirm=beta,my_vm", "my_vm", "beta")
    assert run[run.index('{"confirm_destroy": "yes"}') - 1] == "-e", run
    for n, args in enumerate(
        (
            ["--confirm=alpha", "alpha", "beta"],
            ["--confirm=alpha"],
            ["--confirm=gamma", "alpha"],
            ["--confirm=alpha,beta", "alpha"],
        )
    ):
        result = _just("destroy", *args, settings=_recording(tmp_path / f"refused{n}"))
        assert result.returncode != 0 and "--confirm" in result.stderr, (args, _output(result))
        assert _runs(tmp_path / f"refused{n}", "ansible-playbook") == []
    # Without it, the question is the playbook's, as before.
    run = _playbook(tmp_path / "asked", "destroy", "alpha")
    assert not any("confirm_destroy" in arg for arg in run), run


@pytest.mark.parametrize("args", SIGNING_IN)
def test_attended_with_no_terminal_opens_the_pages_and_signs_in_but_asks_nothing(tmp_path: Path, args) -> None:
    # ATTENDED=1, as the MCP server gives an interactive session's run: someone is at the screen, with no terminal.
    result = _just(*args, settings=[*_recording(tmp_path), "ATTENDED=1"])
    assert result.returncode == 0, _output(result)
    run = _runs(tmp_path, "ansible-playbook")[0]
    assert OFF not in run and run[run.index('{"claude_vm_login_terminal":false}') - 1] == "-e", run
    # From the command line only: an exported ATTENDED, a name other tools may use, changes nothing.
    run = _playbook(tmp_path / "exported", *args, env={"ATTENDED": "1"})
    assert run[run.index(OFF) - 1] == "-e", run


@pytest.mark.parametrize("args", SIGNING_IN)
def test_a_run_at_a_terminal_leaves_the_desktop_steps_on(tmp_path: Path, args) -> None:
    with _terminal_stdin() as stdin:
        run = _playbook(tmp_path, *args, stdin=stdin)
    assert OFF not in run, run


def _interrupted(started: Path, *command: str) -> tuple[int, str]:
    """Run just at a pseudo-terminal of its own, Ctrl-C its process group once started exists, and return its
    exit code and output."""
    primary, secondary = pty.openpty()
    try:
        # No run lock (_just), but for a justfile of the test's own, which has no such setting.
        lock = [] if command and command[0].startswith("--") else ["RUN_LOCK="]
        process = subprocess.Popen(
            [JUST, *lock, *command],
            cwd=REPO,
            env=_env(),
            stdin=secondary,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
            # SIGINT not ignored, whatever started the suite.
            preexec_fn=_default_signals,  # only signal calls, safe beside xdist's thread
        )
        deadline = time.monotonic() + 30
        while not started.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        os.killpg(process.pid, signal.SIGINT)
        output, _ = process.communicate(timeout=30)
    finally:
        os.close(primary)
        os.close(secondary)
    return process.returncode, output


@pytest.mark.parametrize("continues", [True, False])
def test_ctrl_c_that_the_playbook_survives_ends_the_run_well(tmp_path: Path, continues: bool) -> None:
    # Ansible's pause, Ctrl-C then C: the playbook catches the signal and finishes. just waits for it and, with
    # [continue], exits as it does; the script's bash survives the signal too, which Ubuntu's dash would not. The
    # playbook lives a second past the signal, as a pause does: one that ended with it, within a millisecond, could
    # be gone before just's signal thread read the signal, which then found no child running and exited 130.
    started = tmp_path / "started"
    body = f'trap "echo caught" INT; ( trap "" INT; touch "{started}"; exec sleep 1 ); echo finished'
    settings = _recording(tmp_path, playbook_body=body if continues else f'touch "{started}"; sleep 3; exit 1')
    returncode, output = _interrupted(started, *settings, "deploy", "alpha")
    if continues:
        assert returncode == 0, output
        assert "caught" in output and "finished" in output
    else:
        assert returncode != 0, output


def test_without_continue_just_ends_a_run_the_playbook_survived(tmp_path: Path) -> None:
    # The control for the test above: [continue] is what makes it pass. Without it just exits 130 for the
    # Ctrl-C though the playbook caught it and finished, as Ansible's pause, Ctrl-C then C, does. Should a
    # newer just stop doing so, this fails, and [continue] can go. The child ignores the signal and lives a second
    # on: a child that ended with it, within a millisecond, raced just's own reading of the signal, which a
    # loaded machine lost, and just exited 0.
    started = tmp_path / "started"
    (tmp_path / "justfile").write_text(
        "set script-interpreter := ['bash', '-eu']\n"
        "\n"
        "[script]\n"
        "run:\n"
        '    exec bash -c \'trap "echo caught" INT; '
        f'( trap "" INT; touch "{started}"; exec sleep 1 ); echo finished\'\n'
    )
    returncode, output = _interrupted(started, "--justfile", str(tmp_path / "justfile"), "run")
    assert "caught" in output and "finished" in output, output
    assert returncode == 130, output


# ---------------------------------------------------------------- vault ----


@pytest.mark.parametrize(
    ("content", "action"), [("vault_proxmox_api_token_secret: x\n", "encrypt"), (VAULT_HEADER, "edit")]
)
def test_vault_encrypts_a_plaintext_vault_and_edits_an_encrypted_one(tmp_path: Path, content: str, action: str) -> None:
    _stand_in(tmp_path / "bin", "ansible-vault")
    vault = _vault(tmp_path, content)
    result = _just(
        "vault", settings=[f"BIN={tmp_path / 'bin'}", f"VAULT_FILE={vault}", f"VAULT_PASS={tmp_path / 'none'}"]
    )
    assert result.returncode == 0, _output(result)
    assert _runs(tmp_path, "ansible-vault") == [[action, str(vault)]]


def test_vault_opens_with_vault_pass_where_there_is_one(tmp_path: Path) -> None:
    _stand_in(tmp_path / "bin", "ansible-vault")
    (tmp_path / ".vault_pass").write_text("x\n")
    vault = _vault(tmp_path)
    result = _just(
        "vault", settings=[f"BIN={tmp_path / 'bin'}", f"VAULT_FILE={vault}", f"VAULT_PASS={tmp_path / '.vault_pass'}"]
    )
    assert result.returncode == 0, _output(result)
    assert _runs(tmp_path, "ansible-vault") == [
        ["edit", "--vault-password-file", str(tmp_path / ".vault_pass"), str(vault)]
    ]


def test_vault_names_just_init_when_the_vault_is_missing(tmp_path: Path) -> None:
    result = _just("vault", settings=[f"BIN={tmp_path}", f"VAULT_FILE={tmp_path / 'none.yml'}"])
    assert result.returncode != 0
    assert "missing. Run: just init" in _output(result)


# ---------------------------------------------------------------- install ----
# The locked packages into a virtualenv of the user's, or the checkout's own made with uv when none is brought,
# then the collections into the checkout's own folder; --lock the lock alone.
ENVIRONMENT = sysconfig.get_path("scripts")


def _uv(tmp_path: Path) -> Path:
    """A uv that records its arguments and the environment it was given to sync."""
    _stand_in(
        tmp_path / "uv-bin",
        "uv",
        f'echo "UV_PROJECT_ENVIRONMENT=$UV_PROJECT_ENVIRONMENT" >> "{tmp_path / "uv-env"}"\n'
        f'echo "UV_PYTHON_DOWNLOADS=${{UV_PYTHON_DOWNLOADS:-}}" >> "{tmp_path / "uv-env"}"',
    )
    return tmp_path / "uv-bin" / "uv"


# The offline check first, then the install: an ansible-galaxy that finds a collection not at its pin offline.
NOT_THE_PINS = 'case "$*" in *--offline*) exit 1 ;; esac'
OFFLINE_CHECK = ["collection", "install", "-r", "requirements.yml", "--offline"]


def test_install_syncs_the_lock_into_python_s_own_environment(tmp_path: Path) -> None:
    uv = _uv(tmp_path)
    _stand_in(tmp_path / "bin", "ansible-galaxy", NOT_THE_PINS)
    result = _just("install", settings=[f"PYTHON={sys.executable}", f"UV={uv}", f"BIN={tmp_path / 'bin'}"])
    assert result.returncode == 0, _output(result)
    # --inexact: the environment is the user's, and nothing in it the lock does not list is removed; and uv
    # downloads no Python for it.
    assert _runs(tmp_path, "uv")[0][:5] == ["sync", "--locked", "--inexact", "--python", sys.executable]
    assert (tmp_path / "uv-env").read_text().splitlines() == [
        f"UV_PROJECT_ENVIRONMENT={sys.prefix}",
        "UV_PYTHON_DOWNLOADS=never",
    ]
    # The collections into this checkout's own folder for them, whichever environment, with ansible-galaxy's response
    # cache off: it turns one failed request to Galaxy into a failed install (test_galaxy_install.py).
    collections = _env_run("--collections", python=sys.executable).stdout.strip()
    assert _runs(tmp_path, "ansible-galaxy") == [
        OFFLINE_CHECK,
        ["collection", "install", "-r", "requirements.yml", "-p", collections, "--no-cache"],
    ]


def test_install_has_uv_write_the_bytecode_and_fails_naming_a_module_of_lib_that_does_not_compile(
    tmp_path: Path,
) -> None:
    # X69's finding 2 (card H45): no read after an install compiles. In a checkout of the test's own whose
    # lib/claude_vm holds a module that does not compile, uv is given UV_COMPILE_BYTECODE, and the install then fails on
    # that module, named in tools/bytecode.py's one line, before the collections.
    checkout = tmp_path / "checkout"
    (checkout / "tools").mkdir(parents=True)
    shutil.copy2(JUSTFILE, checkout / "justfile")
    for tool in ("check", "env-run", "stale_scripts.py", "bytecode.py"):
        shutil.copy2(REPO / "tools" / tool, checkout / "tools" / tool)
    shutil.copy2(REPO / "uv.lock", checkout / "uv.lock")
    broken = checkout / "lib" / "claude_vm" / "broken.py"
    broken.parent.mkdir(parents=True)
    broken.write_text("def broken(:\n")
    seen = tmp_path / "uv-env"
    uv = _stand_in(tmp_path / "uv-bin", "uv", f'echo "UV_COMPILE_BYTECODE=${{UV_COMPILE_BYTECODE:-}}" > "{seen}"')
    galaxy = _stand_in(tmp_path / "bin", "ansible-galaxy", NOT_THE_PINS)
    settings = [f"PYTHON={sys.executable}", f"UV={uv.parent / 'uv-bin' / 'uv'}", f"BIN={tmp_path / 'bin'}"]
    result = _just(f"--justfile={checkout / 'justfile'}", "install", settings=settings, cwd=checkout)
    assert result.returncode == 1, _output(result)
    with pytest.raises(SyntaxError) as raised:
        compile(broken.read_bytes(), str(broken), "exec", dont_inherit=True)
    said = f"error: lib/claude_vm/broken.py does not compile: SyntaxError: {raised.value}"
    assert result.stderr.splitlines()[-1] == said, _output(result)
    assert seen.read_text() == "UV_COMPILE_BYTECODE=1\n" and not galaxy.exists()


def test_install_has_uv_write_the_bytecode_of_the_checkout_s_own_environment_too(tmp_path: Path) -> None:
    # The recipe's other sync, on the road with no virtualenv (card H45, review 286): the stand-in uv keeps the variable
    # and fails, which ends the recipe there.
    seen = tmp_path / "uv-env"
    body = f'echo "UV_COMPILE_BYTECODE=${{UV_COMPILE_BYTECODE:-}}" > "{seen}"'
    _stand_in(tmp_path / "uv-bin", "uv", body, rc=2)
    result = _just("install", settings=[f"UV={tmp_path / 'uv-bin' / 'uv'}"], env=_no_virtualenv(tmp_path))
    assert result.returncode != 0, _output(result)
    assert "--managed-python" in (tmp_path / "uv.args").read_text().split()
    assert seen.read_text() == "UV_COMPILE_BYTECODE=1\n"


def test_install_says_collections_already_at_their_pins_without_ansible_galaxy_s_advice(tmp_path: Path) -> None:
    # ansible-galaxy's "Nothing to do" for them advises its own --force, which just install refuses as an option it
    # does not have: the offline check says so instead, and ansible-galaxy never installs.
    advice = 'case "$*" in *--offline*) ;; *) echo "consider using --force" ;; esac'
    _stand_in(tmp_path / "bin", "ansible-galaxy", advice)
    result = _just("install", settings=[f"PYTHON={sys.executable}", f"UV={_uv(tmp_path)}", f"BIN={tmp_path / 'bin'}"])
    assert result.returncode == 0, _output(result)
    assert "The Galaxy collections are already the ones requirements.yml pins: nothing to install." in result.stdout
    assert "--force" not in _output(result)
    assert _runs(tmp_path, "ansible-galaxy") == [OFFLINE_CHECK]


def test_install_lock_only_writes_the_lock(tmp_path: Path) -> None:
    # Not even an environment: uv from PATH writes the lock.
    uv = _uv(tmp_path)
    result = _just("install", "--lock", settings=["PYTHON=/nonexistent", f"UV={uv}"])
    assert result.returncode == 0, _output(result)
    assert _runs(tmp_path, "uv") == [["lock"]]


def _not_a_virtualenv(tmp_path: Path) -> Path:
    python = tmp_path / "python3"
    python.write_text("#!/bin/sh\nexit 1\n")
    python.chmod(0o755)
    return python


def test_install_refuses_a_python_that_is_no_virtualenv(tmp_path: Path) -> None:
    python = _not_a_virtualenv(tmp_path)
    uv = _uv(tmp_path)
    result = _just("install", settings=[f"PYTHON={python}", f"UV={uv}"])
    assert result.returncode != 0
    assert f"error: [{python}] is not the Python of a virtualenv" in _output(result)
    assert _runs(tmp_path, "uv") == []


def test_install_refuses_the_base_python_of_the_tests_virtualenv() -> None:
    base = Path(sys.base_prefix) / "bin" / "python3"
    if sys.prefix == sys.base_prefix or not base.exists():
        pytest.skip("the tests do not run in a virtualenv with a base python3 beside it")
    refused = _just("install", settings=[f"PYTHON={base}", "UV=false"])
    assert refused.returncode != 0
    assert "is not the Python of a virtualenv" in _output(refused)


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


@pytest.mark.parametrize("version", BELOW)
@pytest.mark.parametrize("given", ["PYTHON", "python3"])
def test_install_refuses_a_virtualenv_below_the_floor_before_uv_starts(tmp_path: Path, version, given) -> None:
    # Named by PYTHON, or python3 as this directory's shell finds it when that is a virtualenv: said by what it was
    # given as, in one sentence, and nothing synced or installed.
    python = _python_reporting(tmp_path, version, "python" if given == "PYTHON" else "python3")
    _stand_in(tmp_path / "bin", "ansible-galaxy", NOT_THE_PINS)
    settings = [f"UV={_uv(tmp_path)}", f"BIN={tmp_path / 'bin'}"]
    if given == "PYTHON":
        result = _just("install", settings=[f"PYTHON={python}", *settings])
    else:
        first = {"PATH": f"{python.parent}{os.pathsep}{_env()['PATH']}"}
        result = _just("install", settings=["PYTHON=", *settings], env=first)
    assert result.returncode == 1, _output(result)
    named = python if given == "PYTHON" else "python3"
    assert result.stderr.splitlines()[-1] == BELOW_THE_FLOOR.format(named=named, version=version), _output(result)
    assert "Installing" not in result.stdout
    assert _runs(tmp_path, "uv") == [] and _runs(tmp_path, "ansible-galaxy") == []


@pytest.mark.parametrize("version", AT_OR_ABOVE)
def test_install_takes_a_virtualenv_at_or_above_the_floor(tmp_path: Path, version: str) -> None:
    python = _python_reporting(tmp_path, version)
    _stand_in(tmp_path / "bin", "ansible-galaxy", NOT_THE_PINS)
    result = _just("install", settings=[f"PYTHON={python}", f"UV={_uv(tmp_path)}", f"BIN={tmp_path / 'bin'}"])
    assert result.returncode == 0, _output(result)
    assert "needs Python" not in _output(result)
    # The Python it named, as that Python says it is: the tests' own, behind the stand-in.
    assert _runs(tmp_path, "uv")[0][:5] == ["sync", "--locked", "--inexact", "--python", sys.executable]


@pytest.mark.parametrize(
    "args",
    [["status"], ["lint", "yaml"], ["docs"], ["vault"], ["test", "unit"], ["code", "alpha"], ["settings", "tailscale"]],
)
def test_every_recipe_that_runs_a_tool_refuses_a_python_that_is_no_virtualenv(tmp_path: Path, args) -> None:
    # Its scripts directory would be /usr/local/bin or the like, where a system-wide Ansible lives.
    python = _not_a_virtualenv(tmp_path)
    result = _just(
        *args,
        settings=[
            f"PYTHON={python}",
            f"VAULT_FILE={_vault(tmp_path)}",
            _settings_files(tmp_path),
            f"LOG_DIR={tmp_path / 'logs'}",
        ],
    )
    assert result.returncode != 0
    assert f"error: [{python}] is not the Python of a virtualenv, and this project runs its tools only from" in _output(
        result
    )


def test_recipes_run_the_tools_of_python_s_environment(tmp_path: Path) -> None:
    # A Python whose environment's scripts are stand-ins: what env-run --bin asks it is where the tools come from.
    _stand_in(tmp_path / "env" / "bin", "ansible-playbook")
    _stand_in(tmp_path / "env" / "bin", "ansible-galaxy")
    (tmp_path / "env" / "bin" / "python").symlink_to(sys.executable)
    python = tmp_path / "python3"
    python.write_text(f'#!/bin/sh\necho "{tmp_path / "env" / "bin"}"\n')
    python.chmod(0o755)
    result = _just(
        "login",
        settings=[
            f"PYTHON={python}",
            f"VAULT_FILE={_vault(tmp_path)}",
            _settings_files(tmp_path),
            f"LOG_DIR={tmp_path / 'logs'}",
        ],
    )
    assert result.returncode == 0, _output(result)
    assert _runs(tmp_path / "env", "ansible-playbook")[0][-1] == "playbooks/login.yml"


def test_a_bin_in_the_environment_is_not_the_tools(tmp_path: Path) -> None:
    _stand_in(tmp_path / "bin", "ansible-playbook")
    _stand_in(tmp_path / "bin", "ansible-galaxy")
    python = _not_a_virtualenv(tmp_path)
    result = _just(
        "status",
        settings=[f"PYTHON={python}", f"VAULT_FILE={_vault(tmp_path)}", _settings_files(tmp_path)],
        env={"BIN": str(tmp_path / "bin")},
    )
    assert result.returncode != 0 and _runs(tmp_path, "ansible-playbook") == []


def test_help_and_a_refusal_start_no_python(tmp_path: Path) -> None:
    ran = tmp_path / "ran"
    python = tmp_path / "python3"
    python.write_text(f'#!/bin/sh\ntouch "{ran}"\n')
    python.chmod(0o755)
    assert _just(settings=[f"PYTHON={python}"]).returncode == 0
    assert _just("help", "deploy", settings=[f"PYTHON={python}"]).returncode == 0
    assert _just("deploy", "--only", "bogus", settings=[f"PYTHON={python}"]).returncode != 0
    assert _just("deploy", "--tags", "claude_code", settings=[f"PYTHON={python}"]).returncode != 0
    assert _just("deploy", "configure", settings=[f"PYTHON={python}"]).returncode != 0
    assert _just("settings", "--all", "tailscale", settings=[f"PYTHON={python}"]).returncode != 0
    assert not ran.exists()


# uv writes the path an environment was synced by into the first line of each
# command it installs, and make venv synced through the checkout's .venv link,
# so every command named the link and broke when it went; a sync that installs
# nothing rewrites none. just install reinstalls each locked package with such a
# command (tools/stale_scripts.py), and only those: pip's own, from making the
# environment, would be reinstalled on every run and never change.
STALE_SCRIPTS = REPO / "tools" / "stale_scripts.py"


def _stale_scripts():
    return load_module(STALE_SCRIPTS, register=False)


def _installed(site: Path, scripts: Path, package: str, commands: dict[str, str]) -> None:
    """A package as an installer leaves it: its dist-info in site, and its commands in scripts, each starting with
    the first line given, listed in its RECORD."""
    info = site / f"{package}-1.0.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {package}\nVersion: 1.0\n")
    scripts.mkdir(parents=True, exist_ok=True)
    record = [f"{info.name}/METADATA,,", f"{info.name}/RECORD,,"]
    for name, first in commands.items():
        (scripts / name).write_text(f"{first}\nimport sys\n")
        record.append(f"{os.path.relpath(scripts / name, site)},,")
    (info / "RECORD").write_text("\n".join(record) + "\n")


def _sh(python: str) -> str:
    """The first lines uv gives a command whose Python's path is too long for one, or has a space in it."""
    return "#!/bin/sh\n'''exec' " + python + ' "$0" "$@"\n' + "' '''"


def test_stale_scripts_names_the_locked_packages_whose_commands_start_another_python(tmp_path: Path) -> None:
    env = tmp_path / "env"
    scripts, site = env / "bin", env / "lib" / "site-packages"
    # The checkout's old .venv: a link to the environment, so its Python is the same one.
    link = tmp_path / "checkout" / ".venv"
    link.parent.mkdir()
    link.symlink_to(env)
    scripts.mkdir(parents=True)
    (scripts / "python").write_text("")
    assert (link / "bin" / "python").resolve() == (scripts / "python").resolve()
    far = tmp_path / ("long" * 30) / "bin" / "python"

    _installed(site, scripts, "by-the-link", {"by-the-link": f"#!{link}/bin/python"})
    _installed(site, scripts, "too-long", {"too-long": _sh(f"'{far}'")})
    _installed(site, scripts, "current", {"current": f"#!{scripts}/python", "current-sh": _sh(f"'{scripts}/python'")})
    _installed(site, scripts, "by-env", {"by-env": "#!/usr/bin/env python3"})
    # uv's relocatable form: the Python beside the command, wherever the environment is.
    beside = '"$(dirname -- "$(realpath -- "$0")")"/' + "'python'"
    _installed(site, scripts, "relocatable", {"relocatable": _sh(beside)})
    _installed(site, scripts, "unlocked", {"unlocked": f"#!{link}/bin/python"})
    locked = {"by-the-link", "too-long", "current", "by-env", "relocatable"}

    assert _stale_scripts().stale(scripts, [str(site)], locked) == {
        "by-the-link": [("by-the-link", f"{link}/bin/python")],
        "too-long": [("too-long", str(far))],
    }


def test_stale_scripts_looks_at_what_uv_lock_pins_by_uv_s_spelling() -> None:
    module = _stale_scripts()
    names = module.locked(REPO / "uv.lock")
    assert {"ansible-core", "pytest", "markdown", "ruamel-yaml"} <= names
    assert "pip" not in names
    assert [module.normalized(name) for name in ("Markdown", "ruamel.yaml", "charset_normalizer")] == [
        "markdown",
        "ruamel-yaml",
        "charset-normalizer",
    ]


LOCK_GROUPS = """
[[package]]
name = "project"
version = "0"
source = {{ virtual = "." }}
{default}
dependencies = [{{ name = "a" }}]

[package.dev-dependencies]
dev = [{{ name = "b", extra = ["x"] }}]
other = [{{ name = "c" }}]

[[package]]
name = "a"
dependencies = [{{ name = "d" }}]

[[package]]
name = "b"

[package.optional-dependencies]
x = [{{ name = "e" }}]

[[package]]
name = "c"

[[package]]
name = "d"

[[package]]
name = "e"
"""


def test_stale_scripts_looks_only_at_what_the_sync_installs(tmp_path: Path) -> None:
    # A package of a group no sync installs (the add-on's control: segno, with a command) is never reinstalled, so
    # naming its stale command would fail just install's --check on every run.
    module = _stale_scripts()
    names = module.locked(REPO / "uv.lock")
    assert {"fido2", "segno"}.isdisjoint(names)
    assert {"ansible-core", "pytest", "zensical", "mcp", "starlette", "uvicorn", "cryptography"} <= names
    lock = tmp_path / "uv.lock"
    expected = {
        'default-groups = ["dev"]': {"a", "b", "d", "e"},
        "": {"a", "b", "d", "e"},
        'default-groups = ["other"]': {"a", "c", "d"},
        'default-groups = "all"': {"a", "b", "c", "d", "e"},
    }
    for default, reached in expected.items():
        lock.write_text(LOCK_GROUPS.format(default=default))
        assert module.locked(lock) == reached, default


def _environment_naming_its_link(tmp_path: Path) -> tuple[Path, Path, Path]:
    """A real virtualenv whose pytest - a package uv.lock pins - starts its Python by a link to the environment, as
    make venv left them; returns its python, that command, and the link."""
    env = tmp_path / "env"
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(env)], check=True)
    python = env / "bin" / "python"
    paths = json.loads(
        subprocess.run(
            [python, "-c", "import json, sysconfig; print(json.dumps(sysconfig.get_paths()))"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    )
    link = tmp_path / "checkout" / ".venv"
    link.parent.mkdir()
    link.symlink_to(env)
    _installed(Path(paths["purelib"]), Path(paths["scripts"]), "pytest", {"pytest": f"#!{link}/bin/python"})
    return python, Path(paths["scripts"]) / "pytest", link


def _fixing_uv(tmp_path: Path, fixes: bool) -> tuple[Path, Path]:
    """A uv that records each run's arguments, a line per run; with fixes, a reinstall rewrites the command's first
    line as uv's does."""
    record = tmp_path / "uv-runs"
    uv = tmp_path / "uv"
    fix = 'sed -i.orig "1s|.*|#!$UV_PROJECT_ENVIRONMENT/bin/python|" "$UV_PROJECT_ENVIRONMENT/bin/pytest"'
    reinstall = f'case "$*" in *--reinstall-package*) {fix};; esac\n' if fixes else ""
    uv.write_text(f'#!/bin/sh\necho "$*" >> {record}\n{reinstall}')
    uv.chmod(0o755)
    return uv, record


def test_install_reinstalls_a_package_whose_commands_start_another_python(tmp_path: Path) -> None:
    python, command, link = _environment_naming_its_link(tmp_path)
    uv, record = _fixing_uv(tmp_path, fixes=True)
    _stand_in(tmp_path / "galaxy-bin", "ansible-galaxy")
    settings = [f"PYTHON={python}", f"UV={uv}", f"BIN={tmp_path / 'galaxy-bin'}"]
    result = _just("install", settings=settings)
    assert result.returncode == 0, _output(result)
    assert f"1 command in [{command.parent}] starts a Python outside it" in result.stderr
    assert f"  {link}/bin/python: pytest" in result.stderr
    first_run = record.read_text().splitlines()
    assert len(first_run) == 1, first_run
    assert first_run[0].endswith(f"--python {python} --reinstall-package pytest"), first_run
    assert command.read_text().startswith(f"#!{python.parent}/python\n")
    # Fixed, so the next just install reinstalls nothing.
    again = _just("install", settings=settings)
    assert again.returncode == 0, _output(again)
    assert "--reinstall-package" not in record.read_text().splitlines()[-1]
    assert "Python outside" not in again.stderr


def test_install_fails_when_the_reinstall_left_a_command_starting_another_python(tmp_path: Path) -> None:
    # Said, rather than reinstalled again on every just install.
    python, command, _ = _environment_naming_its_link(tmp_path)
    uv, _ = _fixing_uv(tmp_path, fixes=False)
    _stand_in(tmp_path / "galaxy-bin", "ansible-galaxy")
    result = _just("install", settings=[f"PYTHON={python}", f"UV={uv}", f"BIN={tmp_path / 'galaxy-bin'}"])
    assert result.returncode != 0
    assert (
        f"error: after the reinstall, 1 command in [{command.parent}] still starts a Python outside it" in result.stderr
    )
    assert _runs(tmp_path, "ansible-galaxy") == []


# ---------------------------------------------------------------- init ----
# init runs for real here, every tool a stand-in: uv (through just install),
# ansible-galaxy and ansible-playbook, which runs twice - the questions, then
# the checks - and a pre-commit it must never run. INIT_FILES, VAULT_FILE,
# VAULT_PASS and GIT_HOOK are files in tmp_path, never the checkout's.
ASK = '{"init_ask":true}'
SECRET = "11111111-2222-3333-4444-555555555555"


def _init_settings(tmp_path: Path, settings_body: str = "") -> list[str]:
    """Stand-ins for what just init runs, and the settings that point it at them and at files in tmp_path."""
    bin_dir = tmp_path / "bin"
    # As Ansible does, the first run of the log's path makes the file.
    _stand_in(
        bin_dir, "ansible-playbook", f'[ -z "${{ANSIBLE_LOG_PATH:-}}" ] || touch "$ANSIBLE_LOG_PATH"\n{settings_body}'
    )
    _stand_in(bin_dir, "pre-commit")
    _stand_in(bin_dir, "ansible-galaxy")
    _stand_in(bin_dir, "uv")
    # The environment's Python, which runs the trap's tools/live end.
    if not (bin_dir / "python").exists():
        (bin_dir / "python").symlink_to(sys.executable)
    copies = []
    for name in ("hosts.yml", "local.yml", "vault.yml"):
        (tmp_path / f"{name}.example").write_text(f"# {name}\n")
        copies.append(str(tmp_path / name))
    settings = [f"BIN={bin_dir}", f"UV={bin_dir / 'uv'}", f"INIT_FILES={' '.join(copies)}"]
    settings.append(f"GIT_HOOK={tmp_path / 'hooks' / 'pre-commit'}")
    # Not the copies: tools/check settings reads its files with the environment's Python, which a stand-in has not.
    settings.append(_settings_files(tmp_path / "settings"))
    settings += [
        f"VAULT_FILE={tmp_path / 'vault.yml'}",
        f"VAULT_PASS={tmp_path / '.vault_pass'}",
        f"LOG_DIR={tmp_path / 'logs'}",
        f"LIVE_DIR={tmp_path / 'live'}",
        f"HOSTS_DIR={tmp_path / 'hosts'}",
    ]
    return settings


def _init(tmp_path: Path, *args: str, stdin=subprocess.DEVNULL, env=None, settings_body: str = "", cwd=REPO):
    settings = _init_settings(tmp_path, settings_body)
    result = _just("init", *args, settings=settings, env=env, stdin=stdin, cwd=cwd)
    return result, _runs(tmp_path, "ansible-playbook")


def _at_a_terminal(tmp_path: Path, *args: str, env=None):
    with _terminal_stdin() as stdin:
        return _init(tmp_path, *args, stdin=stdin, env=env)


def test_ctrl_c_that_init_s_questions_survive_goes_on_to_the_checks(tmp_path: Path) -> None:
    # init's first playbook is not its last command, so it is not exec'd: the script's bash waits through the
    # Ctrl-C the questions catch, and runs the checks after them.
    started = tmp_path / "started"
    body = f'case "$*" in *init_settings.yml) trap "echo caught" INT; touch "{started}"; sleep 3; echo finished ;; esac'
    settings = _init_settings(tmp_path, settings_body=body)
    returncode, output = _interrupted(started, *settings, "init", "--no-prompt")
    assert returncode == 0, output
    assert "caught" in output and "finished" in output
    assert [run[-1] for run in _runs(tmp_path, "ansible-playbook")] == [
        "playbooks/init_settings.yml",
        "playbooks/init_check.yml",
    ]


def test_init_installs_first_then_the_hook_the_config_the_questions_and_the_checks(tmp_path: Path) -> None:
    hook, hooked = tmp_path / "hooks" / "pre-commit", tmp_path / "hooked"
    result, runs = _init(tmp_path, settings_body=f'[ ! -x "{hook}" ] || touch "{hooked}"')
    assert result.returncode == 0, _output(result)
    order = (tmp_path / "order").read_text().split()
    # The install, then the hook, then the questions (and the copies before them).
    assert order.index("uv") < order.index("ansible-playbook"), order
    assert hooked.exists() and hook.read_bytes() == HOOK.read_bytes() and os.access(hook, os.X_OK)
    assert "Installed git's pre-commit hook." in result.stdout
    # Never pre-commit install, whose hook names this checkout's Python in the folder every worktree shares.
    assert _runs(tmp_path, "pre-commit") == []
    assert "Created" in result.stdout and (tmp_path / "hosts.yml").exists()
    # The copies readable by you alone: the vault is plaintext until just vault encrypts it, and the guide has you
    # fill it in by hand first.
    for name in ("hosts.yml", "local.yml", "vault.yml"):
        assert stat.S_IMODE((tmp_path / name).stat().st_mode) == 0o600, name
    assert runs[0][:2] == ["-i", "playbooks/inventory/init.yml"] and runs[0][-1] == "playbooks/init_settings.yml"
    # The checks of Proxmox after the questions, loading the project's inventory: no -i of init's own.
    assert [run[-1] for run in runs] == ["playbooks/init_settings.yml", "playbooks/init_check.yml"]
    assert "-i" not in runs[1]
    # The run logged once, on stderr: stdout is the run's own, which just status --json prints JSON on.
    said = re.findall(r"Logging this run to .*/logs/\d{8}-\d{6}-init\.log", result.stderr)
    assert len(said) == 1, result.stderr


PRE_COMMIT_S_HOOK = (
    "#!/usr/bin/env bash\n# File generated by pre-commit: https://pre-commit.com\nINSTALL_PYTHON=/a/venv/bin/python\n"
)


@pytest.mark.parametrize(
    ("before", "aside"),
    [
        (PRE_COMMIT_S_HOOK, False),
        ("#!/bin/sh\n# claude-on-proxmox's pre-commit hook, as an earlier version wrote it\n", False),
        ("#!/bin/sh\n# agent-warehouse's pre-commit hook, as another worktree's version wrote it\n", False),
        ("#!/bin/sh\necho a hook of another tool's\n", True),
    ],
    ids=["pre-commit-s", "an-earlier-one", "this-one-s-older", "another-tool-s"],
)
def test_init_replaces_pre_commit_s_hook_and_moves_another_tool_s_aside(
    tmp_path: Path, before: str, aside: bool
) -> None:
    # Another tool's hook goes on running: tools/git-hook runs pre-commit.legacy first, as pre-commit's own does.
    hook = tmp_path / "hooks" / "pre-commit"
    hook.parent.mkdir()
    hook.write_text(before)
    result, _ = _init(tmp_path)
    assert result.returncode == 0, _output(result)
    assert hook.read_bytes() == HOOK.read_bytes()
    legacy = hook.with_name("pre-commit.legacy")
    assert (legacy.read_text() if legacy.exists() else None) == (before if aside else None)
    # Said, since the run's summary counts its tasks alone.
    said = "another tool's, now pre-commit.legacy, still runs first" if aside else "Updated git's pre-commit hook"
    assert said in result.stdout, _output(result)


def test_init_leaves_its_hook_as_it_is(tmp_path: Path) -> None:
    hook = tmp_path / "hooks" / "pre-commit"
    assert _init(tmp_path)[0].returncode == 0
    os.utime(hook, (1, 1))
    result, _ = _init(tmp_path)
    assert result.returncode == 0, _output(result)
    assert hook.stat().st_mtime == 1 and not hook.with_name("pre-commit.legacy").exists()
    assert "pre-commit hook" not in result.stdout, result.stdout


def test_init_puts_no_hook_in_a_core_hooks_path_of_yours(tmp_path: Path) -> None:
    # A core.hooksPath folder may be every repository's. GIT_HOOK empty is git's own place, which the variables
    # point into tmp_path, so even a hook put there reaches no folder of the developer's.
    yours = tmp_path / "your-hooks"
    yours.mkdir()
    env = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.hooksPath", "GIT_CONFIG_VALUE_0": str(yours)}
    result = _just("init", settings=[*_init_settings(tmp_path), "GIT_HOOK="], env=env)
    assert result.returncode == 0, _output(result)
    assert "warning: git's core.hooksPath is set, so just init put no git hook there" in result.stderr
    assert list(yours.iterdir()) == []


def test_an_init_run_here_that_names_no_hook_puts_it_in_a_folder_of_the_module_s(tmp_path: Path) -> None:
    hook = Path(_hooks_dir()) / "pre-commit"
    hook.unlink(missing_ok=True)
    settings = [setting for setting in _init_settings(tmp_path) if not setting.startswith("GIT_HOOK=")]
    result = _just("init", settings=settings)
    assert result.returncode == 0, _output(result)
    assert hook.read_bytes() == HOOK.read_bytes()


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


def test_init_opens_the_vault_for_its_checks_with_vault_pass(tmp_path: Path) -> None:
    (tmp_path / ".vault_pass").write_text("x\n")
    result, runs = _init(tmp_path)
    assert result.returncode == 0, _output(result)
    assert runs[1][runs[1].index("--vault-password-file") + 1] == str(tmp_path / ".vault_pass")


def test_init_finds_the_vault_pass_its_questions_just_made(tmp_path: Path) -> None:
    # The questions encrypt the vault and write .vault_pass in the same run: the checks must be given it.
    vault, password = tmp_path / "vault.yml", tmp_path / ".vault_pass"
    header = "'$ANSIBLE_VAULT;1.1;AES256'"
    made = f'case "$*" in *init_settings.yml*) echo {header} > "{vault}"; echo x > "{password}";; esac'
    result, runs = _init(tmp_path, settings_body=made)
    assert result.returncode == 0, _output(result)
    assert len(runs) == 2, runs
    assert runs[1][runs[1].index("--vault-password-file") + 1] == str(tmp_path / ".vault_pass")


def test_init_checks_with_a_password_file_of_ansibles_own(tmp_path: Path) -> None:
    (tmp_path / "vault.yml").write_text(VAULT_HEADER)
    result, runs = _init(tmp_path, env={"ANSIBLE_VAULT_PASSWORD_FILE": str(tmp_path / "password")})
    assert result.returncode == 0, _output(result)
    assert runs[1][-1] == "playbooks/init_check.yml" and "--vault-password-file" not in runs[1]


def test_init_skips_its_checks_when_nothing_opens_the_vault(tmp_path: Path) -> None:
    (tmp_path / "vault.yml").write_text(VAULT_HEADER)
    result, runs = _init(tmp_path)
    assert result.returncode == 0, _output(result)
    assert [run[-1] for run in runs] == ["playbooks/init_settings.yml"]
    assert "Proxmox is not checked" in result.stdout


def test_init_asks_only_at_a_terminal(tmp_path: Path) -> None:
    result, runs = _init(tmp_path)
    assert result.returncode == 0, _output(result)
    assert ASK not in runs[0], runs
    result, runs = _at_a_terminal(tmp_path)
    assert result.returncode == 0, _output(result)
    settings, checks = runs[2], runs[3]
    assert settings[settings.index(ASK) - 1] == "-e", settings
    # The checks ask too, for a storage or a bridge.
    assert checks[checks.index(ASK) - 1] == "-e", checks
    # Copied once, said once.
    assert "Created" not in result.stdout


def test_no_prompt_asks_nothing_even_at_a_terminal(tmp_path: Path) -> None:
    result, runs = _at_a_terminal(tmp_path, "--no-prompt")
    assert result.returncode == 0, _output(result)
    assert all(ASK not in run for run in runs), runs


GIVEN = [
    "--address", "pve.lan", "--token-user", "deploy@pam", "--token-id", "claude", "--github-user", "octo-cat",
    "--tailscale", "off", "--storage", "local-zfs", "--bridge", "vmbr1",
]  # fmt: skip


def test_the_values_given_reach_both_playbooks_as_one_json_extra_var(tmp_path: Path) -> None:
    result, runs = _init(tmp_path, *GIVEN, "--token-secret-file", "~/.config/pve-token")
    assert result.returncode == 0, _output(result)
    passed = [[json.loads(arg) for arg in run if arg.startswith('{"init_given"')] for run in runs]
    # The checks, which settle the storage and the bridge, are given the same.
    assert (
        passed[0]
        == passed[1]
        == [
            {
                "init_given": {
                    "host": "pve.lan",
                    "token_user": "deploy@pam",
                    "token_name": "claude",
                    "token_secret_file": "~/.config/pve-token",
                    "github_user": "octo-cat",
                    "storage": "local-zfs",
                    "bridge": "vmbr1",
                    "tailscale": "off",
                }
            }
        ]
    )


def test_a_relative_secret_file_is_where_just_was_started(tmp_path: Path) -> None:
    result, runs = _init(tmp_path, "--token-secret-file", "pve-token", cwd=REPO / "roles")
    assert result.returncode == 0, _output(result)
    given = json.loads(next(arg for arg in runs[0] if arg.startswith('{"init_given"')))
    assert given["init_given"]["token_secret_file"] == f"{REPO / 'roles'}/pve-token"


def test_no_value_given_passes_no_init_given(tmp_path: Path) -> None:
    result, runs = _init(tmp_path, "--host", "")
    assert result.returncode == 0, _output(result)
    assert not any("init_given" in arg for run in runs for arg in run), runs


def test_init_s_host_with_a_dot_or_a_colon_is_still_the_address_and_said(tmp_path: Path) -> None:
    # 2.4's just init --host pve.lan, through 2.x: --host names a host from 2.5, and a bare word is never an address.
    result, runs = _init(tmp_path, "--host", "pve.lan")
    assert result.returncode == 0, _output(result)
    assert "is taken for --address pve.lan, as before" in result.stderr
    given = json.loads(next(arg for arg in runs[0] if arg.startswith('{"init_given"')))
    assert given["init_given"]["host"] == "pve.lan"
    refused, runs = _init(tmp_path / "both", "--host", "pve.lan", "--address", "pve.example")
    assert refused.returncode != 0 and "its address is --address" in refused.stderr and runs == []


@pytest.mark.parametrize("option", [["--github-user", "octo-cat"], ["--tailscale", "on"]])
def test_init_of_another_host_refuses_what_is_every_hosts(tmp_path: Path, option: list[str]) -> None:
    result, runs = _init(tmp_path, "--host", "nuc", *option)
    assert result.returncode != 0 and "are every host's, in the shared files" in result.stderr and runs == []


def test_an_exported_value_is_not_given(tmp_path: Path) -> None:
    result, runs = _init(tmp_path, env={"HOST": "exported.lan", "GITHUB_USER": "exported"})
    assert result.returncode == 0, _output(result)
    assert not any("exported" in arg for run in runs for arg in run), runs


@pytest.mark.parametrize(
    "option", ["address", "host", "token-user", "token-id", "token-secret-file", "github-user", "storage", "bridge"]
)
@pytest.mark.parametrize("value", ["a'b", 'a"b', "a b", "$(x)", "a`b", "a;b", "a\nb", "ålpha"])
def test_a_given_value_outside_its_characters_is_refused_before_anything_runs(
    tmp_path: Path, option: str, value: str
) -> None:
    result, runs = _init(tmp_path, f"--{option}", value)
    assert result.returncode != 0
    assert NOT_MATCHED in result.stderr
    assert runs == [] and not (tmp_path / "order").exists()


def test_tailscale_is_on_or_off(tmp_path: Path) -> None:
    result, runs = _init(tmp_path, "--tailscale", "yes")
    assert result.returncode != 0 and NOT_MATCHED in result.stderr and runs == []


@pytest.mark.parametrize(
    "args",
    [
        pytest.param([f"TOKEN_SECRET={SECRET}"], id="make-s-spelling"),
        pytest.param([f"AGENT_WAREHOUSE_TOKEN_SECRET={SECRET}"], id="the-variable"),
        pytest.param(["--address", "pve.lan", SECRET], id="a-bare-word"),
        pytest.param(["--token-secret", SECRET], id="an-option"),
        pytest.param([f"--token-secret={SECRET}"], id="an-option-with-its-value"),
    ],
)
def test_the_token_secret_is_refused_on_the_command_line_and_never_said(tmp_path: Path, args: list[str]) -> None:
    result, runs = _init(tmp_path, *args)
    assert result.returncode != 0
    assert "11111111-2222" not in _output(result)
    assert runs == [] and not (tmp_path / "order").exists()


def test_the_token_secret_as_a_setting_is_refused_and_never_said(tmp_path: Path) -> None:
    result = _just(f"AGENT_WAREHOUSE_TOKEN_SECRET={SECRET}", "init", settings=_safe(tmp_path))
    assert result.returncode != 0 and "11111111-2222" not in _output(result)


def test_a_word_after_init_s_options_is_refused_naming_the_two_ways_in(tmp_path: Path) -> None:
    result, _ = _init(tmp_path, f"TOKEN_SECRET={SECRET}")
    assert "just init takes only its options" in result.stderr
    assert "--token-secret-file" in result.stderr and "AGENT_WAREHOUSE_TOKEN_SECRET" in result.stderr


def test_the_secret_in_the_environment_reaches_no_argument(tmp_path: Path) -> None:
    result, runs = _init(tmp_path, "--address", "pve.lan", env={"AGENT_WAREHOUSE_TOKEN_SECRET": SECRET})
    assert result.returncode == 0, _output(result)
    assert SECRET not in "\n".join(arg for run in runs for arg in run) + _output(result)


# ---------------------------------------------------------------- exported names ----


@pytest.mark.parametrize(
    ("args", "env", "never"),
    [
        (["deploy", "alpha"], {"TYPE": "check"}, "--check"),
        (["deploy", "alpha"], {"TAGS": "claude_code"}, "--tags"),
        (["deploy", "alpha"], {"STAGE": "configure", "ROLES": "common", "tags": "common"}, "--tags"),
        (["deploy", "alpha"], {"VM_NAME": "beta"}, '{"vm_name": "beta"}'),
    ],
)
def test_an_exported_name_changes_nothing(tmp_path: Path, args, env, never) -> None:
    run = _playbook(tmp_path, *args, env=env)
    assert run[-1] == "deploy.yml" and never not in run, run


# ---------------------------------------------------------------- tools/env-run ----
ENV_RUN = REPO / "tools" / "env-run"
HOOK = REPO / "tools" / "git-hook"


def _env_run(*args: str, python: str) -> subprocess.CompletedProcess[str]:
    env = {"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", "/"), "PYTHON": python}
    return subprocess.run([str(ENV_RUN), *args], env=env, capture_output=True, text=True, check=False, timeout=60)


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


def test_install_started_in_another_repository_makes_this_checkout_s_own_environment(tmp_path: Path) -> None:
    # Started in another project's folder with its virtualenv active: never a sync into that virtualenv.
    env = _virtualenv_first(tmp_path)
    data = Path(_env_run_in(env, "--data").stdout.strip())
    other = tmp_path / "other"
    other.mkdir()
    subprocess.run(["git", "init", "-q", str(other)], check=True, env=_git_env())
    galaxy = tmp_path / "galaxy"
    galaxy.write_text(f"#!/bin/sh\n{NOT_THE_PINS}\n")
    galaxy.chmod(0o755)
    # Never a write outside the test's folder, whatever the run chose: the virtualenv on PATH is the suite's own.
    _stand_in(
        tmp_path / "uv-bin",
        "uv",
        f'printf "%s\\n" "$UV_PROJECT_ENVIRONMENT" > "{tmp_path / "uv-env"}"\n'
        f'case "$UV_PROJECT_ENVIRONMENT" in "{tmp_path}"/*) ;; *) exit 9 ;; esac\n'
        'mkdir -p "$UV_PROJECT_ENVIRONMENT/bin"\n'
        f'ln -sf "{sys.executable}" "$UV_PROJECT_ENVIRONMENT/bin/python"\n'
        f'cp "{galaxy}" "$UV_PROJECT_ENVIRONMENT/bin/ansible-galaxy"',
    )
    started = [f"STARTED_IN={other}", f"UV={tmp_path / 'uv-bin' / 'uv'}"]
    result = _just(f"--justfile={JUSTFILE}", "install", settings=started, env=env, cwd=other)
    assert result.returncode == 0, _output(result)
    assert (tmp_path / "uv-env").read_text().splitlines() == [f"{data}/venv"]
    # And a recipe that runs a tool takes it from there too, not from the virtualenv on PATH: its Python records
    # tools/status, which would read the developer's settings, and runs nothing of it.
    seen = tmp_path / "status.args"
    python = data / "venv" / "bin" / "python"
    python.unlink()
    python.write_text(
        f'#!/bin/sh\nif [ "$1" = tools/status ]; then echo "$0" >> "{seen}"; exit 0; fi\nexec "{sys.executable}" "$@"\n'
    )
    python.chmod(0o755)
    status = _just(
        f"--justfile={JUSTFILE}",
        "status",
        "--only",
        "vms",
        settings=[
            f"STARTED_IN={other}",
            f"VAULT_FILE={_vault(tmp_path)}",
            _settings_files(tmp_path),
            f"STATUS_DIR={tmp_path / 'status'}",
            f"HOSTS_DIR={tmp_path / 'hosts'}",
            f"LOG_DIR={tmp_path / 'logs'}",
        ],
        env=env,
        cwd=other,
    )
    assert status.returncode == 0, _output(status)
    assert seen.read_text() == f"{python}\n", _output(status)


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
    # init runs install as a recipe of its own ({{ self }}), started in this checkout: STARTED_IN keeps where the
    # person was, so that one too never takes the virtualenv on PATH there.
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


def test_install_makes_this_checkout_s_own_environment_with_uv_when_there_is_none_of_yours(tmp_path: Path) -> None:
    env = _no_virtualenv(tmp_path)
    data = Path(_env_run_in(env, "--data").stdout.strip())
    # A uv that records what it was asked, and makes the environment's python and ansible-galaxy as a sync would.
    galaxy = tmp_path / "galaxy"
    galaxy.write_text(f'#!/bin/sh\n{NOT_THE_PINS}\nprintf "%s\\n" "$@" > "{tmp_path / "galaxy.args"}"\n')
    galaxy.chmod(0o755)
    record = _stand_in(
        tmp_path / "uv-bin",
        "uv",
        f'printf "%s\\n" "$UV_PROJECT_ENVIRONMENT" "$UV_PYTHON_DOWNLOADS" > "{tmp_path / "uv-env"}"\n'
        'mkdir -p "$UV_PROJECT_ENVIRONMENT/bin"\n'
        f'ln -sf "{sys.executable}" "$UV_PROJECT_ENVIRONMENT/bin/python"\n'
        f'cp "{galaxy}" "$UV_PROJECT_ENVIRONMENT/bin/ansible-galaxy"',
    )
    result = _just("install", settings=[f"UV={tmp_path / 'uv-bin' / 'uv'}"], env=env)
    assert result.returncode == 0, _output(result)
    assert f"Installing into this checkout's own environment, {data}/venv" in result.stdout
    # Exactly the lock's, on a Python uv downloads, never one of the machine's.
    assert record.read_text().split("--end--")[0].split() == [
        "sync",
        "--locked",
        "--managed-python",
        "--python",
        "3.14",
    ]
    assert (tmp_path / "uv-env").read_text().splitlines() == [f"{data}/venv", "automatic"]
    assert (tmp_path / "galaxy.args").read_text().split() == [
        "collection",
        "install",
        "-r",
        "requirements.yml",
        "-p",
        f"{data}/collections",
        "--no-cache",
    ]


def test_install_moves_this_checkout_s_folder_from_its_1x_name_and_makes_its_environment_again(tmp_path: Path) -> None:
    # The collections are kept; the environment is made again, since uv wrote the old path into each of its commands.
    env = _no_virtualenv(tmp_path)
    data = Path(_env_run_in(env, "--data").stdout.strip())
    legacy = Path(_env_run_in(env, "--legacy-data").stdout.strip())
    (legacy / "collections" / "ansible_collections").mkdir(parents=True)
    (legacy / "collections" / "kept").write_text("kept")
    (legacy / "venv" / "bin").mkdir(parents=True)
    (legacy / "venv" / "bin" / "old-command").write_text(f"#!{legacy}/venv/bin/python\n")
    galaxy = tmp_path / "galaxy"
    galaxy.write_text(f"#!/bin/sh\n{NOT_THE_PINS}\n")
    galaxy.chmod(0o755)
    _stand_in(
        tmp_path / "uv-bin",
        "uv",
        'mkdir -p "$UV_PROJECT_ENVIRONMENT/bin"\n'
        f'ln -sf "{sys.executable}" "$UV_PROJECT_ENVIRONMENT/bin/python"\n'
        f'cp "{galaxy}" "$UV_PROJECT_ENVIRONMENT/bin/ansible-galaxy"',
    )
    result = _just("install", settings=[f"UV={tmp_path / 'uv-bin' / 'uv'}"], env=env)
    assert result.returncode == 0, _output(result)
    assert f"Moved this checkout's own folder from {legacy} to {data}" in result.stdout
    assert not legacy.exists() and (data / "collections" / "kept").read_text() == "kept"
    assert not (data / "venv" / "bin" / "old-command").exists() and (data / "venv" / "bin" / "python").exists()


def test_every_recipe_points_ansible_at_this_checkout_s_collections(tmp_path: Path) -> None:
    seen = tmp_path / "collections"
    result = _just("login", settings=_recording(tmp_path, f'printf %s "$ANSIBLE_COLLECTIONS_PATH" > "{seen}"'))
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
    assert f"Deleted this checkout's own environment and collections, {data}" in cleaned.stdout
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


def test_the_vagrant_vm_gets_no_share_of_the_checkout_and_a_pinned_box() -> None:
    text = (REPO / "Vagrantfile").read_text()
    # Vagrant's default share would hand the VM .vault_pass and the vault, read-write.
    assert re.search(r'^\s*config\.vm\.synced_folder "\.", "/vagrant", disabled: true$', text, flags=re.M)
    assert re.search(r'^\s*config\.vm\.box_version = "[0-9]+\.[0-9]+\.[0-9]+"$', text, flags=re.M)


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
    "syntax": ("ansible-playbook", ["--syntax-check", "deploy.yml"]),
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
        "integration": [run for run in runs if run in (["test", "-s", "configure"], ["test", "-s", "image"])],
        "provision": [run for run in runs if run == ["test", "-s", "provision"]],
        "system": [run for run in runs if run == ["test", "-s", "system"]],
        "marker": [run for run in runs if run == ["test", "-s", "marker"]],
    }


@pytest.mark.parametrize(
    ("args", "runs"),
    [
        ([], ["lint", "unit", "role", "integration", "provision", "system"]),
        (["unit"], ["unit"]),
        (["molecule"], ["role", "integration", "provision", "system"]),
        (["role"], ["role"]),
        (["integration"], ["integration"]),
        (["provision"], ["provision"]),
        (["system"], ["system"]),
        (["unit", "provision"], ["unit", "provision"]),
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
    for part in ("role", "integration", "provision", "system"):
        assert bool(molecule[part]) == (part in runs), (part, molecule)


@pytest.mark.parametrize(
    ("args", "tool"),
    [
        ([], "yamllint"),
        (["unit"], "pytest"),
        (["role"], "molecule"),
        (["integration"], "molecule"),
        (["provision"], "molecule"),
        (["engine"], "pytest"),
        (["system"], "molecule"),
    ],
    ids=["lint", "unit", "role", "integration", "provision", "engine", "system"],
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


def test_every_role_scenario_runs_one_after_another(tmp_path: Path) -> None:
    result = _just("test", "role", settings=_testing(tmp_path))
    assert result.returncode == 0, _output(result)
    assert _molecule(tmp_path)["role"] == _evaluate("scenario_roles").split()


@pytest.mark.parametrize(
    ("roles", "expect"), [("common", ["common"]), ("common,claude_code", ["common", "claude_code"])]
)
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
    assert sorted(order) == sorted(
        [*_evaluate("scenario_roles").split(), "configure", "image", "provision", "system", "marker"]
    ), order
    assert order[:2] == ["provision", "configure"], order


def test_jobs_runs_the_scenarios_side_by_side_each_in_a_log_of_its_own(tmp_path: Path) -> None:
    result = _just("test", "molecule", "--jobs", "3", settings=[*_lanes(tmp_path), "stamp=20261106-120000"])
    assert result.returncode == 0, _output(result)
    scenarios = [*_evaluate("scenario_roles").split(), "configure", "image", "provision", "system", "marker"]
    ran = _lanes_ran(tmp_path)
    assert sorted(ran) == sorted(scenarios), ran
    # Each with neither the run's log nor colour: every scenario's Ansible would write into that one file.
    assert all("log= color=1" in said for said in ran.values()), ran
    assert ran["configure"].startswith("test -s configure") and ran["common"].startswith("test log=")
    said = _output(result)
    assert f"{len(scenarios)} Molecule scenarios, 3 at a time" in said and f"{len(scenarios)} scenarios passed" in said
    for scenario in scenarios:
        assert re.search(rf"^{scenario} passed in \d+ s$", said, flags=re.M), (scenario, said)
        log = tmp_path / "logs" / f"20261106-120000-test-{scenario}.log"
        folder = scenario if scenario not in ("configure", "image", "provision", "system", "marker") else REPO.name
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


# The short set's one run, after lint: the new engine's tests and today's that read the tree (conftest.py's TREE), on
# the unit part's workers and groups.
SHORT = ["-p", "live_pytest", "tests/unit", "-m", "engine or tree", "-n", "auto", "--dist", "loadgroup"]


def _branches(tmp_path: Path) -> dict[str, str]:
    """A repository of the two branches the short set compares, as a card's worktree has them: main, with a file of
    today's, CLAUDE.md, a page, the pages' navigation and a test of today's; base-first, which adds a module of the new
    engine; and the card's branch from base-first's tip, checked out. The environment that points git at it (GIT_DIR,
    GIT_WORK_TREE), so a recipe run reads it and never this checkout."""
    work = tmp_path / "repo"
    env = {**GIT_ENV, "GIT_DIR": str(work / ".git"), "GIT_WORK_TREE": str(work)}
    for name in ("justfile", "CLAUDE.md", "docs/README.md", "zensical.toml", "tests/unit/test_today.py"):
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
        " CLAUDE.md, docs/ and zensical.toml\n"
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
        "error: just test --short is for a change that touches no file of main's but CLAUDE.md, docs/ and"
        " zensical.toml, and the tree here differs from base-first's tip in:"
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


# A new file in a folder today's product reads whole, which today's guards of that folder would read, none of them in
# the short set: review 18's three plants (a playbook's task file, a helper of playbooks/files/, a role's task file),
# then one in each other such folder.
NEW_IN_TODAYS = "new in a folder today's product reads whole, whose guards the short set does not run"


@pytest.mark.parametrize(
    "path",
    [
        "playbooks/tasks/aw_probe.yml",
        "playbooks/files/aw-probe.txt",
        "roles/github_projects/tasks/aw_probe.yml",
        "roles/common/molecule/default/aw_probe.yml",
        "filter_plugins/aw_probe.py",
        "callback_plugins/aw_probe.py",
        "inventory/group_vars/all/aw_probe.yml",
        "molecule/configure/aw_probe.yml",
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
    assert check.stderr.splitlines()[1:-1] == [f"  {path}, {NEW_IN_TODAYS}"], check.stderr
    assert check.stdout == ""


# Names git writes quoted where it is not given -z: a newline, a tab, a double quote or a backslash in them. Each is
# refused all the same, a control character said as ?.
QUOTED = [
    ("tests/unit/test_n\nl.py", f"tests/unit/test_n?l.py, {NOT_RUN}"),
    ("tests/unit/test_t\tx.py", f"tests/unit/test_t?x.py, {NOT_RUN}"),
    ('tests/unit/test_q"x.py', f'tests/unit/test_q"x.py, {NOT_RUN}'),
    ("tests/unit/test_b\\x.py", f"tests/unit/test_b\\x.py, {NOT_RUN}"),
    ("playbooks/tasks/aw\nprobe.yml", f"playbooks/tasks/aw?probe.yml, {NEW_IN_TODAYS}"),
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


# ---------------------------------------------------------------- just status ----


def _status(
    tmp_path: Path, *args: str, rc: int = 0, settings: list[str] | None = None
) -> subprocess.CompletedProcess[str]:
    """just status against the stand-in for its engine (_python), which exits rc."""
    (tmp_path / "status-rc").parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / "status-rc").write_text(str(rc))
    return _just("status", *args, settings=[*_safe(tmp_path), *(settings or [])])


def _engine_runs(tmp_path: Path) -> list[list[str]]:
    return _runs(tmp_path, "python")


def test_status_runs_the_engine_and_exits_with_its_code(tmp_path: Path) -> None:
    for code in (0, 1, 2, 3):
        result = _status(tmp_path, rc=code)
        assert result.returncode == code, _output(result)
    assert len(_engine_runs(tmp_path)) == 4
    assert not (tmp_path / "ansible-playbook.args").exists()


def test_status_json_says_nothing_of_its_log_on_stderr_which_is_for_what_it_warned_of(tmp_path: Path) -> None:
    plain = _status(tmp_path / "plain")
    assert "Logging this run" in plain.stderr, _output(plain)
    quiet = _status(tmp_path / "quiet", "--json")
    assert quiet.returncode == 0, _output(quiet)
    assert "Logging this run" not in quiet.stderr, _output(quiet)


def test_status_says_what_it_was_given_as_options_of_its_own(tmp_path: Path) -> None:
    result = _status(tmp_path, "--json", "--only", "vms,storage", "alpha", "be_ta")
    assert result.returncode == 0, _output(result)
    run = _engine_runs(tmp_path)[0]
    assert run[run.index("--names") + 1] == "alpha,be-ta"
    assert run[run.index("--only") + 1] == "vms,storage"
    assert "--json" in run
    assert run[run.index("--vault-file") + 1] == str(tmp_path / "vault.yml")
    assert run[run.index("--cache") + 1] == str(tmp_path / "status")


def test_status_passes_ansible_args_after_its_own(tmp_path: Path) -> None:
    result = _status(tmp_path, settings=["ANSIBLE_ARGS=-e foo=bar"])
    assert result.returncode == 0, _output(result)
    run = _engine_runs(tmp_path)[0]
    assert run[-2:] == ["-e", "foo=bar"], run


def test_a_setting_under_a_name_1_0_renamed_is_refused_by_its_new_name(tmp_path: Path) -> None:
    # The check reads YAML with the environment's Python: this one's, whole, in place of a stand-in.
    _python(tmp_path)
    (tmp_path / "local.yml").write_text(
        'vm_cores: 4\n"claude_remote_control": false\nclaude_login_timeout: ""\nclaude_login_args:\n'
        "vm_password: a-console-password\n"
        "claude_code_global_instructions: |\n  claude_vm_default_name: words in the instructions\n"
    )
    (tmp_path / "hosts.yml").write_text("all: {children: {proxmox: {hosts: {pve: {claude_vm_default_name: beta}}}}}\n")
    output = _refused(tmp_path, "status")
    local, hosts = tmp_path / "local.yml", tmp_path / "hosts.yml"
    assert f"error: {local} sets claude_remote_control, which is claude_code_remote_control from 1.0" in output
    assert f"error: {local} sets vm_password, which is vault_vm_password from 1.0: it is a secret" in output
    assert f"error: {hosts} sets claude_vm_default_name, which is vm_default_name from 1.0" in output
    # Empty, or text in another setting's value, it sets nothing: not said; and a password is never said back.
    assert "claude_login_timeout" not in output and "claude_login_args" not in output
    assert f"{local} sets claude_vm_default_name" not in output and "a-console-password" not in output
    # A file it cannot read is said, never passed.
    (tmp_path / "hosts.yml").write_text("all: [unclosed\n")
    assert f"error: {hosts} is not YAML at line 2" in _refused(tmp_path, "status")
    (tmp_path / "local.yml").write_text("claude_code_remote_control: false\n")
    (tmp_path / "hosts.yml").write_text("all: {}\n")
    assert _just("status", settings=_recording(tmp_path)).returncode == 0


def test_a_setting_under_a_name_1_1_gave_a_new_one_is_still_read_and_said(tmp_path: Path) -> None:
    # Through 1.x the name a setting had in 1.0 still works: the run goes on, told the new name; empty, it sets nothing.
    _python(tmp_path)
    (tmp_path / "local.yml").write_text(
        'vscode_claude_terminal: false\nvscode_workspaces_dir: ""\nvscode_claude_sessions: false\n'
    )
    (tmp_path / "hosts.yml").write_text("all: {}\n")
    result = _just("status", settings=_recording(tmp_path))
    local = tmp_path / "local.yml"
    assert result.returncode == 0, result.stderr[-2000:]
    assert f"warning: {local} sets vscode_claude_terminal, which 1.1 calls editor_claude_terminal" in result.stderr
    assert f"warning: {local} sets vscode_claude_sessions, which 1.1 calls claude_sessions_sync" in result.stderr
    assert "vscode_workspaces_dir" not in result.stderr
    # Both names of a pair: the new one is the one used, and the old one is said to be ignored, not "still read".
    (tmp_path / "local.yml").write_text("vscode_session_notes: false\neditor_session_notes: true\n")
    result = _just("status", settings=_recording(tmp_path))
    assert result.returncode == 0, result.stderr[-2000:]
    assert (
        f"warning: {local} sets both vscode_session_notes and editor_session_notes: editor_session_notes is the one"
        " used, and vscode_session_notes is ignored" in result.stderr
    ), result.stderr
    assert "is still read" not in result.stderr


def test_the_hop_s_account_is_read_from_the_proxmox_host_s_own_entry_alone(tmp_path: Path) -> None:
    # vm_ssh_jump anywhere else would read, for every host, exactly like the host's own: refused in a local.yml with one
    # host as with two, and in hosts.yml but on a host of the proxmox group.
    _python(tmp_path)
    local, hosts = tmp_path / "local.yml", tmp_path / "hosts.yml"
    local.write_text("vm_cores: 4\n")
    hosts.write_text("all: {children: {proxmox: {hosts: {pve: {ansible_host: 192.0.2.10, vm_ssh_jump: forwarder}}}}}\n")
    assert _just("status", settings=_recording(tmp_path)).returncode == 0
    for where, text in (
        (local, "vm_ssh_jump: forwarder\n"),
        (hosts, "all: {vars: {vm_ssh_jump: forwarder}, children: {proxmox: {hosts: {pve: {}}}}}\n"),
        (hosts, "all: {children: {claude_vms: {vars: {vm_ssh_jump: forwarder}}, proxmox: {hosts: {pve: {}}}}}\n"),
    ):
        local.write_text("vm_cores: 4\n")
        hosts.write_text("all: {children: {proxmox: {hosts: {pve: {}}}}}\n")
        where.write_text(text)
        assert f"error: {where} sets vm_ssh_jump other than on the Proxmox host's own entry" in _refused(
            tmp_path, "status"
        ), text


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("hosts.yml", "all: {children: {proxmox: {hosts: {pve: {ansible_host: 192.0.2.10, vm_ssh_route: host}}}}}\n"),
        # Under all: vars: Ansible gives it to localhost; still one place for it, local.yml.
        ("hosts.yml", "all: {vars: {vm_ssh_route: host}, children: {proxmox: {hosts: {pve: {}}}}}\n"),
        # A hosts.yaml beside the hosts.yml, which Ansible reads as one more inventory source.
        ("hosts.yaml", "all: {children: {proxmox: {hosts: {pve: {vm_ssh_route: direct}}}}}\n"),
    ],
)
def test_the_route_set_in_a_hosts_file_is_refused_by_name(tmp_path: Path, name: str, text: str) -> None:
    # Set where localhost reads it, a local.yml: on the Proxmox host's own entry it would be taken for that host's
    # and read by nothing, and one place for it is easier to find.
    _python(tmp_path)
    (tmp_path / "local.yml").write_text("vm_ssh_route: host\n")
    hosts = tmp_path / "hosts.yml"
    hosts.write_text("all: {children: {proxmox: {hosts: {pve: {ansible_host: 192.0.2.10}}}}}\n")
    assert _just("status", settings=_recording(tmp_path)).returncode == 0
    (tmp_path / name).write_text(text)
    refused = _refused(tmp_path, "status")
    assert f"error: {tmp_path / name} sets vm_ssh_route, which is set in local.yml" in refused, refused
    assert "refused anywhere in a hosts file, since on the Proxmox host's own entry, or its group's" in refused


def test_the_check_tells_of_every_name_1_1_gave_anew_as_just_settings_finds_them(tmp_path: Path) -> None:
    # tools/check finds them in defaults.yml alone, by the role prefix, since it runs before every recipe and imports
    # neither Ansible nor claude_vm; just settings finds them through the roles' argument_specs. The two are one list:
    # a local.yml that sets every old name is told of each, by its new name, and of nothing else.
    defaults, _feeds = wiring.wiring()
    pairs = wiring.named_anew(defaults, wiring.specs())
    assert len(pairs) == 4, pairs
    _python(tmp_path)
    (tmp_path / "local.yml").write_text("".join(f"{old}: false\n" for old in pairs))
    result = subprocess.run(
        [str(REPO / "tools" / "check"), "settings", str(tmp_path / "bin"), str(tmp_path / "local.yml")],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    told = dict(re.findall(r"^warning: \S+ sets (\w+), which 1\.1 calls (\w+): it is still read", result.stderr, re.M))
    assert result.returncode == 0 and told == pairs, result.stderr


def test_every_recipe_that_reads_the_settings_checks_them_for_a_renamed_name() -> None:
    recipes = _json()["recipes"]
    checking = {name for name, recipe in recipes.items() if "tools/check settings" in json.dumps(recipe["body"])}
    assert checking == {"init", "deploy", "code", "login", "status", "settings", "destroy"}, sorted(checking)


@pytest.mark.parametrize("only", ["vms,,storage", "vms storage", "VMS", "access;id", ",vms"])
def test_status_refuses_a_section_it_has_not_got(tmp_path: Path, only: str) -> None:
    assert NOT_MATCHED in _refused(tmp_path, "status", "--only", only)


# ---------------------------------------------------------------- just settings ----


def _settings(tmp_path: Path, *args: str, settings=()) -> tuple[subprocess.CompletedProcess[str], list[list[str]]]:
    """just settings with a python that only records its arguments: tools/settings itself would read this checkout's
    own settings, which on a developer's machine are real. tests/unit/test_settings.py runs the tool."""
    _stand_in(tmp_path / "bin", "python")
    result = _just("settings", *args, settings=[*_safe(tmp_path), *settings])
    return result, _runs(tmp_path, "python")


def test_settings_alone_shows_how_to_use_it_before_any_check_of_the_vault(tmp_path: Path) -> None:
    # How to use it needs no vault: a fresh checkout has none yet.
    result, runs = _settings(tmp_path, settings=[f"VAULT_FILE={tmp_path / 'missing.yml'}"])
    assert result.returncode == 0, _output(result)
    assert runs == [["tools/settings", "--usage", "--json="]]
    assert _runs(tmp_path, "ansible-galaxy") == []
    result, runs = _settings(tmp_path / "json", "--json")
    assert runs == [["tools/settings", "--usage", "--json=true"]], _output(result)


def test_settings_passes_its_options_its_word_and_the_vault_password_file(tmp_path: Path) -> None:
    password = tmp_path / "vault_pass"
    password.write_text("not-a-password\n")
    result, runs = _settings(tmp_path, "tailscale", "--changed", "--json", settings=[f"VAULT_PASS={password}"])
    assert result.returncode == 0, _output(result)
    expected = ["--vault-password-file", str(password), "--all=", "--changed=true", "--json=true", "--", "tailscale"]
    assert runs == [["tools/settings", *expected]]
    assert _runs(tmp_path, "ansible-galaxy") == [["collection", "install", "-r", "requirements.yml", "--offline"]]


def test_settings_passes_no_password_file_where_there_is_none(tmp_path: Path) -> None:
    result, runs = _settings(tmp_path, "--all", settings=[f"VAULT_PASS={tmp_path / 'none'}"])
    assert result.returncode == 0, _output(result)
    assert runs == [["tools/settings", "--all=true", "--changed=", "--json=", "--"]]


def test_settings_all_beside_a_name_is_refused_before_python_starts(tmp_path: Path) -> None:
    result, runs = _settings(tmp_path, "--all", "tailscale")
    assert result.returncode != 0 and runs == []
    assert "just settings --all lists every setting: give it no role or variable" in _output(result)


def test_settings_passes_a_value_as_one_argument_and_runs_none_of_it(tmp_path: Path) -> None:
    # The one free-text value on the just line: it reaches the script as a positional argument, never its text.
    ran = tmp_path / "ran"
    value = f"$(touch {ran}) `touch {ran}` 'single' \"double\" ; | & spaces"
    result, runs = _settings(
        tmp_path, "vm_default_name", "--value", value, settings=[f"VAULT_PASS={tmp_path / 'none'}"]
    )
    assert result.returncode == 0, _output(result)
    expected = [f"--value={value}", "--all=", "--changed=", "--json=", "--", "vm_default_name"]
    assert runs == [["tools/settings", *expected]]
    assert not ran.exists()


@pytest.mark.parametrize(
    "args",
    [
        ["--value", "x"],
        ["--all", "--value", "x"],
        ["vm_cores", "--changed", "--value", "8"],
        ["--reset"],
        ["--all", "--reset"],
        ["vm_cores", "--changed", "--reset"],
    ],
)
def test_settings_value_or_reset_without_one_setting_named_is_refused_before_python_starts(tmp_path, args) -> None:
    result, runs = _settings(tmp_path, *args)
    assert result.returncode != 0 and runs == []
    assert "--value and --reset each change the one setting named beside it" in _output(result)


def test_settings_reset_passes_on_with_its_one_setting(tmp_path: Path) -> None:
    result, runs = _settings(tmp_path, "vm_cores", "--reset", settings=[f"VAULT_PASS={tmp_path / 'none'}"])
    assert result.returncode == 0, _output(result)
    assert runs == [["tools/settings", "--reset=true", "--all=", "--changed=", "--json=", "--", "vm_cores"]]


def test_settings_reset_beside_a_value_is_refused_before_python_starts(tmp_path: Path) -> None:
    result, runs = _settings(tmp_path, "vm_cores", "--reset", "--value", "4")
    assert result.returncode != 0 and runs == []
    assert "one or the other" in _output(result)


def test_settings_says_no_word_back_when_it_refuses_a_second(tmp_path: Path) -> None:
    # A secret typed as a second word, --value forgotten, is not put on the screen again.
    result, runs = _settings(tmp_path, "tailscale_auth_key", "notsaidback")
    assert result.returncode != 0 and runs == []
    assert "notsaidback" not in _output(result) and " one " in _output(result)


def test_settings_refuses_a_control_character_in_a_value_before_anything_runs(tmp_path: Path) -> None:
    result, runs = _settings(tmp_path, "vm_cores", "--value", "8\n9")
    assert result.returncode != 0 and runs == [] and NOT_MATCHED in _output(result)


def test_settings_checks_the_vault_before_it_reads_anything(tmp_path: Path) -> None:
    result, runs = _settings(tmp_path, "tailscale", settings=[f"VAULT_FILE={tmp_path / 'missing.yml'}"])
    assert result.returncode != 0 and runs == []
    assert "missing.yml missing. Run: just init" in _output(result)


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


def test_init_draws_its_two_playbooks_as_one_run_whose_trap_says_its_end(tmp_path: Path) -> None:
    seen = tmp_path / "live-env"
    said = "${AGENT_WAREHOUSE_LIVE-unset}|${AGENT_WAREHOUSE_LIVE_STATE-unset}"
    settings = _init_settings(tmp_path, f'echo "{said}" >> "{seen}"')
    result = _just("init", settings=settings)
    assert result.returncode == 0, _output(result)
    state = rf"{re.escape(str(tmp_path / 'live'))}/\d{{8}}-\d{{6}}-init-\d+\.json"
    title = re.fullmatch(rf"init\|{state}", seen.read_text().split()[0])
    assert title and len(set(seen.read_text().split())) == 1, seen.read_text()
    nested = tmp_path / "nested"
    nested.mkdir()
    seen_nested = nested / "live-env"
    result = _just("live_run=test", "init", settings=_init_settings(nested, f'echo "{said}" >> "{seen_nested}"'))
    assert result.returncode == 0, _output(result)
    assert set(seen_nested.read_text().split()) == {"unset|unset"}
    # LIVE_DIR= keeps no state to carry the run between its playbooks: each prints as it did, nothing joined.
    stateless = tmp_path / "stateless"
    stateless.mkdir()
    seen_stateless = stateless / "live-env"
    settings = [*_init_settings(stateless, f'echo "{said}" >> "{seen_stateless}"'), "LIVE_DIR="]
    result = _just("init", settings=settings)
    assert result.returncode == 0, _output(result)
    assert set(seen_stateless.read_text().split()) == {"unset|unset"}
