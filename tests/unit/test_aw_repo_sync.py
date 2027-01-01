"""`aw code`'s repository sync: lib/claude_vm/engine/repository.py, the helper's verbs that run today's git_sync_info
and git_sync_apply, git send-pack, the rsync of the changes' and the ignored files, and the four settings (cards G53
to G56; docs/architecture/engine/4-engine.md, §16.4).

repo_sync_cases.py's cases, those that run no git_sync_apply and its apply's of the branches, the tags, the ignored
files and the changes not committed, collected from that file by its path and run against the modules as the helper's
scripts define them (`PACKED`, `APPLIED`), here alone: pytest collects no module of that name. The sync's own decisions,
table by table, in this process: the match by origin, what each refusal and each "left and said" says, with the
helpers run here on repositories of the test's own, send-pack to a path and rsync to a folder (`_Local`, `_Helpers`).
Then through `code.window` in this process against the fake, the VM reached at F30's stand-in machine: this
computer's Claude Code directory and the checkouts, and the VM's home, each in the test's own directory, a stand-in
claude beside the VM's, git under GIT_CONFIG_GLOBAL=/dev/null and GIT_CONFIG_NOSYSTEM=1.
"""

from __future__ import annotations

import ast
import asyncio
import contextlib
import dataclasses
import hashlib
import io
import json
import os
import shlex
import shutil
import subprocess
import sys
import types
import uuid
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from aw_kit import own_start
from aw_machine import SSH_FOLDER
from fleet_fixture import Template
from harness import REPO, _lines, load_module
from pki import proxmox_pki
from test_aw_code import Editors
from test_aw_create import FIRST, Made, _making, _ok
from test_aw_handoff import CLAUDE, ID, MARKER, Ctx, World, _commit, _git

from claude_vm import repo_sync, route
from claude_vm.cli.started import Source
from claude_vm.engine import code, fleet, handoff, repository
from claude_vm.fleet import hosts, paths, registry
from claude_vm.guest import bundle
from claude_vm.hosts.model import Request
from claude_vm.runs import detached, rundir
from claude_vm.runs import job as jobs
from claude_vm.schema import printer
from claude_vm.ssh import runner

ROWS = ("repo_sync", "repo_sync_ignored", "repo_sync_max_size", "repo_sync_exclude")
SHARED = "ansible.module_utils.git_sync"


def _packed(verb: str, shared: dict[str, types.ModuleType] | None = None) -> dict[str, types.ModuleType]:
    """Each module the helper's script for verb defines (bundle.script), by its name there, those of shared taken as
    they are, with sys.modules as it was after."""
    sources = bundle.sources(verb)
    names = (*bundle.PACKAGES, *sources)
    saved = {name: sys.modules.get(name) for name in names}
    made: dict[str, types.ModuleType] = {}
    try:
        for name in bundle.PACKAGES:
            sys.modules[name] = types.ModuleType(name)
        for name, source in sources.items():
            if name in (shared or {}):
                made[name] = sys.modules[name] = (shared or {})[name]
                continue
            made[name] = sys.modules[name] = types.ModuleType(name)
            exec(compile(source, name, "exec"), made[name].__dict__)
    finally:
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module
    return made


PACKED = _packed(repository.VERB)
INFO, BASIC = PACKED[repository.VERB], PACKED[bundle.BASIC]
APPLIED = _packed(repository.APPLY, PACKED)
APPLY = APPLIED[repository.APPLY]
# repo_sync_cases.py's section whose apply cases are the changes not committed', card G56's, counted apart.
CHANGES_SECTION = "the changes not committed"


def _ended(main, args) -> tuple[int, dict]:
    """main run as the helper runs it (basic.py's run): its exit status and its one document."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), pytest.raises(SystemExit) as ended:
        BASIC.run(main, args)
    return ended.value.code, json.loads(out.getvalue())


def _run_main(main, args):
    status, document = _ended(main, args)
    assert status == 0, document
    return document


def _fail_main(main, args):
    status, document = _ended(main, args)
    assert status == 1 and document.get("failed"), document
    return document


def _uses(cases: types.ModuleType) -> dict[str, tuple[int, set[str]]]:
    """Each case of cases, its line and the names it and the helpers it calls use."""
    tree = ast.parse(Path(cases.__file__).read_text())
    functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}

    def used(name: str, seen: set[str]) -> set[str]:
        seen.add(name)
        found = {node.id for node in ast.walk(functions[name]) if isinstance(node, ast.Name)}
        for each in found & set(functions) - seen:
            found |= used(each, seen)
        return found

    return {name: (node.lineno, used(name, set())) for name, node in functions.items() if name.startswith("test_")}


def _of_the_changes(cases: types.ModuleType, uses: dict[str, tuple[int, set[str]]]) -> set[str]:
    """The cases that reach git_sync_apply in CHANGES_SECTION."""
    lines = Path(cases.__file__).read_text().splitlines()
    heads = [number for number, line in enumerate(lines, 1) if line.startswith("# ---")] + [len(lines) + 1]
    spans = [(start, end) for start, end in zip(heads, heads[1:], strict=False) if CHANGES_SECTION in lines[start - 1]]
    return {name for name, (line, used) in uses.items()
            if "apply" in used and any(start < line < end for start, end in spans)}  # fmt: skip


def _carried() -> types.ModuleType:
    cases = load_module("tests/unit/repo_sync_cases.py", "carried_repo_sync_cases", register=False)
    cases.info, cases.shared, cases.apply = INFO, PACKED[SHARED], APPLY
    cases.run_main, cases.fail_main = _run_main, _fail_main
    return cases


CARRIED = _carried()
USES = _uses(CARRIED)
APPLYING = {name for name, (_, used) in USES.items() if "apply" in used}
CHANGES = _of_the_changes(CARRIED, USES)
globals().update({name: case for name, case in vars(CARRIED).items() if name.startswith("test_")})


@pytest.fixture(autouse=True)
def _own_git_config(monkeypatch):
    # Never the developer's own, which changes what git says and does: an init.defaultBranch, a hook, an excludesFile.
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


def test_the_carried_cases_run_on_the_modules_the_helper_packs() -> None:
    assert CARRIED.info is INFO and INFO.AnsibleModule is BASIC.AnsibleModule and INFO.git is PACKED[SHARED].git
    assert INFO.__dict__["__name__"] == repository.VERB and repository.VERB in bundle.MODULES
    assert CARRIED.apply is APPLY and APPLY.AnsibleModule is BASIC.AnsibleModule and APPLY.git is PACKED[SHARED].git
    assert (
        APPLY.__dict__["__name__"] == repository.APPLY
        and bundle.MODULES[repository.APPLY] == bundle.MODULES[repository.VERB]
    )
    carried = [name for name in vars(CARRIED) if name.startswith("test_")]
    assert len(carried) == 90 and len(APPLYING - CHANGES) == 35 and len(CHANGES) == 9 and CHANGES < APPLYING
    assert all(globals()[name] is getattr(CARRIED, name) for name in carried)


# ---------------------------------------------------------------- the settings and what is refused ----


def test_the_four_settings_are_rows_of_their_types_and_defaults() -> None:
    wanted = {
        "repo_sync": ("bool", True, True),
        "repo_sync_ignored": ("bool", True, True),
        "repo_sync_max_size": ("str", "256M", True),
        "repo_sync_exclude": ("list[str]", (), False),
    }
    assert {name: (registry.row(name).type, registry.row(name).default, registry.row(name).agent)
            for name in ROWS} == wanted  # fmt: skip
    assert registry.row("repo_sync_max_size").default == repository.SIZE


@pytest.mark.parametrize(
    ("settings", "source", "refused"),
    [
        ({"repo_sync_max_size": "lots"}, "/src/demo", True),
        ({"repo_sync_max_size": "-1G"}, "/src/demo", True),
        ({"repo_sync_max_size": "lots", "repo_sync": False}, "/src/demo", False),
        ({"repo_sync_max_size": "lots"}, None, False),
        ({"repo_sync_max_size": "0"}, "/src/demo", False),
        ({"repo_sync_max_size": "1G"}, "/src/demo", False),
    ],
    ids=["no size", "a negative size", "the sync off", "no source", "no bound", "a size"],
)
def test_a_bound_that_is_no_size_is_refused_before_anything_is_read_where_a_sync_is(settings, source, refused):
    asked = code.Asked("delta", "demo", "zed", "", source=source and Source(source, "elsewhere"))
    if not refused:
        assert code.before(asked, settings) == "zed"
        return
    with pytest.raises(code.Failed) as failed:
        code.before(asked, settings)
    size = settings["repo_sync_max_size"]
    assert failed.value.sentence == (
        "repo_sync_max_size is the most one repository sync sends, a size such as 256M or 1G, or 0 for no bound, not"
        f" {size}."
    )


@pytest.mark.parametrize(
    ("files_dir", "said"),
    [("/home/dev/projects/.agent-warehouse", False), ("/srv/my files", True), ("/", True),
     ("/home/dev/projects", True), ("/srv/../etc", True), ("srv/files", True)],
)  # fmt: skip
def test_the_sync_s_own_directory_is_one_plain_path_or_the_one_line_why(files_dir, said) -> None:
    line = repository.directory_said(files_dir, "/home/dev/projects", "demo")
    assert line == (
        f"editor_files_dir, {files_dir}, is no directory code can keep the repository sync in, one plain absolute path"
        " of letters, digits, . _ - and /, so nothing was carried to demo there (repo_sync)."
        if said
        else ""
    )


def test_the_source_s_word_says_whether_a_mismatch_is_said_and_its_folder_is_read() -> None:
    asked = code.Asked("delta", "demo", source=Source("/src/demo", "elsewhere"))
    assert repository.started(asked) == "elsewhere" and repository.elsewhere(asked)
    assert repository.folder_of(asked) == "/src/demo"
    this = code.Asked("delta", "demo", source=Source("/src/agent-warehouse", "this"))
    assert repository.started(this) == "this" and not repository.elsewhere(this)
    assert repository.folder_of(code.Asked("delta", "demo")) == "" and not repository.elsewhere(code.Asked("delta"))


def test_next_steps_line_is_code_s_own_with_the_editor_and_the_host_and_none_before_the_write() -> None:
    selected = {"git": True, "branches": {"main": "a" * 40}, "tags": {}, "head": {"branch": "main", "commit": "a" * 40}}
    plan = repo_sync.repo_sync_plan(selected, {"sync": True, "repository": "octo/demo", "source": "/src/demo"})
    opening = SimpleNamespace(asked=code.Asked("delta", "demo"), key="zed", settings={"editor": "code"},
                              host=SimpleNamespace(host_flag="lab"))  # fmt: skip
    applied = {"branches": {"own": ["main"]}, "tree": {"brought": True}}
    line = repository.next_line(plan, opening, "demo", applied)
    wanted = printer.line("code", {"name": "delta", "project": "demo", "editor": "zed"}, refused=False, host_flag="lab")
    assert line.startswith("demo on delta: main there has commits of its own") and line.endswith(f", then: {wanted}")
    assert repository.next_line(plan, opening, "demo", None) == ""
    opening.settings, opening.host.host_flag = {"editor": "zed"}, ""
    assert line.replace(" --editor zed --host lab", "") == repository.next_line(plan, opening, "demo", applied)


# ---------------------------------------------------------------- the read, here and on a checkout of the test's ----


class _Helpers:
    """The handoff's two helpers, each today's git_sync_info or git_sync_apply as the helper packs it, run in this
    process; each ask recorded; the VM's a Stopped where stop is given, the apply's answer answer where one is given;
    a module's failure a Stopped, as handoff.Handoff's helpers make one. Its rsync is rsync to a folder here, or
    failed's exit status and words where failed is set."""

    def __init__(self, stop: str = "", answer: object = None) -> None:
        self.asked: list[tuple[str, dict]] = []
        self.stop = stop
        self.answer = answer
        self.plan: dict = {}
        self.failed: tuple[int, str] | None = None
        self.lines: list[list[str]] = []
        self.meanwhile: Any = None

    async def rsync(self, files, source: str = "", mirror: str = "", lines: bool = False) -> tuple[int, str]:
        assert lines
        self.lines.append(list(files))
        if self.meanwhile:
            self.meanwhile()
        if self.failed:
            return self.failed
        done = subprocess.run(["rsync", "-az", "-r", "--files-from=-", "--itemize-changes", f"{source}/", f"{mirror}/"],
                              input="\n".join(files), capture_output=True, text=True, check=False)  # fmt: skip
        return done.returncode, done.stderr.strip()

    async def helper_here(self, verb: str, asked: dict) -> dict:
        self.asked.append(("here", dict(asked)))
        return _run_main(INFO.main, asked)

    async def helper_there(self, verb: str, asked: dict, limits: object, written: str = "") -> dict:
        assert limits is handoff.READING and not written
        self.asked.append(("there", dict(asked)))
        if self.stop:
            raise handoff.Stopped(self.stop, refused=False)
        if verb == repository.APPLY and self.answer is not None:
            return self.answer  # type: ignore[return-value]
        _, document = _ended({repository.VERB: INFO.main, repository.APPLY: APPLY.main}[verb], asked)
        return handoff.Handoff._failed(verb, document, "delta")


class _Local(repository.Sync):
    """The sync with its two transports to the VM made local: the directory's script run here by sh, and send-pack to
    the checkout's path, git-receive-pack (receive_pack) found on PATH; and git here a plain child, as send-pack is."""

    receive_pack = "git-receive-pack"

    async def on_machine(self, name: str, words) -> runner.Done:
        done = subprocess.run(["sh", "-c", repository.COMMANDS[name], "sh", *words], capture_output=True, text=True,
                              check=False)  # fmt: skip
        return runner.Done(done.returncode, tuple(done.stdout.splitlines()), done.stderr.strip())

    async def send(self, refs) -> tuple[int, str]:
        process = subprocess.run(
            ["git", "--no-optional-locks", "-C", self.plan["source"], "send-pack", "--force", "--stdin",
             f"--receive-pack={self.receive_pack}", self.folder],
            input="\n".join(refs), capture_output=True, text=True,
            env={**os.environ, "LC_ALL": "C", "GIT_TERMINAL_PROMPT": "0"}, check=False,
        )  # fmt: skip
        return process.returncode, process.stderr.strip()

    async def git_here(self, argv, given: str) -> tuple[int, str]:
        environ = {**os.environ, "LC_ALL": "C", "GIT_TERMINAL_PROMPT": "0"}
        process = subprocess.run(list(argv), input=given, capture_output=True, text=True, env=environ, check=False)
        return process.returncode, (process.stderr if process.returncode else process.stdout).strip()


def _pair(root: Path) -> tuple[Path, Path]:
    """A checkout here of octo/demo, its origin a GitHub one by SSH, two branches and an ignored notes/ folder; and a
    clone of it where a VM's projects directory would be, its origin GitHub's."""
    here = root / "src" / "demo"
    here.mkdir(parents=True)
    _git(here, "init", "--quiet", "--initial-branch", "main")
    (here / ".gitignore").write_text("notes/\n.env\ndeep/\n.vault_pass\n")
    _git(here, "add", ".gitignore")
    _commit(here, "README")
    _git(here, "branch", "feat/x")
    _git(here, "remote", "add", "origin", "git@github.com:octo/demo.git")
    there = root / "vm" / "projects" / "demo"
    there.parent.mkdir(parents=True)
    _git(there.parent, "clone", "--quiet", str(here), "demo")
    _git(there, "remote", "set-url", "origin", "https://github.com/octo/demo.git")
    (here / "notes").mkdir()
    (here / "notes" / "plan.md").write_text("plan\n")
    return here, there


def _sync(
    opening: SimpleNamespace, root: Path, files_dir: str = "", carry: bool = True, carried: bool = False
) -> list[tuple[str, str, dict]]:
    """The read, then with carry the carry, of opening's sync to root's VM checkout, carrying --session's repository
    where carried: what they said."""
    settled = {"target": str(root / "vm" / "projects" / "demo"), "root": str(root / "vm" / "projects"),
               "files_dir": files_dir or str(root / "vm" / "projects" / ".agent-warehouse")}  # fmt: skip
    sync = opening.sync = _Local(opening)
    sync.session_carried = carried
    sync.receive_pack = getattr(opening, "receive_pack", _Local.receive_pack)

    async def both() -> None:
        await sync.read(settled)
        if getattr(opening, "after_read", None):
            opening.after_read()
        if carry:
            await sync.carry()

    asyncio.run(both())
    return opening.heard


def _opening(
    settings: dict,
    source: Path | None,
    stop: str = "",
    word: str = "elsewhere",
    session: str = "",
    answer: object = None,
) -> SimpleNamespace:
    """The Opening a sync is given, its fleet's home NOWHERE's but where a test sets another."""
    heard: list[tuple[str, str, dict]] = []
    ctx = SimpleNamespace(emit=lambda kind, machine, text, **data: heard.append((kind, text, data)))
    given = None if source is None else Source(str(source), word)
    asked = code.Asked("delta", "" if session else "demo", "zed", session, source=given)
    host = SimpleNamespace(host_flag="", home=_home(NOWHERE), environ={})
    return SimpleNamespace(ctx=ctx, machine="delta", settings=settings, asked=asked, key="zed", heard=heard, host=host,
                           handoff=_Helpers(stop, answer))  # fmt: skip


NOWHERE = Path("/nonexistent/agent-warehouse")


def _home(root: Path, state: Path | None = None, key: Path | None = None) -> paths.Home:
    """A fleet's home at root, its state folder and its key file in it but where state or key is given."""
    return paths.Home(root=root, state=state or root / "state", key_file=key or root / "key", how="variable")


def _said(heard: list[tuple[str, str, dict]]) -> str:
    """The last report the sync made, each with its NEXT STEPS line under repository; before it, where send-pack ran,
    what is sent, its line ""."""
    kinds = [(kind, data) for kind, _, data in heard]
    assert kinds in ([("report", {}), ("next", {"matter": "repository"})] * count for count in (1, 2)), heard
    assert len(heard) == 2 or (heard[0][1].startswith("Sending ") and heard[1][1] == ""), heard
    return heard[-2][1]


def _next(heard: list[tuple[str, str, dict]]) -> str:
    return heard[-1][1]


def test_the_read_writes_nothing_at_either_end_and_says_nothing_where_it_carries(tmp_path) -> None:
    here, there = _pair(tmp_path)
    (here / "README").write_text("changed\n")
    before = _tree(tmp_path)
    opening = _opening({}, here)
    assert _sync(opening, tmp_path, carry=False) == []
    assert _tree(tmp_path) == before
    manifest = f"{tmp_path}/vm/projects/.agent-warehouse/repo-sync/demo/manifest.json"
    assert [where for where, _ in opening.handoff.asked] == ["here", "there", "here", "here"]
    assert opening.handoff.asked[1][1] == {"path": str(there), "manifest": manifest}
    assert opening.handoff.asked[2][1] == {"path": str(here), "select": True, "ignored": True, "exclude": [],
                                           "previous": []}  # fmt: skip


def test_a_run_the_agents_server_started_carries_no_ignored_file_whatever_the_settings_say(
    tmp_path, monkeypatch
) -> None:
    # An ignored file is where a person keeps what git must not see (.env, notes): an agent's run, which needs no
    # dialog to switch anything off, is never the one to copy it to a VM, so the select read leaves them out. The mark
    # is code's start's (code.started), by the detached run's starter, which its job records too (cancel's owner).
    here, _ = _pair(tmp_path)
    monkeypatch.setattr(detached, "_RUNNING", False)
    monkeypatch.setattr(detached, "_SERVER", None)
    monkeypatch.setattr(printer, "_program", printer.program())
    server = "0123456789abcdef"
    for given, starter, ignored in (
        (None, {"kind": "detach"}, True),
        (server, {"kind": "mcp", "server": server}, False),
    ):
        if given is not None:
            monkeypatch.setenv(detached.SERVER, given)
        detached.begin()
        opening = _opening({"repo_sync_ignored": True}, here)
        opening.asked, recorded = code.started(opening.asked, types.SimpleNamespace(detached_run=True))
        _sync(opening, tmp_path, carry=False)
        [select] = [asked for where, asked in opening.handoff.asked if where == "here" and asked.get("select")]
        assert (recorded, select["ignored"]) == (starter, ignored), (given, select)


def test_the_carry_says_what_the_apply_did_in_today_s_words(tmp_path) -> None:
    here, there = _pair(tmp_path)
    (here / "README").write_text("changed\n")
    (here / ".vault_pass").write_text("pw\n")
    opening = _opening({}, here)
    heard = _sync(opening, tmp_path)
    said, commit = _said(heard), _git(here, "rev-parse", "HEAD")
    assert heard[0][1].startswith(f"Sending 2 of {here}'s branches and tags to delta, ")
    assert heard[0][1].endswith(" of git objects it lacks: repo_sync: false sends none, repo_sync_max_size bounds it.")
    assert said == (
        f"demo on delta has {here}'s 2 branches (1 new there) and 0 tags, 1 ignored file (notes/plan.md) and 1 change"
        f" not committed, its checkout on main at {commit[:8]}. Left here: .vault_pass (this project's own secrets and"
        " records, never carried). repo_sync: false turns this off."
    )
    assert _next(heard) == ""
    folder = tmp_path / "vm" / "projects" / ".agent-warehouse" / "repo-sync" / "demo"
    assert (folder.stat().st_mode & 0o777) == 0o700 and (folder / "manifest.json").is_file()
    assert _git(there, "rev-parse", "feat/x") == commit and _git(there, "status", "--porcelain") == "M README"
    assert (there / "notes" / "plan.md").read_text() == (folder / "tree" / "notes" / "plan.md").read_text() == "plan\n"
    assert (there / "README").read_text() == (folder / "tree" / "README").read_text() == "changed\n"
    given, plan = opening.handoff.asked[-1][1], opening.sync.plan
    assert set(given) == {"checkout", "manifest", "source", "branches", "tags", "head", "session_branch", "tree",
                          "upstreams", "mirror", "stamps", "ignored", "gone", "unignored"}  # fmt: skip
    assert (given["checkout"], given["manifest"], given["tree"], given["mirror"]) == (
        str(there),
        str(folder / "manifest.json"),
        {"bring": True, "why": "", "modified": ["README"], "deleted": [], "new": [], "links": []},
        str(folder / "tree"),
    )
    assert (given["ignored"], given["gone"], given["unignored"]) == (["notes/plan.md"], [], [])
    assert given["stamps"] == plan["stamps"] and set(plan["stamps"]) == {"README", "notes/plan.md"}
    assert opening.handoff.lines == [["./README", "./notes/plan.md"]]


def _origin(url: str):
    def made(here: Path, there: Path, root: Path) -> None:
        _git(there, "remote", "set-url", "origin", url)

    return made


def _inside(here: Path, there: Path, root: Path) -> None:
    (there / ".git").rename(root / "vm" / "projects" / ".git")


def _shallow(here: Path, there: Path, root: Path) -> Path:
    shallow = root / "src" / "shallow" / "demo"
    shallow.parent.mkdir(parents=True)
    _git(shallow.parent, "clone", "--quiet", "--depth", "1", f"file://{here}", "demo")
    _git(shallow, "remote", "set-url", "origin", "git@github.com:octo/demo.git")
    return shallow


def _merging(here: Path, there: Path, root: Path) -> None:
    _git(here, "switch", "--quiet", "feat/x")
    (here / "README").write_text("x\n")
    _git(here, "-c", "user.name=Dev", "-c", "user.email=dev@example.com", "commit", "--quiet", "-am", "x")
    _git(here, "switch", "--quiet", "main")
    (here / "README").write_text("main\n")
    _git(here, "-c", "user.name=Dev", "-c", "user.email=dev@example.com", "commit", "--quiet", "-am", "main")
    with contextlib.suppress(Exception):
        _git(here, "-c", "user.name=Dev", "-c", "user.email=dev@example.com", "merge", "--quiet", "feat/x")


def _files(files: dict[str, str]):
    def made(here: Path, there: Path | None, root: Path) -> None:
        for name, text in files.items():
            path = here / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)

    return made


def _ahead(here: Path, there: Path, root: Path) -> None:
    _commit(here, "more")


# A key's header, put together here so that no scanner of this file takes the test for a key.
KEY = "-----BEGIN OPENSSH " + "PRIVATE KEY-----\nb3Blbg==\n"
LEFT = [
    ("another repository, the folder's name alone the same", _origin("https://github.com/octo/other.git"), {},
     ["{here} is a checkout of octo/demo, and {there} on delta of octo/other, so nothing of {here} was carried to"
      " demo there (repo_sync)."]),
    ("the VM's origin not GitHub's", _origin("https://gitlab.example.com/octo/demo.git"), {},
     ["{there} on delta has no GitHub origin, so nothing of {here} was carried to demo there (repo_sync)."]),
    ("the VM's folder inside a checkout, not at its top", _inside, {},
     ["{there} on delta is not a git checkout, so nothing of {here} was carried to demo there (repo_sync)."]),
    ("a shallow checkout here, read as any", _shallow, {}, ["demo on delta has {here}'s "]),
    ("an operation under way here", _merging, {},
     [" Its checkout stays as it is there: a merge is under way in {here}."]),
    ("tier 0 at any depth, whatever .worktreeinclude says",
     _files({"deep/a/b/.vault_pass": "pw\n", ".worktreeinclude": "deep/\n"}), {},
     [" Left here: deep/ (this project's own secrets and records, never carried)."]),
    (".worktreeinclude naming a credential", _files({".env": "TOKEN=x\n", ".worktreeinclude": ".env\n"}), {},
     [" Carried because .worktreeinclude names them, credentials by their names: .env."]),
    ("a credential .worktreeinclude does not name", _files({".env": "TOKEN=x\n"}), {},
     [".env (a credential by its name, unless .worktreeinclude names it)"]),
    ("a secret told by its first bytes", _files({"notes/keys/server.txt": KEY}), {},
     ["notes/keys/server.txt (it starts as a vault or a private key does)"]),
    ("repo_sync_exclude", _files({}), {"repo_sync_exclude": ["notes/"]}, [" Left here: notes/ (repo_sync_exclude)."]),
    ("repo_sync_ignored off", _files({}), {"repo_sync_ignored": False},
     ["demo on delta has {here}'s 2 branches (1 new there) and 0 tags, its checkout on main at "]),
    ("past repo_sync_max_size", _ahead, {"repo_sync_max_size": "1B"},
     ["demo on delta has {here}'s no branch. Its checkout stays as it is there: its branches were not sent.",
      " Left here: 2 branches (",
      " of git objects to send, past repo_sync_max_size) and notes/ (1 file, 5 B) (past repo_sync_max_size)."]),
]  # fmt: skip


@pytest.mark.parametrize(("arrange", "settings", "wanted"), [row[1:] for row in LEFT], ids=[row[0] for row in LEFT])
def test_each_refusal_and_each_thing_left_is_said_and_the_run_goes_on(tmp_path, arrange, settings, wanted) -> None:
    here, there = _pair(tmp_path)
    source = arrange(here, there, tmp_path) or here
    said = _said(_sync(_opening(settings, source), tmp_path))
    for each in wanted:
        assert each.format(here=source, there=there) in said, said
    if settings.get("repo_sync_ignored") is False:
        assert "ignored file" not in said and "notes/plan.md" not in said


def test_a_folder_that_holds_a_file_never_carried_is_left_whole(tmp_path) -> None:
    here, _ = _pair(tmp_path)
    _files({"notes/keys/server.txt": KEY})(here, None, tmp_path)
    said = _said(_sync(_opening({}, here), tmp_path))
    assert "ignored file" not in said
    assert said.endswith(
        " Left here: notes/keys/server.txt (it starts as a vault or a private key does) and notes/plan.md (its folder"
        " holds a file that is never carried). repo_sync: false turns this off."
    )


@pytest.mark.parametrize(
    ("settings", "source", "checkout"),
    [({"repo_sync": False}, True, False), ({}, False, False), ({}, True, True)],
    ids=["the sync off", "no source", "started in this checkout, another project"],
)
def test_nothing_is_said_where_no_sync_is_read_or_aw_was_started_in_this_checkout(
    tmp_path, monkeypatch, settings, source, checkout
) -> None:
    here, there = _pair(tmp_path)
    _git(there, "remote", "set-url", "origin", "https://github.com/octo/other.git")
    opening = _opening(settings, here if source else None, word="this" if checkout else "elsewhere")
    assert _sync(opening, tmp_path) == []
    assert [where for where, _ in opening.handoff.asked] == (["here", "there"] if checkout else [])


def test_what_the_vm_cannot_read_is_said_and_the_run_goes_on(tmp_path) -> None:
    here, _ = _pair(tmp_path)
    opening = _opening({}, here, stop="The VM could not run its helper: no python3 there.")
    said = _said(_sync(opening, tmp_path))
    assert said == (
        f"The VM could not run its helper: no python3 there, so nothing of {here} was carried to demo there"
        " (repo_sync)."
    )


def test_with_session_its_branch_is_handed_to_the_plan_and_the_tree_is_left_to_it(tmp_path) -> None:
    here, _ = _pair(tmp_path)
    (here / "README").write_text("changed\n")
    opening = _opening({}, here, session=ID)
    opening.handoff.plan = {"session": {"branch": "main"}}
    said = _said(_sync(opening, tmp_path))
    assert " Its checkout stays as it is there: --session moves it." in said
    assert "not committed" not in said and not opening.sync.plan["tree"].get("bring")


def test_with_session_its_repository_carried_the_plan_has_no_session_branch_and_brings_the_tree(tmp_path) -> None:
    # Review 330's M1: main's code_repo_session_branch is "" where the sync carries the session, whose apply then moves
    # the checkout.
    here, _ = _pair(tmp_path)
    (here / "README").write_text("changed\n")
    opening = _opening({}, here, session=ID)
    opening.handoff.plan = {"session": {"branch": "main"}}
    said = _said(_sync(opening, tmp_path, carried=True))
    assert opening.sync.plan["session_branch"] == "" and opening.sync.plan["tree"].get("bring"), opening.sync.plan
    assert "1 change not committed, its checkout on main at" in said, said


CARRIES = [
    ("every condition holds", {}, True),
    ("another folder here", {"top": "/src/other"}, False),
    ("another branch here", {"branch": "feat/x"}, False),
    ("no directory to keep it in", {"files_dir": "projects"}, False),
    ("another repository there", {"origin": "https://github.com/octo/other.git"}, False),
    ("a folder of the fleet's", {"home": True}, False),
]


@pytest.mark.parametrize(("change", "wanted"), [row[1:] for row in CARRIES], ids=[row[0] for row in CARRIES])
def test_the_sync_carries_session_only_where_every_condition_its_writes_run_under_holds(
    tmp_path, change, wanted
) -> None:
    # main's code_repo_carries_session (00496311), and the fleet's folders the engine never carries from.
    here, there = _pair(tmp_path)
    if "origin" in change:
        _git(there, "remote", "set-url", "origin", change["origin"])
    opening = _opening({}, here, session=ID)
    if change.get("home"):
        opening.host.home = _home(here.parent)
    sync = _Local(opening)
    root = tmp_path / "vm" / "projects"
    files_dir = str(root) if change.get("files_dir") else str(root / ".agent-warehouse")
    asyncio.run(sync.match(str(there), str(root), files_dir))
    top = change.get("top") or _git(here, "rev-parse", "--show-toplevel")
    assert sync.carries(top, change.get("branch", "main")) is wanted and sync.session_carried is wanted
    assert [where for where, _ in opening.handoff.asked] == ["here", "there"]


@pytest.mark.parametrize("key", ["carried", "tips"])
@pytest.mark.parametrize("answer", [7, "notes/plan.md", ["notes/plan.md", 7]], ids=["a number", "a string", "a mix"])
def test_a_vm_answer_whose_names_are_no_list_of_names_is_said_never_a_traceback(tmp_path, key, answer) -> None:
    here, there = _pair(tmp_path)
    opening = _opening({}, here)
    helper_there = opening.handoff.helper_there

    async def answered(verb, asked, limits, written=""):
        found = await helper_there(verb, asked, limits, written)
        return {**found, "repo": {**found["repo"], key: answer}}

    opening.handoff.helper_there = answered
    assert _said(_sync(opening, tmp_path)) == (
        f"The read of {there} on delta answered its {key} as no list of names, so nothing of {here} was carried to"
        " demo there (repo_sync)."
    )


def test_what_the_vm_s_manifest_says_was_carried_is_the_select_read_s_previous(tmp_path) -> None:
    here, there = _pair(tmp_path)
    manifest = tmp_path / "vm" / "projects" / ".agent-warehouse" / "repo-sync" / "demo" / "manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"ignored": {"notes/old.md": {}, "notes/plan.md": {}}}))
    opening = _opening({}, here)
    _said(_sync(opening, tmp_path))
    assert opening.handoff.asked[2][1]["previous"] == ["notes/old.md", "notes/plan.md"]
    assert opening.sync.plan["gone"] == ["notes/old.md"]


def test_a_directory_no_sync_could_be_kept_in_is_said_once_the_two_match(tmp_path) -> None:
    here, _ = _pair(tmp_path)
    opening = _opening({}, here)
    said = _said(_sync(opening, tmp_path, files_dir="/srv/my files"))
    assert said == repository.directory_said("/srv/my files", "", "demo")
    assert [where for where, _ in opening.handoff.asked] == ["here", "there"]


# ---------------------------------------------------------------- the carry, on checkouts of the test's ----


def _worktree_there(here: Path, there: Path, root: Path) -> None:
    _git(there, "worktree", "add", "--quiet", str(root / "vm-wt"), "feat/x")
    _git(here, "switch", "--quiet", "feat/x")
    _commit(here, "more")
    _git(here, "switch", "--quiet", "main")


def _edited_there(here: Path, there: Path, root: Path) -> None:
    (there / "README").write_text("edited on the VM\n")
    _commit(here, "more")


# What a second sync says, each after a first one and what was done between them, and NEXT STEPS' line's start.
SECOND = [
    ("a branch a worktree there has", _worktree_there, " Left there as it is: feat/x (a worktree there has it).", ""),
    ("a checkout whose tree the VM changed", _edited_there,
     " Its checkout stays as it is there: it has changes of its own.",
     "demo on delta: its checkout there has changes of its own, so the sync left it as it is."),
]  # fmt: skip


@pytest.mark.parametrize(("between", "wanted", "line"), [row[1:] for row in SECOND], ids=[row[0] for row in SECOND])
def test_what_a_second_sync_leaves_there_is_said_and_kept_for_next_steps(tmp_path, between, wanted, line) -> None:
    here, there = _pair(tmp_path)
    _said(_sync(_opening({}, here), tmp_path))
    between(here, there, tmp_path)
    before = {name: _git(there, "rev-parse", name) for name in ("main", "feat/x")}
    readme = (there / "README").read_bytes()
    heard = _sync(_opening({}, here), tmp_path)
    assert wanted in _said(heard), heard
    assert _next(heard).startswith(line) and (_next(heard) == "") == (not line), _next(heard)
    assert {name: _git(there, "rev-parse", name) for name in ("main", "feat/x")} == before
    assert (there / "README").read_bytes() == readme


def _tag_there(here: Path, there: Path, root: Path, opening: SimpleNamespace, monkeypatch) -> None:
    _git(there, "tag", "v1")
    _commit(here, "more")
    _git(here, "tag", "v1")


def _no_receive_pack(here: Path, there: Path, root: Path, opening: SimpleNamespace, monkeypatch) -> None:
    opening.receive_pack = str(root / "nowhere" / "git-receive-pack")


def _no_branch_write(here: Path, there: Path, root: Path, opening: SimpleNamespace, monkeypatch) -> None:
    monkeypatch.setattr(APPLY, "WRITES", tuple(verb for verb in APPLY.WRITES if verb != ("branch",)))


def _linked_dir(here: Path, there: Path, root: Path, opening: SimpleNamespace, monkeypatch) -> None:
    (root / "elsewhere").mkdir()
    ours = root / "vm" / "projects" / ".agent-warehouse"
    ours.mkdir()
    (ours / repository.SUBDIR).symlink_to(root / "elsewhere")


def _unread_answer(here: Path, there: Path, root: Path, opening: SimpleNamespace, monkeypatch) -> None:
    opening.handoff.answer = {**_whole(), "branches": {**_whole()["branches"], "created": 1}}


def _send_failed_and_the_line_lost(here: Path, there: Path, root: Path, opening: SimpleNamespace, monkeypatch) -> None:
    opening.receive_pack = str(root / "nowhere" / "git-receive-pack")
    read = opening.handoff.helper_there

    async def lost(verb, asked, limits, written=""):
        if verb != repository.APPLY:
            return await read(verb, asked, limits, written)
        opening.handoff.asked.append(("there", dict(asked)))
        raise handoff.Stopped("git_sync_apply could not run on delta: the connection was lost.", refused=False)

    opening.handoff.helper_there = lost


# What one sync says where the carry meets each of these: what it says, and whether the apply ran. Past the first
# three, each row alone catches a fault of its own: the link, a directory script that follows one; the answer, an
# answer read at one level; the lost line, a failed send said as sent.
ONCE = [
    ("a tag the VM has for another object", _tag_there, [" Left there as it is: tag v1 (another object there)."],
     True),
    ("a send-pack that fails", _no_receive_pack,
     [" Not there, its commit did not arrive: feat/x and main. git send-pack failed: "], True),
    ("a write the apply refuses", _no_branch_write,
     ["git branch is not one of the writes a sync makes (on delta), after git send-pack sent its refs, so demo there"
      " was left as the apply left it (repo_sync)."], True),
    ("a link where the sync's directory goes", _linked_dir,
     ["{root}/vm/projects/.agent-warehouse/repo-sync/demo on delta, its manifest or its mirror (tree), is a link or no"
      " folder: code writes only in a directory of its own, never where a link leads, so nothing of {here} was carried"
      " to demo there (repo_sync). Move it away, then run this again."], False),
    ("an answer code does not read", _unread_answer,
     ["What git_sync_apply on delta answered is no answer code reads, so what it carried to demo there is not said"
      " (repo_sync)."], True),
    ("a send that failed, then a lost line", _send_failed_and_the_line_lost,
     ["git_sync_apply could not run on delta: the connection was lost, after git send-pack failed (",
      "), so what the apply changed in demo there, if it ran, is not known (repo_sync)."], True),
]  # fmt: skip


@pytest.mark.parametrize(("arrange", "wanted", "applied"), [row[1:] for row in ONCE], ids=[row[0] for row in ONCE])
def test_what_the_carry_meets_is_said_and_the_run_goes_on(tmp_path, monkeypatch, arrange, wanted, applied) -> None:
    here, there = _pair(tmp_path)
    opening = _opening({}, here)
    arrange(here, there, tmp_path, opening, monkeypatch)
    said = _said(_sync(opening, tmp_path))
    for each in wanted:
        assert each.format(root=tmp_path, here=here) in said, said
    assert (opening.handoff.asked[-1][1].get("checkout") == str(there)) is applied
    assert not (tmp_path / "elsewhere" / "demo").exists()


def _exclude(here: Path, *patterns: str) -> None:
    (here / ".git" / "info" / "exclude").write_text("".join(f"{pattern}\n" for pattern in patterns))


def _later(path: Path, text: str) -> None:
    """path written with text, its time moved on: a change rsync's comparison of sizes and times always sees."""
    path.write_text(text)
    stamp = path.stat().st_mtime + 5
    os.utime(path, (stamp, stamp))


def _vm_made(here: Path, there: Path, root: Path, opening: SimpleNamespace) -> None:
    (there / "notes").mkdir()
    (there / "notes" / "plan.md").write_text("the VM's\n")


def _vm_edited(here: Path, there: Path, root: Path, opening: SimpleNamespace) -> None:
    (there / "notes" / "plan.md").write_text("the VM's\n")
    _later(here / "notes" / "plan.md", "plan 2\n")


def _vm_tracks(here: Path, there: Path, root: Path, opening: SimpleNamespace) -> None:
    _vm_made(here, there, root, opening)
    _git(there, "add", "--force", "notes/plan.md")
    _git(there, "-c", "user.name=Dev", "-c", "user.email=dev@example.com", "commit", "--quiet", "-m", "vm")


def _vm_link(here: Path, there: Path, root: Path, opening: SimpleNamespace) -> None:
    (root / "elsewhere").mkdir()
    (there / "notes").symlink_to(root / "elsewhere")


def _gone_here(here: Path, there: Path, root: Path, opening: SimpleNamespace) -> None:
    (here / "notes" / "plan.md").unlink()


def _nothing(here: Path, there: Path, root: Path, opening: SimpleNamespace) -> None:
    pass


def _comment_lines(here: Path, there: Path, root: Path, opening: SimpleNamespace) -> None:
    _exclude(here, "\\#a.md", ";b.md")
    (here / "#a.md").write_text("a\n")
    (here / ";b.md").write_text("b\n")


def _rsync_failed(here: Path, there: Path, root: Path, opening: SimpleNamespace) -> None:
    _later(here / "notes" / "plan.md", "plan 2\n")
    opening.handoff.failed = (23, "rsync: [sender] change_dir failed\nrsync error: some files/attrs were not"
                                  " transferred (see previous errors) (code 23)")  # fmt: skip


def _age_files(here: Path, there: Path, root: Path, opening: SimpleNamespace) -> None:
    _exclude(here, "/vault-key", "/vault.age", "/keys.txt")
    (here / "vault-key").write_text("key\n")
    (here / "vault.age").write_text("sealed\n")
    (here / "keys.txt").write_text(f"# created: 2026-12-06T10:00:00-08:00\n{'AGE-SECRET-' + 'KEY-1' + 'Q' * 58}\n")


def _fleet_inside(here: Path, there: Path, root: Path, opening: SimpleNamespace) -> None:
    _exclude(here, "/fleet-home/*", "!/fleet-home/current", "/host.yml", "/machines.yml", "/.worktreeinclude")
    for name in ("fleet-home/client.yml", "fleet-home/fleet/machines.yml", "fleet-home/fleet/hosts/nuc/host.yml",
                 "fleet-home/.env", "host.yml", "machines.yml"):  # fmt: skip
        (here / name).parent.mkdir(parents=True, exist_ok=True)
        (here / name).write_text(f"{name}\n")
    (here / "fleet-home" / "current").symlink_to("fleet")
    (here / ".worktreeinclude").write_text("fleet-home/.env\n")
    (root / "spelled").symlink_to(here / "fleet-home")
    opening.host.home = _home(root / "spelled")


def _key_linked(here: Path, there: Path, root: Path, opening: SimpleNamespace) -> None:
    _exclude(here, "/bak/")
    (root / "data").mkdir()
    (root / "data" / "key").write_text("no key's words\n")
    (here / "bak").mkdir()
    os.link(root / "data" / "key", here / "bak" / "k2")
    opening.host.home = _home(root / "fleet", key=root / "data" / "key")


def _home_committed(here: Path, there: Path, root: Path, opening: SimpleNamespace) -> None:
    (here / "fleet-home").mkdir()
    (here / "fleet-home" / "client.yml").write_text("client\n")
    _git(here, "add", "--force", "fleet-home/client.yml")
    _git(here, "-c", "user.name=Dev", "-c", "user.email=dev@example.com", "commit", "--quiet", "-m", "home")
    opening.host.home = _home(here / "fleet-home")


def _a_key_now(here: Path, name: str = "notes/plan.md") -> None:
    _later(here / name, f"{'AGE-SECRET-' + 'KEY-1' + 'Q' * 58}\n")


def _no_rsync() -> None:
    raise AssertionError("rsync was started for a file changed after the read")


def _changed_after_read(here: Path, there: Path, root: Path, opening: SimpleNamespace) -> None:
    opening.after_read = lambda: _a_key_now(here)
    opening.handoff.meanwhile = _no_rsync


def _changed_in_rsync(here: Path, there: Path, root: Path, opening: SimpleNamespace) -> None:
    opening.handoff.meanwhile = lambda: _a_key_now(here)


def _source_in_home(here: Path, there: Path, root: Path, opening: SimpleNamespace) -> None:
    opening.host.home = _home(root / "src", key=root / "data" / "key")


def _kept(text: str):
    def held(here: Path, there: Path, root: Path) -> None:
        assert (there / "notes" / "plan.md").read_text() == text

    return held


def _not_through_the_link(here: Path, there: Path, root: Path) -> None:
    assert list((root / "elsewhere").iterdir()) == []


def _taken_away(here: Path, there: Path, root: Path) -> None:
    assert not (there / "notes" / "plan.md").exists()


def _both_arrived(here: Path, there: Path, root: Path) -> None:
    assert ((there / "#a.md").read_text(), (there / ";b.md").read_text()) == ("a\n", "b\n")


def _none_of_them(here: Path, there: Path, root: Path) -> None:
    assert not any((there / name).exists() for name in ("vault-key", "vault.age", "keys.txt"))


def _the_project_s_own(here: Path, there: Path, root: Path) -> None:
    assert ((there / "host.yml").read_text(), (there / "machines.yml").read_text()) == ("host.yml\n", "machines.yml\n")
    assert not (there / "fleet-home").exists()


def _in_neither(here: Path, there: Path, root: Path) -> None:
    mirror = root / "vm" / "projects" / ".agent-warehouse" / "repo-sync" / "demo" / "tree"
    assert not (mirror / "notes").exists() and not (there / "notes").exists()


def _not_the_link(here: Path, there: Path, root: Path) -> None:
    assert not (there / "bak").exists()


def _nothing_there(here: Path, there: Path, root: Path) -> None:
    assert not (there / "notes").exists() and not (root / "vm" / "projects" / ".agent-warehouse").exists()


LEFT_THERE = " Left there as it is: notes/plan.md (the VM's own there)."
# What becomes of an ignored file: what is done before the first sync, then where given between it and a second (each
# sync's Opening given), the settings of the last, what the last says, and what holds there. Past the first three,
# each row alone catches a fault of its own: the link, a write through one (_within dropped); gone here, a copy never
# taken away (gone not given); the two left out of a run, a copy taken away because it was not sent (gone made of what
# was not sent); the # and ; lines, a list line without its ./; the failed rsync, its words or an earlier run's copy
# taken (stamps not given); the key and age files, the never list or the first bytes without M3's names; the fleet's
# home, a home in the source compared by its name or its spelling, a link or a file .worktreeinclude names kept in;
# the source in the home, a read of it; the two changed after the read, a changed file sent (no check before rsync) or
# its copy kept in the mirror (none after); the hard link, a selection asked of only where the home lies in the source;
# the committed home, refs sent whatever their commits hold.
CHANGED = " 1 ignored file changed here after the read, so it was not carried and goes on the next run: notes/plan.md."
IGNORED = [
    ("a file the VM made there", _vm_made, None, {}, [LEFT_THERE], _kept("the VM's\n")),
    ("a file the VM edited", None, _vm_edited, {}, [LEFT_THERE], _kept("the VM's\n")),
    ("a path git tracks there", _vm_tracks, None, {}, ["notes/plan.md (the VM's own there)"], _kept("the VM's\n")),
    ("a link on its way there", _vm_link, None, {}, ["notes/plan.md (the VM's own there)"], _not_through_the_link),
    ("gone here", None, _gone_here, {}, [" Taken away there, as they are gone here: notes/plan.md."], _taken_away),
    ("left out of a run: repo_sync_ignored off", None, _nothing, {"repo_sync_ignored": False}, [], _kept("plan\n")),
    ("left out of a run: past repo_sync_max_size", None, _nothing, {"repo_sync_max_size": "1B"},
     [" notes/ (1 file, 5 B) (past repo_sync_max_size)"], _kept("plan\n")),
    ("a list line that starts with # or ;", _comment_lines, None, {},
     ["3 ignored files (#a.md, ;b.md and notes/plan.md)"], _both_arrived),
    ("a failed rsync", None, _rsync_failed, {},
     [" rsync could not send every file (exit 23): rsync error: some files/attrs were not transferred (see previous"
      " errors) (code 23).", " Not there, as they did not arrive as sent: notes/plan.md."], _kept("plan\n")),
    ("the key and age files", _age_files, None, {},
     ["keys.txt (it starts as a vault or a private key does)",
      "vault-key (this project's own secrets and records, never carried)",
      "vault.age (this project's own secrets and records, never carried)"], _none_of_them),
    ("a fleet's home in the source", _fleet_inside, None, {},
     ["fleet-home/ (4 files) (aw's fleet home, never carried)", "fleet-home/current (aw's fleet home, never carried)",
      "4 ignored files (.worktreeinclude, host.yml, machines.yml and notes/plan.md)", "!fleet-home/.env"],
     _the_project_s_own),
    ("the source in a fleet's home", _source_in_home, None, {},
     ["{here} lies in the folders of aw's fleet, whose files never go to a VM, so nothing of it was carried to demo"
      " there (repo_sync)."], _nothing_there),
    ("changed after the read", _changed_after_read, None, {}, [CHANGED], _in_neither),
    ("changed while rsync runs", _changed_in_rsync, None, {}, [CHANGED], _in_neither),
    ("a hard link of the fleet's key", _key_linked, None, {}, ["bak/k2 (aw's fleet home, never carried)"],
     _not_the_link),
    ("a commit that touches a fleet's home in the source", _home_committed, None, {},
     ["a commit of {here} to be sent (", ") touches aw's fleet home ({here}/fleet-home), whose files never go to a VM,"
      " so nothing of {here} was carried to demo there (repo_sync)."], _nothing_there),
]  # fmt: skip


@pytest.mark.parametrize(
    ("first", "between", "settings", "wanted", "held"), [row[1:] for row in IGNORED], ids=[row[0] for row in IGNORED]
)
def test_an_ignored_file_goes_by_the_mirror_and_what_the_vm_made_or_the_fleet_keeps_stays(
    tmp_path, first, between, settings, wanted, held
) -> None:
    here, there = _pair(tmp_path)
    opening = _opening({} if between else settings, here)
    if first:
        first(here, there, tmp_path, opening)
    said = _said(_sync(opening, tmp_path))
    if between:
        opening = _opening(settings, here)
        between(here, there, tmp_path, opening)
        said = _said(_sync(opening, tmp_path))
    for each in wanted:
        assert (each[1:] not in said) if each.startswith("!") else (each.format(here=here) in said), said
    held(here, there, tmp_path)
    if settings.get("repo_sync_ignored") is False:
        assert "ignored file" not in said and "notes/plan.md" not in said, said


def _changed(here: Path, there: Path, root: Path, opening: SimpleNamespace) -> None:
    (here / "README").write_text("changed here\n")


def _with_new(here: Path, there: Path, root: Path, opening: SimpleNamespace) -> None:
    _changed(here, there, root, opening)
    (here / "new.py").write_text("print(1)\n")
    (here / "vault-key").write_text("key\n")


def _deleted(here: Path, there: Path, root: Path, opening: SimpleNamespace) -> None:
    (here / "README").unlink()


def _linked(here: Path, there: Path, root: Path, opening: SimpleNamespace) -> None:
    (here / "link").symlink_to("README")


def _staged(here: Path, there: Path, root: Path, opening: SimpleNamespace) -> None:
    (here / "staged.py").write_text("print(2)\n")
    _git(here, "add", "staged.py")


def _again_here(here: Path) -> None:
    _later(here / "README", "changed here, again\n")


def _vm_changed_the_sync_s(here: Path, there: Path, root: Path, opening: SimpleNamespace) -> None:
    (there / "README").write_text("the VM's\n")
    _again_here(here)


def _vm_staged_the_sync_s(here: Path, there: Path, root: Path, opening: SimpleNamespace) -> None:
    _git(there, "add", "README")
    _again_here(here)


def _vm_ignores_one(here: Path, there: Path, root: Path, opening: SimpleNamespace) -> None:
    (there / ".git" / "info" / "exclude").write_text("new.py\n")
    (there / "new.py").write_text("the VM's own\n")
    _changed(here, there, root, opening)
    (here / "new.py").write_text("print(1)\n")


def _past_the_bound(here: Path, there: Path, root: Path, opening: SimpleNamespace) -> None:
    (here / "README").write_text("changed here, past the bound\n")


def _not_sent(opening: SimpleNamespace) -> None:
    assert "./README" not in opening.handoff.lines[-1], opening.handoff.lines


def _change_after_read(here: Path, there: Path, root: Path, opening: SimpleNamespace) -> None:
    _changed(here, there, root, opening)
    opening.after_read = lambda: _a_key_now(here, "README")
    opening.handoff.meanwhile = lambda: _not_sent(opening)


def _change_in_rsync(here: Path, there: Path, root: Path, opening: SimpleNamespace) -> None:
    _changed(here, there, root, opening)
    opening.handoff.meanwhile = lambda: _a_key_now(here, "README")


def _unstaged(status: str):
    """There, git status says status, nothing is staged, and git diff HEAD says what it says here of the files git
    tracks here (a file staged and never committed is a new one there)."""

    def held(here: Path, there: Path, root: Path) -> None:
        assert _git(there, "status", "--porcelain") == status
        assert _git(there, "diff", "--cached") == "" and not (there / "vault-key").exists()
        assert _git(there, "diff", "HEAD") == _git(here, "diff", "HEAD", "--diff-filter=MD")

    return held


def _the_link(here: Path, there: Path, root: Path) -> None:
    _unstaged("?? link")(here, there, root)
    assert os.readlink(there / "link") == "README"


def _readme(text: str, status: str):
    def held(here: Path, there: Path, root: Path) -> None:
        assert (there / "README").read_text() == text and _git(there, "status", "--porcelain") == status

    return held


def _kept_out(here: Path, there: Path, root: Path) -> None:
    _readme("README\n", "")(here, there, root)
    assert not (root / "vm" / "projects" / ".agent-warehouse" / "repo-sync" / "demo" / "tree" / "README").exists()


def _vm_s_own_kept(here: Path, there: Path, root: Path) -> None:
    _readme("README\n", "")(here, there, root)
    assert (there / "new.py").read_text() == "the VM's own\n"


OWN = " Its checkout stays as it is there: it has changes of its own."
OWN_LINE = "demo on delta: its checkout there has changes of its own, so the sync left it as it is."
CHANGE_CHANGED = (
    " 1 file of the changes not committed changed here after the read, so it was not carried and goes on the next run:"
    " README."
)
NOT_ARRIVED = " Its checkout stays as it is there: a file of its changes did not arrive as sent, or has no plain path"
# What becomes of the changes not committed: what is done before the first sync, then where given between it and a
# second, the settings of the last, what the last says, NEXT STEPS' line's start, and what holds there. Each row alone
# catches a fault of its own: the first, the tree given without its changes or their files never sent, or a new file
# the selection leaves sent all the same; the deletion, the tree's deleted list not given; the link, its links not
# given; the file staged, a staged file staged there; the VM's change to the sync's file, a path the manifest names
# taken for the sync's whatever it holds; the VM's staging of it, a change staged there taken for the sync's; the file
# the VM's git ignores, one overwritten; the bound, the changes sent past it; the two changed after the read, a changed
# file of the changes sent (no check before rsync) or its copy kept in the mirror and the tree brought (none after).
TREE = [
    ("a changed file and a new one, unstaged", _with_new, None, {},
     ["1 ignored file (notes/plan.md) and 2 changes not committed, its checkout on main at ",
      " Left here: vault-key (this project's own secrets and records, never carried)."], "",
     _unstaged("M README\n?? new.py")),
    ("a deleted file", _deleted, None, {}, ["and 1 change not committed, its checkout on main at "], "",
     _unstaged("D README")),
    ("a link", _linked, None, {}, ["and 1 change not committed, its checkout on main at "], "", _the_link),
    ("a file staged and never committed", _staged, None, {}, ["and 1 change not committed, its checkout on main at "],
     "", _unstaged("?? staged.py")),
    ("the VM changed a file the sync wrote", _changed, _vm_changed_the_sync_s, {}, [OWN], OWN_LINE,
     _readme("the VM's\n", "M README")),
    ("the VM staged a file the sync wrote", _changed, _vm_staged_the_sync_s, {}, [OWN], OWN_LINE,
     _readme("changed here\n", "M  README")),
    ("an ignored file of the VM's at a changed path", _vm_ignores_one, None, {},
     [" Its checkout stays as it is there: a file git ignores there is where its changes go: new.py."], "",
     _vm_s_own_kept),
    ("the bound passed", _past_the_bound, None, {"repo_sync_max_size": "10B"},
     ["1 ignored file (notes/plan.md).", " Its checkout stays as it is there: its changes not committed hold 29 B, past"
      " repo_sync_max_size.", "!change not committed"], "", _kept_out),
    ("a change changed after the read", _change_after_read, None, {}, [NOT_ARRIVED, CHANGE_CHANGED], "", _kept_out),
    ("a change changed while rsync runs", _change_in_rsync, None, {}, [NOT_ARRIVED, CHANGE_CHANGED], "", _kept_out),
]  # fmt: skip


@pytest.mark.parametrize(
    ("first", "between", "settings", "wanted", "line", "held"), [row[1:] for row in TREE], ids=[row[0] for row in TREE]
)
def test_the_changes_not_committed_go_all_or_none_unstaged_and_what_the_vm_made_keeps_the_tree(
    tmp_path, first, between, settings, wanted, line, held
) -> None:
    here, there = _pair(tmp_path)
    opening = _opening({} if between else settings, here)
    first(here, there, tmp_path, opening)
    heard = _sync(opening, tmp_path)
    if between:
        opening = _opening(settings, here)
        between(here, there, tmp_path, opening)
        heard = _sync(opening, tmp_path)
    said = _said(heard)
    for each in wanted:
        assert (each[1:] not in said) if each.startswith("!") else (each in said), said
    assert _next(heard).startswith(line) and (_next(heard) == "") == (not line), _next(heard)
    held(here, there, tmp_path)


def test_the_handoff_s_rsync_keeps_its_words_line_by_line_for_the_sync_and_in_one_line_for_the_sessions(
    tmp_path, monkeypatch
) -> None:
    # The sync says rsync's last line (repo_sync._files_said), which a one-line answer would bury under the first.
    from claude_vm.runs import children

    words = b"rsync: [sender] change_dir failed\nrsync error: some files/attrs were not transferred (code 23)\n"
    started: list[list[str]] = []

    async def start(job, argv, *rest):
        started.append(list(argv))

        async def communicate(given: bytes) -> tuple[bytes, bytes]:
            return b"", words

        return SimpleNamespace(communicate=communicate, returncode=23)

    monkeypatch.setattr(children, "start", start)
    made = runner.machine(f"agent-warehouse-{uuid.uuid4()}", "192.0.2.7", "dev", tmp_path / "cp",
                          known_hosts=tmp_path / "known_hosts")  # fmt: skip
    target = dataclasses.replace(made, routed_as="direct", routed_from=runner.decided_from(made))
    opening = SimpleNamespace(reached=target, host=SimpleNamespace(environ={}), ctx=SimpleNamespace(job=None))
    rsync: Any = handoff.Handoff.rsync
    lines = asyncio.run(rsync(SimpleNamespace(opening=opening), ["./#a.md"], "/src/demo", "/srv/tree", lines=True))
    one = asyncio.run(rsync(SimpleNamespace(opening=opening), ["./#a.md"], "/src/demo", "/srv/tree"))
    assert lines == (23, words.decode().strip()) and one == (23, " ".join(words.decode().split()))
    assert started[0][:5] == ["rsync", "-az", "-r", "--files-from=-", "--itemize-changes"]
    assert started[0][-2:] == ["/src/demo/", "192.0.2.7:/srv/tree/"]


def _whole() -> dict:
    """An answer of git_sync_apply's whole shape, as its main starts it."""
    return {
        "branches": {key: [] for key in repository.LISTS["branches"]},
        "tags": {key: [] for key in repository.LISTS["tags"]},
        "tree": {"brought": False, "why": "", "reason": "", "head": "", "changes": 0, "late": []},
        "files": {key: [] for key in repository.LISTS["files"]},
        "excluded": [],
        "error": "",
    }


def _with(part: str, key: str, value: object) -> dict:
    whole = _whole()
    if key:
        whole[part][key] = value
    else:
        whole[part] = value
    return whole


# Answers of the apply that are no answer code reads: review 338's five shapes, then each other part out of shape.
UNREAD = [
    ("a count for created", _with("branches", "created", 3)),
    ("a word for changes", _with("tree", "changes", "many")),
    ("a count for own", _with("branches", "own", 7)),
    ("a count for late", _with("tree", "late", 7)),
    ("a count for differ", _with("tags", "differ", 7)),
    ("a number among the names", _with("files", "written", ["notes/plan.md", 7])),
    ("a word for brought", _with("tree", "brought", "yes")),
    ("a flag for changes", _with("tree", "changes", True)),
    ("fewer than no changes", _with("tree", "changes", -1)),
    ("a number for why", _with("tree", "why", 7)),
    ("a missing list", {**_whole(), "files": {"written": []}}),
    ("files a list", _with("files", "", [])),
    ("no error", {key: value for key, value in _whole().items() if key != "error"}),
    ("a list", []),
]


@pytest.mark.parametrize("answer", [row[1] for row in UNREAD], ids=[row[0] for row in UNREAD])
def test_an_apply_answer_out_of_shape_anywhere_is_no_answer_code_reads(answer) -> None:
    assert not repository.answered(answer)


def test_an_apply_answer_of_its_whole_shape_is_read_and_said() -> None:
    whole = _with("branches", "created", ["feat/x"])
    whole["tree"] |= {"brought": True, "head": "a" * 40, "changes": 2, "late": ["notes/new.md"]}
    assert repository.answered(whole) and repository.answered(_whole())
    plan = {"sync": True, "source": "/src/demo", "head": {"branch": "main", "commit": "a" * 40},
            "branches": {"main": "a" * 40, "feat/x": "a" * 40}, "tags": {}}  # fmt: skip
    assert repo_sync.repo_sync_said(plan, "delta", "demo", whole, {"rc": 0, "words": ""}).startswith(
        "demo on delta has /src/demo's 2 branches (1 new there) and 0 tags and 2 changes not committed, its checkout"
        " on main at aaaaaaaa."
    )


# What the sync's directory script finds there, and its answer: each link or other thing where the directory, its
# folder, its manifest or its mirror go is refused, and nothing is written where it leads.
LAYOUTS = [
    ("nothing yet", {}, "ok"),
    ("a link at repo-sync", {"repo-sync": "->elsewhere"}, "refused"),
    ("a file at repo-sync", {"repo-sync": "file"}, "refused"),
    ("a link at the project's folder", {"repo-sync/demo": "->elsewhere"}, "refused"),
    ("a file at the project's folder", {"repo-sync/demo": "file"}, "refused"),
    ("a link at the manifest", {"repo-sync/demo/manifest.json": "->elsewhere/kept"}, "refused"),
    ("a link at the manifest's temporary", {"repo-sync/demo/manifest.json.tmp": "->elsewhere/kept"}, "refused"),
    ("a folder at the manifest", {"repo-sync/demo/manifest.json": "folder"}, "refused"),
    ("a link at the mirror", {"repo-sync/demo/tree": "->elsewhere"}, "refused"),
    ("a file at the mirror", {"repo-sync/demo/tree": "file"}, "refused"),
    ("a mirror already there", {"repo-sync/demo/tree": "folder"}, "ok"),
]


def test_the_sync_s_directory_is_made_only_where_no_link_or_other_thing_stands(tmp_path) -> None:
    for name, layout, answer in LAYOUTS:
        root = tmp_path / name.replace(" ", "-").replace("'", "")
        (root / "elsewhere").mkdir(parents=True)
        (root / "elsewhere" / "kept").write_text("kept\n")
        ours = root / "files"
        ours.mkdir()
        for rel, what in layout.items():
            path = ours / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            if what.startswith("->"):
                path.symlink_to(root / what[2:])
            elif what == "file":
                path.write_text("x\n")
            else:
                path.mkdir()
        done = subprocess.run(["sh", "-c", repository.REPO_DIR, "sh", str(ours / repository.SUBDIR), "demo"],
                              capture_output=True, text=True, check=False)  # fmt: skip
        assert (done.returncode, done.stdout) == (0, f"{answer}\n"), name
        assert sorted(each.name for each in (root / "elsewhere").iterdir()) == ["kept"], name
        assert (root / "elsewhere" / "kept").read_text() == "kept\n", name
        if answer == "ok":
            assert ((ours / repository.SUBDIR / "demo").stat().st_mode & 0o777) == 0o700


# Each write the apply refuses to make, and its words: its fixed list of git's verbs alone.
REFUSED_WRITES = [
    (("push", "origin", "main"), "git push is not one of the writes a sync makes."),
    (("update-ref", "refs/heads/main", "a" * 40), "update-ref writes only under refs/agent-warehouse/."),
    (("config", "--local", "user.name", "Dev"), "config writes only a branch's upstream."),
]


@pytest.mark.parametrize(("args", "msg"), REFUSED_WRITES, ids=["another verb", "update-ref elsewhere", "config"])
def test_the_apply_refuses_every_write_but_its_own(tmp_path, args, msg) -> None:
    BASIC.ASKED.clear()
    module = APPLY.AnsibleModule(argument_spec={})
    out = io.StringIO()
    with contextlib.redirect_stdout(out), pytest.raises(SystemExit) as ended:
        APPLY.Apply(module, str(tmp_path)).write(*args)
    assert ended.value.code == 1 and json.loads(out.getvalue()) == {"failed": True, "msg": msg, "warnings": []}


def test_send_pack_goes_over_the_run_s_own_ssh_line_each_word_whole(tmp_path) -> None:
    record = tmp_path / "ssh.json"
    ssh = tmp_path / "bin" / "ssh"
    ssh.parent.mkdir()
    ssh.write_text(f"#!{sys.executable}\nimport json, sys\njson.dump(sys.argv[1:], open({str(record)!r}, 'w'))\n"
                   "sys.exit(255)\n")  # fmt: skip
    ssh.chmod(0o755)
    given = (("SetEnv", "AW_WORD=a b$HOME"),)
    settled = route.hop_settings(user="root", host="198.51.100.4", control_dir="/tmp/aw-hop")
    hop = runner.Hop(" ".join(route.hop_argv(settled, "192.0.2.7", "accept-new")), os.path.basename(settled["socket"]))
    made = runner.machine(f"agent-warehouse-{uuid.uuid4()}", "192.0.2.7", "dev", tmp_path / "cp",
                          known_hosts=tmp_path / "known_hosts", hop=hop, given=given, ssh=str(ssh))  # fmt: skip
    target = dataclasses.replace(made, routed_as="hop", routed_from=runner.decided_from(made))
    source = tmp_path / "src"
    source.mkdir()
    _git(source, "init", "--quiet", "--initial-branch", "main")
    _commit(source, "README")
    folder = "/home/dev/projects/demo"
    argv, env = repository.send_command(str(source), target, folder, {"PATH": os.environ["PATH"]})
    assert argv == ["git", "--no-optional-locks", "-C", str(source), "send-pack", "--force", "--stdin",
                    "--receive-pack=/usr/bin/git-receive-pack", f"192.0.2.7:{folder}"]  # fmt: skip
    assert {key: env[key] for key in ("GIT_SSH_VARIANT", "GIT_TERMINAL_PROMPT", "LC_ALL")} == {
        "GIT_SSH_VARIANT": "ssh", "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"
    }  # fmt: skip
    env |= {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    done = subprocess.run(argv, input="refs/heads/main:refs/agent-warehouse/sent/heads/main", env=env,
                          capture_output=True, text=True, check=False)  # fmt: skip
    assert done.returncode != 0
    line = shlex.split(env["GIT_SSH_COMMAND"])
    assert line == [str(ssh), *runner.options(target), "-l", "dev", "-p", "22"]
    # The run's own options, the hop's among them, then the person's: every word whole.
    for word in ("BatchMode=yes", "ControlPath=", f"ProxyCommand={hop.proxy_command}", "SetEnv=AW_WORD=a b$HOME"):
        assert any(each == word or each.startswith(word) for each in line), (word, line)
    words = json.loads(record.read_text())
    assert words[: len(line) - 1] == line[1:] and words[-2:] == ["192.0.2.7", f"/usr/bin/git-receive-pack '{folder}'"]
    for bad in ("/home/dev/my projects/demo", "/home/dev/../demo", "projects/demo"):
        with pytest.raises(ValueError, match="is no plain absolute path a send could go to"):
            repository.send_command(str(source), target, bad, {})


def _tree(*folders: Path) -> dict[str, tuple[int, str]]:
    """Each file under folders, .git's too, by its path: its time and its bytes' digest."""
    return {str(path): (path.stat().st_mtime_ns, hashlib.sha256(path.read_bytes()).hexdigest())
            for folder in folders for path in sorted(folder.rglob("*"))
            if path.is_file() and not path.is_symlink()}  # fmt: skip


# ---------------------------------------------------------------- through code, on the stand-in ----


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
    """delta made by G3's provision at a stand-in machine with octo/demo checked out, as test_aw_handoff.py's world
    makes it: here on feat/x, pushed, with a branch never pushed, an ignored document, a .vault_pass and a change; the
    VM's checkout on main, its origin GitHub's; the VM's claude a stand-in."""
    machine = made.stand_in("m0", FIRST)
    _ok(made.deploy("delta"))
    root = tmp_path.resolve()
    bare = root / "remotes" / "octo" / "demo.git"
    bare.mkdir(parents=True)
    _git(bare, "init", "--quiet", "--bare", "--initial-branch", "main")
    seed = root / "seed"
    seed.mkdir()
    _git(seed, "init", "--quiet", "--initial-branch", "main")
    (seed / ".gitignore").write_text("docs/plan-*.md\n.vault_pass\n")
    _git(seed, "add", ".gitignore")
    _commit(seed, "README")
    _git(seed, "push", "--quiet", str(bare), "main")
    here = root / "here" / ".claude"
    demo = root / "here" / "src" / "demo"
    demo.parent.mkdir(parents=True)
    _git(demo.parent, "clone", "--quiet", str(bare), "demo")
    _git(demo, "switch", "--quiet", "--create", "feat/x")
    commit = _commit(demo, "work")
    _git(demo, "push", "--quiet", "--set-upstream", "origin", "feat/x")
    _git(demo, "branch", "spike")
    (demo / "docs").mkdir()
    (demo / "docs" / "plan-a.md").write_text("a plan\n")
    (demo / ".vault_pass").write_text("pw\n")
    (demo / "README").write_text("changed\n")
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
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setattr(handoff, "PYTHON", "python3")
    exec_path = subprocess.run(["git", "--exec-path"], capture_output=True, text=True, check=True).stdout.strip()
    monkeypatch.setattr(repository, "RECEIVE_PACK", f"{exec_path}/git-receive-pack")
    editors = Editors(root / "editors", extension=True)
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    engine_guard.first_on_path(editors.folder)
    return World(made=made, machine=machine, here=here, there=machine.home / ".claude", demo=demo, bare=bare,
                 commit=commit, checkout=checkout, editors=editors, ours=projects / ".agent-warehouse")  # fmt: skip


# Each carry beside the sessions off, and the sessions': what the run says is the repository's and the window's.
QUIET = ("claude_sessions_sync=false", "claude_memory_sync=false", "claude_instructions_sync=false",
         "claude_settings_sync=false", "claude_plugins_sync=false", "claude_history_sync=false",
         "claude_extensions_sync=false")  # fmt: skip


def _code(world: World, source: Path, *words: str, session: str = "") -> SimpleNamespace:
    """code.window in this process for delta --project demo, or --session session, started in source (held as
    aw_kit.own_start holds a run's folder), with QUIET and words as its --set: the events it emitted, said whole and
    each report, and the Failed it ended with, or None."""
    environ = dict(os.environ)
    home = paths.home(REPO, environ)
    made = jobs.create(paths.jobs_dir(home), "code", "code delta", "pve", ["delta"], {"kind": "terminal"}, True)
    rundir.make(made)
    heard: list[jobs.Event] = []
    made.listen(heard.append)
    started = Source(str(own_start(source, world.made.home)), "elsewhere")

    async def body() -> code.Failed | None:
        ctx = Ctx(job=made, cancelled=asyncio.Event(), emit=made.emit)
        reached = hosts.reach(hosts.Layout(home, environ), Request(host="", names=("delta",)))
        with fleet.open_for_run(home, reached, (*QUIET, *words), environ, aside=contextlib.nullcontext) as host:
            try:
                asked = code.Asked("delta", "" if session else "demo", "zed", session, source=started)
                await code.window(ctx, host, asked)
            except code.Failed as failed:
                return failed
        return None

    try:
        failed = asyncio.run(body())
    finally:
        rundir.remove(made)
        jobs.drop(made)
    said = " ".join(" ".join(event.text for event in heard if event.kind == "report").split())
    assert MARKER not in json.dumps([[event.kind, event.text, event.data] for event in heard])
    steps = [(event.text, event.data.get("outcome")) for event in heard if event.kind == "step"]
    nexts = [event.text for event in heard if event.kind == "next" and event.data.get("matter") == "repository"]
    reports = [event.text for event in heard if event.kind == "report"]
    return SimpleNamespace(failed=failed, said=said, steps=steps, nexts=nexts, reports=reports)


@pytest.fixture
def asked(monkeypatch) -> list[tuple[str, dict]]:
    """Each helper script a run makes, here or on the VM: its verb and what it was asked."""
    made: list[tuple[str, dict]] = []
    script = bundle.script

    def recorded(entry, given):
        made.append((entry[0], dict(given)))
        return script(entry, given)

    monkeypatch.setattr(bundle, "script", recorded)
    return made


@pytest.fixture
def gits(world, tmp_path, engine_guard) -> Path:
    """A stand-in git first on this computer's PATH, never the VM's: each call's words, a line each, then git's own
    run. The file the lines go to."""
    real, log, folder = shutil.which("git"), tmp_path / "git.log", tmp_path / "git-stand-in"
    assert real
    folder.mkdir()
    (folder / "git").write_text(
        "#!/bin/sh\n"
        f"{{ for word in \"$@\"; do printf '%s\\037' \"$word\"; done; printf '\\n'; }} >> {shlex.quote(str(log))}\n"
        f'exec {shlex.quote(real)} "$@"\n'
    )
    (folder / "git").chmod(0o755)
    engine_guard.first_on_path(folder)
    return log


# The git commands the reads here run (git_sync_info's): send-pack is the one other.
READ_VERBS = {"rev-parse", "cat-file", "diff", "for-each-ref", "rev-list", "status", "symbolic-ref", "ls-files",
              "check-ignore", "merge-base"}  # fmt: skip
# The verbs that also write, held to the reads git_sync_info makes of them.
READ_ONLY_AS = {"config": {"--get", "--get-all"}, "stash": {"list"}, "worktree": {"list"}}


def _verb(words: list[str]) -> str:
    """git's verb among a call's words, the first after -C's folder, every -c's setting and git's own options; for
    one of READ_ONLY_AS, with the word after it."""
    rest = words[3:]
    while rest[0].startswith("-"):
        rest = rest[2:] if rest[0] == "-c" else rest[1:]
    return " ".join(rest[:2]) if rest[0] in READ_ONLY_AS else rest[0]


def test_a_branch_never_pushed_arrives_checked_out_then_nothing_changes_and_the_vm_s_work_is_left(
    world, asked, gits
) -> None:
    """The provision scenario's twice-sync (main's ada6bbfe), an engine test: two runs of code --project, the branch
    never pushed, the change not committed and the ignored document arrive, and the second run's events show no
    write, nor does anything there change."""
    _git(world.demo, "switch", "--quiet", "spike")
    spike = _commit(world.demo, "spike-work")
    gits.write_text("")
    ran = _code(world, world.demo)
    calls = [line.split("\x1f")[:-1] for line in _lines(gits)]
    assert ran.failed is None, ran.failed.sentence
    assert (
        f"demo on delta has {world.demo}'s 3 branches (2 new there) and 0 tags, 1 ignored file (docs/plan-a.md) and 1"
        f" change not committed, its checkout on spike at {spike[:8]}."
    ) in ran.said, ran.said
    assert " Left here: .vault_pass (this project's own secrets and records, never carried)." in ran.said
    assert ran.nexts == ["", ""]
    assert _git(world.checkout, "symbolic-ref", "--short", "HEAD") == "spike"
    assert _git(world.checkout, "rev-parse", "HEAD") == spike
    # The change not committed, unstaged there: git diff HEAD says the same at both ends.
    assert _git(world.checkout, "status", "--porcelain") == "M README"
    assert _git(world.checkout, "diff", "--cached") == ""
    assert _git(world.checkout, "diff", "HEAD") == _git(world.demo, "diff", "HEAD") != ""
    assert {"main", "feat/x", "spike"} <= set(_git(world.checkout, "branch", "--format=%(refname:short)").split())
    assert ran.steps.index(("copy-sessions", "done")) < ran.steps.index(("carry-repo", None))
    assert ("carry-repo", "done") in ran.steps
    assert ran.steps.index(("read-repo", "done")) < ran.steps.index(("editor-here", None))
    assert [verb for verb, _ in asked if verb == repository.APPLY] == [repository.APPLY]
    folder = world.ours / repository.SUBDIR / "demo"
    assert (folder.stat().st_mode & 0o777) == 0o700 and (folder / "manifest.json").is_file()
    # The ignored document, by rsync over the run's own line into the mirror, put in place, out of git status there.
    assert (world.checkout / "docs" / "plan-a.md").read_text() == "a plan\n"
    assert (folder / repository.MIRROR / "docs" / "plan-a.md").read_text() == "a plan\n"
    assert not (world.checkout / ".vault_pass").exists()
    # The one git command the run made here that is no read is send-pack: never push. git's own children name no -C.
    ours = [words for words in calls if words[:1] == ["--no-optional-locks"]]
    sends = [words for words in ours if words[3:4] == ["send-pack"]]
    assert sends == [["--no-optional-locks", "-C", str(world.demo), "send-pack", "--force", "--stdin",
                      f"--receive-pack={repository.RECEIVE_PACK}", sends[0][-1]]], sends  # fmt: skip
    assert sends[0][-1].endswith(f":{world.checkout}")
    reads = READ_VERBS | {f"{verb} {word}" for verb, words in READ_ONLY_AS.items() for word in words}
    assert {_verb(words) for words in ours} - {"send-pack"} <= reads, ours
    assert {words[0] for words in calls if words[:1] != ["--no-optional-locks"]} <= {"pack-objects"}, calls
    # A second run changes nothing, there or in the sync's own directory.
    before = _tree(world.checkout, folder)
    again = _code(world, world.demo)
    assert again.failed is None, again.failed.sentence
    sent = [text for text in again.reports if text.startswith("Sending ")]
    assert all(", 0 B of git objects it lacks:" in text for text in sent), sent
    assert " new there" not in again.said and " moved)" not in again.said and ", 1 moved" not in again.said
    assert (
        f"{world.demo}'s 3 branches and 0 tags, 1 ignored file (docs/plan-a.md) and 1 change not committed, its"
        f" checkout on spike at {spike[:8]}."
    ) in again.said, again.said
    assert _tree(world.checkout, folder) == before
    # A commit made on the VM, on the branch it is on, and more work here: the VM's is left, and said.
    vm_work = _commit(world.checkout, "vm-work")
    _commit(world.demo, "more-here")
    third = _code(world, world.demo)
    assert third.failed is None, third.failed.sentence
    assert " Left there as it is: spike (commits of its own)." in third.said, third.said
    assert third.nexts[-1].startswith(
        "demo on delta: spike there has commits of its own, so the sync left it as it is."
    )
    assert " Push or drop that work there, then: " in third.nexts[-1]
    assert _git(world.checkout, "rev-parse", "HEAD") == vm_work


def test_another_repository_is_its_one_line_and_nothing_is_read_or_written(world, asked) -> None:
    _git(world.checkout, "remote", "set-url", "origin", "https://github.com/octo/other.git")
    before = _tree(world.demo, world.checkout)
    ran = _code(world, world.demo)
    assert ran.failed is None, ran.failed.sentence
    assert _tree(world.demo, world.checkout) == before and not (world.ours / repository.SUBDIR).exists()
    assert ("carry-repo", "done") in ran.steps and repository.APPLY not in [verb for verb, _ in asked]
    assert (
        f"{world.demo} is a checkout of octo/demo, and {world.checkout} on delta of octo/other, so nothing of"
        f" {world.demo} was carried to demo there (repo_sync)."
    ) in ran.said
    assert [given for verb, given in asked if verb == repository.VERB] == [
        {"path": str(world.demo)},
        {"path": str(world.checkout), "manifest": f"{world.ours}/{repository.SUBDIR}/demo/manifest.json"},
    ]


def test_a_vm_that_cannot_run_the_read_is_said_and_the_window_opens(world, monkeypatch) -> None:
    monkeypatch.setattr(handoff, "PYTHON", "/nonexistent/python3")
    ran = _code(world, world.demo)
    assert ran.failed is None, ran.failed.sentence
    assert f", so nothing of {world.demo} was carried to demo there (repo_sync)." in ran.said
    assert ("read-repo", "done") in ran.steps and ran.nexts == [""]
    assert [each[0] for each in world.editors.started() if each[1:] != ["--version"]], "the window opens"


def test_a_session_the_sync_carries_needs_no_push_and_continues_with_its_changes(world, monkeypatch) -> None:
    """main's 00496311 (test_code_session.py), carried: --session from the session's own checkout, its last commit never
    pushed and a change not committed, needs no push; the sync's apply alone moves the VM's checkout, and a checkout
    there it could not bring to the session's commit ends the run before claude resumes."""
    world.session()
    unpushed = _commit(world.demo, "unpushed")

    async def never(self) -> None:
        raise AssertionError("--session's own fetch and fast-forward ran")

    monkeypatch.setattr(handoff.Handoff, "forward", never)
    reads: list[str] = []
    helper_here = handoff.Handoff.helper_here

    async def counted(self, verb, asked):
        reads.append(verb if set(asked) != {"path"} else "the match's")
        return await helper_here(self, verb, asked)

    monkeypatch.setattr(handoff.Handoff, "helper_here", counted)
    ran = _code(world, world.demo, session=ID)
    assert ran.failed is None, ran.failed.sentence
    assert reads.count("the match's") == 1, reads
    assert _git(world.checkout, "symbolic-ref", "--short", "HEAD") == "feat/x"
    assert _git(world.checkout, "rev-parse", "HEAD") == unpushed
    assert (world.checkout / "README").read_text() == "changed\n"
    assert (world.checkout / "docs" / "plan-a.md").read_text() == "a plan\n"
    assert ("carry-repo", "done") in ran.steps
    opened = [each for each in world.editors.started() if each[1:] != ["--version"]]
    (world.checkout / "work").write_text("the VM's own\n")
    later = _commit(world.demo, "later")
    stopped = _code(world, world.demo, session=ID)
    assert stopped.failed is not None and not stopped.failed.refused
    assert stopped.failed.sentence.startswith(
        f"{world.checkout} on delta was not brought to feat/x at {later[:12]}, where session {ID} is here: "
    ), stopped.failed.sentence
    assert ("carry-repo", "done") not in stopped.steps
    assert [each for each in world.editors.started() if each[1:] != ["--version"]] == opened
    assert _git(world.checkout, "rev-parse", "HEAD") == unpushed


def test_a_session_the_sync_carries_leaves_a_detached_head_the_last_sync_made_to_its_apply(world) -> None:
    # Review 356's L1: --session's refusal of a detached HEAD no ref holds is lifted where the sync carries the
    # session, as main's session_read.yml has it, and the apply moves one the last sync left (git_sync_apply's
    # RECORD_DETACHED) to the session's branch.
    world.session()
    _git(world.demo, "switch", "--quiet", "--detach")
    loose = _commit(world.demo, "loose")
    first = _code(world, world.demo)
    assert first.failed is None, first.failed.sentence
    assert _git(world.checkout, "rev-parse", "HEAD") == loose
    assert _git(world.checkout, "branch", "--show-current") == ""
    _git(world.demo, "switch", "--quiet", "feat/x")
    ran = _code(world, world.demo, session=ID)
    assert ran.failed is None, ran.failed.sentence
    assert _git(world.checkout, "symbolic-ref", "--short", "HEAD") == "feat/x"
    assert _git(world.checkout, "rev-parse", "HEAD") == _git(world.demo, "rev-parse", "HEAD")


COMMIT = "c0ffee" * 6 + "abcd"
UNMOVED = [
    ("nothing applied", True, None, "the sync did not move it"),
    ("brought at another commit", True, {"tree": {"brought": True, "head": "f" * 40}}, "the sync did not move it"),
    ("left, and why", True, {"tree": {"brought": False, "why": "its own changes."}}, "its own changes"),
    ("brought at the commit", True, {"tree": {"brought": True, "head": COMMIT}}, ""),
    ("not the session's", False, None, ""),
]


@pytest.mark.parametrize(("carried", "applied", "why"), [row[1:] for row in UNMOVED], ids=[row[0] for row in UNMOVED])
def test_a_carried_session_s_checkout_not_brought_to_its_commit_is_said(tmp_path, carried, applied, why) -> None:
    # Review 356's M1: main's repo_write.yml asserts both the tree brought and its head at the session's commit.
    sync = _Local(_opening({}, tmp_path, session=ID))
    sync.session_carried, sync.applied, sync.folder = carried, applied, "/vm/projects/demo"
    said = sync.unmoved(ID, "feat/x", COMMIT)
    wanted = f"/vm/projects/demo on delta was not brought to feat/x at {COMMIT[:12]}, where session {ID} is here: "
    assert said == (f"{wanted}{why}." if why else ""), said
