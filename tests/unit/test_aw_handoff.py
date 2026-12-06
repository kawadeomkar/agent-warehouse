"""`aw code`'s session handoff: lib/claude_vm/engine/handoff.py, and the helper's verbs that run today's modules of
playbooks/library (card G18; docs/architecture/engine.md §16.4, §16.10).

test_session_handoff.py's cases of the handoff, carried through `code.window` in this process against the fake, the VM
reached at F30's stand-in machine: this computer's Claude Code directory and checkouts, and the VM's home, each in the
test's own directory, a stand-in claude beside the VM's, git under GIT_CONFIG_GLOBAL=/dev/null, real checkouts at both
ends cloned from one bare repository whose origin on the VM only looks like GitHub's. That file stays as it is: it holds
the modules' and sessions.py's own cases, on the very files the helper packs.
"""

from __future__ import annotations

import ast
import asyncio
import contextlib
import io
import json
import os
import shlex
import subprocess
import sys
import types
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
from aw_machine import SSH_FOLDER, Machine, unbounded
from fleet_fixture import Template
from harness import REPO, load_module
from pki import proxmox_pki
from test_aw_code import Editors
from test_aw_create import FIRST, Made, _making, _ok

from claude_vm import sessions
from claude_vm.engine import carry, code, fleet, handoff
from claude_vm.fleet import hosts, paths
from claude_vm.guest import bundle
from claude_vm.hosts.model import Request
from claude_vm.runs import job as jobs
from claude_vm.runs import rundir

copy = load_module("playbooks/library/claude_sessions_copy.py")
ID = "0a608ad8-1b2c-4d3e-8f90-123456789abc"
OTHER = "bc0e637b-2c3d-4e4f-9a01-23456789abcd"
TWICE = "178468f7-1b2c-4d3e-8f90-123456789abc"
MARKER = "TRANSCRIPT-MARKER-6f1d2c"
UTILS = REPO / "playbooks" / "module_utils"
VERSION = "2.1.308"
CLAUDE = """#!/bin/sh
echo '2.1.400 (Claude Code)'
"""


def _git(path: Path, *args: str) -> str:
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    done = subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True, env=env, check=True)
    return done.stdout.strip()


def _commit(path: Path, name: str) -> str:
    (path / name).write_text(name + "\n")
    _git(path, "add", name)
    _git(path, "-c", "user.name=Dev", "-c", "user.email=dev@example.com", "commit", "--quiet", "-m", name)
    return _git(path, "rev-parse", "HEAD")


def _transcript(sid: str, cwd: Path, here: Path, branch: str, *, version: str = VERSION) -> bytes:
    folder = sessions.claude_project_folder(str(cwd))
    base = {"cwd": str(cwd), "sessionId": sid, "version": version, "gitBranch": branch}
    memory = f"{here}/projects/{folder}/memory/"
    saved = f"{here}/projects/{folder}/{sid}/tool-results/toolu_1.txt"
    prompt = {"type": "prompt_snapshot", "systemPrompt": [f"You have a persistent file-based memory at `{memory}`."]}
    result = [{"type": "tool_result", "content": f"Saved to {saved}"}]
    entries = [
        {**base, "type": "attachment", "attachment": prompt},
        {**base, "type": "user", "message": {"role": "user", "content": f"print the token {MARKER}"}},
        {**base, "type": "user", "message": {"role": "user", "content": result}},
        {**base, "type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": MARKER}]}},
    ]
    return "".join(json.dumps(entry, separators=(",", ":")) + "\n" for entry in entries).encode()


class World(SimpleNamespace):
    """This computer's Claude Code directory and checkouts, and the VM, delta, at its stand-in machine."""

    def folder(self, cwd: Path) -> Path:
        return self.here / "projects" / sessions.claude_project_folder(str(cwd))

    def session(self, sid: str = ID, cwd: Path | None = None, branch: str = "feat/x", **given) -> Path:
        cwd = self.demo if cwd is None else cwd
        folder = self.folder(cwd)
        (folder / sid / "tool-results").mkdir(parents=True, exist_ok=True)
        (folder / sid / "tool-results" / "toolu_1.txt").write_text("a tool's output\n")
        path = folder / f"{sid}.jsonl"
        path.write_bytes(_transcript(sid, cwd, self.here, branch, **given))
        return path

    def copy_of(self, sid: str = ID, cwd: Path | None = None) -> Path:
        folder = sessions.claude_project_folder(str(self.demo if cwd is None else cwd))
        return self.there / "projects" / folder / f"{sid}.jsonl"


@pytest.fixture
def pki(tmp_path):
    return proxmox_pki(tmp_path / "pki", key_usage=True)


# Made again on each worker that needs it, joining no group: the folder of the fleet whole_fleet copies.
EACH_WORKER = {"worker_fleet"}


@pytest.fixture(scope="module")
def worker_fleet(tmp_path_factory) -> Template:
    """The fleet whole_fleet copies for this module's tests on this worker: a folder of its own, empty until the first
    test that asks makes the fleet there (fleet_fixture.Template)."""
    return Template(tmp_path_factory.mktemp("worker-fleet"))


@pytest.fixture
def made(home, tmp_path, pki, worker_fleet) -> Iterator[Made]:
    yield from _making(home, tmp_path, pki, True, worker_fleet)


@pytest.fixture
def world(made, tmp_path, monkeypatch, engine_guard) -> World:
    """delta made by G3's provision at a stand-in machine; a bare repository, octo/demo, cloned here on feat/x with its
    work pushed and on the VM as GitHub's origin, rewritten there to the bare one; the VM's claude a stand-in."""
    machine = made.stand_in("m0", FIRST)
    _ok(made.deploy("delta"))
    root = tmp_path.resolve()
    bare = root / "remotes" / "octo" / "demo.git"
    bare.mkdir(parents=True)
    _git(bare, "init", "--quiet", "--bare", "--initial-branch", "main")
    seed = root / "seed"
    seed.mkdir()
    _git(seed, "init", "--quiet", "--initial-branch", "main")
    _commit(seed, "README")
    _git(seed, "push", "--quiet", str(bare), "main")
    here = root / "here" / ".claude"
    demo = root / "here" / "src" / "demo"
    demo.parent.mkdir(parents=True)
    _git(demo.parent, "clone", "--quiet", str(bare), "demo")
    _git(demo, "switch", "--quiet", "--create", "feat/x")
    commit = _commit(demo, "work")
    _git(demo, "push", "--quiet", "--set-upstream", "origin", "feat/x")
    projects = machine.home / "projects"
    projects.mkdir()
    _git(projects, "clone", "--quiet", str(bare), "demo")
    checkout = projects / "demo"
    _git(checkout, "remote", "set-url", "origin", "https://github.com/octo/demo.git")
    _git(checkout, "config", f"url.{bare}.insteadOf", "https://github.com/octo/demo.git")
    claude = machine.home / ".local" / "bin" / "claude"
    claude.parent.mkdir(parents=True, exist_ok=True)
    if claude.is_symlink() or claude.exists():
        claude.unlink()
    claude.write_text(CLAUDE)
    claude.chmod(0o755)
    here.mkdir(parents=True)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(here))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setattr(handoff, "PYTHON", "python3")
    editors = Editors(root / "editors", extension=True)
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    engine_guard.first_on_path(editors.folder)
    return World(made=made, machine=machine, here=here, there=machine.home / ".claude", demo=demo, bare=bare,
                 commit=commit, checkout=checkout, editors=editors, ours=projects / ".agent-warehouse")  # fmt: skip


class Ctx(SimpleNamespace):
    """A run's context in this process: its job, its emit and its cancel flag."""


def _code(world: World, *words: str, session: str = "", project: str = "", editor: str = "zed") -> SimpleNamespace:
    """code.window in this process for delta, with words as its --set: the events it emitted, said whole, and the
    Failed it ended with, or None."""
    environ = dict(os.environ)
    home = paths.home(REPO, environ)
    made = jobs.create(paths.jobs_dir(home), "code", "code delta", "pve", ["delta"], {"kind": "terminal"}, True)
    rundir.make(made)
    heard: list[jobs.Event] = []
    made.listen(heard.append)

    async def body() -> code.Failed | None:
        ctx = Ctx(job=made, cancelled=asyncio.Event(), emit=made.emit)
        reached = hosts.reach(hosts.Layout(home, environ), Request(host="", names=("delta",)))
        with fleet.open_for_run(home, reached, words, environ, aside=contextlib.nullcontext) as host:
            try:
                await code.window(ctx, host, code.Asked("delta", project, editor, session))
            except code.Failed as failed:
                return failed
        return None

    try:
        failed = asyncio.run(body())
    finally:
        rundir.remove(made)
        jobs.drop(made)
    said = " ".join(" ".join(event.text for event in heard if event.kind == "report").split())
    text = json.dumps([[event.kind, event.text, event.data] for event in heard])
    assert MARKER not in text, "a transcript's content reached the run's events"
    return SimpleNamespace(failed=failed, said=said, heard=heard)


def _done(ran: SimpleNamespace) -> str:
    assert ran.failed is None, ran.failed.sentence
    return ran.said


def _vm_words(machine: Machine, since: int = 0) -> list[list[str]]:
    """Each command the VM ran, as its words: rsync's own as it gave them, every other as the runner's one word."""
    found = []
    for call in machine.calls()[since:]:
        if call["outcome"] == "ran":
            argv = call["argv"]
            found.append(argv[argv.index("rsync") :] if "--server" in argv else shlex.split(unbounded(argv[-1])))
    return found


# ---------------------------------------------------------------- the helper's verbs ----


@pytest.mark.parametrize("verb", sorted(bundle.MODULES))
def test_each_module_verb_packs_today_s_module_unchanged_with_its_module_utils(verb) -> None:
    packed = bundle.sources(verb)
    utils = [f"ansible.module_utils.{name}" for name in bundle.MODULES[verb]]
    assert list(packed) == [bundle.BASIC, *utils, verb, bundle.DISPATCHER]
    assert packed[verb] == (REPO / "playbooks" / "library" / f"{verb}.py").read_text()
    for name in bundle.MODULES[verb]:
        assert packed[f"ansible.module_utils.{name}"] == (UTILS / f"{name}.py").read_text()
    assert packed[bundle.BASIC] == (REPO / "lib" / "claude_vm" / "guest" / "helper" / "basic.py").read_text()
    assert verb not in bundle.sources() and bundle.BASIC not in bundle.sources("clones")


def _helped(verb: str, asked: dict) -> tuple[int, dict]:
    script = bundle.script([verb], asked).encode()
    done = subprocess.run(bundle.command(sys.executable), input=script, capture_output=True, check=False)
    lines = done.stdout.decode().splitlines()
    assert lines[0] == bundle.STARTED and len(lines) == 2, done
    return done.returncode, json.loads(lines[1])


def _calls(tree: ast.AST, module: str, name: str) -> list[str]:
    """The function around each call of module.name in tree."""
    found = []
    for function in ast.walk(tree):
        if isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
            for node in ast.walk(function):
                if isinstance(node, ast.Call) and ast.unparse(node.func) == f"{module}.{name}":
                    found.append(function.name)
    return found


def test_the_module_runs_each_command_through_one_function_of_its_kind() -> None:
    tree = ast.parse((REPO / "lib" / "claude_vm" / "engine" / "handoff.py").read_text())
    assert _calls(tree, "runner", "run") == ["on_machine"]
    assert _calls(tree, "remote", "helper") == ["helper_there"]
    assert sorted(_calls(tree, "children", "start")) == ["helper_here", "rsync"]
    imported = {alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import | ast.ImportFrom)
                for alias in node.names}  # fmt: skip
    assert not {"subprocess", "pty", "os"} & imported


def test_a_module_s_main_runs_as_ansible_runs_it_and_fails_as_ansible_fails_it(tmp_path) -> None:
    claude = tmp_path / ".claude"
    folder = claude / "projects" / "-x"
    folder.mkdir(parents=True)
    (folder / f"{ID}.jsonl").write_bytes(_transcript(ID, tmp_path, claude, "main"))
    status, found = _helped("claude_sessions_info", {"path": str(claude), "ids": [ID]})
    assert status == 0 and [each["id"] for each in found["sessions"]] == [ID]
    assert found["sessions"][0]["cwd"] == str(tmp_path) and MARKER not in json.dumps(found)
    assert (found["registered"], found["mirrored"], found["version"], found["warnings"]) == ({}, {}, "", [])
    status, found = _helped("claude_sessions_info", {"path": str(claude), "nosuch": 1})
    assert (status, found["failed"], found["msg"]) == (1, True, "Unsupported parameters: nosuch")
    status, found = _helped("claude_sessions_info", {})
    assert (status, found["msg"]) == (1, "missing required arguments: path")
    status, found = _helped("git_checkouts_info", {"paths": [str(tmp_path)], "branch": "-x"})
    assert (status, found["msg"]) == (1, "'-x' is not a branch name git accepts.")
    status, found = _helped("git_checkouts_info", {"paths": [], "under": str(tmp_path)})
    assert (status, found["msg"]) == (1, "parameters are mutually exclusive: paths|under")


def test_the_bound_is_a_size_and_one_that_is_none_is_refused_before_anything_is_read() -> None:
    opening = SimpleNamespace(settings={"claude_sessions_sync_max_size": "1K"}, host=SimpleNamespace(environ={}),
                              asked=SimpleNamespace(name="delta"))  # fmt: skip
    assert handoff.Handoff(opening, "").before(True, True) == 1024
    for none in ("0", "", "false"):
        opening.settings["claude_sessions_sync_max_size"] = none
        assert handoff.Handoff(opening, "").before(True, True) == 0
    opening.settings["claude_sessions_sync_max_size"] = "lots"
    with pytest.raises(handoff.Stopped, match="not lots"):
        handoff.Handoff(opening, "").before(True, True)
    with pytest.raises(handoff.Stopped, match="editor_claude_terminal: false"):
        handoff.Handoff(opening, ID).before(False, True)
    assert (handoff.human(0), handoff.human(2048), handoff.human(256 << 20)) == ("0.00 Bytes", "2.00 KB", "256.00 MB")


def test_this_computer_s_claude_code_is_claude_config_dir_s_else_home_s() -> None:
    assert handoff.here_dir({"CLAUDE_CONFIG_DIR": "/c", "HOME": "/h"}) == "/c"
    assert handoff.here_dir({"HOME": "/h/"}) == "/h/.claude"
    assert handoff.candidates("/home/dev/.claude") == [
        "/home/dev/.local/bin/claude",
        "/usr/local/bin/claude",
        "/usr/bin/claude",
    ]


def _packed(verb: str) -> tuple[types.ModuleType, types.ModuleType]:
    """verb's module and its basic.py, each defined as the helper's script defines them (bundle.script), with
    sys.modules as it was after."""
    sources = bundle.sources(verb)
    names = (*bundle.PACKAGES, *sources)
    saved = {name: sys.modules.get(name) for name in names}
    made: dict[str, types.ModuleType] = {}
    try:
        for name in bundle.PACKAGES:
            sys.modules[name] = types.ModuleType(name)
        for name, source in sources.items():
            made[name] = sys.modules[name] = types.ModuleType(name)
            exec(compile(source, name, "exec"), made[name].__dict__)
    finally:
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module
    return made[verb], made[bundle.BASIC]


THIRD = "c1d2e3f4-5a6b-4c7d-8e9f-0a1b2c3d4e5f"
REFUSING_PS = """#!/bin/sh
echo 'Unable to find /proc: mount -t proc proc /proc' >&2
exit 1
"""
NOT_READ = (
    "The running sessions were not read: this machine's processes cannot be read, from /proc or by ps, so each session"
    " registered to a live process is taken as open."
)


def _main_run(module: types.ModuleType, basic: types.ModuleType, asked: dict) -> tuple[object, dict]:
    """module's main run as the helper runs it (basic.py's run): its exit status and its one document."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), pytest.raises(SystemExit) as ended:
        basic.run(module.main, asked)
    return ended.value.code, json.loads(out.getvalue())


def test_with_no_proc_the_read_goes_on_and_says_when_the_running_sessions_were_not_read(
    tmp_path, monkeypatch, engine_guard
) -> None:
    """X25's macOS half (card F48): with no /proc, a registered process's command line is read by ps; where ps fails
    having read nothing (procps with no /proc mounted, review 313's finding 1) or there is no ps, the read says the
    running sessions were not read and takes each registered to a live process as open, the rest of the machine's
    asking (path, mirror, claude) read as ever. The seam is /proc itself (finding 4)."""
    info, basic = _packed("claude_sessions_info")
    assert info.PROC == "/proc"
    monkeypatch.setattr(info, "PROC", str(tmp_path / "no-proc"))
    claude = tmp_path / ".claude"
    (claude / "projects" / "-x").mkdir(parents=True)
    (claude / "projects" / "-x" / f"{ID}.jsonl").write_bytes(_transcript(ID, tmp_path, claude, "main"))
    (tmp_path / "mirror" / "-x").mkdir(parents=True)
    (tmp_path / "mirror" / "-x" / f"{OTHER}.jsonl").write_bytes(b"{}\n")
    (tmp_path / "claude").write_text(CLAUDE)
    (tmp_path / "claude").chmod(0o755)
    stand_in = str(tmp_path / "claude")
    asked = {"path": str(claude), "ids": [ID], "mirror": str(tmp_path / "mirror"), "claude": [stand_in]}
    process = subprocess.Popen(["claude", "600"], executable="/bin/sleep")
    try:
        (claude / "sessions").mkdir()
        for pid, sid in ((process.pid, ID), (os.getpid(), THIRD)):
            (claude / "sessions" / f"{pid}.json").write_text(json.dumps({"pid": pid, "sessionId": sid}))
        status, read = _main_run(info, basic, asked)
        assert (status, read["registered"], read["warnings"]) == (0, {ID: process.pid}, [])
        assert (read["sessions"][0]["open"], read["version"]) == (process.pid, "2.1.400")
        assert list(read["mirrored"]) == [f"-x/{OTHER}.jsonl"]
        (tmp_path / "refusing").mkdir()
        (tmp_path / "refusing" / "ps").write_text(REFUSING_PS)
        (tmp_path / "refusing" / "ps").chmod(0o755)
        engine_guard.first_on_path(tmp_path / "refusing")
        status, refused = _main_run(info, basic, asked)
        taken = {ID: process.pid, THIRD: os.getpid()}
        assert status == 0 and refused == {**read, "warnings": [NOT_READ], "registered": taken}
        run = subprocess.run

        def no_ps(args, *given, **named):
            if args[0] == "ps":
                raise FileNotFoundError(2, "No such file or directory", "ps")
            return run(args, *given, **named)

        monkeypatch.setattr(subprocess, "run", no_ps)
        status, unread = _main_run(info, basic, asked)
    finally:
        process.kill()
        process.wait()
    assert (status, unread.pop("warnings"), read.pop("warnings")) == (0, [NOT_READ], [])
    assert unread.pop("registered") == {ID: process.pid, THIRD: os.getpid()} and read.pop("registered")
    assert unread == read


PLANTED_UTILS = """import datetime


def read(text):
    return datetime.datetime.strptime(text, "%Y")
"""
PLANTED = f"""from ansible.module_utils.planted_utils import read


def main():
    return read("{MARKER} in a transcript")
"""


def test_an_exception_s_document_names_its_type_and_the_last_line_of_the_packed_sources_it_left(monkeypatch) -> None:
    """Card F48: the line is the last frame in the module's own sources (its module_utils' here), never the standard
    library's frame below it nor main's above it; and the exception's text, which may hold a secret, is not said."""
    _, basic = _packed("claude_sessions_info")
    for name, source in (("ansible.module_utils.planted_utils", PLANTED_UTILS), ("planted", PLANTED)):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
        exec(compile(source, name, "exec"), sys.modules[name].__dict__)
    out = io.StringIO()
    with contextlib.redirect_stdout(out), pytest.raises(SystemExit) as ended:
        basic.run(sys.modules["planted"].main, {})
    assert ended.value.code == 1 and MARKER not in out.getvalue()
    assert json.loads(out.getvalue()) == {
        "failed": True,
        "error": "ValueError",
        "module": "ansible.module_utils.planted_utils",
        "line": 5,
        "warnings": [],
    }


@pytest.mark.parametrize(
    ("module", "line", "said"),
    [
        ("claude_sessions_info", 284, " at line 284 of claude_sessions_info"),
        ("ansible.module_utils.agent_warehouse", 1, " at line 1 of ansible.module_utils.agent_warehouse"),
        ("claude_sessions_info\nTypeError", 284, ""),
        ("a b", 284, ""),
        ("x" * 101, 284, ""),
        (".".join(["a"] * 10), 1, f" at line 1 of {'.'.join(['a'] * 10)}"),
        (".".join(["a"] * 11), 1, ""),
        ("a." + "x" * 100, 1, f" at line 1 of a.{'x' * 100}"),
        ("a." + "x" * 101, 1, ""),
        (".x", 284, ""),
        (None, 284, ""),
        ("claude_sessions_info", True, ""),
        ("claude_sessions_info", 0, ""),
        ("claude_sessions_info", 1_000_000, ""),
        ("claude_sessions_info", "284", ""),
        ("claude_sessions_info", None, ""),
    ],
)
def test_the_failure_says_where_the_machine_says_it_raised_only_as_a_module_and_a_line(module, line, said) -> None:
    """The machine's document is the machine's word: its module is said only as a dotted name, its line only as a
    whole number of a source's size."""
    document = {"failed": True, "error": "TypeError", "module": module, "line": line}
    with pytest.raises(handoff.Stopped) as stopped:
        handoff.Handoff._failed("claude_sessions_info", document, "one")
    assert stopped.value.sentence == f"claude_sessions_info failed on one, raising TypeError{said}."
    assert not stopped.value.refused


# ---------------------------------------------------------------- through code, on the stand-in ----


def test_the_run_reads_and_writes_only_the_test_s_own_claude_code(world, tmp_path) -> None:
    """The guard: this computer's Claude Code is the test's (CLAUDE_CONFIG_DIR), the VM's its stand-in's home, its
    claude the stand-in beside it, git's global config none."""
    assert Path(handoff.here_dir(os.environ)) == world.here and world.here.is_relative_to(tmp_path)
    assert world.there.is_relative_to(tmp_path) and os.environ["GIT_CONFIG_GLOBAL"] == os.devnull
    assert Path(handoff.candidates(str(world.there))[0]).read_text() == CLAUDE


def test_a_session_arrives_with_its_four_edits_and_is_left_alone_on_the_second_run(world) -> None:
    source = world.session()
    said = _done(_code(world))
    copied = world.copy_of()
    vm_checkout = str(world.checkout)
    there = str(world.there)
    folder = world.folder(world.demo).name
    memory = f"{there}/projects/{sessions.claude_project_folder(vm_checkout)}/memory/"
    results = f"{there}/projects/{folder}/{ID}/tool-results"
    expected, _ = copy.edit_transcript(source.read_bytes(), ID, vm_checkout, memory, str(world.here), results, folder)
    assert copied.read_bytes() == expected and expected != source.read_bytes()
    text = copied.read_text()
    assert vm_checkout in text.splitlines()[-1] and memory in text and results in text and str(world.here) not in text
    assert (Path(results) / "toolu_1.txt").read_text() == "a tool's output\n"
    assert "1 of this machine's Claude Code sessions of the last 30 days, of octo/demo, is on delta (1 copied now)" in (
        said
    )
    assert "Copying 1 of this machine's Claude Code sessions to delta" in said
    manifest = world.ours / "claude-sessions" / "manifest.json"
    assert oct((world.ours / "claude-sessions").stat().st_mode & 0o777) == "0o700" and manifest.is_file()
    stamp, before = copied.stat().st_mtime_ns, manifest.read_bytes()
    said = _done(_code(world))
    assert copied.stat().st_mtime_ns == stamp and copied.read_bytes() == expected and manifest.read_bytes() == before
    assert "is on delta (0 copied now)" in said


def test_a_copy_continued_on_the_vm_is_never_written_over(world) -> None:
    source = world.session()
    _done(_code(world))
    copied = world.copy_of()
    with copied.open("ab") as handle:
        handle.write(b'{"type":"user","message":{"role":"user","content":"there"}}\n')
    kept = copied.read_bytes()
    with source.open("ab") as handle:
        handle.write(b'{"type":"user","message":{"role":"user","content":"here"}}\n')
    said = _done(_code(world))
    assert copied.read_bytes() == kept
    assert "Left as they are, changed both there and here since they were copied: 0a608ad8" in said


def test_another_repository_s_session_and_one_in_two_folders_here_are_not_copied(world, tmp_path) -> None:
    other = tmp_path / "here" / "src" / "other"
    other.mkdir(parents=True)
    _git(other, "init", "--quiet")
    _git(other, "remote", "add", "origin", "https://github.com/octo/other.git")
    world.session(OTHER, other, "main")
    world.session()
    world.session(TWICE)
    twice = world.folder(world.demo).parent / "-elsewhere"
    twice.mkdir()
    (twice / f"{TWICE}.jsonl").write_bytes(_transcript(TWICE, world.demo, world.here, "feat/x"))
    said = _done(_code(world))
    assert world.copy_of().is_file() and not world.copy_of(OTHER, other).exists()
    assert not world.copy_of(TWICE).exists()
    assert "Not copied, in more than one folder here, so claude --resume could not tell which: 178468f7." in said


def test_a_session_newer_than_the_vm_s_claude_is_left_with_the_deploy_that_installs_it(world) -> None:
    world.session(version="2.2.0")
    said = _done(_code(world))
    assert not world.copy_of().exists()
    assert (
        "Not copied, written by a Claude Code newer than delta's 2.1.400: 0a608ad8. To copy them, install 2.2.0 there:"
        " aw deploy delta --only configure --set claude_code_version=2.2.0, then aw code delta again."
    ) in said


def test_the_bound_sends_the_newest_that_fit_and_says_the_rest(world) -> None:
    old = world.session(OTHER)
    newest = world.session()
    os.utime(old, (newest.stat().st_mtime - 60,) * 2)
    size = newest.stat().st_size + len("a tool's output\n")
    said = _done(_code(world, f"claude_sessions_sync_max_size={size + 10}B"))
    assert world.copy_of().is_file() and not world.copy_of(OTHER).exists()
    assert "1 more session" in said and "stayed here, past claude_sessions_sync_max_size" in said


def test_with_the_sync_off_nothing_is_read_or_copied(world) -> None:
    world.session()
    since = len(world.machine.calls())
    said = _done(_code(world, "claude_sessions_sync=false", *(f"{name}=false" for name in carry.SWITCHES.values())))
    assert not world.copy_of().exists() and not (world.ours / "claude-sessions").exists()
    assert "Claude Code sessions" not in said
    assert not [words for words in _vm_words(world.machine, since) if words[:1] == ["/usr/bin/python3"] or
                words[:1] == ["python3"]]  # fmt: skip


def test_a_link_where_the_sessions_directory_goes_is_never_written_through(world, tmp_path) -> None:
    world.session()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    world.ours.mkdir()
    (world.ours / "claude-sessions").symlink_to(elsewhere)
    said = _done(_code(world))
    assert list(elsewhere.iterdir()) == [] and not world.copy_of().exists()
    assert "Nothing was copied: " in said and "is a link or no folder" in said


def test_every_command_on_the_vm_is_the_helper_rsync_s_server_or_one_the_module_names(world) -> None:
    world.session()
    since = len(world.machine.calls())
    _done(_code(world, editor="zed"))
    scripts = set(code.READS.values()) | set(code.WRITES.values()) | {handoff.SESSION_DIR, carry.CONFIG_DIR}
    for words in _vm_words(world.machine, since):
        if words[:2] == ["sh", "-c"]:
            assert words[2] in scripts, words
        elif words[0] == "python3":
            assert words[1:] == bundle.command("python3")[1:], words
        elif words[0] == "rsync":
            assert words[1] == "--server" and words[-1] == f"{world.ours}/claude-sessions/mirror/", words
        else:
            assert words[:2] == list(code.READS["home"]), words


# ---------------------------------------------------------------- --session ----


def test_session_resumes_in_the_claude_terminal_and_the_checkout_reaches_its_commit_by_fast_forward(world) -> None:
    world.session()
    ran = _code(world, session=ID, editor="vscode")
    said = _done(ran)
    assert _git(world.checkout, "rev-parse", "HEAD") == world.commit
    assert _git(world.checkout, "symbolic-ref", "--short", "HEAD") == "feat/x"
    assert _git(world.checkout, "rev-parse", "--abbrev-ref", "feat/x@{upstream}") == "origin/feat/x"
    assert world.copy_of().is_file()
    [workspace] = world.ours.rglob("*.code-workspace")
    assert ID in workspace.read_text()
    assert f"The Claude Terminal resumes session {ID}".lower() in said.lower(), said
    assert f"on feat/x at {world.commit[:12]}, where aw code moved it" in said


def test_session_refusals_write_nothing(world) -> None:
    world.session()
    (world.demo / "dirty").write_text("not committed\n")
    ran = _code(world, session=ID)
    assert ran.failed is not None and ran.failed.refused
    assert "has changes that are not committed, which delta would not see" in ran.failed.sentence
    assert not world.copy_of().exists() and world.editors.started() == []
    (world.demo / "dirty").unlink()
    _commit(world.demo, "unpushed")
    ran = _code(world, session=ID)
    assert ran.failed is not None and "is not where origin/feat/x is here: push it" in ran.failed.sentence
    _git(world.demo, "push", "--quiet")
    (world.checkout / "mine").write_text("the VM's own\n")
    ran = _code(world, session=ID)
    assert ran.failed is not None and "has changes of its own" in ran.failed.sentence
    assert not world.copy_of().exists()
    ran = _code(world, session=OTHER)
    assert ran.failed is not None and f"There is no session {OTHER} on this machine" in ran.failed.sentence


def test_session_s_move_never_goes_over_a_path_git_does_not_track_there(world) -> None:
    world.session()
    (world.checkout / "work").write_text("ignored, the VM's\n")
    (world.checkout / ".git" / "info" / "exclude").write_text("work\n")
    ran = _code(world, session=ID)
    assert ran.failed is not None and not ran.failed.refused
    assert "would overwrite what git does not track there, ignored files among them: work" in ran.failed.sentence
    assert (world.checkout / "work").read_text() == "ignored, the VM's\n"
    assert _git(world.checkout, "symbolic-ref", "--short", "HEAD") == "main"


def _untouched(world: World, head: str, branch: str) -> None:
    """Nothing of the run written: no copy, none of code's directory, no window, the VM's checkout as it was."""
    assert not world.copy_of().exists() and not world.ours.exists()
    assert world.editors.started() == []
    assert _git(world.checkout, "rev-parse", "HEAD") == head
    assert _git(world.checkout, "rev-parse", "--abbrev-ref", "HEAD") == branch
    assert _git(world.checkout, "status", "--porcelain", "--untracked-files=all") == ""


def _refused(world: World, said: str) -> code.Failed:
    ran = _code(world, session=ID)
    assert ran.failed is not None, ran.said
    assert said in ran.failed.sentence, ran.failed.sentence
    return ran.failed


def _claude(cwd: Path) -> subprocess.Popen:
    """A process whose argv is claude's, as /proc shows one, working in cwd."""
    return subprocess.Popen(["claude", "600"], executable="/bin/sleep", cwd=cwd)


def _fetched(world: World) -> None:
    _git(world.checkout, "fetch", "--quiet", "origin")


def test_session_asks_whether_remote_control_runs_of_the_unit_its_setting_names(world) -> None:
    """claude_code_remote_control_service set (rc-alpha): `systemctl is-active` is asked of that unit, read through
    remote_control.unit as code and destroy read it (card G40), never of the role's default."""
    world.session()
    since = len(world.machine.calls())
    _done(_code(world, "claude_code_remote_control_service=rc-alpha", session=ID, editor="vscode"))
    asked = [words for words in _vm_words(world.machine, since) if words[:2] == ["systemctl", "is-active"]]
    assert asked == [["systemctl", "is-active", "--quiet", "rc-alpha"]], asked


def test_session_s_branch_with_commits_of_the_vm_s_own_is_left_as_it_is(world) -> None:
    world.session()
    _fetched(world)
    _git(world.checkout, "switch", "--quiet", "--create", "feat/x", "origin/feat/x")
    theirs = _commit(world.checkout, "theirs")
    failed = _refused(world, "has commits that are not on this machine's, so it was left as it is")
    assert not failed.refused
    assert _git(world.checkout, "rev-parse", "feat/x") == theirs
    assert _git(world.checkout, "symbolic-ref", "--short", "HEAD") == "feat/x"
    assert _git(world.checkout, "status", "--porcelain", "--untracked-files=all") == ""
    assert [each for each in world.editors.started() if each[1] != "--version"] == []


def test_session_s_branch_behind_on_the_vm_is_switched_to_and_fast_forwarded_only(world) -> None:
    world.session()
    _fetched(world)
    _git(world.checkout, "branch", "--quiet", "feat/x", "origin/main")
    _git(world.checkout, "branch", "--quiet", "--set-upstream-to=origin/feat/x", "feat/x")
    since = len(world.machine.calls())
    _done(_code(world, session=ID))
    assert _git(world.checkout, "symbolic-ref", "--short", "HEAD") == "feat/x"
    assert _git(world.checkout, "rev-parse", "HEAD") == world.commit
    assert _git(world.checkout, "rev-parse", "--abbrev-ref", "feat/x@{upstream}") == "origin/feat/x"
    git = [words for words in _vm_words(world.machine, since) if words[:2] == ["git", "--no-optional-locks"]]
    checkout = str(world.checkout)
    assert ["git", "--no-optional-locks", "-C", checkout, "switch", "--quiet", "feat/x"] in git
    assert ["git", "--no-optional-locks", "-C", checkout, "merge", "--ff-only", "--quiet", world.commit] in git


def test_session_open_in_a_claude_on_the_vm_is_never_copied_over(world) -> None:
    world.session()
    head = _git(world.checkout, "rev-parse", "HEAD")
    process = _claude(world.there.parent)
    try:
        registry = world.there / "sessions"
        registry.mkdir(parents=True)
        (registry / f"{process.pid}.json").write_text(json.dumps({"pid": process.pid, "sessionId": ID}))
        failed = _refused(world, f"Session {ID} is open on delta (claude, pid {process.pid}). Exit it there first")
    finally:
        process.kill()
        process.wait()
    assert failed.refused
    _untouched(world, head, "main")


def test_session_s_checkout_on_a_detached_head_no_ref_holds_is_never_moved(world) -> None:
    world.session()
    _git(world.checkout, "switch", "--quiet", "--detach")
    loose = _commit(world.checkout, "loose")
    failed = _refused(world, f"is on a detached HEAD at {loose[:12]}, which no branch, remote-tracking branch or tag")
    assert failed.refused
    _untouched(world, loose, "HEAD")


@pytest.mark.skipif(not Path("/proc/self").is_dir(), reason="a claude working in a checkout is read from Linux's /proc")
def test_session_s_checkout_with_a_claude_working_in_it_is_never_moved(world) -> None:
    world.session()
    head = _git(world.checkout, "rev-parse", "HEAD")
    process = _claude(world.checkout)
    try:
        failed = _refused(world, f"claude is running in {world.checkout} on delta (pid {process.pid}). Exit it first")
    finally:
        process.kill()
        process.wait()
    assert failed.refused
    _untouched(world, head, "main")


def test_session_s_checkout_in_a_folder_no_repository_could_be_named_is_never_handed_to_an_editor(world) -> None:
    world.session()
    world.checkout = world.checkout.rename(world.checkout.with_name("demo+x"))
    head = _git(world.checkout, "rev-parse", "HEAD")
    failed = _refused(world, "--session's checkout on delta is in a folder whose name a GitHub repository could not")
    assert failed.refused
    _untouched(world, head, "main")


def test_a_copy_that_fails_after_the_mirror_was_written_is_a_failure_that_says_so(world, monkeypatch) -> None:
    world.session()
    there = handoff.Handoff.helper_there

    async def bad_folder(self, verb, asked, limits, written=""):
        if verb == "claude_sessions_copy":
            asked = {**asked, "sessions": [{**each, "folder": "../x"} for each in asked["sessions"]]}
        return await there(self, verb, asked, limits, written)

    monkeypatch.setattr(handoff.Handoff, "helper_there", bad_folder)
    ran = _code(world)
    assert ran.failed is not None and not ran.failed.refused
    mirror = world.ours / "claude-sessions" / "mirror"
    assert ran.failed.sentence == (
        f"../x/{ID} is not a session's folder and ID (on delta), after rsync sent their files into {mirror.parent}"
        f"/mirror, and what the copy wrote before it stopped stays in {world.there}/projects."
    )
    assert [path for path in mirror.rglob("*.jsonl")] != []


CRASH = f"""import sys
sys.stderr.write('Traceback (most recent call last): ValueError: {MARKER} in a transcript\\n')
sys.exit(1)
"""


@pytest.mark.parametrize(("where", "said"), [("here", "this computer"), ("there", "delta")])
def test_a_verb_that_reads_transcripts_and_fails_says_its_exit_status_alone(world, monkeypatch, where, said) -> None:
    world.session()
    script = bundle.script

    def crashing(entry, asked):
        if entry == ["claude_sessions_info"] and ("mirror" in asked) == (where == "there"):
            return bundle.frame(CRASH)
        return script(entry, asked)

    monkeypatch.setattr(bundle, "script", crashing)
    ran = _code(world)
    assert ran.failed is not None and not ran.failed.refused
    assert ran.failed.sentence == f"claude_sessions_info failed on {said} (exit 1).", ran.failed.sentence
    assert MARKER not in ran.failed.sentence and not world.copy_of().exists()


@pytest.mark.parametrize(
    ("verb", "where"),
    [
        ("claude_sessions_info", "this computer"),
        ("git_checkouts_info", "this computer"),
        ("claude_sessions_copy", "delta"),
    ],
)
def test_a_module_that_raises_says_the_exception_s_type_and_never_its_text(world, monkeypatch, verb, where) -> None:
    world.session()
    sources = bundle.sources

    def raising(name="probe"):
        packed = sources(name)
        if name == verb:
            packed[verb] = f"def main():\n    raise PermissionError(13, '{MARKER} in a transcript')\n"
        return packed

    monkeypatch.setattr(bundle, "sources", raising)
    ran = _code(world)
    assert ran.failed is not None and not ran.failed.refused
    said = f"{verb} failed on {where}, raising PermissionError at line 2 of {verb}"
    assert ran.failed.sentence.removeprefix(said)[:1] in (".", ","), ran.failed.sentence
    assert MARKER not in ran.failed.sentence
