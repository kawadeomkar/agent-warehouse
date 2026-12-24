"""aw install brings the installed program to a signed release (lib/claude_vm/cli/install.py;
docs/architecture/engine/3-cli.md §16.3).

With a repository the test makes, its releases tagged and signed by keys of the test's own and published as a bare
repository in the test's own directory, the system's own git and ssh-keygen, a stand-in uv that records its words and
makes the release's environment a wrapper of the suite's Python, and HOME, the XDG folders and AGENT_WAREHOUSE_HOME in
the test's own home: a first install, `aw install --from .` in a clone of a tag, makes the release's folder, its
release.json, its environment by its real path on --python 3.14, the launcher and the link current; the installed
program's `aw install` brings it to the newest release, or --version's, the release before kept; a tag the running
release's signers do not allow leaves no folder and the link and the launcher as they were; a run killed between the
clone and the rename leaves the old release running; a run that holds the fleet's lock refuses it; --from and H15's
options, and --lock in the installed program, are refused where they do not apply; aw help prints the table's words
alike in the installed program and in the clone of its tag, a checkout. H15's and H15a's: --newer says the newer
release and the interpreter as the stand-in uv knows it, with no run, so while a run holds the fleet, changing nothing;
--rollback goes back to the newest release kept older, checked as kept, refused across a format the older release
does not read, as --version back is, and a run cancelled while the older release answers switches nothing; step 6
asks uv for the newest patch, its refusal no failed install; uv is never asked to uninstall; aw --version says the
release or the checkout, and the interpreter; no start of the installed program writes a file, handed a
job's marker or not. After every case nothing is
written outside the test's homes, and the data folder's vault-key, beside releases/, is byte for byte what it was
(review/trim-rulings.md, V2-2).
"""

from __future__ import annotations

import asyncio
import contextlib
import fcntl
import json
import os
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import sysconfig
import time
import types
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TextIO

import harness
import pytest
from aw_kit import LAUNCHER, environment, on_path, run_launcher
from harness import GIT_ENV, REPO
from test_aw_cli_help import THIS_CHECKOUT, TODAYS_FILES
from test_aw_install_checkout import NO_VIRTUALENV, _no_virtualenv, compile_error, uncompiled

from claude_vm import proc
from claude_vm.cli import help as helps
from claude_vm.cli import install, main, parse
from claude_vm.cli import newer as reading
from claude_vm.cli.before import RunWords
from claude_vm.fleet import paths, record
from claude_vm.runs import job as jobs
from claude_vm.runs import locks
from claude_vm.schema.words import EXITS

PRINCIPAL = "releases@agent-warehouse"
# The words a release's sync gives uv: its lock, a uv-managed CPython 3.14, the mcp group alone of the groups.
SYNC = ["sync", "--locked", "--managed-python", "--python", "3.14", "--no-default-groups"]
TOOLS = ("env-run", "aw", "git-hook", "stale_scripts.py", "bytecode.py")
QUIET_SOURCE = (("receive.autogc", "false"), ("maintenance.auto", "false"), ("gc.auto", "0"))
# What the stand-in uv lists of CPython 3.14's downloads (X20a's JSON): 3.14.9, and 3.14.7, the patch it has
# installed; a free-threaded build, which is no patch of the default variant.
KNOWN_PATCH = {
    "key": "cpython-3.14.9-linux-x86_64-gnu",
    "version": "3.14.9",
    "path": None,
    "url": "https://releases.astral.sh/github/python-build-standalone/releases/download/20261021/"
    "cpython-3.14.9%2B20261021-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz",
    "implementation": "cpython",
    "variant": "default",
}
INSTALLED_PATCH = {
    **KNOWN_PATCH,
    "key": "cpython-3.14.7-linux-x86_64-gnu",
    "version": "3.14.7",
    "url": "https://releases.astral.sh/github/python-build-standalone/releases/download/20260929/"
    "cpython-3.14.7%2B20260929-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz",
}
THREADED_PATCH = {
    **KNOWN_PATCH,
    "key": "cpython-3.14.10+freethreaded-linux-x86_64-gnu",
    "version": "3.14.10",
    "variant": "freethreaded",
}
PATCH_KNOWN = "Python 3.14.7, built 2026-09-29; this uv knows 3.14.9, built 2026-10-21: aw install upgrades it."
PATCH_NEWEST = "Python 3.14.7, built 2026-09-29: the newest this uv knows; a newer uv may know a newer patch."
# --newer's reads of uv, in their order.
READS = [
    ["python", "find", "--managed-python", "--system", "3.14"],
    ["python", "find", "--managed-python", "--system", "--show-version", "3.14"],
    ["python", "list", "3.14", "--only-downloads", "--output-format", "json"],
]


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


def _release(world: World, tag: str, key: Path, signers: Path, news: str = "") -> None:
    """A commit of the working repository whose release_signers allows signers' key, tagged tag and signed with key,
    published in the bare repository; with news, its NEWS, the tag moved there where it was."""
    (world.work / "release_signers").write_text("# the test's own\n" + _line(signers))
    (world.work / "NEWS").write_text(news or f"{tag}\n")
    _git(world.work, "add", "-A")
    _git(world.work, "commit", "-q", "-m", tag)
    signing = ("-c", "gpg.format=ssh", "-c", f"user.signingkey={key}")
    _git(world.work, *signing, "tag", "-f", "-s", "-m", f"release {tag}", tag)
    _git(world.work, "push", "-q", "-f", str(world.source), "main", tag)


def _uv(where: Path) -> Path:
    """A uv that records its words, the variables it is given and where it ran, its PATH and GIT_DIR apart, and apart
    again VIRTUAL_ENV, CONDA_PREFIX and UV_INTERNAL__PARENT_INTERPRETER; runs, as real uv 0.13.5 does on a sync, a find
    and a list but its --only-downloads (H53's probes), the Python UV_INTERNAL__PARENT_INTERPRETER names and conda's
    base, CONDA_PREFIX where CONDA_DEFAULT_ENV is base, root or another name than its folder's, or _CONDA_ROOT names
    it; makes the environment it is given a wrapper of the suite's Python (with UV_STAND_IN_NO_MCP set and no --group
    mcp, a virtualenv whose mcp cannot be imported), so that the release runs, which records the path and
    the words it was started with in python.started, and passes over the compile of lib/claude_vm, its path kept in
    compiled.by, unless the file compiles is in this folder; with UV_STAND_IN_SLEEP set, writes its pid and sleeps
    first; with UV_STAND_IN_FAIL set, exits 2. Its python words, recorded apart with VIRTUAL_ENV, CONDA_PREFIX,
    UV_INTERNAL__PARENT_INTERPRETER and PATH, and with the working folder in uv.python.where, read a stand-in of uv's
    folder, running each Python it looks at as uv does: find, uv's own 3.14.7 (UV_STAND_IN_FIND names another path),
    its path or, with --show-version, its version, but without --system the virtualenv VIRTUAL_ENV names, the conda
    environment CONDA_PREFIX names or a .venv in the working folder or one above it up to where, and with
    UV_STAND_IN_NO_PYTHON none of uv's own before an install, then without --managed-python the first python3 on PATH;
    install, which fails with UV_STAND_IN_INSTALL_FAILS; list, the file UV_STAND_IN_LIST or the downloads it knows,
    each python3 on PATH run but with --only-downloads, and refused with --system, which uv's list has not; or upgrade,
    which runs none, as UV_STAND_IN_UPGRADE says ("waits" writes its pid in upgrade.pid and sleeps). Its folder, for
    first_on_path."""
    folder = where / "uv-bin"
    folder.mkdir()
    wrapper = (
        f'#!/bin/sh\necho "$0 $*" >> "{folder}/python.started"\n'
        "for last; do :; done\n"
        'case "${last:-}" in\n'
        f'*/lib/claude_vm) echo "$0" >> "{folder}/compiled.by"; [ -e "{folder}/compiles" ] || exit 0 ;;\n'
        "esac\n"
        f'exec "{sys.executable}" "$@"\n'
    )
    (folder / "python").write_text(wrapper)
    # A real virtualenv of the suite's base Python that reads the suite's packages, but an mcp that cannot be imported.
    (folder / "without-mcp").write_text(
        "#!/bin/sh\n"
        f'"{Path(sys.base_prefix) / "bin" / "python3"}" -m venv --without-pip "$1" || exit 1\n'
        'site=$(echo "$1"/lib/python*/site-packages)\n'
        f'echo \'import site; site.addsitedir("{sysconfig.get_paths()["purelib"]}")\' > "$site/suite.pth"\n'
        'mkdir "$site/mcp"\n'
        'echo \'raise ModuleNotFoundError("No module named mcp")\' > "$site/mcp/__init__.py"\n'
    )
    patch = folder / "uv-python" / "cpython-3.14.7-linux-x86_64-gnu"
    (patch / "bin").mkdir(parents=True)
    (patch / "bin" / "python3.14").write_text("")
    (patch / "BUILD").write_text("20260929\n")
    (patch.parent / "cpython-3.14-linux-x86_64-gnu").symlink_to(patch.name)
    found = patch.parent / "cpython-3.14-linux-x86_64-gnu" / "bin" / "python3.14"
    (folder / "list.json").write_text(json.dumps([KNOWN_PATCH, INSTALLED_PATCH]))
    (folder / "uv").write_text(
        "#!/bin/sh\n"
        "queried() {\n"
        '  p=${UV_INTERNAL__PARENT_INTERPRETER:-}; [ -n "$p" ] && "$p" </dev/null >/dev/null 2>&1\n'
        "  c=${CONDA_PREFIX:-}; case ${CONDA_DEFAULT_ENV:-} in base | root) ;;\n"
        '    "") [ "${_CONDA_ROOT:-}" = "$c" ] || c= ;; "${c##*/}") c= ;; esac\n'
        '  [ -n "$c" ] && "$c/bin/python" </dev/null >/dev/null 2>&1\n'
        "  :\n"
        "}\n"
        'if [ "$1" = python ]; then\n'
        f'  mine="${{UV_STAND_IN_FIND:-{found}}}"\n'
        f'  echo "$*" >> "{folder}/uv.python"; echo "$PWD" >> "{folder}/uv.python.where"\n'
        '  echo "VIRTUAL_ENV=${VIRTUAL_ENV-unset} CONDA_PREFIX=${CONDA_PREFIX-unset}" \\\n'
        '    "UV_INTERNAL__PARENT_INTERPRETER=${UV_INTERNAL__PARENT_INTERPRETER-unset} PATH=$PATH" \\\n'
        f'    >> "{folder}/uv.python.env"\n'
        '  ask() { "$1" </dev/null >/dev/null 2>&1; echo "$1"; }\n'
        "  on_path() { kept=$IFS; IFS=:; for dir in $PATH; do IFS=$kept\n"
        '    [ -x "$dir/python3" ] && { ask "$dir/python3"; [ "$1" = first ] && exit 0; }; done >&3; IFS=$kept; }\n'
        '  case "$2" in\n'
        '    find) queried; case " $* " in *" --system "*) ;; *)\n'
        '      [ -n "${VIRTUAL_ENV:-}" ] && { ask "$VIRTUAL_ENV/bin/python"; exit 0; }\n'
        '      [ -n "${CONDA_PREFIX:-}" ] && { ask "$CONDA_PREFIX/bin/python"; exit 0; }\n'
        f'      above=$PWD; while case $above in "{where}" | "{where}"/*) ;; *) false ;; esac; do\n'
        '        [ -x "$above/.venv/bin/python" ] && { ask "$above/.venv/bin/python"; exit 0; }; above=${above%/*}\n'
        "      done ;; esac\n"
        '      case " $* " in *" --show-version "*) found=3.14.7 ;; *) found=$mine ;; esac\n'
        f'      if [ -z "${{UV_STAND_IN_NO_PYTHON:-}}" ] || [ -e "{folder}/python-installed" ]; then\n'
        '        echo "$found"; exit 0; fi\n'
        '      case " $* " in *" --managed-python "*) ;; *) on_path first 3>&1 ;; esac\n'
        '      echo "error: No interpreter found for Python 3.14 in managed installations" >&2; exit 2 ;;\n'
        '    install) [ -z "${UV_STAND_IN_INSTALL_FAILS:-}" ] || {\n'
        '      echo "error: Failed to install cpython-3.14.9-linux-x86_64-gnu" >&2; exit 2; }\n'
        f'      touch "{folder}/python-installed"; echo "Installed Python 3.14.9 in 886ms" >&2 ;;\n'
        '    list) case " $* " in *" --system "*)\n'
        "      echo \"error: unexpected argument '--system' found\" >&2; exit 2 ;; esac\n"
        '      case " $* " in *" --only-downloads "*) ;; *) queried; on_path every 3>/dev/null ;; esac\n'
        f'      /bin/cat "${{UV_STAND_IN_LIST:-{folder}/list.json}}" ;;\n'
        '    upgrade) case "${UV_STAND_IN_UPGRADE:-}" in\n'
        '      installed) echo "Installed Python 3.14.9 in 886ms" >&2 ;;\n'
        '      offline) echo "error: Failed to install cpython-3.14.9-linux-x86_64-gnu" >&2; exit 1 ;;\n'
        f'      waits) echo "$$" > "{folder}/upgrade.pid"; sleep 60 ;;\n'
        '      *) echo "Python 3.14 is already on the latest supported patch release" >&2 ;;\n'
        "    esac ;;\n"
        "  esac\n"
        "  exit 0\n"
        "fi\n"
        f'{{ for word in "$@"; do printf "%s\\n" "$word"; done; echo --end--; }} >> "{folder}/uv.args"\n'
        f'echo "UV_PROJECT_ENVIRONMENT=${{UV_PROJECT_ENVIRONMENT:-}}" >> "{folder}/uv.env"\n'
        f'echo "UV_PYTHON_DOWNLOADS=${{UV_PYTHON_DOWNLOADS:-}}" >> "{folder}/uv.env"\n'
        f'echo "PWD=$(pwd -P)" >> "{folder}/uv.env"\n'
        f'echo "UV_COMPILE_BYTECODE=${{UV_COMPILE_BYTECODE:-}}" >> "{folder}/uv.env"\n'
        '{ echo "VIRTUAL_ENV=${VIRTUAL_ENV-unset} CONDA_PREFIX=${CONDA_PREFIX-unset}" \\\n'
        f'  "UV_INTERNAL__PARENT_INTERPRETER=${{UV_INTERNAL__PARENT_INTERPRETER-unset}}"; }} >> "{folder}/uv.unset"\n'
        "queried\n"
        f'echo "PATH=$PATH" >> "{folder}/uv.more"\n'
        f'echo "GIT_DIR=${{GIT_DIR-unset}}" >> "{folder}/uv.more"\n'
        'if [ -n "${UV_STAND_IN_FAIL:-}" ]; then exit 2; fi\n'
        f'if [ -n "${{UV_STAND_IN_SLEEP:-}}" ]; then echo "$$" > "{folder}/uv.pid"; sleep 60; fi\n'
        'case " $* " in *" --group mcp "*) ;; *) if [ -n "${UV_STAND_IN_NO_MCP:-}" ]; then\n'
        f'  rm -rf "$UV_PROJECT_ENVIRONMENT"; /bin/sh "{folder}/without-mcp" "$UV_PROJECT_ENVIRONMENT" || exit 1\n'
        '  echo "uv stand-in: $1"; exit 0\n'
        "fi ;; esac\n"
        'mkdir -p "$UV_PROJECT_ENVIRONMENT/bin"\n'
        'rm -f "$UV_PROJECT_ENVIRONMENT/bin/python"\n'
        f'cp "{folder}/python" "$UV_PROJECT_ENVIRONMENT/bin/python"\n'
        'chmod 755 "$UV_PROJECT_ENVIRONMENT/bin/python"\n'
        'echo "uv stand-in: $1"\n'
    )
    (folder / "uv").chmod(0o755)
    return folder


def _uv_runs(world: World) -> list[list[str]]:
    """The words of each sync of the stand-in uv, but the last two, --project and the folder it names, which is the
    real path of the folder the run was in; no word of any run of uv, its python words among them, is uninstall: a
    run reads its patch's standard library for its life (X20a's draft C)."""
    kept = world.uv / "uv.args"
    text = kept.read_text() if kept.exists() else ""
    runs = [run.splitlines() for run in text.split("--end--\n")[:-1]]
    where = [line.removeprefix("PWD=") for each in _uv_env(world) for line in each if line.startswith("PWD=")]
    assert [run[-2:] for run in runs] == [["--project", each] for each in where], runs
    assert not [run for run in [*runs, *_uv_python(world)] if "uninstall" in run], (runs, _uv_python(world))
    return [run[:-2] for run in runs]


def _uv_python(world: World) -> list[list[str]]:
    """The words of each run of the stand-in uv's python."""
    kept = world.uv / "uv.python"
    return [line.split() for line in harness._lines(kept)]


def _uv_env(world: World) -> list[list[str]]:
    record = world.uv / "uv.env"
    lines = harness._lines(record)
    return [lines[at : at + 4] for at in range(0, len(lines), 4)]


@pytest.fixture
def world(home: Path, tmp_path: Path) -> Iterator[World]:
    """The world, two releases published, v1.0.0 and v1.1.0, both signed by the owner's key, and the home's
    ~/.local/share a link to a folder beside it, so that a release's path and its real path differ; after the test,
    the data folder's vault-key still byte for byte what it was. The bare repository's own config keeps git's
    maintenance out of it: git's local transport takes GIT_CONFIG_COUNT, and so GIT_ENV's maintenance.auto, from the
    receive-pack a push starts there (test_a_push_into_the_world_s_source_starts_no_git_maintenance_there)."""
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
    # A uv of the release's tree's own, which a relative entry of PATH would find first: it leaves a mark, and fails.
    (work / "uv").write_text('#!/bin/sh\ntouch "$HOME/tree-uv-ran"\nexit 7\n')
    (work / "uv").chmod(0o755)
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(tmp_path / "source.git"))
    for name, value in QUIET_SOURCE:
        _git(tmp_path / "source.git", "config", name, value)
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
            try:
                seen = os.lstat(Path(root, each))
            except FileNotFoundError:
                continue
            kept = (0, 0) if stat.S_ISDIR(seen.st_mode) else (seen.st_size, seen.st_mtime_ns)
            found[str(Path(root, each))] = (seen.st_mode, *kept)
    return found


def _unchanged_outside(world: World, before: dict[str, tuple[int, int, int]]) -> None:
    """_outside as before, or the paths that differ said: a path gone between the walk's listing and its lstat is one
    the walk did not find."""
    after = _outside(world)
    differ = sorted(path for path in before.keys() | after.keys() if before.get(path) != after.get(path))
    assert not differ, [(path, before.get(path), after.get(path)) for path in differ]


def _first(
    world: World, *words: str, tag: str = "v1.0.0", first: tuple[Path, ...] = (), env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """A first install: a clone of tag (clone/, or clone-<tag>/ for another), the person's own, and its own aw install
    --from . with words, the folders first first on PATH and env's variables."""
    clone = world.top / ("clone" if tag == "v1.0.0" else f"clone-{tag}")
    if not clone.exists():
        _git(world.top, "clone", "-q", "--branch", tag, str(world.source), str(clone))
    before = _outside(world)
    result = run_launcher(
        "install",
        "--from",
        ".",
        *words,
        home=world.home,
        launcher=clone / "aw",
        cwd=clone,
        env=env,
        first_on_path=(*first, world.uv),
    )
    _unchanged_outside(world, before)
    return result


def _installed(
    world: World,
    *words: str,
    env: dict[str, str] | None = None,
    launcher: Path | None = None,
    first: tuple[Path, ...] = (),
    relative: str = "",
    out: int | TextIO = subprocess.PIPE,
    data_home: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    """The installed program's aw, run by the launcher in ~/.local/bin as a person runs it (or by launcher), with
    words, env and the folders first first on PATH, ahead of the stand-in uv; relative, an entry put before them all;
    its standard output to out; data_home, a folder of the test's home, its XDG_DATA_HOME."""
    before = _outside(world)
    run_env = environment(world.home, env, first_on_path=(*first, world.uv))
    if relative:
        run_env["PATH"] = relative + os.pathsep + run_env["PATH"]
    if data_home is not None:
        assert data_home.is_relative_to(world.home), data_home
        run_env["XDG_DATA_HOME"] = str(data_home)
    result = subprocess.run(
        [str(launcher or world.home / ".local" / "bin" / "aw"), *words],
        cwd=world.top,
        env=run_env,
        stdin=subprocess.DEVNULL,
        stdout=out,
        stderr=subprocess.PIPE,
        text=True,
        timeout=180,
        check=False,
    )
    _unchanged_outside(world, before)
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
    assert len(launcher.read_text().splitlines()) == 3
    assert (folder / ".venv" / install.STAMP).read_text() == "v1.0.0\ngroups: mcp\n"
    assert _uv_runs(world) == [[*SYNC, "--group", "mcp"]]
    given = [f"UV_PROJECT_ENVIRONMENT={real}/.venv", "UV_PYTHON_DOWNLOADS=automatic", f"PWD={real}"]
    assert _uv_env(world) == [[*given, "UV_COMPILE_BYTECODE=1"]]
    assert [each.read()["outcome"] for each in _jobs()] == ["succeeded"]
    # Step 6, once the release is switched: uv's newest patch of 3.14, and what changed said.
    assert _uv_python(world) == [["python", "upgrade", "3.14"]]
    assert result.stdout.splitlines()[-1] == "Python 3.14 is on the newest patch this uv knows.", result.stdout


def test_a_first_install_from_a_clone_of_a_tag_makes_the_release_its_environment_the_launcher_and_the_link(
    world,
) -> None:
    (world.uv / "compiles").touch()
    _installed_first(world)
    # X69's finding 2 (card H45).
    real = Path(os.path.realpath(world.data / "releases" / "v1.0.0"))
    assert uncompiled(real / "lib" / "claude_vm") == []
    assert (world.uv / "compiled.by").read_text() == f"{real}/.venv/bin/python\n"
    # The person's clone is left a checkout, with no release.json: the release is a fresh clone under releases/.
    assert not (world.top / "clone" / "release.json").exists()
    assert paths.kind(world.top / "clone") == "checkout"


@pytest.mark.parametrize("road", ["activated", "first on PATH", "conda"])
def test_a_first_install_from_a_clone_with_no_environment_makes_neither_the_clone_s_environment_nor_its_hook(
    world, road
) -> None:
    """X47's finding 1 (card H47): from a clone with no environment of its own, PYTHON unset, the launcher made the
    clone's whole checkout environment, dev and docs among it, and its git hook, before the release's. A first install
    runs on uv's own Python 3.14, which the launcher asks uv for, installed first where uv has none, and syncs the
    release's environment alone, with the mcp group or without it; the release then runs. Never a virtualenv's, whose
    .pth would run: one activated or first on PATH, a .venv above the clone, or CONDA_PREFIX's (reviews 440 and 443)."""
    without, installed = (("--without", "mcp"), False) if road == "first on PATH" else ((), True)
    uvs_own = Path(sys.base_prefix) / "bin" / "python3"
    ours = world.top / "ours"
    subprocess.run([uvs_own, "-m", "venv", "--without-pip", ours], check=True)
    [site] = ours.glob("lib/python*/site-packages")
    (site / "mark.pth").write_text(f"import pathlib; pathlib.Path({str(world.top / 'pth-ran')!r}).touch()\n")
    above = world.top / ".venv" / "bin"
    above.mkdir(parents=True)
    (above / "python").write_text(f'#!/bin/sh\ntouch "{world.top}/.venv/ran"\nexit 1\n')
    (above / "python").chmod(0o755)
    clone = world.top / "clone"
    _git(world.top, "clone", "-q", "--branch", "v1.0.0", str(world.source), str(clone))
    no_virtualenv = world.top / "no-virtualenv"
    no_virtualenv.mkdir()
    (no_virtualenv / "python3").write_text(NO_VIRTUALENV)
    (no_virtualenv / "python3").chmod(0o755)
    data = subprocess.check_output([clone / "tools" / "env-run", "--data"], env=environment(world.home), text=True)
    env = {"PYTHON": "", "UV_STAND_IN_FIND": str(uvs_own), **({} if installed else {"UV_STAND_IN_NO_PYTHON": "1"})}
    first_on_path = (world.uv, ours / "bin") if road != "conda" else (world.uv, no_virtualenv)
    # Another project's uv configuration, where the person started aw: uv never runs there (review 444, B1).
    start, source = clone, "."
    if road == "first on PATH":
        start, source = world.top / "project", str(clone)
        start.mkdir()
        (start / "uv.toml").write_text('python-downloads-json-url = "file:///their-pythons.json"\n')
        (start / "pyproject.toml").write_text('[tool.uv]\npython-downloads-json-url = "file:///their-pythons.json"\n')
    if road == "activated":
        env["VIRTUAL_ENV"] = str(ours)
    elif road == "conda":
        (ours / "conda-meta").mkdir()
        env["CONDA_PREFIX"], env["CONDA_DEFAULT_ENV"] = str(ours), "base"
    before = _outside(world)
    result = run_launcher(
        "install",
        "--from",
        source,
        *without,
        home=world.home,
        launcher=clone / "aw",
        cwd=start,
        env=env,
        first_on_path=first_on_path,
    )
    # The clone's hook, or the mark of a .pth, would show here, under clone/.git/hooks or world.top.
    _unchanged_outside(world, before)
    assert result.returncode == EXITS["done"], result.stderr
    assert "no Python environment yet" not in result.stderr, result.stderr
    assert not (Path(data.strip()) / "venv").exists()
    assert _uv_runs(world) == [[*SYNC, *([] if without else ["--group", "mcp"])]]
    find = ["python", "find", "--managed-python", "--system", "3.14"]
    first = [] if installed else [find, ["python", "install", "--no-bin", "3.14"]]
    assert _uv_python(world) == [*first, find, ["python", "upgrade", "3.14"]]
    launched = (world.uv / "uv.python.where").read_text().splitlines()[: len(first) + 1]
    assert {os.path.realpath(each) for each in launched} == {os.path.realpath(clone)}, launched
    assert not (world.top / ".venv" / "ran").exists() and not (world.top / "pth-ran").exists()
    assert _current(world) == "releases/v1.0.0"
    version = _installed(world, "--version")
    assert version.stdout.startswith("aw v1.0.0, installed in "), version.stderr
    logs = _installed(world, "logs")
    assert logs.returncode == EXITS["done"], logs.stderr


def test_a_first_install_whose_python_install_fails_ends_with_uv_s_own_error_and_exit(world) -> None:
    """Review 444's B2 (card H47): where uv has no Python 3.14 and cannot install one (offline, say), the launcher ends
    with uv's own error and its exit status, never the shell's words for a failed exec of no Python."""
    clone = world.top / "clone"
    _git(world.top, "clone", "-q", "--branch", "v1.0.0", str(world.source), str(clone))
    env = {"PYTHON": "", "UV_STAND_IN_NO_PYTHON": "1", "UV_STAND_IN_INSTALL_FAILS": "1"}
    before = _outside(world)
    result = run_launcher(
        "install", "--from", ".", home=world.home, launcher=clone / "aw", cwd=clone, env=env, first_on_path=(world.uv,)
    )
    _unchanged_outside(world, before)
    assert result.returncode == 2, result.stderr
    assert result.stderr.splitlines()[-1] == "error: Failed to install cpython-3.14.9-linux-x86_64-gnu", result.stderr
    assert "exec" not in result.stderr and _uv_runs(world) == [] and not (world.data / "releases").exists()


@pytest.mark.parametrize("under", ["checkout", "start"])
def test_a_relative_uv_is_found_where_a_first_install_runs_it(world, under) -> None:
    """Review 448's L1 (card H47): a first install runs uv in the checkout's folder, so a relative UV is looked for
    there, never in the folder aw was started in: one the checkout holds runs, one the start alone holds is no uv."""
    clone, start = world.top / "clone", world.top / "project"
    _git(world.top, "clone", "-q", "--branch", "v1.0.0", str(world.source), str(clone))
    start.mkdir()
    (clone if under == "checkout" else start).joinpath("bin").mkdir()
    (clone if under == "checkout" else start).joinpath("bin", "uv").symlink_to(world.uv / "uv")
    env = {"PYTHON": "", "UV": "./bin/uv", "UV_STAND_IN_FIND": str(Path(sys.base_prefix) / "bin" / "python3")}
    words = ("install", "--from", str(clone))
    result = run_launcher(*words, home=world.home, launcher=clone / "aw", cwd=start, env=env, first_on_path=(world.uv,))
    if under == "checkout":
        assert result.returncode == EXITS["done"], result.stderr
        assert _uv_python(world)[0] == ["python", "find", "--managed-python", "--system", "3.14"]
    else:
        assert (result.returncode, _uv_python(world)) == (1, []), result.stderr
        assert result.stderr == (
            "error: no ./bin/uv: install uv (https://docs.astral.sh/uv/getting-started/installation/), or name it with"
            " UV=\n"
        )


def test_a_first_install_from_a_checkout_with_its_own_environment_runs_on_it(world) -> None:
    """Review 444's low (card H47): install --from in a checkout that has its own environment runs on that one, as
    before H47, and asks uv for no Python of its own. python3 first on PATH is no virtualenv's, as on a lane: CI's is
    its job's virtualenv, which the launcher takes as the person's own (L48)."""
    clone = world.top / "clone"
    _git(world.top, "clone", "-q", "--branch", "v1.0.0", str(world.source), str(clone))
    data = subprocess.check_output([clone / "tools" / "env-run", "--data"], env=environment(world.home), text=True)
    own = Path(data.strip()) / "venv" / "bin" / "python"
    own.parent.mkdir(parents=True)
    own.write_text(f'#!/bin/sh\necho "$@" > "{world.top}/own-ran"\n')
    own.chmod(0o755)
    result = run_launcher(
        "install",
        "--from",
        ".",
        home=world.home,
        launcher=clone / "aw",
        cwd=clone,
        env={"PYTHON": ""},
        first_on_path=(world.uv, _no_virtualenv(world.top)),
    )
    assert result.returncode == 0, result.stderr
    assert (world.top / "own-ran").read_text() == f"-I {os.path.realpath(clone)}/tools/aw install --from .\n"
    assert _uv_python(world) == []


@pytest.mark.parametrize("words", [(), ("init",), ("install",), ("settings",), ("logs",), ("mcp",)])
def test_aw_help_says_the_same_words_in_the_installed_program_and_in_a_checkout_of_its_tag(world, words) -> None:
    """X20a read the installed program's aw help in the checkout's words (H41): the installed release and the person's
    clone of its tag, a checkout, each print the one table's help as this process does, and read back, it names no
    file of today's checkout and takes neither program for a checkout (test_aw_cli_help.py's unsaid)."""
    _installed_first(world)
    clone = world.top / "clone"
    assert paths.kind(clone) == "checkout" and paths.kind(world.data / "current") == "installed"
    expected = helps.of(*words) if words else helps.listing()
    installed = _installed(world, "help", *words)
    on = (on_path(world.home, clone / "aw"),)
    checkout = run_launcher("help", *words, home=world.home, launcher=clone / "aw", cwd=clone, first_on_path=on)
    for result in (installed, checkout):
        assert (result.returncode, result.stdout, result.stderr) == (EXITS["done"], expected, ""), result.stderr
        read = " ".join(result.stdout.split())
        assert TODAYS_FILES.findall(read) + THIS_CHECKOUT.findall(read) == [], read
    if not words:
        assert "Set up the fleet, then ask for what a first deploy needs" in " ".join(installed.stdout.split())


def test_the_installed_program_goes_to_the_newest_release_or_another_and_keeps_the_one_before(world) -> None:
    _installed_first(world)
    # Three variables that name a Python uv runs to read it (review 444, Later 2): the sync is given none of them.
    named = {each: str(world.top / "elsewhere" / each) for each in ("VIRTUAL_ENV", "CONDA_PREFIX")}
    named["UV_INTERNAL__PARENT_INTERPRETER"] = str(world.top / "elsewhere" / "bin" / "python")
    newer = _installed(world, "install", "--without", "mcp", env=named)
    assert newer.returncode == EXITS["done"], newer.stderr
    unset = "VIRTUAL_ENV=unset CONDA_PREFIX=unset UV_INTERNAL__PARENT_INTERPRETER=unset"
    assert harness._lines(world.uv / "uv.unset")[-1] == unset
    assert _current(world) == "releases/v1.1.0"
    assert (world.data / "releases" / "v1.0.0" / "release.json").is_file()
    said = newer.stdout.splitlines()
    assert f"aw is now v1.1.0, in {world.data / 'releases' / 'v1.1.0'}." in said, newer.stdout
    left = world.data / "releases" / "v1.0.0"
    assert f"The release before, in {left}, is kept: aw install --version v1.0.0 goes back to it." in said, newer.stdout
    assert any(each.startswith("Nothing removes a release's folder yet") for each in said), newer.stdout
    assert _uv_runs(world)[-1] == SYNC
    # Back to the one before, by its version with no v: kept whole, so switched to, fetched and synced by nothing;
    # then to it again, which installs nothing.
    back = _installed(world, "install", "--version", "1.0.0")
    assert back.returncode == EXITS["done"], back.stderr
    kept = world.data / "releases" / "v1.0.0"
    assert f"aw is now v1.0.0, in {kept}, kept from before: nothing fetched." in back.stdout.splitlines(), back.stdout
    assert _current(world) == "releases/v1.0.0" and len(_uv_runs(world)) == 2
    again = _installed(world, "install", "--version", "v1.0.0")
    assert again.returncode == EXITS["done"], again.stderr
    assert f"v1.0.0 is the release installed now, in {kept}: nothing to install." in again.stdout.splitlines()
    assert len(_uv_runs(world)) == 2
    assert [each.read()["outcome"] for each in _jobs()] == ["succeeded"] * 4


# ---------------------------------------------------------------- what is refused ----


def test_a_tag_the_running_release_does_not_allow_leaves_no_folder_and_the_link_and_launcher_as_they_were(
    world,
) -> None:
    """The newest tag signed by a key the running release's signers file does not name, though its own names it. X47's
    finding 5 (card H49): the refusal named the staging folder, removed, and the signers' copy in the temporary
    folder, gone; it names the repository and the running release's release_signers, and no path under TMPDIR, a
    folder of the test's own, as macOS's /var/folders is."""
    _installed_first(world)
    _release(world, "v1.2.0", world.stranger, world.stranger)
    launcher = (world.home / ".local" / "bin" / "aw").read_bytes()
    tmpdir = world.home / "tmpdir"
    tmpdir.mkdir()
    result = _installed(world, "install", env={"TMPDIR": str(tmpdir)})
    assert result.returncode == EXITS["failed"], result.stderr
    signers = Path(os.path.realpath(world.data / "releases" / "v1.0.0")) / "release_signers"
    refused = f"error: The tag v1.2.0 of {world.source} is no release signed by a key {signers} allows: git verify-tag"
    assert refused in result.stderr and "No principal matched" in result.stderr, result.stderr
    words = result.stdout + result.stderr
    assert str(tmpdir) not in words, words
    assert "aw-signers-" not in words and "/.v1.2.0." not in words, words
    assert not (world.data / "releases" / "v1.2.0").exists()
    assert _current(world) == "releases/v1.0.0"
    assert (world.home / ".local" / "bin" / "aw").read_bytes() == launcher
    assert len(_uv_runs(world)) == 1
    # Named, the release the running one allows is still taken.
    taken = _installed(world, "install", "--version", "v1.1.0")
    assert taken.returncode == EXITS["done"], taken.stderr
    assert _current(world) == "releases/v1.1.0"


def test_git_s_warning_that_the_annotated_tag_is_no_commit_is_not_said(world) -> None:
    """X47's finding 4 (card H49): git clone --branch of an annotated tag says, on git 2.39 to 2.53, that the tag is not
    a commit, which reached the person on every install that fetched. A git first on PATH says it before the real git
    runs, as those do; the run says it nowhere."""
    real = shutil.which("git")
    folder = world.top / "warning-git"
    folder.mkdir()
    (folder / "git").write_text(
        "#!/bin/sh\n"
        'case " $* " in *" clone "*)\n'
        f'  touch "{world.home}/git-warned"\n'
        '  for word; do [ "${prev:-}" = --branch ] &&'
        ' echo "warning: refs/tags/$word $(printf %040d 7) is not a commit!" >&2; prev=$word; done ;;\n'
        "esac\n"
        f'exec "{real}" "$@"\n'
    )
    (folder / "git").chmod(0o755)
    result = _first(world, first=(folder,))
    assert result.returncode == EXITS["done"], result.stderr
    assert (world.home / "git-warned").exists()
    assert "is not a commit!" not in result.stdout + result.stderr, result.stderr


def test_the_line_dropped_is_git_s_warning_of_the_tag_cloned_alone() -> None:
    dropped = install.not_a_commit("v1.0.0")
    oid = "0" * 40
    assert dropped(f"warning: refs/tags/v1.0.0 {oid} is not a commit!")
    assert not dropped(f"warning: refs/tags/v1.1.0 {oid} is not a commit!")
    assert not dropped("warning: refs/tags/v1.0.0  is not a commit!")
    assert not dropped(f"warning: refs/tags/v1.0.0 {oid} is not a commit! (and more)")
    assert not dropped("warning: refs/tags/v1.0.0 is not a commit!")
    assert not dropped(f"fatal: refs/tags/v1.0.0 {oid} is not a commit!")


def test_aw_ends_quietly_with_its_status_when_its_standard_output_is_closed(world) -> None:
    """X47's finding 6 (card H49): `aw install | head -1` printed Python's BrokenPipeError once the reader closed. With
    its standard output a pipe no one reads, aw says nothing on standard error and keeps its status."""
    _installed_first(world)
    read, write = os.pipe()
    os.close(read)
    try:
        result = _installed(world, "install", "--version", "v1.0.0", out=write)
    finally:
        os.close(write)
    said = [each for each in result.stderr.splitlines() if not each.startswith("aw drives the fleet in ")]
    assert (result.returncode, said) == (EXITS["done"], []), result.stderr
    assert [each.read()["outcome"] for each in _jobs()] == ["succeeded"] * 2


def test_a_verb_s_failed_status_is_kept_when_standard_output_is_closed(monkeypatch, capsys) -> None:
    """Review 440's Later 4 (card H49): the status kept on a closed output is the verb's own, a failure's too, never 0
    for every closed output; nothing said on standard error."""
    read, write = os.pipe()
    os.close(read)
    closed = open(write, "w")
    monkeypatch.setattr(sys, "stdout", closed)
    monkeypatch.setattr(main, "_main", lambda argv: print("words no one reads") or 3)
    try:
        assert main.main(["aw", "status"]) == 3
    finally:
        monkeypatch.undo()
        closed.close()
    assert capsys.readouterr().err == ""


def _account_s_shell(monkeypatch, where: Path, name: str) -> None:
    """The account database's login shell, a program named name in where, as pwd.getpwuid answers it."""
    shell = where / "shells" / name
    shell.parent.mkdir(exist_ok=True)
    shell.write_text("#!/bin/sh\n")
    shell.chmod(0o755)
    monkeypatch.setattr("pwd.getpwuid", lambda uid: types.SimpleNamespace(pw_shell=str(shell)))


def test_on_macos_the_launcher_s_sentence_gives_the_login_shell_s_line_where_its_folder_is_off_path(
    monkeypatch, tmp_path
) -> None:
    """X47's case P5 (card H51): on macOS nothing puts ~/.local/bin on PATH, and the install said only to have it
    there. Where the folder is off the run's PATH, the sentence gives the line for the account's login shell, as the
    account database names it and never as SHELL does (each row's SHELL is another shell); for another shell, with the
    folder on PATH, and on Linux, the sentence as it was."""
    path = tmp_path / "home" / ".local" / "bin" / "aw"
    folder = path.parent
    off, on = "/usr/bin:/bin", f"/usr/bin:{folder}:/bin"
    plain = f"Wrote {path}, which runs the installed program: have {folder} on your PATH."
    rows = [
        ("darwin", "zsh", off, "/bin/bash", ".zprofile"),
        ("darwin", "bash", off, "/bin/zsh", ".bash_profile"),
        ("darwin", "fish", off, "/bin/zsh", None),
        ("darwin", "zsh", on, "/bin/bash", None),
        ("linux", "zsh", off, "/bin/bash", None),
    ]
    for platform, shell, path_env, shell_env, profile in rows:
        _account_s_shell(monkeypatch, tmp_path, shell)
        monkeypatch.setattr(sys, "platform", platform)
        said = install.path_said(path, {"PATH": path_env, "SHELL": shell_env})
        monkeypatch.undo()
        line = f"""echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/{profile}"""
        wanted = plain if profile is None else install.OFF_PATH.format(path=path, folder=folder, shell=shell, line=line)
        assert said == wanted, (platform, shell, path_env)


def test_the_line_said_for_zsh_and_bash_puts_the_launcher_s_folder_first_on_that_shell_s_path(home) -> None:
    """Card H51: each line, run by its own shell (sh where this computer has none: only macOS shows zsh's own), writes
    its profile, which that shell's login then reads with ~/.local/bin first on PATH. The line K32's page gives."""
    page = (REPO / "docs" / "getting-started" / "install.md").read_text()
    for shell, profile in install.PROFILES.items():
        line = install.EXPORT.format(profile=profile)
        assert f"```bash\n{line}\n```" in page, line
        program = shutil.which(shell) or "/bin/sh"
        subprocess.run([program, "-c", line], cwd=home, check=True, timeout=60)
        assert (home / profile).read_text() == 'export PATH="$HOME/.local/bin:$PATH"\n'
        read = [program, "-c", f'. ~/{profile}; printf %s "$PATH"']
        first = subprocess.run(read, cwd=home, check=True, capture_output=True, text=True, timeout=60).stdout
        assert first.split(os.pathsep)[0] == f"{home}/.local/bin", (shell, first)


def test_the_launcher_written_on_macos_off_path_writes_nothing_else_under_the_home(monkeypatch, tmp_path) -> None:
    """Card H51: the line is said, never run: under the stand-in home the launcher is the one file written, and no
    shell's file is read or written; nor is the MCP server's package imported for it (review 440, Later 6)."""
    user, data = tmp_path / "home", tmp_path / "data"
    user.mkdir()
    for name in [each for each in sys.modules if each == "claude_vm.mcp" or each.startswith("claude_vm.mcp.")]:
        monkeypatch.delitem(sys.modules, name)
    _account_s_shell(monkeypatch, tmp_path, "zsh")
    monkeypatch.setattr(sys, "platform", "darwin")
    said: list[str] = []
    ctx = types.SimpleNamespace(emit=lambda kind, step, text: said.append(text))
    install._Steps(ctx, True, {"PATH": "/usr/bin:/bin", "SHELL": "/bin/bash"}).launcher(user, data)
    imported = sorted(each for each in sys.modules if each.startswith("claude_vm.mcp"))
    monkeypatch.undo()
    assert imported == [], imported
    written = sorted(str(each.relative_to(user)) for each in user.rglob("*"))
    assert written == [".local", ".local/bin", ".local/bin/aw"], written
    assert len(said) == 1 and said[0].endswith(">> ~/.zprofile and open a new terminal."), said


def test_a_release_installed_without_mcp_takes_the_group_back_by_the_line_aw_mcp_names(world) -> None:
    """X47's finding 2 (card H48): on a release installed --without mcp, aw mcp named aw install, which had nothing to
    install. It names the line that installs the running release again by its tag, which the parser takes, and which
    syncs the release's environment again with the group, so that aw mcp then runs; asked --without mcp, the group
    goes again."""
    claude = world.top / "claude-bin"
    claude.mkdir()
    (claude / "claude").write_text('#!/bin/sh\n[ "$1" = --version ] && echo "2.1.400 (Claude Code)"\n')
    (claude / "claude").chmod(0o755)
    no_mcp = {"UV_STAND_IN_NO_MCP": "1"}
    assert _first(world, "--without", "mcp", env=no_mcp).returncode == EXITS["done"]
    folder = world.data / "releases" / "v1.0.0"
    assert install.synced_groups(folder) == []
    refused = _installed(world, "mcp", "--show", env=no_mcp, first=(claude,))
    assert refused.returncode == EXITS["refused"], refused.stderr
    [line] = [each for each in refused.stderr.splitlines() if " has no MCP SDK. Run: " in each]
    words = shlex.split(line.split(" Run: ", 1)[1])
    assert words == ["aw", "install", "--version", "v1.0.0"], line
    reading = parse.read(words[1:])
    assert (reading.verb, reading.values) == ("install", {"version": "v1.0.0"})
    taken = _installed(world, *words[1:], env=no_mcp)
    assert taken.returncode == EXITS["done"], taken.stderr
    assert "v1.0.0 is the release installed now" in taken.stdout and ", with the group mcp." in taken.stdout
    assert install.synced_groups(folder) == ["mcp"] and _uv_runs(world)[-1] == [*SYNC, "--group", "mcp"]
    shown = _installed(world, "mcp", "--show", env=no_mcp, first=(claude,))
    assert shown.returncode == EXITS["done"] and shown.stdout.startswith("claude mcp add"), shown.stderr
    # Asked without it, the group goes; asked as it is held, nothing is synced.
    assert _installed(world, *words[1:], "--without", "mcp", env=no_mcp).returncode == EXITS["done"]
    assert install.synced_groups(folder) == [] and _uv_runs(world)[-1] == SYNC
    again = _installed(world, *words[1:], "--without", "mcp", env=no_mcp)
    assert "nothing to install" in again.stdout and len(_uv_runs(world)) == 3, again.stdout


def test_a_stamp_of_one_line_reads_as_unknown_and_any_version_of_the_running_release_syncs_it_once(world) -> None:
    """Review 440's Later 2 (card H48): a program before H48 wrote the stamp as the tag alone, which read as no group,
    so --without mcp kept mcp and said nothing to install. Such a stamp is unknown: --version of the running release
    syncs it once, as asked, and says no group changed; asked again, nothing is synced; kept, the same."""
    _installed_first(world)
    folder = world.data / "releases" / "v1.0.0"
    (folder / ".venv" / install.STAMP).write_text("v1.0.0\n")
    assert install.synced_groups(folder) is None
    synced = _installed(world, "install", "--version", "v1.0.0", "--without", "mcp")
    assert synced.returncode == EXITS["done"], synced.stderr
    assert "its environment is synced again." in synced.stdout and _uv_runs(world)[-1] == SYNC, synced.stdout
    assert install.synced_groups(folder) == []
    again = _installed(world, "install", "--version", "v1.0.0", "--without", "mcp")
    assert "nothing to install" in again.stdout and len(_uv_runs(world)) == 2, again.stdout
    # Kept, where current names another: synced again, and no group said changed (review 443's Later 3).
    assert _installed(world, "install").returncode == EXITS["done"]
    (folder / ".venv" / install.STAMP).write_text("v1.0.0\n")
    back = _installed(world, "install", "--version", "v1.0.0")
    said = f"{os.path.realpath(folder)}/.venv is synced again: its stamp does not say its groups."
    assert said in back.stdout.splitlines() and install.synced_groups(folder) == ["mcp"], back.stdout


def test_a_kept_release_installed_without_mcp_takes_the_group_back_where_current_names_another(world) -> None:
    """Review 440's Later 3 (card H48): aw mcp's line names the running program's release, which current need not
    name; going back to a kept release compared no groups, switched, and brought no mcp. It syncs the kept release
    again where its groups are not those asked, once it is checked: never one whose tracked files changed."""
    no_mcp = {"UV_STAND_IN_NO_MCP": "1"}
    assert _first(world, "--without", "mcp", env=no_mcp).returncode == EXITS["done"]
    assert _installed(world, "install", env=no_mcp).returncode == EXITS["done"]
    assert _current(world) == "releases/v1.1.0"
    old = world.data / "releases" / "v1.0.0"
    # Checked before its groups are synced: a tracked file changed is refused, nothing synced (review 443's Later 2).
    news = (old / "NEWS").read_text()
    (old / "NEWS").write_text("changed\n")
    changed = _installed(world, "install", "--version", "v1.0.0", env=no_mcp)
    assert changed.returncode == EXITS["refused"], changed.stderr
    assert f"error: {old} has files changed from its tag v1.0.0: M NEWS" in changed.stderr.splitlines()
    assert install.synced_groups(old) == [] and len(_uv_runs(world)) == 2
    (old / "NEWS").write_text(news)
    back = _installed(world, "install", "--version", "v1.0.0", env=no_mcp)
    assert back.returncode == EXITS["done"], back.stderr
    said = f"{os.path.realpath(old)}/.venv is synced again, with the group mcp."
    assert said in back.stdout.splitlines(), back.stdout
    assert install.synced_groups(old) == ["mcp"] and _uv_runs(world)[-1] == [*SYNC, "--group", "mcp"]
    assert _current(world) == "releases/v1.0.0" and len(_uv_runs(world)) == 3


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
        locks._let_go(jobs._key(made.folder))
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


def test_install_lock_in_the_installed_program_is_refused_and_fetches_nothing(world) -> None:
    """--lock writes uv.lock after a pin is edited, a checkout's (H44): the installed program refuses it before any
    fetch or lock, where it had fetched and installed the newest release as install alone does."""
    _installed_first(world)
    releases = sorted(each.name for each in (world.data / "releases").iterdir())
    result = _installed(world, "install", "--lock")
    assert result.returncode == EXITS["refused"], result.stderr
    sentence = (
        "error: --lock is a checkout's, which writes uv.lock after a pin is edited: the installed program fetches its"
        " releases with their own lock, with aw install"
    )
    assert result.stderr.splitlines()[-1] == sentence, result.stderr
    assert sorted(each.name for each in (world.data / "releases").iterdir()) == releases
    assert not (world.data / "releases" / "v1.1.0").exists()
    assert _current(world) == "releases/v1.0.0" and len(_uv_runs(world)) == 1
    assert [each.read()["outcome"] for each in _jobs()] == ["succeeded"]


def _in_process(monkeypatch, capsys, root: Path, *words: str) -> tuple[int, list[str]]:
    """aw install with words in this process, its program root root: the status and what it said on standard error."""
    monkeypatch.setattr(install, "PROGRAM_ROOT", root)
    status = main.main([str(REPO / "tools" / "aw"), "install", *words])
    return status, [each for each in capsys.readouterr().err.splitlines() if not each.startswith("aw drives ")]


def _a_tree(where: Path) -> Path:
    (where / ".git").mkdir(parents=True)
    (where / "justfile").write_text("")
    return where


def test_from_newer_and_rollback_are_refused_where_they_do_not_apply(monkeypatch, capsys, home, tmp_path) -> None:
    release = _a_tree(paths.installed()[2] / "releases" / "v3.0.0")
    (release / "release.json").write_text('{"version": "v3.0.0", "repository": "/nowhere"}\n')
    clone, other = _a_tree(tmp_path / "clone"), _a_tree(tmp_path / "other")
    cases = {
        (release, "--from", str(release)): "error: --from is a first install's, in the clone of a release's tag: the"
        " installed program fetches its releases itself, with aw install",
        (release, "--newer", "--rollback"): "error: --newer, --rollback are not taken together: --newer only reads, and"
        " --rollback goes back to the newest release kept older than the one installed now",
        (release, "--version", "v3.0.0", "--rollback"): "error: --version, --rollback are not taken together: --newer"
        " only reads, and --rollback goes back to the newest release kept older than the one installed now",
        (release, "--lock"): "error: --lock is a checkout's, which writes uv.lock after a pin is edited: the installed"
        " program fetches its releases with their own lock, with aw install",
        (clone, "--from", str(clone), "--newer", "--rollback"): "error: --newer, --rollback are not taken with --from,"
        " which installs the release its clone has checked out",
        (clone, "--from", str(other)): f"error: --from names {other}, which is not the tree of the aw that runs,"
        f" {clone}: a first install runs the clone's own aw, in that clone",
        (clone, "--from", str(clone), "--version", "v3.0.0", "--lock"): "error: --version, --lock are not taken with"
        " --from, which installs the release its clone has checked out",
    }
    for (root, *words), sentence in cases.items():
        assert _in_process(monkeypatch, capsys, root, *words) == (EXITS["refused"], [sentence]), words
    # The run --detach starts (--detached-run) is refused --newer, a read with nothing to detach (review 266, 7).
    monkeypatch.setattr(install, "PROGRAM_ROOT", release)
    assert install.installed(RunWords(detached_run=True), "installed", newer=True) == EXITS["refused"]
    assert capsys.readouterr().err.splitlines() == [
        "error: --newer, --detach are not taken together: --newer only reads, and --rollback goes back to the newest"
        " release kept older than the one installed now"
    ]
    assert _jobs() == [] and not (paths.installed()[2] / "current").exists()
    # Neither --newer nor --rollback takes a word.
    for words in (["install", "--newer=yes"], ["install", "--rollback", "v1.0.0"]):
        with pytest.raises(parse.Refused):
            parse.read(words)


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


# ---------------------------------------------------------------- review 180: kept releases, the lock, the writes ----


def _staged(world: World, tag: str) -> list[Path]:
    """What a run left of tag's fetch beside releases/<tag>: its staging folder."""
    return sorted((world.data / "releases").glob(f".{tag}.*"))


def test_a_release_current_does_not_name_fetches_nothing_into_its_own_tree(world) -> None:
    """The release before, run by a launcher of its own after a rollback, while its tag is moved to a commit a
    stranger signed whose release_signers names the stranger: no newer release, and named, it is switched to as kept,
    its tree as it was."""
    _installed_first(world)
    assert _installed(world, "install").returncode == EXITS["done"]
    assert _installed(world, "install", "--version", "1.0.0").returncode == EXITS["done"]
    _release(world, "v1.1.0", world.stranger, world.stranger, news="moved\n")
    kept = world.data / "releases" / "v1.1.0"
    signers = (kept / "release_signers").read_bytes()
    other = world.top / "other"
    other.mkdir()
    os.symlink(kept, other / "current")
    launcher = world.top / "kept-aw"
    launcher.write_text(install.launcher_text(other))
    launcher.chmod(0o755)
    newest = _installed(world, "install", launcher=launcher)
    assert newest.returncode == EXITS["done"], newest.stderr
    assert any(each.endswith("has no newer release: nothing to install.") for each in newest.stdout.splitlines()), (
        newest.stdout
    )
    assert _current(world) == "releases/v1.0.0"
    named = _installed(world, "install", "--version", "v1.1.0", launcher=launcher)
    assert named.returncode == EXITS["done"], named.stderr
    assert f"aw is now v1.1.0, in {kept}, kept from before: nothing fetched." in named.stdout.splitlines()
    assert _current(world) == "releases/v1.1.0" and len(_uv_runs(world)) == 2
    assert (kept / "NEWS").read_text() == "v1.1.0\n" and (kept / "release_signers").read_bytes() == signers


def test_a_kept_release_is_never_fetched_again_and_a_failed_sync_leaves_nothing(world) -> None:
    _installed_first(world)
    assert _installed(world, "install").returncode == EXITS["done"]
    failing = {"UV_STAND_IN_FAIL": "1"}
    back = _installed(world, "install", "--version", "v1.0.0", env=failing)
    assert back.returncode == EXITS["done"], back.stderr
    assert _current(world) == "releases/v1.0.0" and len(_uv_runs(world)) == 2
    _release(world, "v1.2.0", world.owner, world.owner)
    failed = _installed(world, "install", env=failing)
    assert failed.returncode == EXITS["failed"], failed.stderr
    assert failed.stderr.splitlines()[-1].startswith("error: uv sync of "), failed.stderr
    assert not (world.data / "releases" / "v1.2.0").exists() and _staged(world, "v1.2.0") == []
    assert _current(world) == "releases/v1.0.0"
    for version in ("v1.0.0", "v1.1.0"):
        assert json.loads((world.data / "releases" / version / "release.json").read_text())["version"] == version


def test_a_release_whose_code_does_not_compile_is_not_installed_naming_the_module(world) -> None:
    """The release's own tools/bytecode.py, which would say otherwise, is never run."""
    _installed_first(world)
    (world.uv / "compiles").touch()
    broken = world.work / "lib" / "claude_vm" / "broken.py"
    broken.write_text("def broken(:\n")
    (world.work / "tools" / "bytecode.py").write_text("raise SystemExit('the fetched file ran')\n")
    _release(world, "v1.2.0", world.owner, world.owner)
    failed = _installed(world, "install")
    assert failed.returncode == EXITS["failed"], failed.stderr
    real = Path(os.path.realpath(world.data)) / "releases" / "v1.2.0"
    assert failed.stderr.splitlines()[-2:] == [
        f"error: {real}/lib/claude_vm/broken.py does not compile: {compile_error(broken)}",
        f"error: {real}'s bytecode was not written: its Python ended with exit 1.",
    ], failed.stderr
    assert not (world.data / "releases" / "v1.2.0").exists() and _staged(world, "v1.2.0") == []
    assert _current(world) == "releases/v1.0.0"


def test_with_no_version_only_a_release_newer_than_the_running_one_is_installed(world) -> None:
    _installed_first(world)
    assert _installed(world, "install").returncode == EXITS["done"]
    _git(world.source, "tag", "-d", "v1.1.0")
    result = _installed(world, "install")
    assert result.returncode == EXITS["done"], result.stderr
    assert f"v1.1.0 runs, and {world.source} has no newer release: nothing to install." in result.stdout.splitlines()
    assert _current(world) == "releases/v1.1.0" and len(_uv_runs(world)) == 2


def test_install_is_refused_while_another_holds_the_lock_of_the_releases(world) -> None:
    _installed_first(world)
    lock = world.data / "releases" / ".lock"
    held = os.open(lock, os.O_RDWR)
    try:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = _installed(world, "install")
    finally:
        os.close(held)
    assert result.returncode == EXITS["refused"], result.stderr
    assert f"error: another install holds {lock}, the lock of the installed program's releases: run " in (
        result.stderr
    ), result.stderr
    assert not (world.data / "releases" / "v1.1.0").exists() and _current(world) == "releases/v1.0.0"


@pytest.mark.parametrize("there", ["a file of the person's", "a link to a checkout's launcher", "a dangling link"])
def test_a_file_at_the_launcher_s_place_is_left_as_it_is_and_said(world, there) -> None:
    place = world.home / ".local" / "bin" / "aw"
    place.parent.mkdir(parents=True)
    if there == "a file of the person's":
        place.write_text("#!/bin/sh\necho mine\n")
    else:
        os.symlink(LAUNCHER if there == "a link to a checkout's launcher" else world.top / "gone", place)
    seen = os.lstat(place)
    text = os.readlink(place) if place.is_symlink() else place.read_text()
    result = _first(world)
    assert result.returncode == EXITS["done"], result.stderr
    assert f"{place} is not the installed program's launcher, so it is left as it is: it would run {world.data}." in (
        result.stdout.splitlines()
    ), result.stdout
    assert (os.readlink(place) if place.is_symlink() else place.read_text()) == text
    assert os.lstat(place).st_mode == seen.st_mode and _current(world) == "releases/v1.0.0"
    if there != "a file of the person's":
        return
    # Review 268, 7: the person's own file is never called the installed program, and no line is given for it.
    newer = _first(world, tag="v1.1.0")
    assert newer.returncode == EXITS["done"], newer.stderr
    assert f"The release before, in {world.data / 'releases' / 'v1.0.0'}, is kept." in newer.stdout.splitlines()
    older = _first(world)
    assert older.returncode == EXITS["refused"], older.stderr
    clone = world.top / "clone"
    assert (
        f"error: {world.data / 'current'} names v1.1.0, and {clone} is at v1.0.0, which is not newer: nothing installed"
    ) in older.stderr.splitlines(), older.stderr


def test_no_start_of_the_installed_program_writes_a_file_handed_a_marker_or_not(world) -> None:
    """Review 460, finding 1: the installed program, started through v3.0.0's ~/.local/bin/aw, which unsets no marker,
    writes nothing at its start, a read, a refusal and --version among them, whether it was handed a job's marker and
    the launcher's word or not: the program drops them itself (main.py), and the launcher stays v3.0.0's text."""
    _installed_first(world)
    place = world.home / ".local" / "bin" / "aw"
    named = shlex.quote(str(world.data / "current"))
    v3_0_0 = (
        f"#!/bin/sh\nrelease=$(cd -P -- {named} && pwd -P) || exit 1\n"
        'exec "$release/.venv/bin/python" -I "$release/tools/aw" "$@"\n'
    )
    place.write_text(v3_0_0)

    def home() -> dict[str, tuple[int, int, int]]:
        found = {}
        for root, dirs, files in os.walk(world.home):
            dirs[:] = [each for each in dirs if each != "__pycache__"]
            for each in (*dirs, *files):
                seen = os.lstat(Path(root, each))
                kept = (0, 0) if stat.S_ISDIR(seen.st_mode) else (seen.st_size, seen.st_mtime_ns)
                found[str(Path(root, each))] = (seen.st_mode, *kept)
        return found

    before = home()
    marked = {"AGENT_WAREHOUSE_JOB": "0123456789abcdef", "AGENT_WAREHOUSE_ENV_MADE": "/x"}
    for env in (marked, None):
        for words in (("--version",), ("status",), ("no-such-verb",)):
            result = _installed(world, *words, env=env)
            assert "Rewrote" not in result.stderr and "Traceback" not in result.stderr, (words, result.stderr)
            after = home()
            assert after == before, (words, sorted(set(after.items()) ^ set(before.items())))
    assert place.read_text() == v3_0_0 == install.launcher_text(world.data)


def test_a_clone_whose_head_is_not_the_tag_s_commit_is_refused_and_removed(world) -> None:
    """A git that, after a clone, commits on top of it in the clone: the check of HEAD against the tag refuses it."""
    _installed_first(world)
    real = shutil.which("git")
    assert real and os.path.isabs(real)
    folder = world.top / "git-bin"
    folder.mkdir()
    (folder / "git").write_text(
        "#!/bin/sh\n"
        f'"{real}" "$@"; status=$?\n'
        'case " $* " in *" clone "*) [ "$status" = 0 ] && cloned=1 ;; esac\n'
        'if [ -n "${cloned:-}" ]; then\n'
        "  for last; do :; done\n"
        f'  "{real}" -C "$last" -c user.name=x -c user.email=x@x commit -q --allow-empty -m moved || exit 9\n'
        "fi\n"
        'exit "$status"\n'
    )
    (folder / "git").chmod(0o755)
    result = _installed(world, "install", first=(folder,))
    assert result.returncode == EXITS["failed"], result.stderr
    assert result.stderr.splitlines()[-1].endswith(" is not at the tag v1.1.0, which git clone was asked for."), (
        result.stderr
    )
    assert not (world.data / "releases" / "v1.1.0").exists() and _staged(world, "v1.1.0") == []
    assert _current(world) == "releases/v1.0.0" and len(_uv_runs(world)) == 1


def test_the_clone_and_the_sync_get_no_git_variable_and_no_relative_entry_of_path(world) -> None:
    """With GIT_DIR exported, and . and ../trap first on PATH, so that the tree's own uv would run in the tree and a
    git beside releases/ would clone: neither does."""
    _installed_first(world)
    trap = world.data / "trap"
    trap.mkdir()
    (trap / "git").write_text('#!/bin/sh\ntouch "$HOME/trap-git-ran"\nexit 9\n')
    (trap / "git").chmod(0o755)
    elsewhere = world.top / "elsewhere.git"
    relative = os.pathsep.join([".", "../trap"])
    result = _installed(world, "install", env={"GIT_DIR": str(elsewhere)}, relative=relative)
    assert result.returncode == EXITS["done"], result.stderr
    assert not (world.home / "trap-git-ran").exists()
    path, git_dir = harness._lines(world.uv / "uv.more")[-2:]
    entries = path.removeprefix("PATH=").split(os.pathsep)
    assert entries and all(os.path.isabs(each) for each in entries), path
    assert git_dir == "GIT_DIR=unset"
    assert not (world.home / "tree-uv-ran").exists() and not elsewhere.exists()
    assert (world.data / "releases" / "v1.1.0" / ".git").is_dir() and _current(world) == "releases/v1.1.0"


def test_a_link_at_the_release_s_folder_is_refused_and_a_write_that_fails_is_said(world) -> None:
    _installed_first(world)
    theirs = world.home / "theirs"
    theirs.mkdir()
    (theirs / "kept").write_text("mine\n")
    link = world.data / "releases" / "v1.1.0"
    os.symlink(theirs, link)
    linked = _installed(world, "install")
    assert linked.returncode == EXITS["refused"], linked.stderr
    assert f"error: {link} is a link, which install neither follows nor removes: move it aside, and run " in (
        linked.stderr
    ), linked.stderr
    assert "Traceback" not in linked.stderr and os.readlink(link) == str(theirs)
    assert (theirs / "kept").read_text() == "mine\n" and _current(world) == "releases/v1.0.0"
    link.unlink()
    # The data folder written to by nothing but the switch of current: the release is made whole, and kept.
    world.data.chmod(0o555)
    try:
        unwritten = _installed(world, "install")
    finally:
        world.data.chmod(0o755)
    assert unwritten.returncode == EXITS["failed"], unwritten.stderr
    assert unwritten.stderr.splitlines()[-1].startswith("error: install stopped, nothing switched: "), unwritten.stderr
    assert "Traceback" not in unwritten.stderr and _current(world) == "releases/v1.0.0"
    assert (world.data / "releases" / "v1.1.0" / "release.json").is_file()


# ---------------------------------------------------------------- review 181: hooks, kept releases, tags ----


def _hook(where: Path, name: str, then: str = "") -> None:
    """A hook or program at where/name that leaves its name and folder in ~/marks, writes the stranger's line where a
    signers copy beside the folder would be, and then runs then."""
    where.mkdir(exist_ok=True)
    (where / name).write_text(
        f'#!/bin/sh\necho "{where.name}/{name} $PWD" >> "$HOME/marks"\n'
        'cp "$HOME/stranger-line" "$PWD.signers" 2>/dev/null\n'
        f"{then}"
    )
    (where / name).chmod(0o755)


@pytest.mark.parametrize("config", ["a relative core.hooksPath", "a hooks folder that hands on to the tree's"])
def test_no_hook_or_program_of_the_person_s_git_config_runs_from_a_fetched_tree(world, config) -> None:
    """The person's ~/.gitconfig sends git's hooks into the tree it checks out, or to a folder of theirs whose hooks
    run the tree's own, and names a core.fsmonitor in the tree: a stranger's tag is refused, and the owner's
    installed, with none of them run and the running release's signers as they were."""
    _installed_first(world)
    (world.home / "stranger-line").write_text(_line(world.stranger))
    tree = world.work / ".githooks"
    for name in ("post-checkout", "reference-transaction", "fsmonitor"):
        _hook(tree, name)
    if config == "a relative core.hooksPath":
        hooks = ".githooks"
    else:
        hooks = str(world.home / "githooks")
        for name in ("post-checkout", "reference-transaction"):
            _hook(world.home / "githooks", name, f'[ -x ".githooks/{name}" ] && exec ".githooks/{name}" "$@"\n')
    (world.home / ".gitconfig").write_text(f"[core]\n\thooksPath = {hooks}\n\tfsmonitor = .githooks/fsmonitor\n")
    running = (world.data / "releases" / "v1.0.0" / "release_signers").read_bytes()
    _release(world, "v1.2.0", world.stranger, world.stranger)
    refused = _installed(world, "install")
    assert refused.returncode == EXITS["failed"], refused.stderr
    assert "No principal matched" in refused.stderr, refused.stderr
    assert not (world.home / "marks").exists()
    assert not (world.data / "releases" / "v1.2.0").exists() and _staged(world, "v1.2.0") == []
    assert (world.data / "releases" / "v1.0.0" / "release_signers").read_bytes() == running
    _release(world, "v1.2.0", world.owner, world.owner)
    taken = _installed(world, "install")
    assert taken.returncode == EXITS["done"], taken.stderr
    assert not (world.home / "marks").exists()
    assert (world.data / "releases" / "v1.2.0" / ".githooks" / "post-checkout").is_file()
    assert _current(world) == "releases/v1.2.0"


def test_a_first_install_takes_the_final_release_where_a_prerelease_s_tag_names_the_same_commit(world) -> None:
    _git(world.work, "tag", "-a", "-m", "rc", "v1.0.0-rc.2", "v1.0.0^{commit}")
    _git(world.work, "push", "-q", str(world.source), "v1.0.0-rc.2")
    clone = world.top / "clone"
    _git(world.top, "clone", "-q", "--branch", "v1.0.0", str(world.source), str(clone))
    result = _first(world)
    assert result.returncode == EXITS["done"], result.stderr
    assert f"{clone} is at v1.0.0, v1.0.0-rc.2: the release installed is v1.0.0, the final one." in (
        result.stdout.splitlines()
    ), result.stdout
    assert _current(world) == "releases/v1.0.0"


def test_a_first_install_is_refused_where_two_prereleases_name_the_commit_and_where_origin_names_a_password(
    world,
) -> None:
    clone = world.top / "clone"
    _git(world.top, "clone", "-q", "--branch", "v1.0.0", str(world.source), str(clone))
    _git(clone, "tag", "-d", "v1.0.0")
    for each in ("v1.0.0-rc.1", "v1.0.0-rc.2"):
        _git(clone, "tag", each)
    two = _first(world)
    assert two.returncode == EXITS["failed"], two.stderr
    assert f"error: {clone} has not checked out one release's tag (it is at v1.0.0-rc.1, v1.0.0-rc.2): clone the" in (
        two.stderr
    ), two.stderr
    _git(clone, "tag", "v1.0.0")
    _git(clone, "remote", "set-url", "origin", f"https://someone:secret-word@example.invalid{world.source}")
    named = _first(world)
    assert named.returncode == EXITS["failed"], named.stderr
    assert f"error: {clone}'s origin names a user or a password, " in named.stderr, named.stderr
    assert "secret-word" not in named.stdout + named.stderr
    assert not (world.data / "releases").exists() and not (world.data / "current").exists()
    for origin, refused in [
        ("https://token@example.invalid/x.git", True),
        ("ssh://me:pass@example.invalid/x.git", True),
        ("https://example.invalid/x.git", False),
        ("ssh://git@example.invalid/x.git", False),
        ("git@example.invalid:x.git", False),
        (str(world.source), False),
    ]:
        assert install._with_user(origin) is refused, origin


def test_a_kept_release_whose_tag_the_running_signers_refuse_is_not_switched_to_and_kept(world) -> None:
    """The owner's v1.2.0 hands the releases to the stranger's key: v1.0.0, kept and signed by the owner, is refused."""
    _installed_first(world)
    assert _installed(world, "install").returncode == EXITS["done"]
    _release(world, "v1.2.0", world.owner, world.stranger)
    assert _installed(world, "install").returncode == EXITS["done"]
    assert _current(world) == "releases/v1.2.0"
    kept = world.data / "releases" / "v1.0.0"
    record = (kept / "release.json").read_bytes()
    back = _installed(world, "install", "--version", "1.0.0")
    assert back.returncode == EXITS["refused"], back.stderr
    assert "No principal matched" in back.stderr, back.stderr
    assert f"{kept} is kept as it is, and nothing is switched." in back.stdout.splitlines(), back.stdout
    assert (kept / "release.json").read_bytes() == record and _current(world) == "releases/v1.2.0"
    assert len(_uv_runs(world)) == 3


def test_a_running_prerelease_is_brought_to_its_final_release(world) -> None:
    _installed_first(world)
    _release(world, "v1.2.0-rc.1", world.owner, world.owner)
    assert _installed(world, "install", "--version", "v1.2.0-rc.1").returncode == EXITS["done"]
    _release(world, "v1.2.0", world.owner, world.owner)
    result = _installed(world, "install")
    assert result.returncode == EXITS["done"], result.stderr
    assert _current(world) == "releases/v1.2.0"


def test_a_sentence_that_cannot_be_printed_after_the_switch_fails_nothing(world) -> None:
    """Back to a kept release, its standard output a pipe whose reader is gone, whose every write fails on Linux and
    macOS alike (macOS has no /dev/full): the sentences after the switch are lost, no more."""
    _installed_first(world)
    assert _installed(world, "install").returncode == EXITS["done"]
    reader, writer = os.pipe()
    os.close(reader)
    try:
        result = _installed(world, "install", "--version", "1.0.0", out=writer)
    finally:
        os.close(writer)
    assert "nothing switched" not in result.stderr, result.stderr
    assert result.returncode != EXITS["failed"], result.stderr
    assert _current(world) == "releases/v1.0.0"
    assert [each.read()["outcome"] for each in _jobs()] == ["succeeded"] * 3


def test_going_back_to_a_kept_release_asks_no_repository(world) -> None:
    _installed_first(world)
    assert _installed(world, "install").returncode == EXITS["done"]
    world.source.rename(world.top / "source.gone")
    for version in ("1.0.0", "v1.1.0"):
        result = _installed(world, "install", "--version", version)
        assert result.returncode == EXITS["done"], result.stderr
        assert _current(world) == f"releases/v{version.removeprefix('v')}"


def test_from_in_an_older_clone_is_refused_where_current_names_a_newer_release(world) -> None:
    _installed_first(world)
    assert _installed(world, "install").returncode == EXITS["done"]
    result = _first(world)
    assert result.returncode == EXITS["refused"], result.stderr
    clone = world.top / "clone"
    launcher = world.home / ".local" / "bin" / "aw"
    assert (
        f"error: {world.data / 'current'} names v1.1.0, and {clone} is at v1.0.0, which is not newer: the installed"
        f" program, {launcher}, goes back to it with aw install --version v1.0.0"
    ) in result.stderr.splitlines(), result.stderr
    assert _current(world) == "releases/v1.1.0"


def test_a_tag_whose_numbers_run_past_nine_digits_is_no_release(world) -> None:
    _installed_first(world)
    # On v1.0.0's commit, which a clone of v1.1.0 at depth 1 does not bring, so that no git writes it as a file.
    commit = _git(world.source, "rev-parse", "v1.0.0^{commit}").strip()
    with (world.source / "packed-refs").open("a") as refs:
        refs.write(f"{commit} refs/tags/v{'1' * 4400}.0.0\n")
    result = _installed(world, "install")
    assert result.returncode == EXITS["done"], result.stderr
    assert "Traceback" not in result.stderr and _current(world) == "releases/v1.1.0"


def test_a_kept_release_whose_environment_does_not_run_is_synced_again_or_not_switched_to(world) -> None:
    _installed_first(world)
    assert _installed(world, "install").returncode == EXITS["done"]
    kept = world.data / "releases" / "v1.0.0"
    # Its stamp left: the check of its Python alone finds it.
    (kept / ".venv" / "bin" / "python").unlink()
    failed = _installed(world, "install", "--version", "1.0.0", env={"UV_STAND_IN_FAIL": "1"})
    assert failed.returncode == EXITS["failed"], failed.stderr
    assert (kept / "release.json").is_file() and _current(world) == "releases/v1.1.0"
    synced = _installed(world, "install", "--version", "1.0.0")
    assert synced.returncode == EXITS["done"], synced.stderr
    real = os.path.realpath(kept)
    assert f"{real}/.venv is not a whole environment: it is synced again." in synced.stdout.splitlines(), synced.stdout
    assert _current(world) == "releases/v1.0.0" and len(_uv_runs(world)) == 4


def test_a_release_json_a_run_left_empty_is_a_leftover(world) -> None:
    _installed_first(world)
    left = world.data / "releases" / "v1.1.0"
    left.mkdir()
    (left / "release.json").write_text("")
    result = _installed(world, "install")
    assert result.returncode == EXITS["done"], result.stderr
    assert json.loads((left / "release.json").read_text())["version"] == "v1.1.0"
    assert _current(world) == "releases/v1.1.0" and list(left.glob(".release.json.*")) == []


# ---------------------------------------------------------------- review 184: whole environments, a living run ----


def test_an_environment_without_its_stamp_is_synced_again_kept_or_current(world) -> None:
    """A sync cut short leaves no stamp (it is taken away before any sync starts): a kept release's environment is
    synced again before the switch, and current's when an install finds nothing newer, or names it."""
    _installed_first(world)
    assert _installed(world, "install").returncode == EXITS["done"]
    old, new = (Path(os.path.realpath(world.data / "releases" / each)) for each in ("v1.0.0", "v1.1.0"))
    (old / ".venv" / install.STAMP).unlink()
    back = _installed(world, "install", "--version", "1.0.0")
    assert back.returncode == EXITS["done"], back.stderr
    assert f"{old}/.venv is not a whole environment: it is synced again." in back.stdout.splitlines(), back.stdout
    assert (old / ".venv" / install.STAMP).is_file() and len(_uv_runs(world)) == 3
    assert _installed(world, "install").returncode == EXITS["done"] and _current(world) == "releases/v1.1.0"
    (new / ".venv" / install.STAMP).unlink()
    failed = _installed(world, "install", env={"UV_STAND_IN_FAIL": "1"})
    assert failed.returncode == EXITS["failed"], failed.stderr
    assert failed.stderr.splitlines()[-1] == (
        f"error: {new}/.venv, the environment of the release installed now, is not whole: run aw install again once uv"
        " can sync it"
    ), failed.stderr
    assert not (new / ".venv" / install.STAMP).exists() and _current(world) == "releases/v1.1.0"
    kept = world.data / "releases" / "v1.1.0"
    for words in (("install",), ("install", "--version", "v1.1.0")):
        (new / ".venv" / install.STAMP).unlink(missing_ok=True)
        repaired = _installed(world, *words)
        assert repaired.returncode == EXITS["done"], repaired.stderr
        assert repaired.stdout.splitlines()[-2] == (
            f"v1.1.0 is the release installed now, in {kept}: its environment is synced again."
        ), repaired.stdout
    assert (new / ".venv" / install.STAMP).is_file() and len(_uv_runs(world)) == 6
    again = _installed(world, "install")
    assert again.stdout.splitlines()[-2].endswith("has no newer release: nothing to install."), again.stdout
    assert len(_uv_runs(world)) == 6 and _current(world) == "releases/v1.1.0"


def test_a_living_run_keeps_its_own_release_when_current_is_switched(world) -> None:
    """The launcher resolves current once: a run's interpreter and program, by which it starts its later children
    (ansible-playbook beside sys.executable, a detached run), are its release's real paths, which the switch of
    current, here made by the run itself, leaves as they were."""
    _installed_first(world)
    own = os.path.realpath(world.data / "releases" / "v1.0.0")
    started = world.uv / "python.started"
    started.unlink(missing_ok=True)
    result = _installed(world, "install")
    assert result.returncode == EXITS["done"], result.stderr
    assert _current(world) == "releases/v1.1.0"
    assert harness._lines(started)[0] == f"{own}/.venv/bin/python -I {own}/tools/aw install"


def test_a_run_cancelled_while_a_kept_release_is_checked_switches_nothing(world) -> None:
    _installed_first(world)
    assert _installed(world, "install").returncode == EXITS["done"]
    real = shutil.which("git")
    assert real and os.path.isabs(real)
    slow = world.top / "slow-git"
    slow.mkdir()
    (slow / "git").write_text(
        f'#!/bin/sh\ncase " $* " in *" verify-tag "*) echo "$$" >> "{slow}/pid"; sleep 3 ;; esac\nexec "{real}" "$@"\n'
    )
    (slow / "git").chmod(0o755)
    process = subprocess.Popen(
        [str(world.home / ".local" / "bin" / "aw"), "install", "--version", "1.0.0"],
        cwd=world.top,
        env=environment(world.home, None, first_on_path=(slow, world.uv)),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        end = time.monotonic() + 120
        while not (slow / "pid").exists():
            assert process.poll() is None and time.monotonic() < end, "verify-tag never began"
            time.sleep(0.05)
        time.sleep(0.5)
        process.send_signal(signal.SIGINT)
        out, err = process.communicate(timeout=120)
    finally:
        if process.poll() is None:
            harness._end(process)
    assert process.returncode == EXITS["cancelled"], err
    assert "aw is now" not in out and _current(world) == "releases/v1.1.0"
    assert sorted(each.read()["outcome"] for each in _jobs()) == ["cancelled", "succeeded", "succeeded"]


def test_the_installed_program_under_another_xdg_data_home_is_still_the_installed_program(world) -> None:
    _installed_first(world)
    release = Path(os.path.realpath(world.data / "releases" / "v1.0.0"))
    other = world.home / "other-share"
    assert paths.kind(release, {"HOME": str(world.home), "XDG_DATA_HOME": str(other)}) == "installed"
    hooks = sorted(os.listdir(release / ".git" / "hooks"))
    names = sorted(os.listdir(release))
    result = _installed(world, "install", data_home=other)
    assert result.returncode == EXITS["done"], result.stderr
    assert _current(world) == "releases/v1.1.0" and not other.exists()
    assert sorted(os.listdir(release)) == names and sorted(os.listdir(release / ".git" / "hooks")) == hooks


def test_a_kept_release_whose_tracked_files_were_changed_is_refused_and_kept(world) -> None:
    _installed_first(world)
    assert _installed(world, "install").returncode == EXITS["done"]
    kept = world.data / "releases" / "v1.0.0"
    (kept / "NEWS").write_text("changed\n")
    result = _installed(world, "install", "--version", "1.0.0")
    assert result.returncode == EXITS["refused"], result.stderr
    assert f"error: {kept} has files changed from its tag v1.0.0: M NEWS" in result.stderr.splitlines(), result.stderr
    assert f"{kept} is kept as it is, and nothing is switched." in result.stdout.splitlines(), result.stdout
    assert (kept / "NEWS").read_text() == "changed\n" and _current(world) == "releases/v1.1.0"


def test_a_first_install_s_busy_sentence_names_its_own_line(world) -> None:
    releases = world.data / "releases"
    releases.mkdir()
    held = os.open(releases / ".lock", os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = _first(world)
    finally:
        os.close(held)
    assert result.returncode == EXITS["refused"], result.stderr
    [said] = [each for each in result.stderr.splitlines() if each.startswith("error: another install")]
    program = said.removeprefix(f"error: another install holds {releases / '.lock'}, the lock of the installed").split()
    assert said == (
        f"error: another install holds {releases / '.lock'}, the lock of the installed program's releases: run"
        f" {program[3]} install --from . once it has ended"
    ), said
    assert program[3] in ("aw", "./aw", str(world.top / "clone" / "aw")), said


def test_from_in_a_clone_of_a_later_prerelease_is_taken_as_semver_orders_them(world) -> None:
    _installed_first(world)
    _release(world, "v1.2.0-rc.1", world.owner, world.owner)
    assert _installed(world, "install", "--version", "v1.2.0-rc.1").returncode == EXITS["done"]
    _release(world, "v1.2.0-rc.2", world.owner, world.owner)
    result = _first(world, tag="v1.2.0-rc.2")
    assert result.returncode == EXITS["done"], result.stderr
    assert _current(world) == "releases/v1.2.0-rc.2"
    # Review 266, 1: the clone's own launcher refuses --version, so the line back is the installed program's.
    left, launcher = world.data / "releases" / "v1.2.0-rc.1", world.home / ".local" / "bin" / "aw"
    assert (
        f"The release before, in {left}, is kept: the installed program, {launcher}, goes back to it with aw install"
        " --version v1.2.0-rc.1."
    ) in result.stdout.splitlines(), result.stdout
    for newer, older in [
        ("v1.2.0-rc.2", "v1.2.0-rc.1"),
        ("v1.2.0-rc.10", "v1.2.0-rc.2"),
        ("v1.2.0-beta", "v1.2.0-alpha"),
        ("v1.2.0-alpha.beta", "v1.2.0-alpha.1"),
        ("v1.2.0-rc.1", "v1.2.0-rc"),
        ("v1.2.0", "v1.2.0-rc.9"),
        ("v1.2.1-rc.1", "v1.2.0"),
    ]:
        assert install._newer(newer, older) and not install._newer(older, newer), (newer, older)


def test_the_sync_names_the_release_s_project_whatever_uv_project_says(world) -> None:
    _installed_first(world)
    another = world.top / "another-project"
    result = _installed(world, "install", env={"UV_PROJECT": str(another)})
    assert result.returncode == EXITS["done"], result.stderr
    real = os.path.realpath(world.data / "releases" / "v1.1.0")
    last = harness._text(world.uv / "uv.args").split("--end--\n")[-2].splitlines()
    assert last[-2:] == ["--project", real], last


# ---------------------------------------------------------------- H42: the world's own git ----


def test_a_push_into_the_world_s_source_starts_no_git_maintenance_there(world, monkeypatch) -> None:
    """A detached git maintenance in source.git, which a push's receive-pack starts there, writes in what _outside
    walks while a test walks it (objects/maintenance.lock, on git 2.56): the source's own config keeps it out."""
    trace = world.home / "push.trace"
    monkeypatch.setenv("GIT_TRACE", str(trace))
    _release(world, "v1.2.0", world.owner, world.owner)
    started = [line for line in trace.read_text().splitlines() if "run_command:" in line]
    assert any("receive-pack" in line for line in started), started
    assert not [line for line in started if re.search(r"run_command: .*\bgit (?:gc|maintenance)\b", line)], started


# ---------------------------------------------------------------- H15: --newer, --rollback, step 6, --version ----


def _homes(world: World) -> dict[str, tuple[int, int, int]]:
    """Every file and folder of the data folder and of the fleet's home, its state folder with it, as lstat sees it, a
    folder by its mode alone, Python's own __pycache__ left out."""
    fleet = paths.home(REPO)
    found = {}
    for top in (world.data, fleet.root, fleet.state):
        for root, dirs, files in os.walk(top):
            dirs[:] = [each for each in dirs if each != "__pycache__"]
            for each in (*dirs, *files):
                seen = os.lstat(Path(root, each))
                kept = (0, 0) if stat.S_ISDIR(seen.st_mode) else (seen.st_size, seen.st_mtime_ns)
                found[str(Path(root, each))] = (seen.st_mode, *kept)
    return found


def test_newer_answers_with_no_run_while_one_holds_the_fleet_and_changes_nothing(world) -> None:
    """--newer reads the repository's tags and uv's two answers before any run: while a run holds the fleet's lock it
    answers, adds no job and writes nothing in the data folder or the fleet's home; where the repository cannot be
    read it says so, and the interpreter's line still, and exits 1."""
    _installed_first(world)
    syncs, asked = len(_uv_runs(world)), len(_uv_python(world))
    with _a_run():
        before, made = _homes(world), len(_jobs())
        said = _installed(world, "install", "--newer")
        after = _homes(world)
        assert len(_jobs()) == made
    assert said.returncode == EXITS["done"], said.stderr
    assert said.stdout.splitlines() == [
        "v1.1.0 is newer than v1.0.0, which runs: aw install installs it, its signature checked then.",
        PATCH_KNOWN,
    ], said.stdout
    assert [path for path in before.keys() | after.keys() if before.get(path) != after.get(path)] == []
    assert _uv_python(world)[asked:] == READS
    world.source.rename(world.top / "gone.git")
    unread = _installed(world, "install", "--newer")
    assert unread.returncode == EXITS["refused"], unread.stderr
    refusal = f"error: The releases of {world.source}: git ls-remote said: "
    assert [each for each in unread.stderr.splitlines() if each.startswith(refusal)], unread.stderr
    assert unread.stdout.splitlines() == [PATCH_KNOWN], unread.stdout
    assert _current(world) == "releases/v1.0.0" and len(_uv_runs(world)) == syncs
    assert ["python", "upgrade", "3.14"] not in _uv_python(world)[asked:]
    assert [each.read()["outcome"] for each in _jobs()] == ["succeeded"]


def test_the_release_line_says_the_newest_release_above_the_running_one_or_none() -> None:
    newer = "v1.1.0 is newer than {running}, which runs: aw install installs it, its signature checked then."
    lines = {
        (("v1.0.0", "v1.1.0", "v1.2.0-rc.1", "latest"), "v1.0.0"): newer.format(running="v1.0.0"),
        (("v1.1.0",), "v1.1.0-rc.1"): newer.format(running="v1.1.0-rc.1"),
        (("v1.0.0", "v1.1.0"), "v1.1.0"): "v1.1.0 runs, and /src.git has no newer release.",
        (("v1.0.0",), "v1.1.0"): "v1.1.0 runs, and /src.git has no newer release.",
        ((), "v1.1.0"): "v1.1.0 runs, and /src.git has no newer release.",
    }
    for (tags, running), line in lines.items():
        assert install.release_line(tags, running, "/src.git") == line, (tags, running)


def test_the_interpreter_s_line_says_what_this_uv_knows_or_that_uv_cannot_be_asked(home, tmp_path) -> None:
    """uv's answers through the stand-in; uv absent, a sentence. Then, in this process, the line where the patch
    installed is above every download or none is listed, and from answers that are no patch of 3.14 or no list."""
    folder = _uv(tmp_path)
    found = folder / "uv-python" / "cpython-3.14-linux-x86_64-gnu" / "bin" / "python3.14"
    (folder / "newest.json").write_text(json.dumps([THREADED_PATCH, INSTALLED_PATCH]))
    empty = tmp_path / "no-uv"
    empty.mkdir()
    on_path = f"{folder}{os.pathsep}{os.defpath}"
    absent = "error: uv python find --managed-python --system 3.14 did not start (No such file or directory)."
    rows = {
        "a newer patch known": ({"PATH": on_path}, (True, PATCH_KNOWN)),
        "none": ({"PATH": on_path, "UV_STAND_IN_LIST": str(folder / "newest.json")}, (True, PATCH_NEWEST)),
        "uv absent": ({"PATH": str(empty)}, (False, absent)),
    }
    for row, (env, line) in rows.items():
        assert reading.interpreter(env, folder) == line, row
    # A download older than the patch installed is never one aw install upgrades to (review 451, Later 1).
    for listed in (json.dumps([{**KNOWN_PATCH, "version": "3.14.5"}]), "[]"):
        assert install.interpreter_line(str(found), "3.14.7", listed, folder) == PATCH_NEWEST, listed
    for version, listed, why in (("3.14", "[]", "names 3.14, which is no patch of 3.14"), ("3.14.7", "{}", "no list")):
        with pytest.raises(ValueError, match=why):
            install.interpreter_line(str(found), version, listed, folder)


def test_newer_s_reads_take_and_run_no_python_but_uv_s_own_on_any_road(home, tmp_path) -> None:
    """uv takes, and runs to read it (its .pth files with it), the virtualenv VIRTUAL_ENV names, the conda environment
    CONDA_PREFIX names or a .venv above the folder unless find is given --system; conda's base and the Python
    UV_INTERNAL__PARENT_INTERPRETER names on a find; each python3 on PATH, an activated virtualenv's among them, on
    a list but its --only-downloads; and, with no 3.14 of its own, the first python3 on PATH unless find is given
    --managed-python (reviews 443, 447 and 451; H53's probes of uv 0.13.5). On each road --newer runs none but uv's
    own 3.14, and says it."""
    folder = _uv(tmp_path)
    ran = tmp_path / "ran"
    venvs = ("anc/.venv/bin/python", "anc/.venv/bin/python3", "conda/bin/python", "conda/bin/python3")
    for each in (*venvs, "parent/bin/python", "alone/python3"):
        python = tmp_path / each
        python.parent.mkdir(parents=True, exist_ok=True)
        python.write_text(f'#!/bin/sh\necho "{each}" >> "{ran}"\n')
        python.chmod(0o755)
    below = tmp_path / "anc" / "data"
    below.mkdir()
    venv, conda, shim = tmp_path / "anc" / ".venv", tmp_path / "conda", tmp_path / "shim"
    for installed_in in (venv, conda):
        (installed_in / "bin" / "uv").symlink_to(folder / "uv")
    shim.mkdir()
    (shim / "uv").write_text(f'#!/usr/bin/env bash\nexec "{folder / "uv"}" "$@"\n')
    (shim / "uv").chmod(0o755)
    on_path = f"{folder}{os.pathsep}{os.defpath}"
    none = "error: uv python find --managed-python --system 3.14 said: error: No interpreter found for Python 3.14 in"
    rows = {
        # --system
        "a .venv above": ({"PATH": on_path}, below, PATCH_KNOWN),
        # UV_INTERNAL__PARENT_INTERPRETER in UNSET
        "the parent interpreter": (
            {"PATH": on_path, "UV_INTERNAL__PARENT_INTERPRETER": str(tmp_path / "parent" / "bin" / "python")},
            folder,
            PATCH_KNOWN,
        ),
        # CONDA_PREFIX in UNSET; and --only-downloads, where uv is installed in conda's base (review 447 B1)
        "conda's base, uv in it": (
            {"PATH": f"{conda / 'bin'}{os.pathsep}{on_path}", "CONDA_PREFIX": str(conda), "CONDA_DEFAULT_ENV": "base"},
            folder,
            PATCH_KNOWN,
        ),
        # VIRTUAL_ENV in UNSET; and --only-downloads, where uv is installed in the virtualenv (review 447 B1)
        "activated, uv in it": (
            {"PATH": f"{venv / 'bin'}{os.pathsep}{on_path}", "VIRTUAL_ENV": str(venv)},
            folder,
            PATCH_KNOWN,
        ),
        # PATH whole, which a uv that is a script needs (review 447 B2)
        "uv a shim": ({"PATH": f"{shim}{os.pathsep}{on_path}"}, folder, PATCH_KNOWN),
        # --managed-python
        "no 3.14 of uv's own": (
            {"PATH": f"{tmp_path / 'alone'}{os.pathsep}{on_path}", "UV_STAND_IN_NO_PYTHON": "1"},
            folder,
            none,
        ),
    }
    unset = "VIRTUAL_ENV=unset CONDA_PREFIX=unset UV_INTERNAL__PARENT_INTERPRETER=unset"
    for row, (env, cwd, line) in rows.items():
        asked = len(harness._lines(folder / "uv.python"))
        read, said = reading.interpreter(env, cwd)
        assert (read, said[: len(line)]) == (line == PATCH_KNOWN, line), (row, said)
        assert not ran.exists(), (row, ran.read_text())
        reads = READS if read else READS[:1]
        assert [each.split() for each in harness._lines(folder / "uv.python")][asked:] == reads, row
        assert harness._lines(folder / "uv.python.env")[asked:] == [f"{unset} PATH={env['PATH']}"] * len(reads), row


def test_step_6_s_sentence_says_what_uv_changed_and_a_refusal_fails_no_install(world) -> None:
    """uv's answers to python upgrade, in this process; then one through the installed program: a nonzero exit is a
    sentence on standard error, the release installed, the run done."""
    sentences = {
        (0, "Downloading cpython-3.14.9\nInstalled Python 3.14.9 in 886ms\n + cpython-3.14.9-linux-x86_64-gnu"): (
            False,
            "Python 3.14 is now 3.14.9, by uv; the patch before stays, for the runs that use it.",
        ),
        (0, "Python 3.14 is already on the latest supported patch release"): (
            False,
            "Python 3.14 is on the newest patch this uv knows.",
        ),
        (0, "a word of a later uv"): (False, "uv python upgrade 3.14 said: a word of a later uv."),
        (1, "error: Failed to install cpython-3.14.9-linux-x86_64-gnu"): (
            True,
            "Python 3.14 is as it was: uv python upgrade 3.14 ended with exit 1 (error: Failed to install"
            " cpython-3.14.9-linux-x86_64-gnu); the release is installed.",
        ),
        (None, "No such file or directory"): (
            True,
            "Python 3.14 is as it was: uv python upgrade 3.14 did not start (No such file or directory); the release is"
            " installed.",
        ),
    }
    for (status, heard), said in sentences.items():
        assert install.upgrade_said(status, heard) == said, heard
    _installed_first(world)
    offline = _installed(world, "install", env={"UV_STAND_IN_UPGRADE": "offline"})
    assert offline.returncode == EXITS["done"], offline.stderr
    refusal = sentences[1, "error: Failed to install cpython-3.14.9-linux-x86_64-gnu"][1]
    assert offline.stderr.splitlines()[-1] == refusal, offline.stderr
    assert _current(world) == "releases/v1.1.0" and _uv_python(world) == [["python", "upgrade", "3.14"]] * 2
    assert [each.read()["outcome"] for each in _jobs()] == ["succeeded"] * 2


def _fleet_record(vault: int) -> None:
    """The fleet's record, fleet.json, as a release that keeps the vault in format vault wrote it."""
    where = record.path(paths.home(REPO))
    where.parent.mkdir(parents=True, exist_ok=True)
    stores = {**record.KNOWN, "vault": vault}
    held = {"format": record.FORMAT, "fleet": str(uuid.uuid4()), "stores": stores, "controller": record.NONE}
    where.write_text(json.dumps(held) + "\n")


def _raised_kept(world: World, *, jobs: bool = False) -> None:
    """v1.2.0 published, whose fleet/record.py reads the vault up to format 4, where v1.0.0's and v1.1.0's read 3; with
    jobs, it writes its jobs in format 2 as well."""
    found = world.work / "lib" / "claude_vm" / "fleet" / "record.py"
    text = found.read_text()
    assert text.count('MappingProxyType({"vault": 3,') == 1 and text.count('"jobs": 1})') == 1
    text = text.replace('MappingProxyType({"vault": 3,', 'MappingProxyType({"vault": 4,')
    found.write_text(text.replace('"jobs": 1})', '"jobs": 2})') if jobs else text)
    _release(world, "v1.2.0", world.owner, world.owner)


def test_rollback_goes_back_to_the_release_kept_checked_and_never_across_a_format_it_does_not_read(world) -> None:
    """--rollback after a first install alone is refused. Then v1.2.0, whose record.py reads more than v1.0.0's: a
    rollback to v1.0.0 with its files changed is refused as any kept release is; with the vault in format 4, which
    only v1.2.0 reads, it is refused, and so are --version back and a rollback with current gone, each by asking v1.0.0;
    in format 3 it switches as kept, with no network, no sync and no step 6, and names the line back."""
    _installed_first(world)
    releases, kept = world.data / "releases", world.data / "releases" / "v1.0.0"
    alone = _installed(world, "install", "--rollback")
    assert alone.returncode == EXITS["refused"], alone.stderr
    assert alone.stderr.splitlines()[-1] == (
        f"error: {releases} keeps no whole release older than v1.0.0: there is none to go back to"
    ), alone.stderr
    assert _current(world) == "releases/v1.0.0"
    _raised_kept(world)
    assert _installed(world, "install").returncode == EXITS["done"] and _current(world) == "releases/v1.2.0"
    syncs, asked = len(_uv_runs(world)), len(_uv_python(world))
    (kept / "NEWS").write_text("changed\n")
    changed = _installed(world, "install", "--rollback")
    assert changed.returncode == EXITS["refused"], changed.stderr
    assert f"error: {kept} has files changed from its tag v1.0.0: M NEWS" in changed.stderr.splitlines()
    assert f"{kept} is kept as it is, and nothing is switched." in changed.stdout.splitlines(), changed.stdout
    assert _current(world) == "releases/v1.2.0"
    (kept / "NEWS").write_text("v1.0.0\n")
    _fleet_record(4)
    raised = (
        "error: this fleet keeps its vault in format 4, where v1.0.0 reads 3 at most: going back to v1.0.0 is refused,"
        " and v1.2.0 stays installed"
    )
    for words in (("--rollback",), ("--version", "1.0.0")):
        refused = _installed(world, "install", *words)
        assert refused.returncode == EXITS["refused"], refused.stderr
        assert refused.stderr.splitlines()[-1] == raised, (words, refused.stderr)
        assert _current(world) == "releases/v1.2.0"
    other = world.top / "other"
    other.mkdir()
    os.symlink(releases / "v1.2.0", other / "current")
    launcher = world.top / "v1.2.0-aw"
    launcher.write_text(install.launcher_text(other))
    launcher.chmod(0o755)
    (world.data / "current").rename(world.data / "current.aside")
    gone = _installed(world, "install", "--rollback", launcher=launcher)
    assert gone.returncode == EXITS["refused"], gone.stderr
    assert gone.stderr.splitlines()[-1] == raised, gone.stderr
    assert not (world.data / "current").is_symlink()
    (world.data / "current.aside").rename(world.data / "current")
    _fleet_record(3)
    world.source.rename(world.top / "gone.git")
    back = _installed(world, "install", "--rollback")
    assert back.returncode == EXITS["done"], back.stderr
    said = back.stdout.splitlines()
    assert f"aw is now v1.0.0, in {kept}, kept from before: nothing fetched." in said, back.stdout
    left = releases / "v1.2.0"
    assert f"The release before, in {left}, is kept: aw install --version v1.2.0 goes back to it." in said, back.stdout
    assert _current(world) == "releases/v1.0.0"
    assert len(_uv_runs(world)) == syncs and _uv_python(world)[asked:] == []


def test_a_newer_release_s_first_command_goes_back_and_leaves_a_lower_record_as_it_was(world) -> None:
    """install neither checks nor raises the fleet's record (§16.9): with a fleet in format 1, v1.2.0 installed over
    it, whose record.py reads the vault in format 4 and its jobs in format 2, goes back to v1.0.0 with --rollback as its
    first command, and fleet.json is byte for byte as it was. Review 282, 1: v1.2.0 writes no job into the jobs the
    record numbers 1, which v1.0.0 would read as its own."""
    _installed_first(world)
    _fleet_record(1)
    kept = record.path(paths.home(REPO)).read_bytes()
    _raised_kept(world, jobs=True)
    assert _installed(world, "install").returncode == EXITS["done"] and _current(world) == "releases/v1.2.0"
    made = sorted(each.id for each in _jobs())
    back = _installed(world, "install", "--rollback")
    assert back.returncode == EXITS["done"], back.stderr
    assert _current(world) == "releases/v1.0.0"
    assert record.path(paths.home(REPO)).read_bytes() == kept
    assert sorted(each.id for each in _jobs()) == made
    assert "this fleet keeps its jobs in format 1, where this program writes 2" in back.stderr, back.stderr


def test_a_run_cancelled_while_the_older_release_says_what_it_reads_switches_nothing(world) -> None:
    """Review 264's P3: a Ctrl-C while v1.0.0's own Python is asked what it reads, which the stand-in answers only once
    the run reads cancelling; the format check then passes, and the run ends cancelled, nothing switched."""
    _installed_first(world)
    assert _installed(world, "install").returncode == EXITS["done"]
    _fleet_record(1)
    python = Path(os.path.realpath(world.data / "releases" / "v1.0.0")) / ".venv" / "bin" / "python"
    asked, go = world.uv / "reads.pid", world.uv / "reads.go"
    python.write_text(
        f'#!/bin/sh\ncase "$*" in *record.KNOWN*) echo "$$" > "{asked}"; i=0\n'
        f'  while [ ! -e "{go}" ] && [ "$i" -lt 600 ]; do sleep 0.05; i=$((i + 1)); done ;;\nesac\n'
        f'exec "{sys.executable}" "$@"\n'
    )
    process = subprocess.Popen(
        [str(world.home / ".local" / "bin" / "aw"), "install", "--rollback"],
        cwd=world.top,
        env=environment(world.home, None, first_on_path=(world.uv,)),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        end = time.monotonic() + 120
        while not asked.exists() or not asked.read_text().strip():
            assert process.poll() is None and time.monotonic() < end, "v1.0.0 was never asked what it reads"
            time.sleep(0.05)
        process.send_signal(signal.SIGINT)
        while "cancelling" not in [jobs.state(each) for each in _jobs()]:
            assert process.poll() is None and time.monotonic() < end, "the run never read cancelling"
            time.sleep(0.05)
        go.touch()
        out, err = process.communicate(timeout=120)
    finally:
        go.touch()
        if process.poll() is None:
            harness._end(process)
    assert process.returncode == EXITS["cancelled"], err
    assert "aw is now" not in out and "error:" not in err, (out, err)
    assert _current(world) == "releases/v1.1.0"
    assert sorted(each.read()["outcome"] for each in _jobs()) == ["cancelled", "succeeded", "succeeded"]


@pytest.mark.parametrize("sent", [signal.SIGINT, signal.SIGHUP])
def test_a_ctrl_c_or_a_closed_window_during_step_6_leaves_the_install_done(sent, world) -> None:
    """Review 266, 4: the switch is what the run is for (Context.done), so a Ctrl-C once uv python upgrade has written
    its pid stops uv alone: the release stays switched to, the run ends done, and one sentence says what was cut. A
    closed window is recorded the same, and the process dies of it with nothing more said (review 271, 1)."""
    _installed_first(world)
    begun = world.uv / "upgrade.pid"
    process = subprocess.Popen(
        [str(world.home / ".local" / "bin" / "aw"), "install"],
        cwd=world.top,
        env=environment(world.home, {"UV_STAND_IN_UPGRADE": "waits"}, first_on_path=(world.uv,)),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        end = time.monotonic() + 120
        while not begun.exists() or not begun.read_text().strip():
            assert process.poll() is None and time.monotonic() < end, "step 6 never began"
            time.sleep(0.05)
        process.send_signal(sent)
        out, err = process.communicate(timeout=120)
    finally:
        if process.poll() is None:
            harness._end(process)
    closed = sent == signal.SIGHUP
    assert process.returncode == (-sent if closed else EXITS["done"]), err
    assert (out.splitlines()[-1] == install.CUT_SHORT.format(python="3.14")) is not closed, out
    assert _current(world) == "releases/v1.1.0"
    assert [each.read()["outcome"] for each in _jobs()] == ["succeeded"] * 2


def test_step_6_cut_short_says_a_switch_stands_only_where_one_was_made(capsys, tmp_path) -> None:
    """Review 268, 4: an install with nothing newer switches nothing, so its step 6 cut short says nothing stands."""
    done: list[int] = []
    cancelled = types.SimpleNamespace(is_set=lambda: True)
    ctx: Any = types.SimpleNamespace(cancelled=cancelled, emit=lambda *_: None, done=done.append)
    step = install._Steps(ctx, False, {})
    assert asyncio.run(step.upgraded(tmp_path)) == EXITS["cancelled"]
    assert capsys.readouterr().out == "" and done == []
    step.switched()
    assert asyncio.run(step.upgraded(tmp_path)) == EXITS["cancelled"]
    assert capsys.readouterr().out == install.CUT_SHORT.format(python="3.14") + "\n" and done == [EXITS["done"]]


# A read that does not end, as a git ls-remote that waits: it starts a child in a process group of its own, says both
# pids in the file it is given, and sleeps.
SPAWNS = r"""
import os, subprocess, sys, time
child = subprocess.Popen(["sleep", "300"], process_group=0)
with open(sys.argv[1] + ".part", "w") as out:
    out.write(f"{os.getpid()} {child.pid}")
os.rename(sys.argv[1] + ".part", sys.argv[1])
time.sleep(30)
"""


def _spawner(where: Path) -> tuple[list[str], Path]:
    """SPAWNS' command in where, and the file it says its pids in."""
    script = where / "spawns.py"
    script.write_text(SPAWNS)
    return [sys.executable, "-I", str(script), str(where / "spawned")], where / "spawned"


def _gone(pid: int, within: float = 10) -> bool:
    end = time.monotonic() + within
    while time.monotonic() < end:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


def _killed(pids: list[int]) -> None:
    for pid in pids:
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGKILL)


def test_a_read_of_newer_s_that_does_not_end_in_time_is_ended_with_its_tree(monkeypatch, tmp_path) -> None:
    """Review 266, 5: a read is waited for within release.SECONDS, set small here; past it, it is ended with what it
    started in a group of its own, and said."""
    monkeypatch.setattr(reading.release, "SECONDS", 1.5)
    argv, said = _spawner(tmp_path)
    started: list[int] = []
    try:
        read = reading._read(argv, tmp_path, dict(os.environ), "The read")
        started = [int(each) for each in said.read_text().split()] if said.exists() else []
        left = [pid for pid in started if not _gone(pid)]
    finally:
        _killed(started)
    assert read == (False, "The read took longer than 1.5 s.")
    assert len(started) == 2 and left == [], started


def test_a_read_of_newer_s_is_ended_with_its_tree_though_a_signal_cuts_its_end_short(monkeypatch, tmp_path) -> None:
    """Review 269, 1: a first signal that comes as a read past its time is being ended leaves nothing of it running."""
    ends: list[int] = []
    end = proc.end

    def cut_short(pid: int) -> None:
        ends.append(pid)
        if len(ends) == 1:
            raise reading.Signalled(signal.SIGQUIT)
        end(pid)

    monkeypatch.setattr(reading.release, "SECONDS", 1.5)
    monkeypatch.setattr(proc, "end", cut_short)
    argv, said = _spawner(tmp_path)
    started: list[int] = []
    try:
        with pytest.raises(reading.Signalled):
            reading._read(argv, tmp_path, dict(os.environ), "The read")
        started = [int(each) for each in said.read_text().split()] if said.exists() else []
        left = [pid for pid in started if not _gone(pid)]
    finally:
        _killed(started)
    assert len(started) == 2 and left == [], started


def _ignoring_hangups() -> None:
    """In aw, before it starts: the interrupts at their defaults, then SIGHUP ignored, as nohup leaves it."""
    harness._default_signals()
    signal.signal(signal.SIGHUP, signal.SIG_IGN)


def test_newer_s_read_ends_with_its_tree_at_a_ctrl_c_and_at_two_signals_at_once(world) -> None:
    """Reviews 266 (2, 5) and 268 (1, 3): a git ls-remote that waits, having started a child in a group of its own, is
    ended with it at a Ctrl-C, which exits 130, a hangup ignored on the way in (nohup) ending nothing before it; and at
    a SIGTERM and a SIGHUP pending at once, the second stopping nothing of the end the first began: aw dies of one."""
    _installed_first(world)
    argv, said = _spawner(world.top)
    git = world.top / "waiting-git"
    git.mkdir()
    (git / "git").write_text(f"#!/bin/sh\nexec {shlex.join(argv)}\n")
    (git / "git").chmod(0o755)
    for preexec, sent, statuses in (
        (_ignoring_hangups, (signal.SIGHUP, signal.SIGINT), {EXITS["cancelled"]}),
        (harness._default_signals, (signal.SIGTERM, signal.SIGHUP), {-signal.SIGTERM, -signal.SIGHUP}),
    ):
        said.unlink(missing_ok=True)
        process = subprocess.Popen(
            [str(world.home / ".local" / "bin" / "aw"), "install", "--newer"],
            cwd=world.top,
            env=environment(world.home, None, first_on_path=(git, world.uv)),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            preexec_fn=preexec,  # only signal, safe beside xdist's thread
        )
        started: list[int] = []
        try:
            end = time.monotonic() + 120
            while not said.exists():
                assert process.poll() is None and time.monotonic() < end, "git ls-remote never began"
                time.sleep(0.05)
            started = [int(each) for each in said.read_text().split()]
            # Stopped while they are sent, so that both are pending when it goes on.
            os.kill(process.pid, signal.SIGSTOP)
            assert os.WIFSTOPPED(os.waitpid(process.pid, os.WUNTRACED)[1])
            for signum in sent:
                os.kill(process.pid, signum)
            os.kill(process.pid, signal.SIGCONT)
            out, err = process.communicate(timeout=20)
            left = [pid for pid in started if not _gone(pid)]
        finally:
            if process.poll() is None:
                harness._end(process)
            _killed(started)
        assert process.returncode in statuses, (sent, out, err)
        assert len(started) == 2 and left == [], (sent, started)
    assert [each.read()["outcome"] for each in _jobs()] == ["succeeded"]


def test_rollback_takes_the_newest_whole_release_kept_older_than_the_one_installed(tmp_path) -> None:
    releases = tmp_path / "releases"
    for tag, version in (("v1.0.0", "v1.0.0"), ("v1.1.0", "v1.1.0"), ("v1.2.0", "v1.2.0"), ("v1.0.7", "v1.0.6")):
        (releases / tag).mkdir(parents=True)
        (releases / tag / "release.json").write_text(json.dumps({"version": version, "repository": "/src.git"}))
    # A leftover with no record, a link, a staging folder: none is a release kept whole.
    (releases / "v1.1.5").mkdir()
    (releases / "v1.1.6").symlink_to("v1.1.0")
    (releases / ".v1.1.7.123").mkdir()
    chosen = {"v1.2.0": "v1.1.0", "v1.1.9": "v1.1.0", "v1.1.0": "v1.0.0", "v1.1.0-rc.1": "v1.0.0", "v1.0.0": None}
    assert {named: install.older_kept(releases, named) for named in chosen} == chosen
    assert install.older_kept(tmp_path / "none", "v1.1.0") is None


def test_a_format_raised_above_what_the_older_release_reads_is_said_each_by_name() -> None:
    fleet, reads = str(uuid.uuid4()), {"format": 1, "stores": {"vault": 1, "settings": 1, "hosts": 1}}
    kept = {
        (1, 1, 1, 1): None,
        (1, 2, 1, 5): "its vault in format 2, where v1.0.0 reads 1 at most",
        (2, 1, 3, 1): "its record (fleet.json) in format 2, where v1.0.0 reads 1 at most and its settings in format 3,"
        " where v1.0.0 reads 1 at most",
    }
    for (number, vault, settings, jobs_format), said in kept.items():
        stores = {"vault": vault, "settings": settings, "hosts": 1, "jobs": jobs_format}
        assert install.raised(record.FleetRecord(number, fleet, stores), reads, "v1.0.0") == said, stores
    for answer in ({"format": True, "stores": {}}, {"format": 1, "stores": {"vault": 0}}, ["format"]):
        with pytest.raises(ValueError):
            install.raised(record.FleetRecord(1, fleet, record.KNOWN), answer, "v1.0.0")


def test_aw_version_says_the_release_and_its_folder_or_the_checkout_and_the_interpreter(home, capsys) -> None:
    python = ".".join(str(part) for part in sys.version_info[:3])
    release = _a_tree(paths.installed()[2] / "releases" / "v3.0.0")
    (release / "tools").mkdir()
    (release / "release.json").write_text('{"version": "v3.0.0", "repository": "/nowhere"}\n')
    real = Path(os.path.realpath(release))
    assert main.main([str(release / "tools" / "aw"), "--version"]) == EXITS["done"]
    assert capsys.readouterr().out == f"aw v3.0.0, installed in {real}, on Python {python}\n"
    assert main.main([str(REPO / "tools" / "aw"), "--version"]) == EXITS["done"]
    assert capsys.readouterr().out == f"aw from the checkout {REPO.resolve()}, on Python {python}\n"
