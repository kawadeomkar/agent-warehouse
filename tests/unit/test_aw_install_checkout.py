"""aw install in a checkout: the launcher's install_env run as a job under the fleet's lock
(lib/claude_vm/cli/install.py, aw, tools/aw; docs/architecture/engine/3-cli.md §16.3).

In checkouts the test makes, with the program's own lib/ copied in, a stand-in uv that records its words and the
variables it is given, and the state folder in the test's own home: aw install runs the launcher's step once, as a child
that carries its job's marker, with the words today's just install gives uv for each kind of environment, says the
child's lines and writes them to the run's text log, and leaves a job whose record says succeeded; it is refused, the
holder named, while another run holds the fleet's lock, and runs nothing; --lock is uv lock alone, handed the Python
PYTHON names and its environment, here detached; each of the installed program's four options is refused in a
checkout in one sentence (a stray release.json there makes no release), and an installed program's --newer as not
built yet; a failing uv fails the run with EXITS' failed. A Python
that says it is below 3.13, given as PYTHON or found as python3, is refused by install_env before uv starts, in just
install's sentence; one that says 3.13 goes on; tools/aw
refuses a real interpreter below the floor before it imports anything of the checkout's. install writes the bytecode
(X69's finding 2): uv is given UV_COMPILE_BYTECODE, and every module of the checkout's lib/claude_vm has a current .pyc
after it; tools/bytecode.py names a module that does not compile in one line, and the launcher's step fails on it once
the hook is in place. The launcher's two fixes of
review/code/H20.md: a relative XDG_DATA_HOME names the checkout's environment, never the working folder's; and a copy of
the launcher outside its checkout says so in one sentence.
"""

from __future__ import annotations

import ast
import contextlib
import importlib.util
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import types
from collections.abc import Iterator
from pathlib import Path

import harness
import pytest
from aw_kit import LAUNCHER, environment, run_launcher
from harness import GIT_ENV, REPO, load_module

from claude_vm.cli import install, main
from claude_vm.fleet import paths, record
from claude_vm.fleet.record import FleetRecord
from claude_vm.runs import job as jobs
from claude_vm.runs import locks
from claude_vm.runs.attached import BY_CTRL_C, STOP_GRACE
from claude_vm.schema.printer import said
from claude_vm.schema.words import EXITS, Line

# git that reads no config of the developer's.
NO_GIT_CONFIG = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
# Conda's base activated, and a parent interpreter, as a person's shell may hand aw them.
CONDA_AND_PARENT = {
    "CONDA_PREFIX": "/elsewhere/conda",
    "CONDA_DEFAULT_ENV": "base",
    "UV_INTERNAL__PARENT_INTERPRETER": "/elsewhere/parent/bin/python",
}
# A tools/aw that says which checkout it is and with which Python, for the launcher's own cases.
PROGRAM = """#!/usr/bin/env python3
import json
import sys

print(json.dumps({{"checkout": {name!r}, "prefix": sys.prefix}}))
"""
# A python3 first on PATH that is no virtualenv's: tools/env-run then names the checkout's own environment.
NO_VIRTUALENV = "#!/bin/sh\nexit 1\n"
# A job's marker as the launcher takes it, for install_env run directly.
JOB = "0123456789abcdef"
# The launcher's Python version for the checkout's own environment (held equal to the justfile's by test_aw_cli_parse).
MANAGED = re.search(r"^managed_python=(\S+)$", LAUNCHER.read_text(), re.MULTILINE)[1]
# The floor's sentence, just install's (tests/unit/test_justfile.py's BELOW_THE_FLOOR), with aw install's program.
BELOW_THE_FLOOR = (
    "error: [{named}] is Python {version}, and this project needs Python 3.13 or later, as its program aw and"
    " ansible-core 2.22 do: make a virtualenv of Python 3.13 or later and activate it or name it with PYTHON, or bring"
    " none - PYTHON unset and python3 no virtualenv's - and {program} install makes this checkout's own with uv."
)
# install's refusals, as a person reads them.
IN_A_CHECKOUT = (
    "error: {flags} {are} the installed program's, after 3.0 (cards H14 and H15): a checkout gets a newer version with"
    " git pull, and then aw install"
)
NO_RECORD = (
    "error: {file} is not a release's record (its version and its repository): it names no version and repository"
)
COPIED = (
    "error: {launcher} is a copy of aw outside its checkout, so it finds none of the checkout's tools: link to the aw"
    " at the top of your checkout with ln -s, never copy it"
)


def _git(checkout: Path, *args: str) -> None:
    env = {**os.environ, **GIT_ENV}
    subprocess.run(["git", *args], cwd=checkout, env=env, check=True, capture_output=True, timeout=60)


def _checkout(where: Path, name: str, *, program: str = "real") -> Path:
    """A checkout a test makes: a git repository with the launcher and the tools it runs, copied, and this checkout's
    tools/aw with its lib/ copied too (so the handler's program root is this one, never the suite's checkout) - or,
    with program="stand-in", a tools/aw that says which checkout it is."""
    checkout = where / name
    (checkout / "tools").mkdir(parents=True)
    _git(checkout, "init", "--quiet")
    shutil.copy2(LAUNCHER, checkout / "aw")
    for tool in ("env-run", "check", "git-hook", "stale_scripts.py", "bytecode.py"):
        shutil.copy2(REPO / "tools" / tool, checkout / "tools" / tool)
    shutil.copy2(REPO / "uv.lock", checkout / "uv.lock")
    (checkout / "justfile").write_text("# a justfile above, which aw never runs\n")
    if program == "real":
        shutil.copy2(REPO / "tools" / "aw", checkout / "tools" / "aw")
        shutil.copytree(REPO / "lib", checkout / "lib", ignore=shutil.ignore_patterns("__pycache__"))
    else:
        (checkout / "tools" / "aw").write_text(PROGRAM.format(name=name))
    return checkout.resolve()


def _uv(where: Path) -> dict[str, str]:
    """A uv that records each run - its words, the variables it is given and where it ran, and apart CONDA_PREFIX and
    UV_INTERNAL__PARENT_INTERPRETER, whose Python real uv runs on a sync - says one line on each stream, and ends with
    UV_STAND_IN_EXIT's status (0 where it is not set): the variable that names it, for env."""
    uv = where / "uv-bin" / "uv"
    uv.parent.mkdir(parents=True)
    uv.write_text(
        "#!/bin/sh\n"
        f'{{ for word in "$@"; do printf "%s\\n" "$word"; done; echo --end--; }} >> "{where}/uv.args"\n'
        f'echo "UV_PROJECT_ENVIRONMENT=${{UV_PROJECT_ENVIRONMENT:-}}" >> "{where}/uv.env"\n'
        f'echo "UV_PYTHON_DOWNLOADS=${{UV_PYTHON_DOWNLOADS:-}}" >> "{where}/uv.env"\n'
        f'echo "AGENT_WAREHOUSE_JOB=${{AGENT_WAREHOUSE_JOB:-}}" >> "{where}/uv.env"\n'
        f'echo "PWD=$(pwd -P)" >> "{where}/uv.env"\n'
        f'echo "UV_COMPILE_BYTECODE=${{UV_COMPILE_BYTECODE:-}}" >> "{where}/uv.env"\n'
        'echo "CONDA_PREFIX=${CONDA_PREFIX-unset}" \\\n'
        f'  "UV_INTERNAL__PARENT_INTERPRETER=${{UV_INTERNAL__PARENT_INTERPRETER-unset}}" >> "{where}/uv.unset"\n'
        'echo "uv stand-in: $1"\n'
        'echo "uv stand-in says on stderr: $1" >&2\n'
        'exit "${UV_STAND_IN_EXIT:-0}"\n'
    )
    uv.chmod(0o755)
    return {"UV": str(uv)}


def _uv_runs(where: Path) -> list[list[str]]:
    record = where / "uv.args"
    text = record.read_text() if record.exists() else ""
    return [run.splitlines() for run in text.split("--end--\n")[:-1]]


def _uv_env(where: Path) -> list[str]:
    """The variables the first run of uv was given, and the folder it ran in."""
    return harness._lines(where / "uv.env")[:5]


def uncompiled(folder: Path) -> list[str]:
    """Each module under folder with no .pyc beside it that this Python would read at its import as it is: the magic
    number, invalidated by timestamp, the source's mtime and size (importlib.util.cache_from_source's path)."""
    stale = []
    for source in sorted(folder.rglob("*.py")):
        cached = Path(importlib.util.cache_from_source(str(source)))
        header = cached.read_bytes()[:16] if cached.is_file() else b""
        stat = source.stat()
        current = (
            importlib.util.MAGIC_NUMBER
            + (0).to_bytes(4, "little")
            + (int(stat.st_mtime) & 0xFFFFFFFF).to_bytes(4, "little")
            + (stat.st_size & 0xFFFFFFFF).to_bytes(4, "little")
        )
        if header != current:
            stale.append(str(source.relative_to(folder)))
    return stale


def _no_virtualenv(where: Path) -> Path:
    folder = where / "no-virtualenv"
    folder.mkdir(exist_ok=True)
    (folder / "python3").write_text(NO_VIRTUALENV)
    (folder / "python3").chmod(0o755)
    return folder


def _managed(home: Path, checkout: Path) -> Path:
    """The checkout's own environment, made as uv makes it, before the run: its python a wrapper of the suite's own,
    so the program runs and the launcher has nothing to make first. The environment's folder."""
    data = subprocess.check_output([checkout / "tools" / "env-run", "--data"], env=environment(home), text=True)
    venv = Path(data.strip()) / "venv"
    (venv / "bin").mkdir(parents=True)
    (venv / "bin" / "python").write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    (venv / "bin" / "python").chmod(0o755)
    return venv


def _python_reporting(where: Path, version: str, name: str = "python") -> Path:
    """A Python that says it is `version` when asked as a person asks one (`python --version`), and is the suite's
    own, a virtualenv's, for anything else."""
    python = where / f"reports-{version}" / name
    python.parent.mkdir()
    python.write_text(
        "#!/bin/sh\n"
        f'if [ "$#" -eq 1 ] && [ "$1" = --version ]; then echo "Python {version}"; exit 0; fi\n'
        f'exec "{sys.executable}" "$@"\n'
    )
    python.chmod(0o755)
    return python


def _program(checkout: Path) -> str:
    """The program as the launcher says it, run by its path with no aw on PATH that is it."""
    return shlex.quote(str(checkout / "aw"))


def _jobs(home: Path) -> list[jobs.Job]:
    return jobs.listed(paths.jobs_dir(paths.home(REPO)))


def _said(stderr: str) -> list[str]:
    """What a run said on standard error but the dispatch's line of which fleet it drives, the test's own home."""
    return [line for line in stderr.splitlines() if not line.startswith("aw drives the fleet in ")]


def _ended(job: jobs.Job, within: float = 60) -> dict:
    """The record of job once its run has ended, its lock free."""
    end = time.monotonic() + within
    while jobs.lock_held(job):
        if time.monotonic() > end:
            pytest.fail(f"job {job.id} did not end within {within} seconds")
        time.sleep(0.1)
    return job.read()


# ---------------------------------------------------------------- the run ----


# The third case alone holds that a run started in another repository, whose virtualenv is python3 on PATH, has the
# launcher's step make the checkout's own and never sync that one: the step starts where aw was started.
@pytest.mark.parametrize("kind", ["your virtualenv", "the checkout's own", "the checkout's own, from another project"])
def test_install_runs_the_launcher_s_step_once_as_a_job_that_succeeds(home, tmp_path, kind) -> None:
    checkout = _checkout(tmp_path, "co")
    env = {**_uv(tmp_path), **NO_GIT_CONFIG, **CONDA_AND_PARENT}
    first_on_path: tuple[Path, ...] = ()
    start = tmp_path
    if kind == "your virtualenv":
        env["PYTHON"] = sys.executable
    elif kind == "the checkout's own":
        venv = _managed(home, checkout)
        env["PYTHON"], first_on_path = "", (_no_virtualenv(tmp_path),)
    else:
        venv = _managed(home, checkout)
        start = tmp_path / "project"
        start.mkdir()
        _git(start, "init", "--quiet")
        theirs = start / ".venv"
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(theirs)], check=True, timeout=120)
        env["PYTHON"], first_on_path = "", (theirs / "bin",)
    result = run_launcher(
        "install", home=home, launcher=checkout / "aw", cwd=start, env=env, first_on_path=first_on_path
    )
    assert result.returncode == EXITS["done"], result.stderr
    # Today's just install's words for each kind of environment, from the checkout's top, once.
    [ran] = _uv_runs(tmp_path)
    [made] = _jobs(home)
    if kind == "your virtualenv":
        assert ran[:7] == ["sync", "--locked", "--inexact", "--python", sys.executable, "--group", "control"]
        given = [f"UV_PROJECT_ENVIRONMENT={sys.prefix}", "UV_PYTHON_DOWNLOADS=never"]
    else:
        assert ran == ["sync", "--locked", "--managed-python", "--python", MANAGED, "--group", "control"]
        given = [f"UV_PROJECT_ENVIRONMENT={venv}", "UV_PYTHON_DOWNLOADS=automatic"]
    # The child carries the job's marker (runs/children.py), as the launcher's --install-env asks; uv writes the
    # environment's bytecode, and the checkout's own code is compiled by the environment's Python.
    marked = f"AGENT_WAREHOUSE_JOB={made.id}"
    assert _uv_env(tmp_path) == [*given, marked, f"PWD={checkout}", "UV_COMPILE_BYTECODE=1"]
    # Neither sync is handed conda's base or the parent interpreter, whose Python uv would run (review 447 B4).
    assert harness._lines(tmp_path / "uv.unset") == ["CONDA_PREFIX=unset UV_INTERNAL__PARENT_INTERPRETER=unset"]
    assert uncompiled(checkout / "lib" / "claude_vm") == []
    hook = checkout / ".git" / "hooks" / "pre-commit"
    assert hook.read_bytes() == (REPO / "tools" / "git-hook").read_bytes() and os.access(hook, os.X_OK)
    # The child's lines on the stream it said them on, the hint to link aw among them.
    assert "uv stand-in: sync" in result.stdout.splitlines()
    assert "Installed git's pre-commit hook." in result.stdout.splitlines()
    assert "To run aw from any folder, link it into ~/.local/bin" in result.stdout
    assert _said(result.stderr) == ["uv stand-in says on stderr: sync"]
    # A job, its record succeeded, its text log holding the child's lines.
    record = made.read()
    # The command as typed: the launcher by its path, as the program says it.
    assert (record["verb"], record["outcome"]) == ("install", "succeeded")
    assert record["command"] == f"{_program(checkout)} install"
    log = Path(record["log"]).read_text()
    for line in ("uv stand-in: sync", "uv stand-in says on stderr: sync", "Installed git's pre-commit hook."):
        assert f": {line}\n" in log, log


def test_install_writes_no_job_where_the_fleet_keeps_its_jobs_newer_and_holds_the_fleet_s_lock_alone(
    home, tmp_path
) -> None:
    """install passes the fleet's record's check, the way to a newer program, but writes no job into a jobs store
    numbered above what it reads: one line says so, the fleet's lock is held for its run, and no log is kept (§16.9)."""
    checkout = _checkout(tmp_path, "co")
    where = paths.home(REPO)
    record.write(where, FleetRecord(1, "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b", {**record.KNOWN, "jobs": 2}))
    env = {**_uv(tmp_path), **NO_GIT_CONFIG, "PYTHON": sys.executable}
    result = run_launcher("install", home=home, launcher=checkout / "aw", cwd=tmp_path, env=env)
    assert result.returncode == EXITS["done"], result.stderr
    assert len(_uv_runs(tmp_path)) == 1
    unrecorded = (
        f"{_program(checkout)} install writes no job of its own: this fleet keeps its jobs in format 2, where this"
        " program writes 1, so it holds the fleet's lock alone and keeps no log"
    )
    assert _said(result.stderr) == [unrecorded, "uv stand-in says on stderr: sync"]
    assert not paths.jobs_dir(where).exists() and not paths.logs_dir(where).exists()
    held = (paths.locks_dir(where) / locks.FLEET).read_text().splitlines()[0]
    assert json.loads(held) == {"command": f"{_program(checkout)} install"}


@contextlib.contextmanager
def _a_run(home: Path) -> Iterator[jobs.Job]:
    """A run made in the test's own process that holds the fleet's lock exclusively, as an init does."""
    made = jobs.create(paths.jobs_dir(paths.home(REPO)), "init", "aw init", None, [], {"kind": "terminal"}, True)
    try:
        locks.take(made, "fleet", [], "machine")
        yield made
    finally:
        locks._let_go(jobs._key(made.folder))
        if made._held_here() is not None:
            jobs.drop(made)


def test_install_is_refused_naming_the_run_that_holds_the_fleet_and_runs_nothing(home, tmp_path) -> None:
    checkout = _checkout(tmp_path, "held")
    env = {"PYTHON": sys.executable, **_uv(tmp_path), **NO_GIT_CONFIG}
    with _a_run(home) as holder:
        result = run_launcher("install", home=home, launcher=checkout / "aw", env=env)
        assert [each.id for each in _jobs(home)] == [holder.id]
    assert (result.returncode, result.stdout) == (EXITS["refused"], "")
    [said] = _said(result.stderr)
    assert said.startswith(f"error: the fleet is held by job {holder.id}, `aw init`, started "), said
    assert said.endswith(f": `{_program(checkout)} cancel {holder.id}` stops it"), said
    assert _uv_runs(tmp_path) == [] and not (checkout / ".git" / "hooks" / "pre-commit").exists()


def test_install_lock_detached_is_uv_lock_alone_in_a_job(home, tmp_path) -> None:
    checkout = _checkout(tmp_path, "lock")
    env = {"PYTHON": sys.executable, **_uv(tmp_path), **NO_GIT_CONFIG}
    result = run_launcher("install", "--lock", "--detach", home=home, launcher=checkout / "aw", env=env)
    assert result.returncode == EXITS["done"], result.stderr
    [made] = _jobs(home)
    # The starter's lines: the job, and how to follow and cancel it.
    assert result.stdout.splitlines()[0] == made.id, result.stdout
    record = _ended(made)
    assert (record["outcome"], record["starter"]) == ("succeeded", {"kind": "detach"})
    assert _uv_runs(tmp_path) == [["lock", "--python", sys.executable]]
    marked = f"AGENT_WAREHOUSE_JOB={made.id}"
    assert _uv_env(tmp_path)[:3] == [f"UV_PROJECT_ENVIRONMENT={sys.prefix}", "UV_PYTHON_DOWNLOADS=never", marked]
    assert not (checkout / ".git" / "hooks" / "pre-commit").exists()
    # Its output is its log alone: each line the child said, once.
    log = Path(record["log"]).read_text()
    assert log.count("uv stand-in: lock") == 1 and log.count("uv stand-in says on stderr: lock") == 1, log


def test_a_failing_uv_fails_the_run_with_exit_status_two(home, tmp_path) -> None:
    checkout = _checkout(tmp_path, "fails")
    env = {"PYTHON": sys.executable, **_uv(tmp_path), "UV_STAND_IN_EXIT": "3", **NO_GIT_CONFIG}
    result = run_launcher("install", home=home, launcher=checkout / "aw", env=env)
    assert result.returncode == EXITS["failed"] == 2, result.stderr
    [made] = _jobs(home)
    assert made.read()["outcome"] == "failed"
    assert len(_uv_runs(tmp_path)) == 1 and not (checkout / ".git" / "hooks" / "pre-commit").exists()


def _sleeping_uv(where: Path) -> dict[str, str]:
    """A uv that writes its pid once it has begun, says one line and sleeps a minute; at a SIGINT it writes that it had
    one and ends as uv does at a Ctrl-C, 130: the variable that names it, for env."""
    uv = where / "uv-bin" / "uv"
    uv.parent.mkdir(parents=True)
    uv.write_text(
        "#!/bin/sh\n"
        f"trap 'echo interrupted > \"{where}/uv.stopped\"; exit 130' INT\n"
        f'echo "$$" > "{where}/uv.pid"\n'
        'echo "uv stand-in: $1"\n'
        "sleep 60\n"
    )
    uv.chmod(0o755)
    return {"UV": str(uv)}


def _gone(pid: int, within: float = 10) -> bool:
    end = time.monotonic() + within
    while time.monotonic() < end:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


def test_a_ctrl_c_stops_uv_at_once_and_the_run_is_cancelled(home, tmp_path) -> None:
    # The child's group is its own, so a terminal's Ctrl-C, sent to the program's group, reaches uv only through the
    # body (and C14's cancel is the same SIGINT): well inside the grace, never killed at its end.
    checkout = _checkout(tmp_path, "stopped")
    env = environment(home, {"PYTHON": sys.executable, **_sleeping_uv(tmp_path), **NO_GIT_CONFIG})
    begun = tmp_path / "uv.pid"
    with open(tmp_path / "err", "wb") as err:
        process = subprocess.Popen(
            [str(checkout / "aw"), "install"],
            cwd=tmp_path,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=err,
            env=env,
            process_group=0,
            preexec_fn=harness._default_signals,  # only signal, safe beside xdist's thread
        )
    try:
        end = time.monotonic() + 60
        while not begun.exists() or not begun.read_text().strip():
            assert process.poll() is None, (tmp_path / "err").read_text()
            assert time.monotonic() < end, "the stand-in uv never began"
            time.sleep(0.05)
        uv = int(begun.read_text())
        sent = time.monotonic()
        os.killpg(process.pid, signal.SIGINT)
        try:
            status = process.wait(timeout=STOP_GRACE / 2)
        except subprocess.TimeoutExpired:
            pytest.fail(f"aw install did not end within {STOP_GRACE / 2} s of a Ctrl-C: uv was never stopped")
        took = time.monotonic() - sent
    finally:
        if process.poll() is None:
            harness._end(process)
    said = (tmp_path / "err").read_text()
    assert status == EXITS["cancelled"] == 130, said
    assert took < STOP_GRACE / 3, took
    # uv had the SIGINT, and ended of it, by itself.
    assert (tmp_path / "uv.stopped").read_text() == "interrupted\n"
    assert _gone(uv)
    [made] = _jobs(home)
    record = made.read()
    assert (record["outcome"], record["why"], record["exit"]) == ("cancelled", BY_CTRL_C, 130)
    assert "uv stand-in: sync" in Path(record["log"]).read_text()


def test_install_s_own_folder_outside_the_fleet_is_removed_where_a_sigterm_ends_its_run(home, tmp_path) -> None:
    """Review 282, 2: the run that writes no job into the fleet removes the folder its job is in at its end, as it
    removes its own directory, a SIGTERM's end included: the temporary directory is left empty (§16.3)."""
    checkout = _checkout(tmp_path, "killed")
    where = paths.home(REPO)
    record.write(where, FleetRecord(1, "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b", {**record.KNOWN, "jobs": 2}))
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    given = {"PYTHON": sys.executable, **_sleeping_uv(tmp_path), **NO_GIT_CONFIG, "TMPDIR": str(scratch)}
    env = environment(home, given)
    begun = tmp_path / "uv.pid"
    with open(tmp_path / "err", "wb") as err:
        process = subprocess.Popen(
            [str(checkout / "aw"), "install"],
            cwd=tmp_path,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=err,
            env=env,
            process_group=0,
            preexec_fn=harness._default_signals,  # only signal, safe beside xdist's thread
        )
    try:
        end = time.monotonic() + 60
        while not begun.exists() or not begun.read_text().strip():
            assert process.poll() is None, (tmp_path / "err").read_text()
            assert time.monotonic() < end, "the stand-in uv never began"
            time.sleep(0.05)
        assert [each.name[:11] for each in scratch.iterdir() if each.name.startswith("aw-install-")] == ["aw-install-"]
        os.killpg(process.pid, signal.SIGTERM)
        status = process.wait(timeout=STOP_GRACE)
    finally:
        if process.poll() is None:
            harness._end(process)
    assert status == -signal.SIGTERM, (tmp_path / "err").read_text()
    assert sorted(each.name for each in scratch.iterdir()) == []
    assert not paths.jobs_dir(where).exists()


def test_install_s_own_folder_goes_where_its_run_never_began_and_a_detached_one_is_told_its_own_line(
    monkeypatch, capsys, home, tmp_path
) -> None:
    """Review 283, 4 and 6: the folder made for a run the fleet's lock refuses is removed (_ran's own end, before any
    run); and a detached run on that road is told the line it was typed as, --rollback kept, at a terminal."""
    where = paths.home(REPO)
    record.write(where, FleetRecord(1, "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b", {**record.KNOWN, "jobs": 2}))
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    draft = types.SimpleNamespace(command="aw install --rollback", values={"rollback": True})
    with _a_run(home), pytest.raises(locks.Held):
        install._ran(draft, None, where, False)
    assert list(scratch.iterdir()) == []
    capsys.readouterr()
    assert install._ran(draft, None, where, True) == EXITS["refused"]
    kept = "its jobs in format 2, where this program writes 1"
    away = said(install.UNRECORDED_AWAY, {"kept": kept, "line": Line("install", {"rollback": True})})
    assert capsys.readouterr().err == away + "\n"
    assert "install --rollback at a terminal" in away and list(scratch.iterdir()) == []


# ---------------------------------------------------------------- refused before the run ----


def _in_process(monkeypatch, capsys, root: Path, *words: str) -> tuple[int, list[str]]:
    """aw install with words in this process, its program root root: the status and what it said on standard error."""
    monkeypatch.setattr(install, "PROGRAM_ROOT", root)
    status = main.main([str(REPO / "tools" / "aw"), "install", *words])
    return status, _said(capsys.readouterr().err)


def _a_checkout(where: Path) -> Path:
    """A tree D1 tells for a checkout: a justfile and a .git."""
    (where / ".git").mkdir(parents=True)
    (where / "justfile").write_text("")
    return where


@pytest.mark.parametrize(
    ("words", "flags"),
    [
        (("--version", "v3.0.0"), "--version is"),
        (("--newer",), "--newer is"),
        (("--rollback",), "--rollback is"),
        (("--without", "mcp"), "--without is"),
        (("--version=",), "--version is"),
        (("--version", ""), "--version is"),
        (("--without=",), "--without is"),
        (("--without", ""), "--without is"),
        (("--newer", "--lock", "--without", "mcp"), "--newer, --without are"),
    ],
)
def test_the_installed_program_s_options_are_refused_in_a_checkout(monkeypatch, capsys, home, tmp_path, words, flags):
    status, said = _in_process(monkeypatch, capsys, _a_checkout(tmp_path / "co"), *words)
    flag, are = flags.rsplit(" ", 1)
    assert (status, said) == (EXITS["refused"], [IN_A_CHECKOUT.format(flags=flag, are=are)])
    assert _jobs(home) == []


def test_an_installed_program_is_install_py_s_installed_and_a_stray_release_json_leaves_a_checkout(
    monkeypatch, capsys, home, tmp_path
) -> None:
    # Told by its release.json before its .git, as a release is a clone of its tag, in the data folder's releases/:
    # its record is read there before any job (tests/unit/test_aw_install.py holds the rest).
    release = _a_checkout(paths.installed()[2] / "releases" / "v3.0.0")
    (release / "release.json").write_text("{}\n")
    said = NO_RECORD.format(file=release / "release.json")
    assert _in_process(monkeypatch, capsys, release, "--newer") == (EXITS["refused"], [said])
    stray = _a_checkout(tmp_path / "stray")
    (stray / "release.json").write_text("{}\n")
    said = IN_A_CHECKOUT.format(flags="--version", are="is")
    assert _in_process(monkeypatch, capsys, stray, "--version", "v3.0.0") == (EXITS["refused"], [said])
    neither = tmp_path / "neither"
    neither.mkdir()
    assert _in_process(monkeypatch, capsys, neither) == (
        EXITS["refused"],
        [
            f"error: {neither} is neither a checkout of agent-warehouse (a justfile and a .git) nor an installed"
            " release (release.json): aw install has nothing to install"
        ],
    )
    assert _jobs(home) == []


# ---------------------------------------------------------------- the floor ----


def _floor_of_the_project() -> tuple[int, ...]:
    found = re.search(r'^requires-python = ">=(\d+)\.(\d+)"$', (REPO / "pyproject.toml").read_text(), re.MULTILINE)
    assert found, "pyproject.toml's requires-python is >=<major>.<minor>"
    return tuple(int(part) for part in found.groups())


# The versions the launcher's case is asked of, read from requires-python, so the case is held to the floor.
MAJOR, MINOR = _floor_of_the_project()


# Each case beside the fault of the launcher's floor (aw's case of the version) it catches; the high end's is caught by
# python3's case too, whose own is its road.
@pytest.mark.parametrize(
    ("given", "version"),
    [
        # The high end of the "Python 3.1"[0-2] glob, the minor just below the floor.
        ("PYTHON", f"{MAJOR}.{MINOR - 1}.7"),
        # The same glob's low end, 3.10.
        ("PYTHON", "3.10.14"),
        # F7: the "Python 3."[0-9] glob, a minor of one digit.
        ("PYTHON", "3.9.6"),
        # The road of python3 on PATH, PYTHON empty: the floor asked of it, and its sentence naming python3.
        ("python3", f"{MAJOR}.{MINOR - 1}.7"),
    ],
    ids=str,
)
def test_install_env_refuses_a_python_below_the_floor_before_uv_starts(home, tmp_path, version, given) -> None:
    checkout = _checkout(tmp_path, "floor", program="stand-in")
    python = _python_reporting(tmp_path, version, "python" if given == "PYTHON" else "python3")
    env = {**_uv(tmp_path), "AGENT_WAREHOUSE_JOB": JOB, **NO_GIT_CONFIG}
    if given == "PYTHON":
        env["PYTHON"], first_on_path, named = str(python), (), str(python)
    else:
        env["PYTHON"], first_on_path, named = "", (python.parent,), "python3"
    result = run_launcher("--install-env", home=home, launcher=checkout / "aw", env=env, first_on_path=first_on_path)
    assert (result.returncode, result.stdout) == (1, "")
    said = BELOW_THE_FLOOR.format(named=named, version=version, program=_program(checkout))
    assert result.stderr == f"{said}\n"
    assert _uv_runs(tmp_path) == [] and not (checkout / ".git" / "hooks" / "pre-commit").exists()


@pytest.mark.parametrize("version", [f"{MAJOR}.{MINOR}.0", f"{MAJOR}.{MINOR + 1}.2"])
def test_install_env_takes_a_python_at_or_above_the_floor(home, tmp_path, version) -> None:
    checkout = _checkout(tmp_path, "floor", program="stand-in")
    python = _python_reporting(tmp_path, version)
    env = {"PYTHON": str(python), **_uv(tmp_path), "AGENT_WAREHOUSE_JOB": JOB, **NO_GIT_CONFIG}
    result = run_launcher("--install-env", home=home, launcher=checkout / "aw", env=env)
    assert result.returncode == 0, result.stderr
    assert "needs Python" not in result.stdout + result.stderr
    # The Python it named, as that Python says it is: the suite's own, behind the stand-in.
    assert _uv_runs(tmp_path)[0][:5] == ["sync", "--locked", "--inexact", "--python", sys.executable]


def test_aw_install_s_run_fails_with_the_floor_s_sentence_and_no_uv(home, tmp_path) -> None:
    checkout = _checkout(tmp_path, "floor")
    python = _python_reporting(tmp_path, "3.12.7")
    env = {"PYTHON": str(python), **_uv(tmp_path), **NO_GIT_CONFIG}
    result = run_launcher("install", home=home, launcher=checkout / "aw", env=env)
    assert result.returncode == EXITS["failed"], result.stderr
    # The child is the launcher by its path, so it says the program so.
    said = BELOW_THE_FLOOR.format(named=python, version="3.12.7", program=_program(checkout))
    assert _said(result.stderr) == [said]
    [made] = _jobs(home)
    assert made.read()["outcome"] == "failed" and _uv_runs(tmp_path) == []


def test_tools_aw_refuses_below_the_floor_before_it_imports_anything_of_the_checkout_s() -> None:
    tree = ast.parse((REPO / "tools" / "aw").read_text())
    body = [node for node in tree.body if not isinstance(node, ast.Expr)]
    [floor] = [node for node in body if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == "FLOOR"]
    assert ast.literal_eval(floor.value) == _floor_of_the_project()
    # The first if of the file, before the program's own at its end.
    check = next(node for node in body if isinstance(node, ast.If))
    assert ast.unparse(check.test) == "sys.version_info < FLOOR"
    assert ast.unparse(check.body[-1]).startswith("sys.exit(")
    # Before the checkout's lib/ is put on the path, and before any import but the standard library's.
    first_of_ours = next(
        index for index, node in enumerate(body) if "sys.path" in ast.unparse(node) or "claude_vm" in ast.unparse(node)
    )
    assert body.index(check) < first_of_ours
    imports = [node for node in body[: body.index(check)] if isinstance(node, (ast.Import, ast.ImportFrom))]
    assert {alias.name for node in imports for alias in node.names} <= {"annotations", "os", "shlex", "sys", "Path"}


def _below_the_floor() -> tuple[str, str] | None:
    """A real Python below 3.13 on this computer, as the launcher runs it: its path as it says it, and its version."""
    for name in ("python3.12", "python3.11", "python3.10", "python3.9", "/usr/bin/python3"):
        found = shutil.which(name)
        if not found:
            continue
        said = subprocess.run(
            [found, "-I", "-c", "import sys; print(sys.executable); print(*sys.version_info[:3], sep='.')"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if said.returncode != 0:
            continue
        executable, version = said.stdout.split()
        if tuple(int(part) for part in version.split(".")[:2]) < _floor_of_the_project():
            return executable, version
    return None


def test_tools_aw_refuses_a_real_python_below_the_floor_in_just_install_s_sentence(home, tmp_path) -> None:
    old = _below_the_floor()
    if old is None:
        pytest.skip("no Python below 3.13 on this computer")
    executable, version = old
    # A folder a shell would split and that holds a ': the program said as the launcher quotes it.
    checkout = _checkout(tmp_path, "it's old", program="stand-in")
    shutil.copy2(REPO / "tools" / "aw", checkout / "tools" / "aw")
    result = run_launcher("status", home=home, launcher=checkout / "aw", env={"PYTHON": executable})
    assert (result.returncode, result.stdout) == (1, "")
    assert result.stderr == BELOW_THE_FLOOR.format(named=executable, version=version, program=_program(checkout)) + "\n"


# ---------------------------------------------------------------- the launcher's two fixes (review/code/H20.md) ----


def test_a_relative_data_home_names_the_checkout_s_environment_never_the_working_folder_s(home, tmp_path) -> None:
    checkout = _checkout(tmp_path, "relative", program="stand-in")
    # The checkout's folder outside it, under XDG_DATA_HOME, as tools/env-run names it from the kit's home.
    data = subprocess.check_output([checkout / "tools" / "env-run", "--data"], env=environment(home), text=True)
    relative = Path("share") / Path(data.strip()).relative_to(environment(home)["XDG_DATA_HOME"])
    ours = checkout / relative / "venv" / "bin" / "python"
    ours.parent.mkdir(parents=True)
    ours.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    ours.chmod(0o755)
    # The same relative path in the folder aw is run from holds a planted program, which must never run.
    work = tmp_path / "work"
    planted = work / relative / "venv" / "bin" / "python"
    planted.parent.mkdir(parents=True)
    mark = tmp_path / "planted-ran"
    planted.write_text(f"#!/bin/sh\necho planted > '{mark}'\n")
    planted.chmod(0o755)
    env = {"PYTHON": "", **_uv(tmp_path), **NO_GIT_CONFIG}
    result = run_launcher(
        "status",
        home=home,
        launcher=checkout / "aw",
        cwd=work,
        env=env,
        first_on_path=(_no_virtualenv(tmp_path),),
        data_home="share",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == f'{{"checkout": "relative", "prefix": "{sys.prefix}"}}'
    assert not mark.exists() and _uv_runs(tmp_path) == [] and result.stderr == ""


def test_install_on_a_checkout_with_no_environment_yet_syncs_it_once(home, tmp_path) -> None:
    """Review 393's L8: the launcher made the environment first, then aw install's step synced it again. The step
    syncs no second time where the launcher made it as that install started, and only then: an inherited word that it
    was made is never taken."""
    checkout = _checkout(tmp_path, "first")
    _uv(tmp_path)
    uv = tmp_path / "uv-bin" / "uv"
    # This uv makes the environment it syncs, a wrapper of the suite's own Python, as _managed does.
    made = '"$UV_PROJECT_ENVIRONMENT/bin/python"'
    making = (
        f'if [ "$1" = sync ]; then mkdir -p "$UV_PROJECT_ENVIRONMENT/bin"; printf "#!/bin/sh\\nexec %s \\"\\$@\\"\\n"'
        f' "{sys.executable}" > {made}; chmod 755 {made}; fi\n'
    )
    uv.write_text(uv.read_text().replace('exit "${UV_STAND_IN_EXIT:-0}"', making + 'exit "${UV_STAND_IN_EXIT:-0}"'))
    env = {"PYTHON": "", "UV": str(uv), **NO_GIT_CONFIG}
    no_virtualenv = (_no_virtualenv(tmp_path),)
    result = run_launcher(
        "install", home=home, launcher=checkout / "aw", cwd=tmp_path, env=env, first_on_path=no_virtualenv
    )
    assert result.returncode == EXITS["done"], result.stderr
    assert [run[0] for run in _uv_runs(tmp_path)] == ["sync"], _uv_runs(tmp_path)
    assert result.stderr.startswith("This checkout has no Python environment yet: it is made first"), result.stderr
    assert "was made from uv.lock as this install started: it is not synced again." in result.stdout, result.stdout
    # Run again with the word inherited, as from a process the first left it to: the environment is there, and synced.
    venv = Path(_uv_env(tmp_path)[0].split("=", 1)[1])
    again = {**env, "AGENT_WAREHOUSE_ENV_MADE": str(venv / "bin" / "python")}
    result = run_launcher(
        "install", home=home, launcher=checkout / "aw", cwd=tmp_path, env=again, first_on_path=no_virtualenv
    )
    assert result.returncode == EXITS["done"], result.stderr
    assert [run[0] for run in _uv_runs(tmp_path)] == ["sync", "sync"] and "not synced again" not in result.stdout


def test_a_moved_data_home_names_both_folders_before_another_environment_is_made(home, tmp_path) -> None:
    """X48's F13: with XDG_DATA_HOME moved, the launcher made a second whole environment for the checkout, saying only
    that it had none. Where the folder XDG_DATA_HOME unset gives has one, it names both, in one sentence, first; where
    neither has one, it says what it said before."""
    checkout = _checkout(tmp_path, "moved", program="stand-in")
    kept = _managed(home, checkout)
    relative = Path("share") / kept.relative_to(environment(home)["XDG_DATA_HOME"])
    env = {"PYTHON": "", **_uv(tmp_path), **NO_GIT_CONFIG}
    no_virtualenv = (_no_virtualenv(tmp_path),)
    result = run_launcher(
        "status", home=home, launcher=checkout / "aw", env=env, first_on_path=no_virtualenv, data_home="share"
    )
    # The stand-in uv makes no environment, so the run then stops: what it said first is the case.
    assert result.returncode == 1, result.stderr
    said = (
        f"This checkout's own Python environment is in {kept}, but XDG_DATA_HOME names another folder for it,"
        f" {checkout / relative}, which has none yet: one is made there first, from uv.lock, as {_program(checkout)}"
        " install makes it; leave XDG_DATA_HOME unset to run the one it has."
    )
    assert result.stderr.splitlines()[0] == said, result.stderr
    assert [run[0] for run in _uv_runs(tmp_path)] == ["sync"]
    # With no environment where XDG_DATA_HOME unset puts it either, the sentence is the one it was.
    shutil.rmtree(kept)
    result = run_launcher(
        "status", home=home, launcher=checkout / "aw", env=env, first_on_path=no_virtualenv, data_home="share"
    )
    assert result.stderr.splitlines()[0] == (
        f"This checkout has no Python environment yet: it is made first, from uv.lock, as {_program(checkout)} install"
        " makes it."
    ), result.stderr


def test_a_copy_of_the_launcher_outside_its_checkout_says_so_in_one_sentence(home, tmp_path) -> None:
    folder = tmp_path / "bin"
    folder.mkdir()
    copy = folder / "aw"
    shutil.copy2(LAUNCHER, copy)
    for words in (("status",), ("install",), ("--install-env",)):
        result = run_launcher(*words, home=home, launcher=copy, cwd=tmp_path)
        assert (result.returncode, result.stdout) == (1, "")
        assert result.stderr == COPIED.format(launcher=folder.resolve() / "aw") + "\n"


RELEASE_NOT_WHOLE = (
    "error: {release} is a release aw install made, and its environment, {release}/.venv, is not whole, so it is not"
    " run: run the installed program, ~/.local/bin/aw, whose aw install syncs the release it runs again"
)


def test_the_launcher_in_a_release_runs_its_own_environment_and_never_makes_a_checkout_s_or_a_hook(home, tmp_path):
    """I11, from K23a: the agents' server ran a release's launcher, which made a checkout's environment under the data
    folder's checkouts/ and wrote git's hook into the release. Started in a release, the launcher runs the release's own
    .venv on its tools/aw, isolated, as ~/.local/bin/aw does, where install.py's stamp says it is whole, and refuses
    otherwise, naming ~/.local/bin/aw; neither starts uv nor writes a hook."""
    data = Path(environment(home)["XDG_DATA_HOME"]) / paths.NAME
    release = _checkout(data / paths.RELEASES, "v3.0.0", program="stand-in")
    (release / install.RELEASE_FILE).write_text("{}\n")
    assert paths.kind(release) == "installed"
    venv = release / install.ENVIRONMENT
    (venv / "bin").mkdir(parents=True)
    (venv / "bin" / "python").write_text(
        '#!/bin/sh\nprintf "%s\\n" "${AGENT_WAREHOUSE_JOB-unset} ${AGENT_WAREHOUSE_ENV_MADE-unset}" "$@"'
        f' > "{tmp_path}/ran"\necho "the release\'s own python"\n'
    )
    (venv / "bin" / "python").chmod(0o755)
    env = {"PYTHON": "", **_uv(tmp_path), **NO_GIT_CONFIG}
    no_virtualenv = (_no_virtualenv(tmp_path),)
    hook = release / ".git" / "hooks" / "pre-commit"
    # Not whole: no stamp, so a sync that ended early is never run.
    result = run_launcher("status", home=home, launcher=release / "aw", env=env, first_on_path=no_virtualenv)
    assert (result.returncode, result.stdout) == (1, ""), result.stderr
    assert result.stderr == RELEASE_NOT_WHOLE.format(release=release) + "\n"
    assert not (tmp_path / "ran").exists()
    (venv / install.STAMP).write_text("")
    # status holds the release told before pick; --install-env and install --lock, each a branch the launcher takes
    # before pick, hold it before them too: a check placed after either would sync and write the hook there. An
    # inherited job's marker, and an environment said made, reach none of them (§16.8).
    marked = {**env, "AGENT_WAREHOUSE_JOB": "0123456789abcdef", "AGENT_WAREHOUSE_ENV_MADE": "1"}
    for words in (("status", "--json"), ("--install-env",), ("install", "--lock")):
        result = run_launcher(*words, home=home, launcher=release / "aw", env=marked, first_on_path=no_virtualenv)
        assert (result.returncode, result.stdout) == (0, "the release's own python\n"), result.stderr
        assert harness._lines(tmp_path / "ran") == ["unset unset", "-I", str(release / "tools" / "aw"), *words]
    assert _uv_runs(tmp_path) == [] and not hook.exists() and not (data / paths.CHECKOUTS).exists()


# ---------------------------------------------------------------- the bytecode ----


def compile_error(path: Path) -> str:
    """What the compiler says of the module at path, as tools/bytecode.py names it."""
    try:
        compile(path.read_bytes(), str(path), "exec", dont_inherit=True)
    except SyntaxError as error:
        return f"{type(error).__name__}: {error}"
    raise AssertionError(f"{path} compiles")


def test_bytecode_compiles_every_module_under_its_folder_to_what_an_import_reads(tmp_path) -> None:
    folder = tmp_path / "claude_vm"
    (folder / "cli").mkdir(parents=True)
    for name in ("__init__.py", "a.py", "cli/__init__.py", "cli/b.py"):
        (folder / name).write_text(f"NAME = {name!r}\n")
    assert load_module(REPO / "tools" / "bytecode.py", register=False).failed(folder) is None
    assert uncompiled(folder) == []
    (folder / "a.py").write_text("NAME = 'another, of another size'\n")
    assert uncompiled(folder) == ["a.py"]
    assert load_module(REPO / "tools" / "bytecode.py", register=False).failed(folder) is None
    assert uncompiled(folder) == []


# A module that does not compile, beside tools/bytecode.py's other road: a .pyc it cannot write (OSError).
BROKEN = {"a syntax error": b"def b(:\n"}


@pytest.mark.parametrize("fault", [*BROKEN, "no folder for its .pyc"])
def test_bytecode_names_the_first_module_that_does_not_compile_in_one_line(tmp_path, fault) -> None:
    folder = tmp_path / "claude_vm"
    folder.mkdir()
    (folder / "a.py").write_text("A = 1\n")
    broken = folder / "b.py"
    broken.write_bytes(BROKEN.get(fault, b"B = 1\n"))
    (folder / "c.py").write_text("C = 1\n")
    if fault not in BROKEN:
        (folder / "__pycache__").write_text("a file where its folder would be\n")
    line = load_module(REPO / "tools" / "bytecode.py", register=False).failed(folder)
    if fault in BROKEN:
        assert line == f"error: {broken} does not compile: {compile_error(broken)}"
        # The modules before it compiled, none after it.
        assert uncompiled(folder) == ["b.py", "c.py"]
    else:
        assert line is not None and line.startswith(f"error: {folder / 'a.py'} was not compiled: [Errno "), line
    assert "\n" not in line


def test_install_env_fails_naming_a_module_that_does_not_compile_once_the_hook_is_in_place(home, tmp_path) -> None:
    checkout = _checkout(tmp_path, "broken", program="stand-in")
    (checkout / "lib" / "claude_vm").mkdir(parents=True)
    broken = checkout / "lib" / "claude_vm" / "broken.py"
    broken.write_text("def broken(:\n")
    env = {"PYTHON": sys.executable, **_uv(tmp_path), "AGENT_WAREHOUSE_JOB": JOB, **NO_GIT_CONFIG}
    result = run_launcher("--install-env", home=home, launcher=checkout / "aw", env=env)
    assert result.returncode == 1, result.stderr
    named = f"error: lib/claude_vm/broken.py does not compile: {compile_error(broken)}"
    assert result.stderr.splitlines() == ["uv stand-in says on stderr: sync", named]
    assert len(_uv_runs(tmp_path)) == 1 and os.access(checkout / ".git" / "hooks" / "pre-commit", os.X_OK)


# uv writes the path an environment was synced by into the first line of each command it installs, and make venv synced
# through the checkout's .venv link, so every command named the link and broke when it went; a sync that installs
# nothing rewrites none. install_env reinstalls each locked package with such a command (tools/stale_scripts.py), and
# only those: pip's own, from making the environment, would be reinstalled on every run and never change. Carried from
# test_justfile.py by K14, when just install became aw install's: the step runs in a checkout of the test's own.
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


def test_stale_scripts_looks_only_at_the_default_groups(tmp_path: Path) -> None:
    # A package only the add-on's group control brings (segno, with a command), which just install names apart from
    # the default groups, is not read: a stale command of it in a virtualenv of yours stays, and nothing runs it.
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


def _install_env(home: Path, checkout: Path, python: Path, uv: Path) -> subprocess.CompletedProcess[str]:
    """The launcher's install step, as aw install's run starts it, in a checkout of the test's own."""
    env = {"PYTHON": str(python), "UV": str(uv), "AGENT_WAREHOUSE_JOB": JOB, **NO_GIT_CONFIG}
    return run_launcher("--install-env", home=home, launcher=checkout / "aw", env=env)


def test_install_reinstalls_a_package_whose_commands_start_another_python(home, tmp_path: Path) -> None:
    checkout = _checkout(tmp_path, "stale", program="stand-in")
    python, command, link = _environment_naming_its_link(tmp_path)
    uv, record = _fixing_uv(tmp_path, fixes=True)
    result = _install_env(home, checkout, python, uv)
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"1 command in [{command.parent}] starts a Python outside it" in result.stderr
    assert f"  {link}/bin/python: pytest" in result.stderr
    first_run = record.read_text().splitlines()
    assert len(first_run) == 1, first_run
    assert first_run[0].endswith(f"--python {python} --group control --reinstall-package pytest"), first_run
    assert command.read_text().startswith(f"#!{python.parent}/python\n")
    # Fixed, so the next install reinstalls nothing.
    again = _install_env(home, checkout, python, uv)
    assert again.returncode == 0, again.stdout + again.stderr
    assert "--reinstall-package" not in record.read_text().splitlines()[-1]
    assert "Python outside" not in again.stderr


def test_install_fails_when_the_reinstall_left_a_command_starting_another_python(home, tmp_path: Path) -> None:
    # Said, rather than reinstalled again on every install; and the git hook, which comes after, is not put in place.
    checkout = _checkout(tmp_path, "stale", program="stand-in")
    python, command, _ = _environment_naming_its_link(tmp_path)
    uv, _ = _fixing_uv(tmp_path, fixes=False)
    result = _install_env(home, checkout, python, uv)
    assert result.returncode != 0
    assert (
        f"error: after the reinstall, 1 command in [{command.parent}] still starts a Python outside it" in result.stderr
    )
    assert not (checkout / ".git" / "hooks" / "pre-commit").exists()
