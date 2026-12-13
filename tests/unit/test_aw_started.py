"""Where aw was started, one word of four, and the folder a run of code or deploy carries from there as a repository
sync's source (lib/claude_vm/cli/started.py, lib/claude_vm/cli/main.py; docs/architecture/engine/3-cli.md §16.3).

The word is tools/check started's for every start of the table, held in this process beside the shell's own answers,
read in one run of it: this checkout and a folder of it, a worktree nested in it, reached through a link too, another
repository, a folder in no repository, none given, a start relative to the checkout, a copy with no git of its own
inside another work tree, and a start that is gone, is a file or cannot be entered. Only code given --project or
--session, and deploy given --project, carry from a start in this checkout's repository or another one outside its
folder, by its real path and with its word; from a worktree inside it or a folder in no repository, nothing; a path
that holds a template's braces is carried as any other; an exported STARTED_IN changes nothing. main hands the source
to the run's own words, --project's and --session's alike, and refuses, in one sentence, a start that is gone where
the run asks its word, and no other run; install refuses a start that cannot be entered before its run. code's and
deploy's handlers keep the source in what they ask. One run through tools/aw from another repository reaches its
handler. A run the agents' server started carries from the session's folder it names alone, held again, and the
launcher started as the server starts it runs on the server's python3.
"""

from __future__ import annotations

import contextlib
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from aw_kit import environment, run_aw
from harness import GIT_ENV, REPO
from test_aw_install_checkout import _checkout

from claude_vm.cli import dispatch, install, main, started
from claude_vm.engine import code
from claude_vm.runs import detached
from claude_vm.runs.detached import CODE, FOLDER, SERVER
from claude_vm.schema import printer
from claude_vm.schema.words import EXITS

AW = str(REPO / "tools" / "aw")
SESSION = "0a608ad8-1b2c-4d3e-8f90-123456789abc"
JOB = "0123456789abcdef"
# A folder of mode 0 is read and entered by root as by its owner: such a test, or the word table's row, is left out.
NOT_AS_ROOT = pytest.mark.skipif(os.geteuid() == 0, reason="root enters what a folder's mode forbids")
# A tools/aw that is the program's own main, with the run's begin and its dispatch said in place of its handler.
LAUNCHED = """import json, os, sys
sys.path.insert(0, {lib!r})
from claude_vm.cli import dispatch, main
from claude_vm.runs import detached


def handed(root, verb, run, values):
    detached.begin()
    print(json.dumps({{"prefix": sys.prefix, "source": run.source, "folder": os.environ.get({folder!r})}}))
    return 0


dispatch.dispatch = handed
sys.exit(main.main(sys.argv))
"""
# A repository sync's source as cli/started.py hands it: the folder and its word.
SOURCE = ("/src/app", "elsewhere")


def _git(*args: str) -> None:
    subprocess.run(["git", *args], env={**os.environ, **GIT_ENV}, check=True, capture_output=True, timeout=60)


def _world(tmp_path: Path) -> SimpleNamespace:
    """A checkout with a worktree nested under .claude/worktrees/, as this checkout's own are, another repository, a
    folder in no repository, links to the nested worktree and the other repository, and a copy of a checkout with no
    git of its own inside the other repository."""
    outer, other, plain = tmp_path / "outer", tmp_path / "other", tmp_path / "plain"
    for folder in (outer / "sub", other / "deep", plain):
        folder.mkdir(parents=True)
    for repository in (outer, other):
        _git("init", "-q", str(repository))
    _git("-C", str(outer), "commit", "-q", "--allow-empty", "-m", "x")
    nested = outer / ".claude" / "worktrees" / "older"
    _git("-C", str(outer), "worktree", "add", "-q", str(nested))
    (tmp_path / "to-nested").symlink_to(nested, target_is_directory=True)
    (tmp_path / "to-other").symlink_to(other, target_is_directory=True)
    (other / "copy").mkdir()
    (tmp_path / "a-file").write_text("")
    (tmp_path / "locked").mkdir()
    return SimpleNamespace(outer=outer, other=other, plain=plain, nested=nested, copy=other / "copy", top=tmp_path)


def _table(world: SimpleNamespace) -> list[tuple[Path, str, str]]:
    """Each start, the checkout it is asked from and its word; unread for one that cannot be read."""
    outer = world.outer
    rows = [
        (outer, str(outer), "this"),
        (outer, str(outer / "sub"), "this"),
        (outer, "sub", "this"),
        (outer, str(world.nested), "inside"),
        (outer, str(world.top / "to-nested"), "inside"),
        (outer, str(world.other), "elsewhere"),
        (outer, str(world.other / "deep"), "elsewhere"),
        (outer, "../other", "elsewhere"),
        (outer, str(world.top / "to-other"), "elsewhere"),
        (outer, str(world.plain), "none"),
        (outer, "", "none"),
        (world.copy, str(world.other), "this"),
        (outer, str(world.top / "gone"), "unread"),
        (outer, str(world.top / "a-file"), "unread"),
        *([(outer, str(world.top / "locked"), "unread")] if os.geteuid() != 0 else []),
    ]
    variant = world.nested.with_name(world.nested.name.swapcase())
    if variant.exists():
        rows.append((outer, str(variant), "inside"))
    return rows


def _word(start: str, checkout: Path) -> str:
    try:
        return started.word(start, checkout, os.environ)
    except started.Unread:
        return "unread"


def test_the_word_is_tools_check_started_s_for_every_start(tmp_path) -> None:
    world = _world(tmp_path)
    rows = _table(world)
    (tmp_path / "locked").chmod(0)
    try:
        _words_agree(rows)
    finally:
        (tmp_path / "locked").chmod(0o755)


def _words_agree(rows: list[tuple[Path, str, str]]) -> None:
    script = "".join(
        f"(cd {shlex.quote(str(checkout))} && {shlex.quote(str(REPO / 'tools' / 'check'))} started"
        f" {shlex.quote(start)} 2>/dev/null || echo unread)\n"
        for checkout, start, _ in rows
    )
    shell = subprocess.run(
        ["/bin/sh", "-c", script], env={**os.environ, **GIT_ENV}, capture_output=True, text=True, timeout=120
    )
    assert shell.stdout.splitlines() == [word for _, _, word in rows], shell.stderr
    assert [_word(start, checkout) for checkout, start, _ in rows] == [word for _, _, word in rows]
    assert set(started.WORDS) == {word for _, _, word in rows} - {"unread"}


def test_the_word_is_asked_with_git_s_own_variables_as_tools_check_started_has_them(tmp_path) -> None:
    # GIT_CEILING_DIRECTORIES above a folder of another repository: git finds no repository there, for the launcher's
    # word and the program's alike.
    world = _world(tmp_path)
    start = world.other / "deep"
    ceiling = {**os.environ, "GIT_CEILING_DIRECTORIES": str(world.other.resolve())}
    shell = subprocess.run(
        [str(REPO / "tools" / "check"), "started", str(start)],
        cwd=world.outer,
        env={**ceiling, **GIT_ENV},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert (shell.stdout, started.word(str(start), world.outer, ceiling)) == ("none\n", "none"), shell.stderr
    assert started.word(str(start), world.outer, os.environ) == "elsewhere"


def test_only_code_and_deploy_given_a_folder_to_open_carry_from_this_repository_or_another(tmp_path) -> None:
    world = _world(tmp_path)
    braces = tmp_path / "code" / "{{ 6 * 7 }}{% if 1 %}{# x #}" / "app"
    braces.mkdir(parents=True)
    _git("init", "-q", str(braces))
    other, outer = (str(world.other.resolve()), "elsewhere"), world.outer
    sub = (str(outer.resolve() / "sub"), "this")
    rows = [
        ("code", {"project": "demo"}, str(world.other), other),
        ("code", {"session": SESSION}, str(world.other / "deep"), (str(world.other.resolve() / "deep"), "elsewhere")),
        ("deploy", {"project": "demo"}, str(tmp_path / "to-other"), other),
        ("deploy", {"project": "demo"}, str(braces), (str(braces.resolve()), "elsewhere")),
        ("deploy", {"project": ""}, str(world.other), None),
        ("deploy", {"session": SESSION}, str(world.other), None),
        ("code", {}, str(world.other), None),
        ("destroy", {"project": "demo"}, str(world.other), None),
        ("code", {"project": "demo"}, str(outer), (str(outer.resolve()), "this")),
        ("deploy", {"project": "demo"}, str(outer / "sub"), sub),
        ("code", {"session": SESSION}, "sub", sub),
        ("code", {"project": "demo"}, str(world.nested), None),
        ("deploy", {"project": "demo"}, str(world.plain), None),
        ("code", {}, str(tmp_path / "gone"), None),
    ]
    given = {**os.environ, "STARTED_IN": str(world.other)}
    assert [started.source(verb, values, start, outer, given) for verb, values, start, _ in rows] == [
        source for *_, source in rows
    ]
    with pytest.raises(started.Unread):
        started.source("code", {"project": "demo"}, str(tmp_path / "gone"), outer, os.environ)


def _dispatched(monkeypatch) -> list:
    handed: list = []
    monkeypatch.setattr(dispatch, "dispatch", lambda root, verb, run, values: handed.append(run) or 0)
    return handed


def test_main_hands_the_folder_it_was_started_in_to_the_run_s_own_words(monkeypatch, tmp_path) -> None:
    world = _world(tmp_path)
    handed = _dispatched(monkeypatch)
    monkeypatch.setenv("STARTED_IN", str(world.plain))
    monkeypatch.chdir(world.other / "deep")
    assert main.main([AW, "code", "alpha", "--project", "demo"]) == 0
    assert main.main([AW, "code", "alpha", "--session", SESSION]) == 0
    assert main.main([AW, "code", "alpha"]) == 0
    monkeypatch.chdir(world.plain)
    assert main.main([AW, "code", "alpha", "--project", "demo"]) == 0
    deep = (str(world.other.resolve() / "deep"), "elsewhere")
    assert [run.source for run in handed] == [deep, deep, None, None]


@pytest.fixture
def code_fd():
    """The write end of a pipe this process holds, as the agents' server hands one in CODE: its number, as a word."""
    reading, writing = os.pipe()
    yield str(writing)
    for descriptor in (reading, writing):
        with contextlib.suppress(OSError):
            os.close(descriptor)


def test_a_run_the_agents_server_started_carries_nothing(monkeypatch, tmp_path, code_fd) -> None:
    # Its children start in the checkout, which is no person's start: none of its runs started there has a source,
    # from this checkout's repository or any other (G57's folder aside). A job's ID in SERVER and the pipe in CODE
    # mark such a run (runs/detached.py's handing). Nor does it ask git the word; and it is told before begin.
    world = _world(tmp_path)
    handed: list = []
    for name in ("_RUNNING", "_SERVER", "_HANDED"):
        monkeypatch.setattr(detached, name, getattr(detached, name))
    monkeypatch.setattr(printer, "_program", printer._program)

    def begun(root, verb, run, values) -> int:
        detached.begin()
        handed.append((run.source, os.environ.get(SERVER)))
        return 0

    monkeypatch.setattr(dispatch, "dispatch", begun)
    asked: list[str] = []
    given = started._top
    monkeypatch.setattr(started, "_top", lambda folder, environ: asked.append(folder) or given(folder, environ))
    monkeypatch.chdir(world.other / "deep")
    for argv in (["deploy", "alpha", "--project", "demo"], ["code", "alpha", "--session", SESSION]):
        monkeypatch.setenv(SERVER, JOB)
        monkeypatch.setenv(CODE, code_fd)
        assert main.main([AW, *argv]) == 0
    assert asked == []
    monkeypatch.setenv(SERVER, "no job")
    assert main.main([AW, "code", "alpha", "--project", "demo"]) == 0
    deep = (str(world.other.resolve() / "deep"), "elsewhere")
    assert handed == [(None, None), (None, None), (deep, None)] and asked
    served = {**os.environ, SERVER: JOB, CODE: code_fd}
    assert started.source("code", {"project": "demo"}, str(world.outer), world.outer, served) is None


def test_a_server_s_run_carries_from_the_folder_it_named_alone_held_again(
    monkeypatch, capsys, tmp_path, code_fd
) -> None:
    # G57, review 356's H1: the server starts every child in the checkout and names the session's folder in FOLDER,
    # which a run takes as its start where it holds the server's pipe (review 359's M1: SERVER and FOLDER alone, which
    # a project's env can set, steer nothing) and held holds it, a link to it as it; begin takes FOLDER out with
    # SERVER. A folder that cannot be entered is said, as any start that cannot be read.
    world = _world(tmp_path)
    handed: list = []
    for name in ("_RUNNING", "_SERVER", "_HANDED"):
        monkeypatch.setattr(detached, name, getattr(detached, name))
    monkeypatch.setattr(printer, "_program", printer._program)

    def begun(root, verb, run, values) -> int:
        detached.begin()
        handed.append((run.source, os.environ.get(SERVER), os.environ.get(FOLDER)))
        return 0

    monkeypatch.setattr(dispatch, "dispatch", begun)
    other = world.other.resolve()
    (tmp_path / "linked\x1bname").symlink_to(other, target_is_directory=True)
    (tmp_path / "odd\x1bname").mkdir()
    (tmp_path / "to-odd").symlink_to(tmp_path / "odd\x1bname", target_is_directory=True)
    monkeypatch.chdir(REPO)
    named = ["to-other", "plain", "gone", "linked\x1bname", "to-odd"]
    for folder in [str(world.top / name) for name in named] + ["other", "."]:
        monkeypatch.setenv(SERVER, JOB)
        monkeypatch.setenv(CODE, code_fd)
        monkeypatch.setenv(FOLDER, folder)
        assert main.main([AW, "code", "alpha", "--project", "demo"]) == 0, folder
    assert handed == [((str(other), "elsewhere"), None, None)] + [(None, None, None)] * 6
    monkeypatch.chdir(other / "deep")
    deep = ((str(other / "deep"), "elsewhere"), None, None)
    for server in (JOB, None):
        if server:
            monkeypatch.setenv(SERVER, server)
        monkeypatch.setenv(FOLDER, str(world.plain))
        assert main.main([AW, "deploy", "alpha", "--project", "demo"]) == 0
        assert handed[-1] == deep, server
    served = {**os.environ, SERVER: JOB, CODE: code_fd, FOLDER: str(other)}
    assert started.source("login", {"project": "demo"}, str(REPO), REPO, served) is None
    assert started.source("deploy", {"project": "demo"}, str(REPO), REPO, served) == (str(other), "elsewhere")
    locked = world.top / "locked"
    capsys.readouterr()
    if os.geteuid() != 0:
        locked.chmod(0)
        try:
            monkeypatch.setenv(SERVER, JOB)
            monkeypatch.setenv(CODE, code_fd)
            monkeypatch.setenv(FOLDER, str(locked))
            assert main.main([AW, "code", "alpha", "--project", "demo"]) != 0
        finally:
            locked.chmod(0o755)
        error = capsys.readouterr().err
        assert error == f"error: aw was started in {shlex.quote(str(locked))}, which cannot be read\n", error


def test_through_the_launcher_a_server_s_deploy_and_code_run_on_its_python3_and_carry_the_session_s_folder(
    home, tmp_path
) -> None:
    # Review 356's H1, as its P1 ran it: python3 on the PATH a virtualenv's, the checkout with no environment of its
    # own, the session's folder another repository. Started in the checkout as the server starts it, the launcher takes
    # that python3 (told), and the run carries the folder FOLDER names.
    checkout = _checkout(home.parent, "checkout", program="stand-in")
    (checkout / "tools" / "aw").write_text(LAUNCHED.format(lib=str(REPO / "lib"), folder=FOLDER))
    venv = home.parent / "theirs"
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(venv)], check=True, timeout=120)
    (site,) = venv.glob("lib/python3*/site-packages")
    (site / "suite.pth").write_text("".join(f"{entry}\n" for entry in sys.path if entry.endswith("site-packages")))
    session = home.parent / "session"
    session.mkdir()
    _git("init", "-q", str(session))
    reading, writing = os.pipe()
    given = {**GIT_ENV, "PYTHON": "", SERVER: JOB, CODE: str(writing), FOLDER: str(session)}
    env = environment(home, given, (venv / "bin",))
    run = {"cwd": checkout, "env": env, "pass_fds": (writing,), "stdin": subprocess.DEVNULL, "timeout": 120}
    try:
        argvs = [[str(checkout / "aw"), verb, "alpha", "--project", "demo"] for verb in ("code", "deploy")]
        results = [subprocess.run(argv, capture_output=True, text=True, check=False, **run) for argv in argvs]
    finally:
        os.close(reading)
        os.close(writing)
    for result in results:
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout) == {
            "prefix": str(venv),
            "source": [os.path.realpath(session), "elsewhere"],
            "folder": None,
        }, result.stdout


def test_a_run_from_another_repository_given_a_project_reaches_its_handler(home, tmp_path) -> None:
    # The one case through tools/aw: the word asked of git in the program's own process, where nothing else runs
    # first, and the handler's refusal of a home with no fleet after it.
    other = tmp_path / "other"
    other.mkdir()
    _git("init", "-q", str(other))
    result = run_aw("code", "alpha", "--project", "demo", home=home, cwd=other, env=GIT_ENV)
    assert (result.returncode, result.stdout) == (1, ""), result.stderr
    assert result.stderr.rstrip("\n").endswith(" missing. Run: aw init"), result.stderr


def test_a_start_that_is_gone_refuses_a_run_that_asks_its_word_and_no_other(monkeypatch, capsys) -> None:
    handed = _dispatched(monkeypatch)

    def gone() -> str:
        raise FileNotFoundError(2, "No such file or directory")

    monkeypatch.setenv("PWD", "/a folder/that is gone")
    monkeypatch.setattr(os, "getcwd", gone)
    assert main.main([AW, "status"]) == 0 and main.main([AW, "code", "alpha"]) == 0 and len(handed) == 2
    assert main.main([AW, "code", "alpha", "--project", "demo"]) == EXITS["refused"] == 1
    monkeypatch.delenv("PWD")
    assert main.main([AW, "deploy", "alpha", "--project", "demo"]) == EXITS["refused"]
    out, err = capsys.readouterr()
    assert (out, len(handed)) == ("", 2)
    # Gone, PWD or no PWD: a folder of that name, were there one, would be another.
    assert err.splitlines() == ["error: aw was started in a folder that is gone, which cannot be read"] * 2


def test_a_start_getcwd_is_refused_in_is_said_as_one_that_cannot_be_read(monkeypatch, tmp_path) -> None:
    # macOS's getcwd refuses a folder of mode 0, or one under a folder it cannot read, where Linux's answers: never
    # said as gone, and named only where PWD is that folder by stat.
    def refused() -> str:
        raise PermissionError(13, "Permission denied")

    here, other = tmp_path / "here", tmp_path / "other"
    here.mkdir()
    other.mkdir()
    (tmp_path / "to-here").symlink_to(here)
    monkeypatch.chdir(here)
    monkeypatch.setattr(os, "getcwd", refused)
    said = []
    for pwd in (str(tmp_path / "to-here"), str(other), "to-here", "", str(tmp_path / "missing")):
        with pytest.raises(started.Unread) as unread:
            started.here({"PWD": pwd} if pwd else {})
        assert not isinstance(unread.value, started.Gone)
        said.append(started.said(unread.value))
    unnamed = "error: aw was started in a folder that cannot be read"
    named = f"error: aw was started in {shlex.quote(str(tmp_path / 'to-here'))}, which cannot be read"
    assert said == [named, unnamed, unnamed, unnamed, unnamed]


@NOT_AS_ROOT
def test_install_started_in_a_folder_that_cannot_be_entered_is_refused_before_its_run(
    monkeypatch, capsys, home, tmp_path
) -> None:
    # Linux's getcwd answers there, and names it; macOS's refuses, and nothing names it, since "." cannot be looked up
    # there to hold PWD to it: either is the same refusal, never a folder that is gone.
    locked = tmp_path / "locked"
    locked.mkdir()
    monkeypatch.chdir(locked)
    monkeypatch.setenv("PWD", str(locked.resolve()))
    locked.chmod(0)
    try:
        assert install.install(SimpleNamespace(set=())) == EXITS["refused"]
        try:
            folder = os.getcwd()
        except PermissionError:
            folder = str(locked.resolve()) if _looked_up(".") else ""
    finally:
        locked.chmod(0o755)
    named = f"error: aw was started in {shlex.quote(folder)}, which cannot be read\n"
    unnamed = "error: aw was started in a folder that cannot be read\n"
    assert capsys.readouterr() == ("", named if folder else unnamed)


def _looked_up(path: str) -> bool:
    try:
        os.stat(path)
    except PermissionError:
        return False
    return True


def test_code_keeps_the_folder_in_what_it_asks(monkeypatch) -> None:
    kept: list[code.Asked] = []

    class Kept(code.Asked):
        def __init__(self, *given: object, **named: object) -> None:
            super().__init__(*given, **named)  # type: ignore[arg-type]
            kept.append(self)
            raise LookupError("kept")

    monkeypatch.setattr(code, "Asked", Kept)
    with pytest.raises(LookupError, match="kept"):
        code.run(SimpleNamespace(set=(), source=SOURCE), name="alpha", project="demo")
    assert [(each.project, each.source) for each in kept] == [("demo", SOURCE)]
