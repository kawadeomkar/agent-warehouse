"""aw install brings the installed program to a signed release (lib/claude_vm/cli/install.py;
docs/architecture/engine.md §16.3).

With a repository the test makes, its releases tagged and signed by keys of the test's own and published as a bare
repository in the test's own directory, the system's own git and ssh-keygen, a stand-in uv that records its words and
makes the release's environment a wrapper of the suite's Python, and HOME, the XDG folders and AGENT_WAREHOUSE_HOME in
the test's own home: a first install, `aw install --from .` in a clone of a tag, makes the release's folder, its
release.json, its environment by its real path on --python 3.14, the launcher and the link current; the installed
program's `aw install` brings it to the newest release, or --version's, the release before kept; a tag the running
release's signers do not allow leaves no folder and the link and the launcher as they were; a run killed between the
clone and the rename leaves the old release running; a run that holds the fleet's lock refuses it; --from and H15's
options are refused where they do not apply. After every case nothing is written outside the test's homes, and the
data folder's vault-key, beside releases/, is byte for byte what it was (review/trim-rulings.md, V2-2).
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import harness
import pytest
from aw_kit import LAUNCHER, environment, run_launcher
from harness import GIT_ENV, REPO

from claude_vm.cli import install, main
from claude_vm.fleet import paths
from claude_vm.runs import job as jobs
from claude_vm.runs import locks
from claude_vm.schema.words import EXITS

PRINCIPAL = "releases@agent-warehouse"
# The words a release's sync gives uv: its lock, a uv-managed CPython 3.14, the mcp group alone of the groups.
SYNC = ["sync", "--locked", "--managed-python", "--python", "3.14", "--no-default-groups"]
TOOLS = ("env-run", "aw", "git-hook", "stale_scripts.py")


@dataclass
class World:
    """The test's world: its folder, its home, the data folder, the bare repository the releases are published in,
    the working repository they are made in, the owner's key and a stranger's, the stand-in uv's folder, and the key
    file's bytes."""

    top: Path
    home: Path
    data: Path
    source: Path
    work: Path
    owner: Path
    stranger: Path
    uv: Path
    key: bytes


def _git(cwd: Path, *words: str) -> str:
    done = subprocess.run(
        ["git", *words], cwd=cwd, env={**os.environ, **GIT_ENV}, capture_output=True, text=True, timeout=120
    )
    assert done.returncode == 0, done.stderr
    return done.stdout


def _key(where: Path, name: str) -> Path:
    key = where / name
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", name, "-f", str(key)], check=True, timeout=60)
    return key


def _line(key: Path) -> str:
    return f'{PRINCIPAL} namespaces="git" {Path(f"{key}.pub").read_text().strip()}\n'


def _release(world: World, tag: str, key: Path, signers: Path) -> None:
    """A commit of the working repository whose release_signers allows signers' key, tagged tag and signed with key,
    published in the bare repository."""
    (world.work / "release_signers").write_text("# the test's own\n" + _line(signers))
    (world.work / "NEWS").write_text(f"{tag}\n")
    _git(world.work, "add", "-A")
    _git(world.work, "commit", "-q", "-m", tag)
    _git(world.work, "-c", "gpg.format=ssh", "-c", f"user.signingkey={key}", "tag", "-s", "-m", f"release {tag}", tag)
    _git(world.work, "push", "-q", str(world.source), "main", tag)


def _uv(where: Path) -> Path:
    """A uv that records its words, the variables it is given and where it ran; makes the environment it is given a
    wrapper of the suite's Python, so that the release runs; with UV_STAND_IN_SLEEP set, writes its pid and sleeps
    first. Its folder, for first_on_path."""
    folder = where / "uv-bin"
    folder.mkdir()
    wrapper = f'#!/bin/sh\nexec "{sys.executable}" "$@"\n'
    (folder / "python").write_text(wrapper)
    (folder / "uv").write_text(
        "#!/bin/sh\n"
        f'{{ for word in "$@"; do printf "%s\\n" "$word"; done; echo --end--; }} >> "{folder}/uv.args"\n'
        f'echo "UV_PROJECT_ENVIRONMENT=${{UV_PROJECT_ENVIRONMENT:-}}" >> "{folder}/uv.env"\n'
        f'echo "UV_PYTHON_DOWNLOADS=${{UV_PYTHON_DOWNLOADS:-}}" >> "{folder}/uv.env"\n'
        f'echo "PWD=$(pwd -P)" >> "{folder}/uv.env"\n'
        f'if [ -n "${{UV_STAND_IN_SLEEP:-}}" ]; then echo "$$" > "{folder}/uv.pid"; sleep 60; fi\n'
        'mkdir -p "$UV_PROJECT_ENVIRONMENT/bin"\n'
        f'cp "{folder}/python" "$UV_PROJECT_ENVIRONMENT/bin/python"\n'
        'chmod 755 "$UV_PROJECT_ENVIRONMENT/bin/python"\n'
        'echo "uv stand-in: $1"\n'
    )
    (folder / "uv").chmod(0o755)
    return folder


def _uv_runs(world: World) -> list[list[str]]:
    record = world.uv / "uv.args"
    text = record.read_text() if record.exists() else ""
    return [run.splitlines() for run in text.split("--end--\n")[:-1]]


def _uv_env(world: World) -> list[list[str]]:
    lines = (world.uv / "uv.env").read_text().splitlines()
    return [lines[at : at + 3] for at in range(0, len(lines), 3)]


@pytest.fixture
def world(home: Path, tmp_path: Path) -> Iterator[World]:
    """The world, two releases published, v1.0.0 and v1.1.0, both signed by the owner's key, and the home's
    ~/.local/share a link to a folder beside it, so that a release's path and its real path differ; after the test,
    the data folder's vault-key still byte for byte what it was."""
    keys = tmp_path / "keys"
    keys.mkdir()
    work = tmp_path / "work"
    (work / "tools").mkdir(parents=True)
    _git(work, "init", "-q", "-b", "main")
    shutil.copy2(LAUNCHER, work / "aw")
    for tool in TOOLS:
        shutil.copy2(REPO / "tools" / tool, work / "tools" / tool)
    shutil.copytree(REPO / "lib", work / "lib", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy2(REPO / "uv.lock", work / "uv.lock")
    (work / "justfile").write_text("# a justfile, which makes a clone a checkout\n")
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(tmp_path / "source.git"))
    (home / ".local" / "share.real").mkdir(parents=True)
    (home / ".local" / "share").symlink_to("share.real")
    data = paths.installed()[2]
    data.mkdir(parents=True)
    key = os.urandom(64)
    (data / "vault-key").write_bytes(key)
    owner, stranger = _key(keys, "owner"), _key(keys, "stranger")
    made = World(tmp_path, home, data, tmp_path / "source.git", work, owner, stranger, _uv(tmp_path), key)
    _release(made, "v1.0.0", made.owner, made.owner)
    _release(made, "v1.1.0", made.owner, made.owner)
    yield made
    assert (data / "vault-key").read_bytes() == key


def _outside(world: World) -> dict[str, tuple[int, int, int]]:
    """Every file and folder of the test's directory but its home, the kit's stand-ins and uv's records, as lstat sees
    it, a folder by its mode alone: what a run writes outside the homes shows as a difference. Python's own
    __pycache__, which running a tree's program writes there, is left out."""
    skipped = {world.home, world.home.parent / f"{world.home.name}.stand-ins", world.uv}
    found = {}
    for root, dirs, files in os.walk(world.top):
        dirs[:] = [each for each in dirs if Path(root, each) not in skipped and each != "__pycache__"]
        for each in (*dirs, *files):
            seen = os.lstat(Path(root, each))
            kept = (0, 0) if each in dirs else (seen.st_size, seen.st_mtime_ns)
            found[str(Path(root, each))] = (seen.st_mode, *kept)
    return found


def _first(world: World, *words: str) -> subprocess.CompletedProcess[str]:
    """A first install: a clone of v1.0.0, the person's own, and its own aw install --from . with words."""
    clone = world.top / "clone"
    if not clone.exists():
        _git(world.top, "clone", "-q", "--branch", "v1.0.0", str(world.source), str(clone))
    before = _outside(world)
    result = run_launcher(
        "install", "--from", ".", *words, home=world.home, launcher=clone / "aw", cwd=clone, first_on_path=(world.uv,)
    )
    assert _outside(world) == before
    return result


def _installed(world: World, *words: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    """The installed program's aw, run by the launcher in ~/.local/bin as a person runs it, with words."""
    before = _outside(world)
    result = subprocess.run(
        [str(world.home / ".local" / "bin" / "aw"), *words],
        cwd=world.top,
        env=environment(world.home, env, first_on_path=(world.uv,)),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert _outside(world) == before
    return result


def _current(world: World) -> str:
    return os.readlink(world.data / "current")


def _jobs() -> list[jobs.Job]:
    return jobs.listed(paths.jobs_dir(paths.home(REPO)))


# ---------------------------------------------------------------- a first install, and an update ----


def _installed_first(world: World) -> None:
    result = _first(world)
    assert result.returncode == EXITS["done"], result.stderr
    folder = world.data / "releases" / "v1.0.0"
    real = Path(os.path.realpath(folder))
    assert real != folder and real.parent.parent.parent.name == "share.real"
    assert json.loads((folder / "release.json").read_text()) == {"version": "v1.0.0", "repository": str(world.source)}
    assert paths.kind(folder) == "installed" and paths.kind(world.data / "current") == "installed"
    assert _current(world) == "releases/v1.0.0"
    launcher = world.home / ".local" / "bin" / "aw"
    assert launcher.read_text() == install.launcher_text(world.data) and os.access(launcher, os.X_OK)
    assert len(launcher.read_text().splitlines()) == 2
    assert _uv_runs(world) == [[*SYNC, "--group", "mcp"]]
    assert _uv_env(world) == [[f"UV_PROJECT_ENVIRONMENT={real}/.venv", "UV_PYTHON_DOWNLOADS=automatic", f"PWD={real}"]]
    assert [each.read()["outcome"] for each in _jobs()] == ["succeeded"]


def test_a_first_install_from_a_clone_of_a_tag_makes_the_release_its_environment_the_launcher_and_the_link(
    world,
) -> None:
    _installed_first(world)
    # The person's clone is left a checkout, with no release.json: the release is a fresh clone under releases/.
    assert not (world.top / "clone" / "release.json").exists()
    assert paths.kind(world.top / "clone") == "checkout"


def test_the_installed_program_goes_to_the_newest_release_or_another_and_keeps_the_one_before(world) -> None:
    _installed_first(world)
    newer = _installed(world, "install", "--without", "mcp")
    assert newer.returncode == EXITS["done"], newer.stderr
    assert _current(world) == "releases/v1.1.0"
    assert (world.data / "releases" / "v1.0.0" / "release.json").is_file()
    said = newer.stdout.splitlines()
    assert f"aw is now v1.1.0, in {world.data / 'releases' / 'v1.1.0'}." in said, newer.stdout
    assert f"The release before, in {world.data / 'releases' / 'v1.0.0'}, is kept." in said, newer.stdout
    assert any(each.startswith("Nothing removes a release's folder yet") for each in said), newer.stdout
    assert _uv_runs(world)[-1] == SYNC
    # Back to the one before, by its version with no v; then to it again, which installs nothing.
    back = _installed(world, "install", "--version", "1.0.0")
    assert back.returncode == EXITS["done"], back.stderr
    assert _current(world) == "releases/v1.0.0" and _uv_runs(world)[-1] == [*SYNC, "--group", "mcp"]
    again = _installed(world, "install", "--version", "v1.0.0")
    assert again.returncode == EXITS["done"], again.stderr
    assert f"v1.0.0 is the release installed now, in {world.data / 'releases' / 'v1.0.0'}: nothing to install." in (
        again.stdout.splitlines()
    )
    assert len(_uv_runs(world)) == 3
    assert [each.read()["outcome"] for each in _jobs()] == ["succeeded"] * 4


# ---------------------------------------------------------------- what is refused ----


def test_a_tag_the_running_release_does_not_allow_leaves_no_folder_and_the_link_and_launcher_as_they_were(
    world,
) -> None:
    """The newest tag signed by a key the running release's signers file does not name, though its own names it."""
    _installed_first(world)
    _release(world, "v1.2.0", world.stranger, world.stranger)
    launcher = (world.home / ".local" / "bin" / "aw").read_bytes()
    result = _installed(world, "install")
    assert result.returncode == EXITS["failed"], result.stderr
    assert "No principal matched" in result.stderr, result.stderr
    assert not (world.data / "releases" / "v1.2.0").exists()
    assert _current(world) == "releases/v1.0.0"
    assert (world.home / ".local" / "bin" / "aw").read_bytes() == launcher
    assert len(_uv_runs(world)) == 1
    # Named, the release the running one allows is still taken.
    taken = _installed(world, "install", "--version", "v1.1.0")
    assert taken.returncode == EXITS["done"], taken.stderr
    assert _current(world) == "releases/v1.1.0"


def test_a_run_killed_between_the_clone_and_the_rename_leaves_the_old_release_running(world) -> None:
    _installed_first(world)
    launcher = world.home / ".local" / "bin" / "aw"
    text = launcher.read_bytes()
    begun = world.uv / "uv.pid"
    env = environment(world.home, {"UV_STAND_IN_SLEEP": "1"}, first_on_path=(world.uv,))
    with open(world.uv / "err", "wb") as err:
        process = subprocess.Popen(
            [str(launcher), "install"],
            cwd=world.top,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=err,
            process_group=0,
        )
    try:
        end = time.monotonic() + 120
        while not begun.exists() or not begun.read_text().strip():
            assert process.poll() is None, (world.uv / "err").read_text()
            assert time.monotonic() < end, "uv never began"
            time.sleep(0.05)
        os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=30)
    finally:
        if process.poll() is None:
            harness._end(process)
        with contextlib.suppress(ProcessLookupError, ValueError):
            os.killpg(int(begun.read_text()), signal.SIGKILL)
    # The clone was made and checked, and nothing after it: the link, the launcher and the release running as they were.
    assert (world.data / "releases" / "v1.1.0" / "NEWS").is_file()
    assert not (world.data / "releases" / "v1.1.0" / "release.json").exists()
    assert _current(world) == "releases/v1.0.0" and launcher.read_bytes() == text
    begun.unlink()
    # The next run takes the folder left over in its stride.
    result = _installed(world, "install")
    assert result.returncode == EXITS["done"], result.stderr
    assert _current(world) == "releases/v1.1.0"
    assert json.loads((world.data / "releases" / "v1.1.0" / "release.json").read_text())["version"] == "v1.1.0"


@contextlib.contextmanager
def _a_run() -> Iterator[jobs.Job]:
    """A run made in the test's own process that holds the fleet's lock exclusively, as an init does."""
    made = jobs.create(paths.jobs_dir(paths.home(REPO)), "init", "aw init", None, [], {"kind": "terminal"}, True)
    try:
        locks.take(made, "fleet", [], "machine")
        yield made
    finally:
        for _, held, _ in locks._TAKEN.pop(jobs._key(made.folder), []):
            os.close(held)
        if made._held_here() is not None:
            jobs.drop(made)


def test_install_is_refused_while_a_run_holds_the_fleet_s_lock_and_fetches_nothing(world) -> None:
    _installed_first(world)
    with _a_run() as holder:
        result = _installed(world, "install")
    assert result.returncode == EXITS["refused"], result.stderr
    assert f"error: the fleet is held by job {holder.id}, `aw init`, started " in result.stderr, result.stderr
    assert not (world.data / "releases" / "v1.1.0").exists()
    assert _current(world) == "releases/v1.0.0" and len(_uv_runs(world)) == 1


def _in_process(monkeypatch, capsys, root: Path, *words: str) -> tuple[int, list[str]]:
    """aw install with words in this process, its program root root: the status and what it said on standard error."""
    monkeypatch.setattr(install, "PROGRAM_ROOT", root)
    status = main.main([str(REPO / "tools" / "aw"), "install", *words])
    return status, [each for each in capsys.readouterr().err.splitlines() if not each.startswith("aw drives ")]


def _a_tree(where: Path) -> Path:
    (where / ".git").mkdir(parents=True)
    (where / "justfile").write_text("")
    return where


def test_from_and_what_h15_builds_are_refused_where_they_do_not_apply(monkeypatch, capsys, home, tmp_path) -> None:
    release = _a_tree(paths.installed()[2] / "releases" / "v3.0.0")
    (release / "release.json").write_text('{"version": "v3.0.0", "repository": "/nowhere"}\n')
    clone, other = _a_tree(tmp_path / "clone"), _a_tree(tmp_path / "other")
    cases = {
        (release, "--from", str(release)): "error: --from is a first install's, in the clone of a release's tag: the"
        " installed program fetches its releases itself, with aw install",
        (release, "--rollback"): "error: --rollback is not built yet (card H15 builds it)",
        (clone, "--from", str(clone), "--newer", "--rollback"): "error: --newer, --rollback are not built yet (card H15"
        " builds them)",
        (clone, "--from", str(other)): f"error: --from names {other}, which is not the tree of the aw that runs,"
        f" {clone}: a first install runs the clone's own aw, in that clone",
        (clone, "--from", str(clone), "--version", "v3.0.0", "--lock"): "error: --version, --lock are not taken with"
        " --from, which installs the release its clone has checked out",
    }
    for (root, *words), sentence in cases.items():
        assert _in_process(monkeypatch, capsys, root, *words) == (EXITS["refused"], [sentence]), words
    assert _jobs() == [] and not (paths.installed()[2] / "current").exists()


def test_a_first_install_from_a_clone_that_is_at_no_one_release_s_tag_fails_and_writes_nothing(world) -> None:
    clone = world.top / "clone"
    _git(world.top, "clone", "-q", "--branch", "main", str(world.source), str(clone))
    _git(clone, "-c", "user.name=x", "-c", "user.email=x@x", "commit", "-q", "--allow-empty", "-m", "past the tag")
    result = _first(world)
    assert result.returncode == EXITS["failed"], result.stderr
    assert f"error: {clone} has not checked out one release's tag (it is at none): clone the tag itself." in (
        result.stderr.splitlines()
    )
    assert not (world.data / "releases").exists() and not (world.data / "current").exists()
    assert not (world.home / ".local" / "bin" / "aw").exists() and _uv_runs(world) == []
