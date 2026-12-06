"""`aw code`'s repository sync, its read: lib/claude_vm/engine/repository.py, the helper's verb that runs today's
git_sync_info, and the four settings (card G53; docs/architecture/engine/4-engine.md, §16.4).

test_repo_sync.py's cases that run no git_sync_apply, re-collected from that file by its path and run against the
modules as the helper's script defines them (`PACKED`): they move into this file before K24 deletes it; the apply's
are G54's. The read's own decisions, table by table, in this process: the match by origin, what each refusal and each
"left and said" says, with the helpers run here on repositories of the test's own. Then through `code.window` in this
process against the fake, the VM reached at F30's stand-in machine: this computer's Claude Code directory and the
checkouts, and the VM's home, each in the test's own directory, a stand-in claude beside the VM's, git under
GIT_CONFIG_GLOBAL=/dev/null and GIT_CONFIG_NOSYSTEM=1.
"""

from __future__ import annotations

import ast
import asyncio
import contextlib
import hashlib
import io
import json
import os
import sys
import types
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
from aw_kit import own_start
from aw_machine import SSH_FOLDER
from fleet_fixture import Template
from harness import REPO, load_module
from pki import proxmox_pki
from test_aw_code import Editors
from test_aw_create import FIRST, Made, _making, _ok
from test_aw_fleet_registry_today import _documented
from test_aw_handoff import CLAUDE, ID, MARKER, Ctx, World, _commit, _git

from claude_vm import repo_sync
from claude_vm.cli.started import Source
from claude_vm.engine import code, fleet, handoff, repository
from claude_vm.fleet import hosts, paths, registry
from claude_vm.guest import bundle
from claude_vm.hosts.model import Request
from claude_vm.runs import job as jobs
from claude_vm.runs import rundir
from claude_vm.schema import printer

ROWS = ("repo_sync", "repo_sync_ignored", "repo_sync_max_size", "repo_sync_exclude")
SHARED = "ansible.module_utils.git_sync"


def _packed(verb: str) -> dict[str, types.ModuleType]:
    """Each module the helper's script for verb defines (bundle.script), by its name there, with sys.modules as it
    was after."""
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
    return made


PACKED = _packed(repository.VERB)
INFO, BASIC = PACKED[repository.VERB], PACKED[bundle.BASIC]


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


def _applying(cases: types.ModuleType) -> set[str]:
    """The cases of cases that reach today's git_sync_apply, by the names each test and the helpers it calls use."""
    tree = ast.parse(Path(cases.__file__).read_text())
    functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}

    def used(name: str, seen: set[str]) -> set[str]:
        seen.add(name)
        found = {node.id for node in ast.walk(functions[name]) if isinstance(node, ast.Name)}
        for each in found & set(functions) - seen:
            found |= used(each, seen)
        return found

    return {name for name in functions if name.startswith("test_") and "apply" in used(name, set())}


def _carried() -> types.ModuleType:
    cases = load_module("tests/unit/test_repo_sync.py", "carried_test_repo_sync", register=False)
    cases.info, cases.shared = INFO, PACKED[SHARED]
    cases.run_main, cases.fail_main = _run_main, _fail_main
    return cases


CARRIED = _carried()
APPLYING = _applying(CARRIED)
globals().update({name: case for name, case in vars(CARRIED).items()
                  if name.startswith("test_") and name not in APPLYING})  # fmt: skip


@pytest.fixture(autouse=True)
def _own_git_config(monkeypatch):
    # Never the developer's own, which changes what git says and does: an init.defaultBranch, a hook, an excludesFile.
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


def test_the_carried_cases_run_on_the_modules_the_helper_packs() -> None:
    assert CARRIED.info is INFO and INFO.AnsibleModule is BASIC.AnsibleModule and INFO.git is PACKED[SHARED].git
    assert INFO.__dict__["__name__"] == repository.VERB and repository.VERB in bundle.MODULES
    carried = [name for name in vars(CARRIED) if name.startswith("test_") and name not in APPLYING]
    assert len(carried) == 45 and len(APPLYING) == 44
    assert all(globals()[name] is getattr(CARRIED, name) for name in carried)


# ---------------------------------------------------------------- the settings and what is refused ----


def test_the_four_settings_are_rows_as_the_example_documents_them() -> None:
    assert set(ROWS) <= set(_documented())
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
    """The handoff's two helpers, each today's git_sync_info as the helper packs it, run in this process; each ask
    recorded; the VM's a Stopped where stop is given."""

    def __init__(self, stop: str = "") -> None:
        self.asked: list[tuple[str, dict]] = []
        self.stop = stop
        self.plan: dict = {}

    async def helper_here(self, verb: str, asked: dict) -> dict:
        self.asked.append(("here", dict(asked)))
        return _run_main(INFO.main, asked)

    async def helper_there(self, verb: str, asked: dict, limits: object, written: str = "") -> dict:
        assert limits is handoff.READING and not written
        self.asked.append(("there", dict(asked)))
        if self.stop:
            raise handoff.Stopped(self.stop, refused=False)
        return _run_main(INFO.main, asked)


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


def _read(opening: SimpleNamespace, root: Path, files_dir: str = "") -> list[tuple[str, str, dict]]:
    settled = {"target": str(root / "vm" / "projects" / "demo"), "root": str(root / "vm" / "projects"),
               "files_dir": files_dir or str(root / "vm" / "projects" / ".agent-warehouse")}  # fmt: skip
    opening.sync = repository.Sync(opening)
    asyncio.run(opening.sync.read(settled))
    return opening.heard


def _opening(
    settings: dict, source: Path | None, stop: str = "", word: str = "elsewhere", session: str = ""
) -> SimpleNamespace:
    heard: list[tuple[str, str, dict]] = []
    ctx = SimpleNamespace(emit=lambda kind, machine, text, **data: heard.append((kind, text, data)))
    given = None if source is None else Source(str(source), word)
    asked = code.Asked("delta", "" if session else "demo", "zed", session, source=given)
    return SimpleNamespace(ctx=ctx, machine="delta", settings=settings, asked=asked, key="zed", heard=heard,
                           host=SimpleNamespace(host_flag=""), handoff=_Helpers(stop))  # fmt: skip


def _said(heard: list[tuple[str, str, dict]]) -> str:
    """The one report the read made, its NEXT STEPS line "" under repository."""
    assert [(kind, data) for kind, _, data in heard] == [("report", {}), ("next", {"matter": "repository"})], heard
    assert heard[1][1] == ""
    return heard[0][1]


def test_the_read_says_what_a_sync_would_carry_and_writes_nothing_at_either_end(tmp_path) -> None:
    here, there = _pair(tmp_path)
    (here / "README").write_text("changed\n")
    (here / ".vault_pass").write_text("pw\n")
    before = _tree(tmp_path)
    opening = _opening({}, here)
    said = _said(_read(opening, tmp_path))
    commit = _git(here, "rev-parse", "HEAD")
    assert said == (
        f"Read only, nothing sent: demo on delta would get {here}'s 2 branches and 0 tags, on main at {commit[:8]},"
        " 1 ignored file (notes/plan.md) and 1 change not committed. 13 B of files. Left here: .vault_pass (this"
        " project's own secrets and records, never carried). repo_sync: false turns this off."
    )
    assert _tree(tmp_path) == before
    manifest = f"{tmp_path}/vm/projects/.agent-warehouse/repo-sync/demo/manifest.json"
    assert [where for where, _ in opening.handoff.asked] == ["here", "there", "here", "here"]
    assert opening.handoff.asked[1][1] == {"path": str(there), "manifest": manifest}
    assert opening.handoff.asked[2][1] == {"path": str(here), "select": True, "ignored": True, "exclude": [],
                                           "previous": []}  # fmt: skip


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
    ("a shallow checkout here, read as any", _shallow, {}, ["Read only, nothing sent: demo on delta would get "]),
    ("an operation under way here", _merging, {}, [" Its tree stays as it is there: a merge is under way in {here}."]),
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
     ["Read only, nothing sent: demo on delta would get {here}'s 2 branches and 0 tags, on main at "]),
    ("past repo_sync_max_size", _ahead, {"repo_sync_max_size": "1B"},
     ["would get {here}'s no branch. Its tree stays as it is there: its branches were not sent.",
      " Left here: 2 branches (",
      " of git objects to send, past repo_sync_max_size) and notes/ (1 file, 5 B) (past repo_sync_max_size)."]),
]  # fmt: skip


@pytest.mark.parametrize(("arrange", "settings", "wanted"), [row[1:] for row in LEFT], ids=[row[0] for row in LEFT])
def test_each_refusal_and_each_thing_left_is_said_and_the_run_goes_on(tmp_path, arrange, settings, wanted) -> None:
    here, there = _pair(tmp_path)
    source = arrange(here, there, tmp_path) or here
    said = _said(_read(_opening(settings, source), tmp_path))
    for each in wanted:
        assert each.format(here=source, there=there) in said, said
    if settings.get("repo_sync_ignored") is False:
        assert "ignored file" not in said and "notes/plan.md" not in said


def test_a_folder_that_holds_a_file_never_carried_is_left_whole(tmp_path) -> None:
    here, _ = _pair(tmp_path)
    _files({"notes/keys/server.txt": KEY})(here, None, tmp_path)
    said = _said(_read(_opening({}, here), tmp_path))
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
    assert _read(opening, tmp_path) == []
    assert [where for where, _ in opening.handoff.asked] == (["here", "there"] if checkout else [])


def test_what_the_vm_cannot_read_is_said_and_the_run_goes_on(tmp_path) -> None:
    here, _ = _pair(tmp_path)
    opening = _opening({}, here, stop="The VM could not run its helper: no python3 there.")
    said = _said(_read(opening, tmp_path))
    assert said == (
        f"The VM could not run its helper: no python3 there, so nothing of {here} was carried to demo there"
        " (repo_sync)."
    )


def test_with_session_its_branch_is_handed_to_the_plan_and_the_tree_is_left_to_it(tmp_path) -> None:
    here, _ = _pair(tmp_path)
    (here / "README").write_text("changed\n")
    opening = _opening({}, here, session=ID)
    opening.handoff.plan = {"session": {"branch": "main"}}
    said = _said(_read(opening, tmp_path))
    assert " Its tree stays as it is there: --session brings the checkout to its session's commit." in said
    assert "not committed" not in said and not opening.sync.plan["tree"].get("bring")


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
    assert _said(_read(opening, tmp_path)) == (
        f"The read of {there} on delta answered its {key} as no list of names, so nothing of {here} was carried to"
        " demo there (repo_sync)."
    )


def test_what_the_vm_s_manifest_says_was_carried_is_the_select_read_s_previous(tmp_path) -> None:
    here, there = _pair(tmp_path)
    manifest = tmp_path / "vm" / "projects" / ".agent-warehouse" / "repo-sync" / "demo" / "manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"ignored": {"notes/old.md": {}, "notes/plan.md": {}}}))
    opening = _opening({}, here)
    _said(_read(opening, tmp_path))
    assert opening.handoff.asked[2][1]["previous"] == ["notes/old.md", "notes/plan.md"]
    assert opening.sync.plan["gone"] == ["notes/old.md"]


def test_a_directory_no_sync_could_be_kept_in_is_said_once_the_two_match(tmp_path) -> None:
    here, _ = _pair(tmp_path)
    opening = _opening({}, here)
    said = _said(_read(opening, tmp_path, files_dir="/srv/my files"))
    assert said == repository.directory_said("/srv/my files", "", "demo")
    assert [where for where, _ in opening.handoff.asked] == ["here", "there"]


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
    editors = Editors(root / "editors", extension=True)
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    engine_guard.first_on_path(editors.folder)
    return World(made=made, machine=machine, here=here, there=machine.home / ".claude", demo=demo, bare=bare,
                 commit=commit, checkout=checkout, editors=editors, ours=projects / ".agent-warehouse")  # fmt: skip


# Each carry beside the sessions off, and the sessions': what the run says is the repository's and the window's.
QUIET = ("claude_sessions_sync=false", "claude_memory_sync=false", "claude_instructions_sync=false",
         "claude_settings_sync=false", "claude_plugins_sync=false", "claude_history_sync=false",
         "claude_extensions_sync=false")  # fmt: skip


def _code(world: World, source: Path, *words: str) -> SimpleNamespace:
    """code.window in this process for delta --project demo, started in source (held as aw_kit.own_start holds a
    run's folder), with QUIET and words as its --set: the events it emitted, said whole, and the Failed it ended with,
    or None."""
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
                await code.window(ctx, host, code.Asked("delta", "demo", "zed", "", source=started))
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
    return SimpleNamespace(failed=failed, said=said, steps=steps, nexts=nexts)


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


def test_code_reads_what_a_sync_would_carry_says_it_and_writes_nothing_here_or_on_the_vm(world, asked) -> None:
    before = _tree(world.demo, world.checkout)
    ran = _code(world, world.demo)
    assert ran.failed is None, ran.failed.sentence
    assert (
        f"Read only, nothing sent: demo on delta would get {world.demo}'s 3 branches and 0 tags, on feat/x at"
        f" {world.commit[:8]}, 1 ignored file (docs/plan-a.md) and 1 change not committed."
    ) in ran.said
    assert " Left here: .vault_pass (this project's own secrets and records, never carried)." in ran.said
    assert ran.nexts == [""]
    assert ("read-repo", None) in ran.steps and ("read-repo", "done") in ran.steps
    assert ran.steps.index(("alias", "done")) < ran.steps.index(("read-repo", None))
    assert ran.steps.index(("read-repo", "done")) < ran.steps.index(("editor-here", None))
    assert [verb for verb, _ in asked if verb == repository.VERB] == [repository.VERB] * 4
    assert _tree(world.demo, world.checkout) == before
    assert not (world.ours / repository.SUBDIR).exists()
    assert [each[0] for each in world.editors.started() if each[1:] != ["--version"]], "the window opens"


def test_another_repository_is_its_one_line_and_its_files_are_never_read(world, asked) -> None:
    _git(world.checkout, "remote", "set-url", "origin", "https://github.com/octo/other.git")
    ran = _code(world, world.demo)
    assert ran.failed is None, ran.failed.sentence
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
