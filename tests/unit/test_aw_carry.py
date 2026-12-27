"""`aw code`'s carry beside the sessions: lib/claude_vm/engine/carry.py, and the helper's verbs that run today's
claude_config_info and claude_config_carry (card G18a; docs/architecture/engine/4-engine.md §16.4, §16.10).

test_claude_config.py's 69 cases, moved here when K24 deleted that file, run against the modules as the helper's
script defines them (`PACKED`). test_code_session.py's cases of the carry, carried through `code.window` in this
process against the fake, the VM reached at F30's stand-in machine: this computer's Claude Code directory and
checkouts, and the VM's home, each in the test's own directory, a stand-in claude beside the VM's, git under
GIT_CONFIG_GLOBAL=/dev/null.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import stat
import tempfile
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
from aw_machine import SSH_FOLDER
from fleet_fixture import Template
from harness import _lines
from hypothesis import example, given
from hypothesis import strategies as st
from pki import proxmox_pki
from test_aw_code import Editors
from test_aw_create import FIRST, Made, _making, _ok
from test_aw_handoff import ID, MARKER, OTHER, World, _code, _commit, _done, _git, _packed, _vm_words

from claude_vm import claude_config, sessions
from claude_vm.engine import carry, code, handoff
from claude_vm.fleet import registry
from claude_vm.guest import bundle
from claude_vm.guest.layer2 import claude_settings
from claude_vm.secret import Secret

PLUGINS = """#!/bin/sh
here="$(dirname "$0")"
case "$1 $2 $3" in
  'plugin list --json')
    printf '['
    sep=''
    if [ -f "$here/plugins-installed" ]; then
      while read -r id; do printf '%s{"id":"%s","scope":"user"}' "$sep" "$id"; sep=','; done < "$here/plugins-installed"
    fi
    printf ']\\n' ;;
  'plugin marketplace list')
    if [ -f "$here/markets-added" ]; then echo '[{"name":"octo-plugins"}]'; else echo '[]'; fi ;;
  'plugin install '*) echo "$*" >> "$here/plugin-calls"; echo "$3" >> "$here/plugins-installed" ;;
  'plugin marketplace add') echo "$*" >> "$here/plugin-calls"; : > "$here/markets-added" ;;
  *) echo '2.1.400 (Claude Code)' ;;
esac
"""
TIMEOUT = """#!/bin/sh
shift 3
exec "$@"
"""


PACKED = {verb: _packed(verb) for verb in ("claude_config_info", "claude_config_carry")}


def _run_main(main, args):
    """main run as the helper runs it (basic.py's run): its one document, exit_json's."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), pytest.raises(SystemExit) as ended:
        PACKED[main.__module__][1].run(main, args)
    assert ended.value.code == 0, out.getvalue()
    return json.loads(out.getvalue())


# ------------------------------------------------ test_claude_config.py's cases, on the modules the helper packs ----
core = claude_config
reader, writer = PACKED["claude_config_info"][0], PACKED["claude_config_carry"][0]
run_main = _run_main

HERE = "/Users/me/.claude"
DEST = "/home/dev/.claude"
VM_CHECKOUT = "/home/dev/projects/demo"
VM_FOLDER = "-home-dev-projects-demo"
THERE = [{"path": VM_CHECKOUT, "name": "demo", "origin": "https://github.com/octo/demo.git"}]
HERE_DEMO = [
    {
        "path": "/Users/me/demo",
        "exists": True,
        "git": True,
        "toplevel": "/Users/me/demo",
        "origin": "git@github.com:octo/demo.git",
    }
]
MEMORY = {
    "-Users-me-demo": [
        {"path": "MEMORY.md", "size": 10, "digest": "a"},
        {"path": "notes/feedback.md", "size": 5, "digest": "b"},
    ]
}


# ------------------------------------------------------------------------------------------ the core ---
def test_a_repository_s_notes_go_to_the_memory_folder_of_the_vm_s_checkout_of_it():
    plan = core.claude_memory_plan(MEMORY, HERE_DEMO, THERE, HERE, DEST)
    scope = f"projects/{VM_FOLDER}/memory/"
    assert plan["folders"] == [
        {
            "repository": "octo/demo",
            "here": "-Users-me-demo",
            "there": VM_FOLDER,
            "source": "/Users/me/demo",
            "checkout": VM_CHECKOUT,
        }
    ]
    assert plan["scopes"] == [scope]
    assert plan["files"] == [
        {"source": "projects/-Users-me-demo/memory/MEMORY.md", "target": f"{scope}MEMORY.md"},
        {"source": "projects/-Users-me-demo/memory/notes/feedback.md", "target": f"{scope}notes/feedback.md"},
    ]
    assert core.claude_config_rsync(plan) == [
        "projects/-Users-me-demo/memory/MEMORY.md",
        "projects/-Users-me-demo/memory/notes/feedback.md",
    ]
    assert plan["ambiguous"] == []


def test_the_note_says_where_the_other_machine_s_paths_are_and_is_indexed_once():
    plan = core.claude_memory_plan(MEMORY, HERE_DEMO, THERE, HERE, DEST)
    scope = f"projects/{VM_FOLDER}/memory/"
    (note,) = plan["generated"]
    assert note["target"] == f"{scope}{core.NOTE}"
    assert "`/Users/me/demo` is `/home/dev/projects/demo` here." in note["content"]
    assert f"`{HERE}/projects/-Users-me-demo/memory/` is this folder, `{DEST}/{scope}`." in note["content"]
    assert plan["appended"] == {f"{scope}MEMORY.md": core.NOTE_LINE}
    # Without it, or for a path the note could not set in a code span, none.
    assert core.claude_memory_plan(MEMORY, HERE_DEMO, THERE, HERE, DEST, note=False)["generated"] == []
    odd = [dict(HERE_DEMO[0], path="/Users/me/a`b", toplevel="/Users/me/a`b")]
    plan = core.claude_memory_plan({"-Users-me-a-b": MEMORY["-Users-me-demo"]}, odd, THERE, HERE, DEST)
    assert plan["files"] and plan["generated"] == [] and plan["appended"] == {}


def test_without_a_memory_md_the_note_is_written_and_nothing_is_indexed():
    memory = {"-Users-me-demo": [{"path": "only.md", "size": 1, "digest": "c"}]}
    plan = core.claude_memory_plan(memory, HERE_DEMO, THERE, HERE, DEST)
    assert len(plan["generated"]) == 1 and plan["appended"] == {}


def test_notes_in_two_folders_here_of_one_repository_go_nowhere_and_are_named():
    other = dict(HERE_DEMO[0], path="/Users/me/demo-copy", toplevel="/Users/me/demo-copy")
    memory = dict(MEMORY, **{"-Users-me-demo-copy": [{"path": "MEMORY.md", "size": 1, "digest": "d"}]})
    plan = core.claude_memory_plan(memory, [HERE_DEMO[0], other], THERE, HERE, DEST)
    assert plan["folders"] == [] and plan["files"] == []
    assert plan["ambiguous"] == [{"repository": "octo/demo", "folders": ["-Users-me-demo", "-Users-me-demo-copy"]}]
    # A second checkout here without notes is no rival.
    plan = core.claude_memory_plan(MEMORY, [HERE_DEMO[0], other], THERE, HERE, DEST)
    assert [item["here"] for item in plan["folders"]] == ["-Users-me-demo"]


@pytest.mark.parametrize(
    "origin",
    [
        "https://github.com/someone-else/demo.git",  # another owner's repository of the same name
        "https://github.com/octo/demo-api.git",
        "",
    ],
)
def test_the_notes_of_a_repository_the_vm_has_no_checkout_of_stay_here(origin):
    here = [dict(HERE_DEMO[0], origin=origin)]
    assert core.claude_memory_plan(MEMORY, here, THERE, HERE, DEST)["folders"] == []


def test_a_vm_checkout_names_its_repository_only_by_a_github_origin():
    there = [dict(THERE[0], origin="/srv/git/octo/demo.git")]
    assert core.claude_memory_plan(MEMORY, HERE_DEMO, there, HERE, DEST)["folders"] == []


def test_a_checkout_here_that_is_gone_or_no_git_checkout_is_passed_over():
    for change in ({"exists": False}, {"git": False}, {"toplevel": ""}):
        assert core.claude_memory_plan(MEMORY, [dict(HERE_DEMO[0], **change)], THERE, HERE, DEST)["folders"] == []


def test_a_file_name_the_writer_would_refuse_is_never_planned():
    memory = {"-Users-me-demo": [{"path": "../escape.md"}, {"path": ".hidden"}, {"path": "a/../b"}, {"path": "ok.md"}]}
    plan = core.claude_memory_plan(memory, HERE_DEMO, THERE, HERE, DEST)
    assert [item["target"].rsplit("/", 1)[1] for item in plan["files"]] == ["ok.md"]


def test_the_checkouts_asked_about_are_those_of_the_vm_s_repositories_and_the_sessions():
    repo_paths = {"octo/Demo": ["/Users/me/demo", "/Users/me/old-demo"], "octo/other": ["/Users/me/other"]}
    assert core.claude_config_paths(repo_paths, THERE, ["/Users/me/demo", "/Users/me/demo/.claude/worktrees/x"]) == [
        "/Users/me/demo",
        "/Users/me/old-demo",
        "/Users/me/demo/.claude/worktrees/x",
    ]


# ------------------------------------------------------------------------------------------ the reader ---
def _files_under(root, files):
    for path, data in files.items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def test_memory_folders_are_listed_by_name_size_and_digest_and_no_link_is_followed(tmp_path):
    root = tmp_path / ".claude"
    _files_under(
        root,
        {
            "projects/-Users-me-demo/memory/MEMORY.md": b"index\n",
            "projects/-Users-me-demo/memory/deep/note.md": b"x" * 7,
            "projects/-Users-me-demo/memory/.DS_Store": b"\0",
            "projects/-Users-me-empty/memory/.keep": b"",
            "projects/-Users-me-other/notes.txt": b"no memory folder",
        },
    )
    outside = tmp_path / "outside.md"
    outside.write_text("not a note\n")
    (root / "projects" / "-Users-me-demo" / "memory" / "link.md").symlink_to(outside)
    (root / "projects" / "-Users-me-demo" / "memory" / "folder").symlink_to(tmp_path, target_is_directory=True)
    (root / "projects" / "-Users-me-linked").mkdir()
    (root / "projects" / "-Users-me-linked" / "memory").symlink_to(root / "projects" / "-Users-me-demo" / "memory")
    found, over = reader.memory_folders(str(root))
    # A memory folder that holds nothing Claude Code writes is listed with none, so its copies go too.
    assert over == [] and sorted(found) == ["-Users-me-demo", "-Users-me-empty"] and found["-Users-me-empty"] == []
    assert [(item["path"], item["size"]) for item in found["-Users-me-demo"]] == [("MEMORY.md", 6), ("deep/note.md", 7)]
    assert found["-Users-me-demo"][0]["digest"] == reader.file_digest(
        str(root / "projects" / "-Users-me-demo" / "memory" / "MEMORY.md")
    )


def test_a_name_with_a_control_character_or_too_deep_is_passed_over(tmp_path):
    root = tmp_path / "memory"
    _files_under(root, {"a\nb.md": b"1", "1/2/3/4/5/deep.md": b"2", "1/2/3/4/ok.md": b"3"})
    assert [item["path"] for item in reader.plain_files(str(root))] == ["1/2/3/4/ok.md"]


def test_a_memory_folder_past_its_bound_is_left_whole_and_named(tmp_path, monkeypatch):
    root = tmp_path / ".claude"
    _files_under(root, {f"projects/-Users-me-big/memory/{n}.md": b"x" for n in range(3)})
    _files_under(root, {"projects/-Users-me-demo/memory/MEMORY.md": b"x"})
    monkeypatch.setattr(reader, "MEMORY_FILES", 2)
    found, over = reader.memory_folders(str(root))
    assert sorted(found) == ["-Users-me-demo"] and over == ["-Users-me-big"]


def test_the_reader_returns_names_and_digests_and_nothing_a_note_says(tmp_path, patch_module):
    root = tmp_path / ".claude"
    _files_under(root, {"projects/-Users-me-demo/memory/MEMORY.md": b"SECRET-NOTE-TEXT\n"})
    (tmp_path / ".claude.json").write_text(json.dumps({"githubRepoPaths": {"octo/demo": ["/Users/me/demo"]}}))
    result = run_main(reader.main, {"path": str(root), "memory": True, "repo_paths": True})
    assert not result["changed"] and result["repo_paths"] == {"octo/demo": ["/Users/me/demo"]}
    assert "SECRET-NOTE-TEXT" not in json.dumps(result)
    assert list(result["memory"]) == ["-Users-me-demo"]
    assert run_main(reader.main, {"path": str(root)})["memory"] == {}


# ------------------------------------------------------------------------------------------ the writer ---
SCOPE = f"projects/{VM_FOLDER}/memory/"


def _world(tmp_path, files):
    """A mirror holding ``files`` ({path under this machine's ~/.claude: bytes}), and the paths the writer takes."""
    mirror = tmp_path / "ws" / "mirror"
    _files_under(mirror, files)
    return mirror, tmp_path / "vm" / ".claude", tmp_path / "ws" / "manifest.json"


def _carry(mirror, dest, manifest, files, scopes=(SCOPE,), check=False, **kwargs):
    items = [{"source": source, "target": f"{SCOPE}{source.rsplit('/memory/', 1)[1]}"} for source in files]
    return writer.carry(str(dest), str(mirror), str(manifest), list(scopes), items, check=check, **kwargs)


SOURCES = {"projects/-Users-me-demo/memory/MEMORY.md": b"- [x](x.md)\n", "projects/-Users-me-demo/memory/x.md": b"x\n"}


def test_files_are_written_with_their_modes_and_recorded_and_a_second_run_changes_nothing(tmp_path):
    mirror, dest, manifest = _world(tmp_path, SOURCES)
    result, changed = _carry(mirror, dest, manifest, SOURCES)
    assert changed and result["written"] == [f"{SCOPE}MEMORY.md", f"{SCOPE}x.md"] and result["left"] == []
    note = dest / SCOPE / "x.md"
    assert note.read_bytes() == b"x\n" and stat.S_IMODE(note.stat().st_mode) == 0o600
    assert stat.S_IMODE((dest / SCOPE).stat().st_mode) == 0o700
    recorded = json.loads(manifest.read_text())
    assert recorded["format"] == 1 and sorted(recorded["files"]) == [f"{SCOPE}MEMORY.md", f"{SCOPE}x.md"]
    again, changed = _carry(mirror, dest, manifest, SOURCES)
    assert not changed and again["written"] == [] and again["unchanged"] == 2


def test_a_file_changed_on_the_vm_is_left_and_one_still_as_written_is_replaced(tmp_path):
    mirror, dest, manifest = _world(tmp_path, SOURCES)
    _carry(mirror, dest, manifest, SOURCES)
    (dest / SCOPE / "MEMORY.md").write_text("- [x](x.md)\n- [vm](vm.md)\n")
    _files_under(
        mirror,
        {"projects/-Users-me-demo/memory/MEMORY.md": b"new index\n", "projects/-Users-me-demo/memory/x.md": b"y\n"},
    )
    result, _ = _carry(mirror, dest, manifest, SOURCES)
    assert result["left"] == [f"{SCOPE}MEMORY.md"] and result["written"] == [f"{SCOPE}x.md"]
    assert (dest / SCOPE / "MEMORY.md").read_text() == "- [x](x.md)\n- [vm](vm.md)\n"
    assert (dest / SCOPE / "x.md").read_text() == "y\n"


def test_a_file_the_vm_made_itself_is_never_overwritten(tmp_path):
    mirror, dest, manifest = _world(tmp_path, SOURCES)
    _files_under(dest, {f"{SCOPE}x.md": b"the VM's own\n"})
    result, _ = _carry(mirror, dest, manifest, SOURCES)
    assert result["left"] == [f"{SCOPE}x.md"] and (dest / SCOPE / "x.md").read_text() == "the VM's own\n"


def test_a_file_gone_here_is_removed_there_only_while_it_is_as_written(tmp_path):
    mirror, dest, manifest = _world(tmp_path, SOURCES)
    _carry(mirror, dest, manifest, SOURCES)
    (dest / SCOPE / "MEMORY.md").write_text("changed on the VM\n")
    result, changed = _carry(mirror, dest, manifest, {})
    assert changed and result["removed"] == [f"{SCOPE}x.md"] and not (dest / SCOPE / "x.md").exists()
    assert (dest / SCOPE / "MEMORY.md").read_text() == "changed on the VM\n"
    assert json.loads(manifest.read_text())["files"] == {}


def test_a_scope_not_managed_this_run_keeps_its_files_and_records(tmp_path):
    mirror, dest, manifest = _world(tmp_path, SOURCES)
    _carry(mirror, dest, manifest, SOURCES)
    result, changed = _carry(mirror, dest, manifest, {}, scopes=(), prune=False)
    assert not changed and result["removed"] == [] and (dest / SCOPE / "x.md").exists()
    assert len(json.loads(manifest.read_text())["files"]) == 2


def test_the_note_is_written_and_memory_md_gets_its_line_once(tmp_path):
    mirror, dest, manifest = _world(tmp_path, SOURCES)
    generated = [{"target": f"{SCOPE}{core.NOTE}", "content": "the note\n"}]
    appended = {f"{SCOPE}MEMORY.md": core.NOTE_LINE}
    _carry(mirror, dest, manifest, SOURCES, generated=generated, appended=appended)
    assert (dest / SCOPE / core.NOTE).read_text() == "the note\n"
    assert (dest / SCOPE / "MEMORY.md").read_text() == f"- [x](x.md)\n{core.NOTE_LINE}\n"
    again, changed = _carry(mirror, dest, manifest, SOURCES, generated=generated, appended=appended)
    assert not changed and again["unchanged"] == 3
    # An index that ends without a newline, or holds the line already, gets it once.
    assert writer._with_line(b"a", "b") == b"a\nb\n" and writer._with_line(b"a\nb\n", "b") == b"a\nb\n"


# A target's path: a scope of the writer's or of another form, then parts plain or not - . and .., a hidden name, an
# empty one, a line break, an absolute path - and a link put on the way or in the file's place, or none.
_TARGET_PART = st.one_of(
    st.sampled_from(["x.md", "sub", "..", ".", "", ".hidden", "a\nb", "/etc/passwd", "settings.json", "synced"]),
    st.text(max_size=6),
)
_SCOPE = st.sampled_from(
    [SCOPE, "projects/../memory/", "projects/-x/notes/", "", "/", "settings.json", "skills/", "CLAUDE.md"]
)
CONTROL = {chr(code) for code in (*range(32), 127)}
_LINK = st.sampled_from([None, "projects", f"projects/{VM_FOLDER}", SCOPE.rstrip("/"), f"{SCOPE}x.md"])


# Targets outside the memory's scope or no plain path, and scopes of another form: never written, as they were not.
REFUSED_TARGETS = (
    "projects/-home-dev-projects-demo/memory/../../../settings.json",
    "projects/-home-dev-projects-demo/memory/.hidden",
    "/etc/passwd",
    "projects/-home-dev-projects-demo/memory/",
    "projects/-home-dev-projects-demo/memory/a\nb",
    "CLAUDE.md",
)
OTHER_SCOPES = ("projects/../memory/", "projects/-x/notes/", "", "/", "settings.json")


@given(scope=_SCOPE, at=st.one_of(st.none(), _SCOPE), parts=st.lists(_TARGET_PART, max_size=4), link=_LINK)
@example(scope=SCOPE, at=None, parts=["..", "..", "..", "settings.json"], link=None)
@example(scope=SCOPE, at=None, parts=[".hidden"], link=None)
@example(scope=SCOPE, at=None, parts=["x.md"], link=f"projects/{VM_FOLDER}")
@example(scope=SCOPE, at="", parts=["projects/-home-dev-projects-demo/memory/../../../settings.json"], link=None)
@example(scope=SCOPE, at="", parts=["projects/-home-dev-projects-demo/memory/.hidden"], link=None)
@example(scope=SCOPE, at="", parts=["/etc/passwd"], link=None)
@example(scope=SCOPE, at="", parts=["projects/-home-dev-projects-demo/memory/"], link=None)
@example(scope=SCOPE, at="", parts=["projects/-home-dev-projects-demo/memory/a\nb"], link=None)
@example(scope=SCOPE, at="", parts=["CLAUDE.md"], link=None)
@example(scope="projects/../memory/", at=None, parts=["x.md"], link=None)
@example(scope="projects/-x/notes/", at=None, parts=["x.md"], link=None)
@example(scope="", at=None, parts=["x.md"], link=None)
@example(scope="/", at=None, parts=["x.md"], link=None)
@example(scope="settings.json", at=None, parts=["x.md"], link=None)
def test_the_writer_writes_only_inside_its_scope_and_never_through_a_link(scope, at, parts, link) -> None:
    """Whatever target and scope it is handed, the writer writes only a plain path under a scope of its own forms,
    inside the VM's folder, through no link and into none: nothing outside is made or changed. A plain name under the
    memory's scope, with no link, is written. The target is under the scope given where at is None."""
    at = scope if at is None else at
    target = at + "/".join(parts)
    with tempfile.TemporaryDirectory() as folder:
        mirror, dest, manifest = _world(Path(folder), SOURCES)
        elsewhere = Path(folder) / "elsewhere"
        elsewhere.mkdir()
        if link is not None:
            (dest / link).parent.mkdir(parents=True, exist_ok=True)
            (dest / link).symlink_to(elsewhere / Path(link).name, target_is_directory=not link.endswith(".md"))
            if not link.endswith(".md"):
                (elsewhere / Path(link).name).mkdir()
        before = sorted(elsewhere.rglob("*"))
        items = [{"source": "projects/-Users-me-demo/memory/x.md", "target": target}]
        result, _ = writer.carry(str(dest), str(mirror), str(manifest), [scope], items)
        assert sorted(elsewhere.rglob("*")) == before, target
        for written in result["written"]:
            path = os.path.realpath(dest / written)
            assert path.startswith(os.path.realpath(dest) + os.sep) and written.startswith(scope), written
            unplain = [part for part in written.split("/") if part.startswith(".") or any(c in CONTROL for c in part)]
            assert not unplain, written
        made = [path for path in dest.rglob("*") if path.is_file() and not path.is_symlink()]
        assert sorted(str(path.relative_to(dest)) for path in made) == sorted(result["written"]), target
        if (scope, at, link) == (SCOPE, SCOPE, None) and parts in (["x.md"], ["sub", "x.md"], ["x.md", "x.md"]):
            assert result["written"] == [target]
        if scope in OTHER_SCOPES:
            assert result["written"] == [], (scope, target)
        if (scope, link) == (SCOPE, None) and target in REFUSED_TARGETS:
            assert result["written"] == [] and not dest.exists(), target


def test_a_link_on_the_way_or_in_a_file_s_place_is_never_followed(tmp_path):
    mirror, dest, manifest = _world(tmp_path, SOURCES)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (dest / "projects").mkdir(parents=True)
    (dest / "projects" / VM_FOLDER).symlink_to(elsewhere, target_is_directory=True)
    result, _ = _carry(mirror, dest, manifest, SOURCES)
    assert sorted(result["left"]) == [f"{SCOPE}MEMORY.md", f"{SCOPE}x.md"] and list(elsewhere.iterdir()) == []
    (dest / "projects" / VM_FOLDER).unlink()
    (dest / SCOPE).mkdir(parents=True)
    (dest / SCOPE / "x.md").symlink_to(elsewhere / "target.md")
    result, _ = _carry(mirror, dest, manifest, SOURCES)
    assert result["left"] == [f"{SCOPE}x.md"] and not (elsewhere / "target.md").exists()


def test_a_source_rsync_did_not_bring_is_named_and_written_nowhere(tmp_path):
    mirror, dest, manifest = _world(tmp_path, {"projects/-Users-me-demo/memory/x.md": b"x\n"})
    result, _ = _carry(mirror, dest, manifest, SOURCES)
    assert result["unreadable"] == [f"{SCOPE}MEMORY.md"] and result["written"] == [f"{SCOPE}x.md"]


def test_check_mode_writes_nothing(tmp_path):
    mirror, dest, manifest = _world(tmp_path, SOURCES)
    result, changed = _carry(mirror, dest, manifest, SOURCES, check=True)
    assert changed and len(result["written"]) == 2 and not dest.exists() and not manifest.exists()
    assert sorted(path.name for path in (mirror / "projects" / "-Users-me-demo" / "memory").iterdir()) == [
        "MEMORY.md",
        "x.md",
    ]


def test_what_left_the_plan_leaves_the_mirror(tmp_path):
    mirror, dest, manifest = _world(tmp_path, SOURCES)
    _carry(mirror, dest, manifest, {"projects/-Users-me-demo/memory/x.md": b""})
    assert [path.name for path in (mirror / "projects" / "-Users-me-demo" / "memory").iterdir()] == ["x.md"]


def test_the_writer_returns_paths_and_nothing_a_file_holds(tmp_path, patch_module):
    mirror, dest, manifest = _world(tmp_path, {"projects/-Users-me-demo/memory/x.md": b"SECRET-NOTE-TEXT\n"})
    args = {
        "dest": str(dest),
        "mirror": str(mirror),
        "manifest": str(manifest),
        "scopes": [SCOPE],
        "files": [{"source": "projects/-Users-me-demo/memory/x.md", "target": f"{SCOPE}x.md"}],
    }
    result = run_main(writer.main, args)
    assert result["changed"] and result["written"] == [f"{SCOPE}x.md"]
    assert "SECRET-NOTE-TEXT" not in json.dumps(result)
    assert os.path.exists(dest / SCOPE / "x.md")


# ------------------------------------------------------------------------------------- what review found ---
def test_a_write_that_fails_is_named_left_unrecorded_and_the_rest_goes_on(tmp_path):
    mirror, dest, manifest = _world(tmp_path, SOURCES)
    (dest / "projects").mkdir(parents=True)
    # A file where one memory folder's parent goes: every write under it fails; the other folder's and the run do not.
    (dest / "projects" / VM_FOLDER).write_text("in the way\n")
    other = "projects/-home-dev-projects-other/memory/"
    items = [{"source": source, "target": f"{SCOPE}{source.rsplit('/memory/', 1)[1]}"} for source in SOURCES]
    items.append({"source": "projects/-Users-me-demo/memory/x.md", "target": f"{other}x.md"})
    result, changed = writer.carry(str(dest), str(mirror), str(manifest), [SCOPE, other], items)
    assert sorted(result["not_written"]) == [f"{SCOPE}MEMORY.md", f"{SCOPE}x.md"]
    assert result["written"] == [f"{other}x.md"]
    assert list(json.loads(manifest.read_text())["files"]) == [f"{other}x.md"]


def test_a_file_planned_that_rsync_did_not_bring_is_never_removed_there(tmp_path):
    mirror, dest, manifest = _world(tmp_path, SOURCES)
    _carry(mirror, dest, manifest, SOURCES)
    for path in (mirror / "projects" / "-Users-me-demo" / "memory").iterdir():
        path.unlink()
    result, _ = _carry(mirror, dest, manifest, SOURCES, prune=False)
    assert sorted(result["unreadable"]) == [f"{SCOPE}MEMORY.md", f"{SCOPE}x.md"] and result["removed"] == []
    assert (dest / SCOPE / "x.md").exists() and len(json.loads(manifest.read_text())["files"]) == 2


def test_a_mirror_or_manifest_folder_that_is_a_link_is_refused_whole(tmp_path):
    mirror, dest, manifest = _world(tmp_path, SOURCES)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "keep.txt").write_text("not the mirror's\n")
    os.rename(mirror, tmp_path / "real-mirror")
    mirror.symlink_to(elsewhere, target_is_directory=True)
    result, changed = _carry(mirror, dest, manifest, SOURCES)
    assert result["refused"] and not changed and (elsewhere / "keep.txt").exists() and not dest.exists()


def test_an_emptied_memory_folder_removes_its_copies_and_writes_no_note(tmp_path):
    root = tmp_path / ".claude"
    (root / "projects" / "-Users-me-demo" / "memory").mkdir(parents=True)
    found, _ = reader.memory_folders(str(root))
    assert found == {"-Users-me-demo": []}
    plan = core.claude_memory_plan(found, HERE_DEMO, THERE, HERE, DEST)
    assert plan["scopes"] == [SCOPE] and plan["files"] == [] and plan["generated"] == []
    # Beside a second checkout here whose folder holds notes, the emptied one is no rival.
    other = dict(HERE_DEMO[0], path="/Users/me/demo-copy", toplevel="/Users/me/demo-copy")
    plan = core.claude_memory_plan(
        dict(found, **{"-Users-me-demo-copy": MEMORY["-Users-me-demo"]}), [HERE_DEMO[0], other], THERE, HERE, DEST
    )
    assert [item["here"] for item in plan["folders"]] == ["-Users-me-demo-copy"]


# ------------------------------------------------------------------------------ instructions and settings ---
SETTINGS_HERE = {
    "model": "claude-opus-5-5",
    "effortLevel": "xhigh",
    "theme": "dark",
    "permissions": {"allow": ["Bash(just test:*)"], "defaultMode": "auto", "additionalDirectories": ["/Users/me/x"]},
    "autoMode": {"allow": ["$defaults"], "environment": ["- trusted repo: octo/demo"]},
    "env": {"ANTHROPIC_API_KEY": "SECRET-KEY-VALUE"},
    "hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "~/.claude/tools/x.sh"}]}]},
    "apiKeyHelper": "~/bin/key",
    "statusLine": {"type": "command", "command": "jq ."},
    "somethingNew": 1,
}


def test_a_setting_never_carried_is_refused_by_name_and_one_that_runs_a_program_is_not():
    assert core.claude_settings_refused(["env", "permissions", "statusLine", "hooks", "a b", "apiKeyHelper"]) == [
        "a b",
        "apiKeyHelper",
        "env",
        "permissions",
    ]
    asked = core.claude_settings_asked(["statusLine", "env"])
    assert asked["keys"][-1] == "statusLine" and "env" not in asked["keys"]
    assert asked["parts"] == {
        "permissions": ["allow", "ask", "deny", "defaultMode"],
        "autoMode": ["allow", "soft_deny"],
    }


def test_the_settings_carried_are_the_list_s_and_the_rest_is_said_by_why():
    found = reader.settings_from(SETTINGS_HERE, core.claude_settings_asked())
    plan = core.claude_settings_plan(found, managed=["autoUpdatesChannel", "env", "theme"])
    assert plan["values"] == {
        "model": "claude-opus-5-5",
        "effortLevel": "xhigh",
        "permissions.allow": ["Bash(just test:*)"],
        "permissions.defaultMode": "auto",
        "autoMode.allow": ["$defaults"],
    }
    assert "theme" not in plan["items"] and "permissions.deny" in plan["items"]
    assert plan["left"] == {
        "role": ["theme"],
        "program": ["hooks", "statusLine"],
        "never": ["apiKeyHelper", "autoMode.environment", "env", "permissions.additionalDirectories"],
        "other": ["somethingNew"],
    }
    # claude_settings_sync_keys carries a program's setting; the role's own key is still the role's.
    plan = core.claude_settings_plan(
        reader.settings_from(SETTINGS_HERE, core.claude_settings_asked(["statusLine"])),
        managed=["permissions"],
        extra=["statusLine"],
    )
    assert plan["values"]["statusLine"] == {"type": "command", "command": "jq ."}
    assert not any(item.startswith("permissions.") for item in plan["values"])
    assert "permissions" in plan["left"]["role"]


def test_the_reader_returns_a_value_only_where_it_was_asked_for(tmp_path, patch_module):
    root = tmp_path / ".claude"
    root.mkdir()
    (root / "settings.json").write_text(json.dumps(SETTINGS_HERE))
    result = run_main(reader.main, {"path": str(root), "settings": core.claude_settings_asked()})
    assert "SECRET-KEY-VALUE" not in json.dumps(result) and "~/bin/key" not in json.dumps(result)
    assert result["settings"]["values"]["model"] == "claude-opus-5-5"
    assert "env" in result["settings"]["present"]
    # A file that is no JSON object, or a link, is said so, and nothing of it is read.
    (root / "settings.json").write_text("[1, 2]")
    assert run_main(reader.main, {"path": str(root), "settings": core.claude_settings_asked()})["settings"] == {
        "present": [],
        "values": {},
        "parts_left": [],
        "unreadable": True,
    }
    (root / "settings.json").unlink()
    (root / "settings.json").symlink_to(tmp_path / "elsewhere.json")
    assert reader.settings(str(root), core.claude_settings_asked())["unreadable"] is True


def test_the_global_instructions_and_rules_are_listed_with_the_imports_named(tmp_path):
    root = tmp_path / ".claude"
    _files_under(
        root,
        {
            "CLAUDE.md": b"Be brief. See @~/notes/style.md and @notes/x.md, not `@code`.\n",
            "rules/python.md": b"x",
            "rules/.hidden": b"y",
        },
    )
    found, imports, over = reader.instructions(str(root))
    assert [item["path"] for item in found] == ["CLAUDE.md", "rules/python.md"] and not over
    assert imports == ["~/notes/style.md", "notes/x.md"]
    plan = core.claude_config_plan(
        {"instructions": found, "imports": imports}, [], THERE, HERE, DEST, {"instructions": True}
    )
    assert plan["files"] == [
        {"source": "CLAUDE.md", "target": "CLAUDE.md"},
        {"source": "rules/python.md", "target": "rules/python.md"},
    ]
    assert plan["scopes"] == ["CLAUDE.md", "rules/"]
    # claude_code_global_instructions makes CLAUDE.md the role's: never carried, never removed.
    owned = core.claude_config_plan(
        {"instructions": found}, [], THERE, HERE, DEST, {"instructions": True, "instructions_owned": True}
    )
    assert owned["files"] == [{"source": "rules/python.md", "target": "rules/python.md"}]
    assert owned["scopes"] == ["rules/"] and owned["instructions"]["owned"]


def test_the_writer_writes_claude_md_and_rules_and_no_other_file_at_the_top(tmp_path):
    files = {"CLAUDE.md": b"Be brief.\n", "rules/a.md": b"a\n", "settings.json": b"{}"}
    mirror, dest, manifest = _world(tmp_path, files)
    items = [{"source": path, "target": path} for path in ("CLAUDE.md", "rules/a.md", "settings.json")]
    result, _ = writer.carry(str(dest), str(mirror), str(manifest), ["CLAUDE.md", "rules/", "settings.json"], items)
    assert result["written"] == ["CLAUDE.md", "rules/a.md"] and not (dest / "settings.json").exists()


def test_a_settings_file_here_that_cannot_be_read_changes_nothing_there():
    plan = core.claude_settings_plan({"unreadable": True}, extra=["hooks"])
    assert plan["items"] == [] and plan["values"] == {} and plan["unreadable"]


def test_a_program_s_setting_is_an_item_only_while_named_and_the_role_s_keys_go_to_the_writer():
    found = reader.settings_from(SETTINGS_HERE, core.claude_settings_asked())
    plan = core.claude_settings_plan(found, managed=["env"])
    assert not {"hooks", "statusLine"} & set(plan["items"]) and plan["managed"] == ["env"]
    # Named, it is carried; the role's own key never an item.
    plan = core.claude_settings_plan(found, managed=["hooks"], extra=["statusLine"])
    assert "hooks" not in plan["items"] and plan["items"].count("statusLine") == 1


def test_a_setting_taken_out_of_the_list_goes_from_the_vm_while_as_carried_whatever_it_is(tmp_path):
    dest = tmp_path / ".claude"
    dest.mkdir()
    _, copies, _ = writer.carry_settings(
        str(dest),
        {"values": {"spinnerTipsEnabled": False, "model": "opus"}, "items": ["spinnerTipsEnabled", "model"]},
        {},
        False,
    )
    # No longer named: not one of this run's items, so it goes, as carried; model, still one, stays.
    result, copies, changed = writer.carry_settings(
        str(dest), {"values": {"model": "opus"}, "items": ["model"], "managed": []}, copies, False
    )
    assert changed and result["removed"] == ["spinnerTipsEnabled"] and list(copies) == ["model"]
    assert json.loads((dest / "settings.json").read_text()) == {"model": "opus"}


def test_a_setting_the_role_now_writes_loses_its_record_and_keeps_its_value(tmp_path):
    dest = tmp_path / ".claude"
    dest.mkdir()
    _, copies, _ = _settings(dest, {"model": "opus", "permissions.allow": ["Bash(ls)"]})
    # claude_code_settings names model and permissions now: the role's, never removed by the carry.
    result, copies, _ = writer.carry_settings(
        str(dest), {"values": {}, "items": [], "managed": ["model", "permissions"]}, copies, False
    )
    assert result["removed"] == [] and copies == {}
    assert json.loads((dest / "settings.json").read_text()) == {"model": "opus", "permissions": {"allow": ["Bash(ls)"]}}


def test_nothing_carried_is_removed_while_this_machine_s_settings_could_not_be_read(tmp_path):
    dest = tmp_path / ".claude"
    dest.mkdir()
    _, copies, _ = _settings(dest, {"model": "opus"})
    plan = core.claude_settings_plan({"unreadable": True})
    result, kept, changed = writer.carry_settings(str(dest), plan, copies, False)
    assert not changed and result["removed"] == [] and kept == copies
    assert json.loads((dest / "settings.json").read_text()) == {"model": "opus"}


def _settings(dest, values, items=None, recorded=None, check=False):
    items = list(values) if items is None else items
    return writer.carry_settings(str(dest), {"values": values, "items": items}, recorded or {}, check)


def test_settings_are_set_key_by_key_and_every_other_key_of_the_file_is_kept(tmp_path):
    dest = tmp_path / ".claude"
    dest.mkdir()
    (dest / "settings.json").write_text(json.dumps({"autoUpdatesChannel": "stable", "permissions": {"ask": ["x"]}}))
    result, copies, changed = _settings(dest, {"model": "opus", "permissions.allow": ["Bash(ls)"]})
    assert changed and result["written"] == ["model", "permissions.allow"]
    text = (dest / "settings.json").read_text()
    assert json.loads(text) == {
        "autoUpdatesChannel": "stable",
        "permissions": {"ask": ["x"], "allow": ["Bash(ls)"]},
        "model": "opus",
    }
    assert text.startswith('{\n  "autoUpdatesChannel"') and text.endswith("}\n")
    assert stat.S_IMODE((dest / "settings.json").stat().st_mode) == 0o600
    values = {"model": "opus", "permissions.allow": ["Bash(ls)"]}
    again, copies_again, changed = _settings(dest, values, recorded=copies)
    assert not changed and again["written"] == [] and copies_again == copies


def test_a_setting_changed_on_the_vm_is_left_and_one_gone_here_is_removed_while_as_carried(tmp_path):
    dest = tmp_path / ".claude"
    dest.mkdir()
    _, copies, _ = _settings(dest, {"model": "opus", "theme": "dark", "permissions.allow": ["a"]})
    data = json.loads((dest / "settings.json").read_text())
    data["model"] = "sonnet"  # /model on the VM
    (dest / "settings.json").write_text(json.dumps(data))
    items = ["model", "theme", "permissions.allow"]
    result, copies, _ = _settings(dest, {"model": "fable"}, items=items, recorded=copies)
    assert result["left"] == ["model"] and sorted(result["removed"]) == ["permissions.allow", "theme"]
    assert json.loads((dest / "settings.json").read_text()) == {"model": "sonnet"}
    # The one left keeps its record: were the VM's value to come back to what was carried, it is carried again.
    assert list(copies) == ["model"]


def test_a_program_s_setting_taken_out_of_the_list_is_removed_while_as_carried_and_left_once_changed(tmp_path):
    dest = tmp_path / ".claude"
    dest.mkdir()
    hook = {"Stop": [{"hooks": [{"type": "command", "command": "say done"}]}]}
    _, copies, _ = _settings(dest, {"hooks": hook, "statusLine": {"type": "command", "command": "jq ."}})
    data = json.loads((dest / "settings.json").read_text())
    data["statusLine"] = {"type": "command", "command": "made on the VM"}
    (dest / "settings.json").write_text(json.dumps(data))
    result, copies, _ = _settings(dest, {}, items=["hooks", "statusLine"], recorded=copies)
    assert result["removed"] == ["hooks"] and result["left"] == []
    assert json.loads((dest / "settings.json").read_text()) == {"statusLine": data["statusLine"]}


def test_the_settings_are_written_as_the_role_writes_them_so_its_next_configure_changes_nothing(tmp_path):
    dest = tmp_path / ".claude"
    dest.mkdir()
    (dest / "settings.json").write_text(json.dumps({"theme": "dark", "attribution": {"pr": "made with \u2728"}}))
    _settings(dest, {"model": "opus", "modelSettings": {"z": 1, "a": "\u00e9"}})
    text = (dest / "settings.json").read_text()
    data = json.loads(text)
    # to_nice_json(indent=2): sorted keys, ASCII escapes, ", " and ": ", then the role's newline.
    assert text == json.dumps(data, indent=2, sort_keys=True, separators=(",", ": "), ensure_ascii=True) + "\n"
    assert text.isascii() and data["attribution"]["pr"] == "made with \u2728"


def test_a_lone_surrogate_in_a_value_or_a_prompt_is_carried_never_the_module_s_end(tmp_path):
    dest = tmp_path / ".claude"
    dest.mkdir()
    lone = json.loads('"split \\ud83d emoji"')
    result, _, changed = _settings(dest, {"model": lone})
    assert changed and result["written"] == ["model"]
    assert json.loads((dest / "settings.json").read_text())["model"] == lone
    line = dict(_line(SID, 1, lone), project=VM_CHECKOUT)
    assert writer.carry_history(str(dest), [line], False) == 1
    assert json.loads((dest / "history.jsonl").read_text())["display"] == lone


def test_a_settings_file_that_is_no_object_or_a_link_is_left_whole(tmp_path):
    dest = tmp_path / ".claude"
    dest.mkdir()
    (dest / "settings.json").write_text("[]")
    result, _, changed = _settings(dest, {"model": "opus"})
    assert result["unreadable"] and not changed and (dest / "settings.json").read_text() == "[]"
    (dest / "settings.json").unlink()
    (dest / "settings.json").symlink_to(tmp_path / "target.json")
    result, _, _ = _settings(dest, {"model": "opus"})
    assert result["unreadable"] and not (tmp_path / "target.json").exists()


def test_the_settings_record_is_kept_beside_the_files_in_the_manifest(tmp_path):
    mirror, dest, manifest = _world(tmp_path, SOURCES)
    settings = {"values": {"model": "opus"}, "items": ["model"]}
    result, changed = _carry(mirror, dest, manifest, SOURCES, settings=settings)
    assert changed and result["settings"]["written"] == ["model"]
    recorded = json.loads(manifest.read_text())
    assert list(recorded["settings"]) == ["model"] and len(recorded["files"]) == 2
    again, changed = _carry(mirror, dest, manifest, SOURCES, settings=settings)
    assert not changed and again["settings"]["written"] == []


def test_check_mode_sets_no_setting(tmp_path):
    dest = tmp_path / ".claude"
    result, _, changed = _settings(dest, {"model": "opus"}, check=True)
    assert changed and result["written"] == ["model"] and not dest.exists()


# ------------------------------------------------------------------------------------------- plugins ---
PLUGINS_HERE = {
    "enabled": ["lsp@octo-plugins", "pyright-lsp@claude-plugins-official", "own@local-market"],
    "marketplaces": {
        "octo-plugins": "octo/plugins",
        "claude-plugins-official": "anthropics/claude-plugins-official",
        "local-market": "",
    },
}


def test_the_plugins_missing_on_the_vm_are_installed_with_the_marketplaces_they_need():
    there = {
        "readable": True,
        "installed": ["pyright-lsp@claude-plugins-official"],
        "marketplaces": ["claude-plugins-official"],
    }
    plan = core.claude_plugins_plan(PLUGINS_HERE, there)
    assert plan == {
        "install": ["lsp@octo-plugins"],
        "marketplaces": ["octo/plugins"],
        "left": ["own@local-market"],
        "unread": False,
    }
    # A VM whose Claude Code did not answer installs nothing; one that has them all, nothing either.
    assert core.claude_plugins_plan(PLUGINS_HERE, {"readable": False})["unread"] is True
    assert core.claude_plugins_plan({"enabled": []}, {})["unread"] is False


@pytest.mark.parametrize("plugin", ["-x@m", "a@-m", "a", "a@b c", "a@b\n"])
def test_an_id_that_could_read_as_an_option_or_is_no_plugin_s_is_left(plugin):
    plan = core.claude_plugins_plan({"enabled": [plugin], "marketplaces": {}}, {"readable": True})
    assert plan["install"] == [] and plan["left"] == [plugin]


def test_the_plugins_enabled_here_for_the_user_are_read_from_claude_code_s_files(tmp_path):
    root = tmp_path / ".claude"
    (root / "plugins").mkdir(parents=True)
    installed = {
        "version": 2,
        "plugins": {
            "lsp@octo-plugins": [{"scope": "user", "installPath": "/x"}],
            "off@octo-plugins": [{"scope": "user"}],
            "project@octo-plugins": [{"scope": "project", "projectPath": "/Users/me/demo"}],
        },
    }
    (root / "plugins" / "installed_plugins.json").write_text(json.dumps(installed))
    (root / "plugins" / "known_marketplaces.json").write_text(
        json.dumps(
            {
                "octo-plugins": {"source": {"source": "github", "repo": "octo/plugins"}},
                "local": {"source": {"source": "directory", "path": "/Users/me/m"}},
            }
        )
    )
    (root / "settings.json").write_text(
        json.dumps(
            {"enabledPlugins": {"lsp@octo-plugins": True, "off@octo-plugins": False, "project@octo-plugins": True}}
        )
    )
    assert reader.plugins_here(str(root)) == {
        "enabled": ["lsp@octo-plugins"],
        "marketplaces": {"octo-plugins": "octo/plugins", "local": ""},
    }


def test_the_vm_s_claude_code_is_asked_what_it_has_and_one_that_does_not_answer_is_unread(tmp_path):
    claude = tmp_path / "claude"
    claude.write_text(
        "#!/bin/sh\n"
        'case "$2 $3" in\n'
        '  "list --json") echo \'[{"id":"lsp@octo-plugins","scope":"user"},{"id":"p@x","scope":"project"}]\' ;;\n'
        '  "marketplace list") echo \'[{"name":"octo-plugins","source":"github","repo":"octo/plugins"}]\' ;;\n'
        "esac\n"
    )
    claude.chmod(0o755)
    found = reader.plugins_there([str(tmp_path / "missing"), str(claude)])
    assert found == {
        "readable": True,
        "claude": str(claude),
        "installed": ["lsp@octo-plugins"],
        "marketplaces": ["octo-plugins"],
    }
    claude.write_text("#!/bin/sh\necho 'not json'\n")
    assert reader.plugins_there([str(claude)])["readable"] is False
    assert reader.plugins_there([str(tmp_path / "missing")]) == {
        "readable": False,
        "claude": "",
        "installed": [],
        "marketplaces": [],
    }


# --------------------------------------------------------------------------------------- the history ---
SID = "0a608ad8-1b2c-4d3e-8f90-123456789abc"
OTHER_SID = "bc0e637b-2c3d-4e4f-9a01-23456789abcd"


def _line(sid, when, text="run the tests"):
    return {"display": text, "pastedContents": {}, "timestamp": when, "project": "/Users/me/demo", "sessionId": sid}


def test_the_history_of_the_sessions_copied_is_appended_with_the_vm_s_checkout_in_time_order():
    lines = [_line(SID, 20), _line(OTHER_SID, 5), _line(SID, 3)]
    plan = core.claude_history_plan(lines, {SID: VM_CHECKOUT})
    assert plan == [dict(_line(SID, 3), project=VM_CHECKOUT), dict(_line(SID, 20), project=VM_CHECKOUT)]


def test_the_reader_takes_the_lines_of_the_sessions_asked_for_within_its_bound(tmp_path, monkeypatch):
    root = tmp_path / ".claude"
    root.mkdir()
    text = "".join(json.dumps(line) + "\n" for line in (_line(SID, 1), _line(OTHER_SID, 2), _line(SID, 3)))
    (root / "history.jsonl").write_text(text + '{"sessionId":"' + SID + '","timestamp":4')
    lines, over = reader.history(str(root), [SID])
    assert [line["timestamp"] for line in lines] == [1, 3] and not over
    monkeypatch.setattr(reader, "HISTORY_BYTES", len(json.dumps(_line(SID, 1))) + 1)
    lines, over = reader.history(str(root), [SID])
    assert [line["timestamp"] for line in lines] == [1] and over
    assert reader.history(str(root), []) == ([], False)


def test_the_writer_appends_each_line_once_and_never_through_a_link(tmp_path):
    dest = tmp_path / ".claude"
    lines = [dict(_line(SID, 1), project=VM_CHECKOUT), dict(_line(SID, 2), project=VM_CHECKOUT)]
    assert writer.carry_history(str(dest), lines, False) == 2
    assert stat.S_IMODE((dest / "history.jsonl").stat().st_mode) == 0o600
    with (dest / "history.jsonl").open("a") as handle:
        handle.write(json.dumps(_line(SID, 9, "typed on the VM")) + "\n")
    assert writer.carry_history(str(dest), lines + [dict(_line(SID, 3), project=VM_CHECKOUT)], False) == 1
    held = [json.loads(line) for line in (dest / "history.jsonl").read_text().splitlines()]
    assert [line["timestamp"] for line in held] == [1, 2, 9, 3]
    assert writer.carry_history(str(dest), lines, True) == 0
    (dest / "history.jsonl").unlink()
    (dest / "history.jsonl").symlink_to(tmp_path / "elsewhere")
    assert writer.carry_history(str(dest), lines, False) == 0 and not (tmp_path / "elsewhere").exists()


# ------------------------------------------------------------------------------------ the extensions ---
def test_the_extensions_are_listed_but_the_account_s_synced_skills_and_never_through_a_link(tmp_path):
    root = tmp_path / ".claude"
    _files_under(
        root,
        {
            "skills/review/SKILL.md": b"a",
            "skills/review/scripts/run.sh": b"b",
            "skills/synced/x/guide/SKILL.md": b"c",
            "skills/.trash/old/SKILL.md": b"d",
            "agents/reviewer.md": b"e",
            "commands/ship.md": b"f",
            "keybindings.json": b"{}",
            "projects/-Users-me-demo/memory/MEMORY.md": b"g",
        },
    )
    (root / "agents" / "linked.md").symlink_to(tmp_path)
    found, over = reader.extensions(str(root))
    assert [item["path"] for item in found] == [
        "skills/review/SKILL.md",
        "skills/review/scripts/run.sh",
        "agents/reviewer.md",
        "commands/ship.md",
        "keybindings.json",
    ]
    assert not over
    plan = core.claude_config_plan({"extensions": found}, [], THERE, HERE, DEST, {"extensions": True})
    assert [item["target"] for item in plan["files"]] == [item["path"] for item in found]
    assert "skills/" in plan["scopes"] and "keybindings.json" in plan["scopes"]


def test_extensions_past_their_bound_are_left_whole(tmp_path, monkeypatch):
    root = tmp_path / ".claude"
    _files_under(root, {"agents/a.md": b"a", "agents/b.md": b"b"})
    monkeypatch.setattr(reader, "EXTENSION_FILES", 1)
    assert reader.extensions(str(root)) == ([], True)


def test_extensions_past_their_bound_manage_no_scope_so_nothing_carried_before_is_removed():
    here = {"extensions": [], "extensions_over": True}
    plan = core.claude_config_plan(here, [], THERE, HERE, DEST, {"extensions": True})
    assert plan["scopes"] == [] and plan["extensions"]["over"]


def test_the_writer_never_writes_the_account_s_synced_skills(tmp_path):
    mirror, dest, manifest = _world(tmp_path, {"skills/synced/x/SKILL.md": b"x", "agents/a.md": b"a"})
    items = [{"source": path, "target": path} for path in ("skills/synced/x/SKILL.md", "agents/a.md")]
    result, _ = writer.carry(str(dest), str(mirror), str(manifest), ["skills/", "agents/"], items)
    assert result["written"] == ["agents/a.md"] and not (dest / "skills").exists()


# ------------------------------------------------------------------------- what could not be read here ---
def test_a_link_or_a_file_the_reader_may_not_open_is_unread_never_gone(tmp_path):
    root = tmp_path / ".claude"
    _files_under(
        root,
        {
            "rules/a.md": b"a",
            "rules/locked.md": b"b",
            "skills/review/SKILL.md": b"c",
            "skills/synced/x/SKILL.md": b"d",
            "projects/-Users-me-demo/memory/MEMORY.md": b"e",
            "projects/-Users-me-demo/memory/locked.md": b"f",
        },
    )
    elsewhere = tmp_path / "dotfiles"
    _files_under(elsewhere, {"CLAUDE.md": b"Be brief.\n", "skill/SKILL.md": b"g"})
    (root / "CLAUDE.md").symlink_to(elsewhere / "CLAUDE.md")
    (root / "skills" / "linked").symlink_to(elsewhere / "skill", target_is_directory=True)
    (root / "skills" / "synced" / "linked").symlink_to(elsewhere / "skill", target_is_directory=True)
    (root / "agents").symlink_to(elsewhere, target_is_directory=True)
    for path in ("rules/locked.md", "projects/-Users-me-demo/memory/locked.md"):
        (root / path).chmod(0)
    try:
        if os.access(root / "rules" / "locked.md", os.R_OK):
            pytest.skip("a file mode 0 is still read here (root)")
        unread = []
        found, _, over = reader.instructions(str(root), unread)
        assert [item["path"] for item in found] == ["rules/a.md"] and not over
        memory, _ = reader.memory_folders(str(root), unread)
        assert [item["path"] for item in memory["-Users-me-demo"]] == ["MEMORY.md"]
        extended, _ = reader.extensions(str(root), unread)
        assert [item["path"] for item in extended] == ["skills/review/SKILL.md"]
    finally:
        for path in ("rules/locked.md", "projects/-Users-me-demo/memory/locked.md"):
            (root / path).chmod(0o600)
    # The account's synced skills are never carried, a link there no more than a file.
    assert sorted(unread) == [
        "CLAUDE.md",
        "agents",
        "projects/-Users-me-demo/memory/locked.md",
        "rules/locked.md",
        "skills/linked",
    ]


def test_what_was_not_read_here_is_held_there_and_nothing_at_or_below_it_is_removed(tmp_path):
    here = {
        "memory": {"-Users-me-demo": [{"path": "MEMORY.md", "size": 1, "digest": "a"}]},
        "instructions": [{"path": "rules/a.md", "size": 1, "digest": "b"}],
        "extensions": [],
        "unread": ["CLAUDE.md", "rules/locked.md", "skills/linked", "projects/-Users-me-demo/memory/notes"],
    }
    options = {"memory": True, "instructions": True, "extensions": True}
    plan = core.claude_config_plan(here, HERE_DEMO, THERE, HERE, DEST, options)
    assert sorted(plan["held"]) == [
        "CLAUDE.md",
        f"projects/{VM_FOLDER}/memory/notes",
        "rules/locked.md",
        "skills/linked",
    ]
    # What earlier runs wrote there, each now gone from this run's files: removed, but where it is held.
    gone = {
        "CLAUDE.md": b"Be brief.\n",
        "rules/old.md": b"old\n",
        "rules/locked.md": b"locked\n",
        "skills/linked/SKILL.md": b"skill\n",
        "skills/other/SKILL.md": b"other\n",
        f"projects/{VM_FOLDER}/memory/notes/a.md": b"note\n",
    }
    mirror, dest, manifest = _world(tmp_path, {path: data for path, data in gone.items()})
    items = [{"source": path, "target": path} for path in gone]
    writer.carry(str(dest), str(mirror), str(manifest), plan["scopes"], items)
    result, _ = writer.carry(str(dest), str(mirror), str(manifest), plan["scopes"], [], held=plan["held"])
    assert sorted(result["removed"]) == ["rules/old.md", "skills/other/SKILL.md"]
    assert all((dest / path).exists() for path in gone if path not in result["removed"])


def test_a_claude_code_directory_that_is_not_there_carries_nothing_and_removes_nothing(tmp_path, patch_module):
    asked = core.claude_settings_asked()
    found = run_main(
        reader.main,
        {"path": str(tmp_path / "none"), "memory": True, "instructions": True, "extensions": True, "settings": asked},
    )
    assert found["missing"] and found["instructions"] == [] and found["unread"] == []
    assert found["settings"]["unreadable"]
    options = {"memory": True, "instructions": True, "extensions": True, "settings": True}
    plan = core.claude_config_plan(found, [], THERE, HERE, DEST, options)
    assert plan["scopes"] == [] and plan["settings"]["items"] == [] and plan["settings"]["unreadable"]
    assert plan["missing"]


def test_rules_past_their_bound_are_left_whole_and_manage_no_scope(tmp_path, monkeypatch):
    root = tmp_path / ".claude"
    _files_under(root, {"CLAUDE.md": b"x", "rules/a.md": b"a", "rules/b.md": b"b"})
    monkeypatch.setattr(reader, "RULES_FILES", 1)
    found, _, over = reader.instructions(str(root))
    assert [item["path"] for item in found] == ["CLAUDE.md"] and over
    plan = core.claude_config_plan(
        {"instructions": found, "rules_over": over}, [], THERE, HERE, DEST, {"instructions": True}
    )
    assert plan["scopes"] == ["CLAUDE.md"] and plan["instructions"]["over"]


def test_a_memory_folder_two_checkouts_here_share_by_claude_code_s_naming_goes_nowhere():
    # /Users/me/my.app and /Users/me/my-app are both -Users-me-my-app to Claude Code: whose notes are they?
    here = [
        dict(HERE_DEMO[0], path="/Users/me/my.app", toplevel="/Users/me/my.app"),
        dict(
            HERE_DEMO[0], path="/Users/me/my-app", toplevel="/Users/me/my-app", origin="git@github.com:octo/other.git"
        ),
    ]
    memory = {"-Users-me-my-app": MEMORY["-Users-me-demo"]}
    plan = core.claude_memory_plan(memory, here, THERE, HERE, DEST)
    assert plan["folders"] == [] and plan["scopes"] == []
    assert plan["shared"] == [{"repository": "octo/demo", "folder": "-Users-me-my-app"}]


def test_a_path_the_note_cannot_write_as_text_gets_no_note():
    there = [dict(THERE[0], path="/home/dev/projects/d\udce9mo")]
    plan = core.claude_memory_plan(MEMORY, HERE_DEMO, there, HERE, DEST)
    assert plan["folders"] and plan["generated"] == [] and plan["appended"] == {}


def test_a_note_that_cannot_be_written_as_text_is_named_never_the_module_s_end(tmp_path):
    mirror, dest, manifest = _world(tmp_path, SOURCES)
    note = [{"target": f"{SCOPE}{core.NOTE}", "content": "\udce9"}]
    result, _ = _carry(mirror, dest, manifest, SOURCES, generated=note)
    assert result["not_written"] == [f"{SCOPE}{core.NOTE}"] and len(result["written"]) == 2


def test_a_file_that_can_run_here_can_run_there(tmp_path):
    files = {"skills/review/scripts/run.sh": b"#!/bin/sh\necho ok\n", "skills/review/SKILL.md": b"run it\n"}
    mirror, dest, manifest = _world(tmp_path, files)
    (mirror / "skills" / "review" / "scripts" / "run.sh").chmod(0o755)
    items = [{"source": path, "target": path} for path in files]
    writer.carry(str(dest), str(mirror), str(manifest), ["skills/"], items)
    script, skill = dest / "skills" / "review" / "scripts" / "run.sh", dest / "skills" / "review" / "SKILL.md"
    assert stat.S_IMODE(script.stat().st_mode) == 0o700 and stat.S_IMODE(skill.stat().st_mode) == 0o600
    # A copy an earlier version made 0600 is let run, once.
    script.chmod(0o600)
    _, changed = writer.carry(str(dest), str(mirror), str(manifest), ["skills/"], items)
    assert changed and stat.S_IMODE(script.stat().st_mode) == 0o700
    _, changed = writer.carry(str(dest), str(mirror), str(manifest), ["skills/"], items)
    assert not changed


def test_a_manifest_folder_that_is_a_file_is_refused_whole_and_a_mirror_that_is_one_brings_nothing(tmp_path):
    mirror, dest, manifest = _world(tmp_path, SOURCES)
    os.rename(tmp_path / "ws", tmp_path / "real-ws")
    (tmp_path / "ws").write_text("in the way\n")
    result, changed = _carry(mirror, dest, manifest, SOURCES)
    assert result["refused"] and not changed and not dest.exists()
    assert (tmp_path / "ws").read_text() == "in the way\n"
    # A file where the mirror goes holds none of the files: each is named as rsync not having brought it.
    (tmp_path / "ws").unlink()
    (tmp_path / "ws").mkdir()
    mirror.write_text("in the way\n")
    result, _ = _carry(mirror, dest, manifest, SOURCES)
    assert not result["refused"] and len(result["unreadable"]) == 2 and mirror.read_text() == "in the way\n"


def test_a_last_history_line_left_unfinished_is_ended_before_any_is_appended(tmp_path):
    dest = tmp_path / ".claude"
    dest.mkdir()
    (dest / "history.jsonl").write_bytes(b'{"display":"x","sessionId":"a","timestamp":1}\n{"display":"cut')
    lines = [{"display": "y", "sessionId": SID, "timestamp": 2}]
    assert writer.carry_history(str(dest), lines, False) == 1
    text = (dest / "history.jsonl").read_bytes().split(b"\n")
    assert text[1] == b'{"display":"cut' and json.loads(text[2]) == lines[0] and text[3] == b""
    assert writer.carry_history(str(dest), lines, False) == 0


def test_the_carried_cases_run_on_the_modules_the_helper_packs() -> None:
    for verb, module in (("claude_config_info", reader), ("claude_config_carry", writer)):
        assert module is PACKED[verb][0] and module.AnsibleModule is PACKED[verb][1].AnsibleModule
        assert module.__dict__["__name__"] == verb and verb in bundle.MODULES


# ---------------------------------------------------------------- the switches and what is refused ----


def test_the_switches_are_seven_rows_on_by_default_and_the_keys_beside_them_are_no_agent_s() -> None:
    for name in (*carry.SWITCHES.values(), "claude_sessions_sync_subagents"):
        row = registry.row(name)
        assert (row.type, row.default, row.agent) == ("bool", True, True), name
    keys = registry.row("claude_settings_sync_keys")
    assert (keys.type, keys.default, keys.agent) == ("list[str]", (), False)


def test_a_setting_never_carried_is_refused_by_name_before_anything_is_read() -> None:
    asked = code.Asked("delta", "", "zed", "")
    with pytest.raises(code.Failed, match=r"\Aclaude_settings_sync_keys names apiKeyHelper, env, which code never"):
        code.before(asked, {"claude_settings_sync_keys": ("env", "statusLine", "apiKeyHelper")})
    assert code.before(asked, {"claude_settings_sync_keys": ("statusLine",)}) == "zed"
    assert code.before(asked, {"claude_settings_sync_keys": ("env",), "claude_settings_sync": False}) == "zed"


def test_the_claude_code_step_s_keys_are_never_carried() -> None:
    given = {
        "claude_code_settings": {"model": "claude-opus-5-5", "permissions": {"allow": ["Bash(ls)"]}},
        "anthropic_api_key": Secret("sk-test"),
        "claude_code_version": "stable",
        "claude_code_install_method": "native",
    }
    written = claude_settings.managed(SimpleNamespace(settings=given))
    assert set(written) == {"model", "permissions", "env", "autoUpdatesChannel"}
    assert set(written) <= set(carry.managed(given)) and carry.managed({}) == ["autoUpdatesChannel", "env"]
    plan = claude_config.claude_settings_plan({"values": {"model": "x"}, "present": ["model"]}, carry.managed(given))
    assert plan["values"] == {} and plan["left"]["role"] == ["model"]


def test_the_plugin_commands_run_under_gnu_timeout_on_the_vm() -> None:
    assert carry.COMMANDS["plugin"] == ("/usr/bin/timeout", "-k", "30", "300")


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


def _this_computer(world: World) -> None:
    """A session of octo/demo with a subagent, its auto memory, the instructions, settings with what never leaves this
    computer among them, a plugin from a marketplace on GitHub, a subagent of the person's own, a skill the account
    syncs, and the session's prompts among another's."""
    world.session()
    folder = world.folder(world.demo)
    (folder / ID / "subagents").mkdir()
    (folder / ID / "subagents" / "agent-1.jsonl").write_text("{}\n")
    (world.here.parent / ".claude.json").write_text(json.dumps({"githubRepoPaths": {"octo/demo": [str(world.demo)]}}))
    (folder / "memory").mkdir()
    (folder / "memory" / "MEMORY.md").write_text("- [Feedback](feedback.md) - how to work here\n")
    (folder / "memory" / "feedback.md").write_text(f"{MARKER}\n")
    lines = ((MARKER, 1, ID), ("elsewhere", 2, OTHER), ("go on", 3, ID))
    (world.here / "history.jsonl").write_text("".join(
        json.dumps({"display": text, "pastedContents": {}, "timestamp": when, "project": str(world.demo),
                    "sessionId": sid}) + "\n" for text, when, sid in lines))  # fmt: skip
    (world.here / "plugins").mkdir()
    (world.here / "plugins" / "installed_plugins.json").write_text(
        json.dumps({"version": 2, "plugins": {"lsp@octo-plugins": [{"scope": "user"}]}})
    )
    (world.here / "plugins" / "known_marketplaces.json").write_text(
        json.dumps({"octo-plugins": {"source": {"source": "github", "repo": "octo/plugins"}}})
    )
    (world.here / "agents").mkdir()
    (world.here / "agents" / "reviewer.md").write_text("Review it.\n")
    (world.here / "skills" / "synced" / "x").mkdir(parents=True)
    (world.here / "skills" / "synced" / "x" / "SKILL.md").write_text("synced\n")
    (world.here / "CLAUDE.md").write_text("Be brief.\n")
    (world.here / "settings.json").write_text(json.dumps({
        "model": "claude-opus-5-5",
        "enabledPlugins": {"lsp@octo-plugins": True},
        "permissions": {"allow": ["Bash(just test:*)"], "additionalDirectories": ["/Users/me"]},
        "env": {"ANTHROPIC_API_KEY": MARKER},
        "hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": MARKER}]}]},
    }))  # fmt: skip


@pytest.fixture
def world(made, tmp_path, monkeypatch, engine_guard) -> World:
    """delta made by G3's provision at a stand-in machine with octo/demo checked out, as test_aw_handoff.py's world
    makes it; this computer's Claude Code as _this_computer fills it; the VM's claude a stand-in that answers its
    plugin commands and records each install, under GNU timeout (a stand-in of it where /usr/bin has none)."""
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
    claude.write_text(PLUGINS)
    claude.chmod(0o755)
    if not Path(carry.TIMEOUT[0]).is_file():
        timeout = root / "timeout"
        timeout.write_text(TIMEOUT)
        timeout.chmod(0o755)
        monkeypatch.setitem(carry.COMMANDS, "plugin", (str(timeout), *carry.TIMEOUT[1:]))
    here.mkdir(parents=True)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(here))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setattr(handoff, "PYTHON", "python3")
    editors = Editors(root / "editors", extension=True)
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    engine_guard.first_on_path(editors.folder)
    built = World(made=made, machine=machine, here=here, there=machine.home / ".claude", demo=demo, bare=bare,
                  commit=commit, checkout=checkout, editors=editors, ours=projects / ".agent-warehouse")  # fmt: skip
    _this_computer(built)
    return built


def _memory(world: World) -> Path:
    return world.there / "projects" / sessions.claude_project_folder(str(world.checkout)) / "memory"


def _calls(world: World) -> list[str]:
    calls = world.machine.home / ".local" / "bin" / "plugin-calls"
    return _lines(calls)


def _tree(*folders: Path) -> dict[str, tuple[int, bytes]]:
    """Each file under folders, by its path: its time and its bytes."""
    return {str(path): (path.stat().st_mtime_ns, path.read_bytes()) for folder in folders
            for path in sorted(folder.rglob("*")) if path.is_file() and not path.is_symlink()}  # fmt: skip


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


NAMED = (
    "octo/demo",
    "1 of this machine's Claude Code sessions",
    "1 copied now",
    "1 subagent file copied now",
    "/resume and then Ctrl+A",
    "3 files written now",
    "model, permissions.allow written now",
    "lsp@octo-plugins",
    "2 of their prompts added",
    *(f"{switch}: false" for switch in ("claude_sessions_sync", "claude_sessions_sync_subagents", "claude_memory_sync",
                                        "claude_instructions_sync", "claude_settings_sync", "claude_plugins_sync",
                                        "claude_extensions_sync", "claude_history_sync")),
)  # fmt: skip
CONTENT = (MARKER, "how to work here", "Be brief.", "Review it.", "claude-opus-5-5", "Bash(just test:*)", "/Users/me")


def test_the_sync_copies_the_vm_s_repositories_sessions_with_their_edits(world) -> None:
    said = _done(_code(world))
    assert [named for named in NAMED if named not in said] == []
    assert [content for content in CONTENT if content in said] == []
    copies = world.there / "projects"
    folder = world.folder(world.demo).name
    assert sorted(path.name for path in copies.iterdir()) == sorted(
        [folder, sessions.claude_project_folder(str(world.checkout))]
    )
    assert (copies / folder / ID / "subagents" / "agent-1.jsonl").read_text() == "{}\n"
    assert (world.there / "agents" / "reviewer.md").read_text() == "Review it.\n"
    assert not (world.there / "skills").exists()
    assert stat.S_IMODE((world.ours / "claude-config").stat().st_mode) == 0o700


def test_the_repository_s_auto_memory_goes_to_the_vm_checkout_s_memory_folder_with_the_note(world) -> None:
    _done(_code(world))
    memory = _memory(world)
    assert sorted(path.name for path in memory.iterdir()) == ["MEMORY.md", "carried-by-aw-code.md", "feedback.md"]
    assert (memory / "feedback.md").read_text() == f"{MARKER}\n"
    index = (memory / "MEMORY.md").read_text().splitlines()
    assert index[0] == "- [Feedback](feedback.md) - how to work here" and len(index) == 2
    assert index[1].startswith("- [Carried by aw code]")
    assert f"`{world.demo}` is `{world.checkout}` here." in (memory / "carried-by-aw-code.md").read_text()
    assert stat.S_IMODE((memory / "feedback.md").stat().st_mode) == 0o600
    assert stat.S_IMODE(memory.stat().st_mode) == 0o700
    assert (world.ours / "claude-config" / "manifest.json").is_file()
    said = _done(_code(world))
    assert "(0 files written now)" in said and (memory / "MEMORY.md").read_text().splitlines() == index


def test_the_global_instructions_and_the_portable_settings_go_and_nothing_else_of_settings(world) -> None:
    _done(_code(world))
    assert (world.there / "CLAUDE.md").read_text() == "Be brief.\n"
    assert json.loads((world.there / "settings.json").read_text()) == {
        "model": "claude-opus-5-5",
        "permissions": {"allow": ["Bash(just test:*)"]},
    }
    assert stat.S_IMODE((world.there / "settings.json").stat().st_mode) == 0o600
    second = _done(_code(world))
    assert "Settings: 2 on delta. " in second and "permissions.allow written now" not in second


def test_a_program_s_setting_goes_only_while_named(world) -> None:
    _done(_code(world, "claude_settings_sync_keys=hooks"))
    assert "hooks" in json.loads((world.there / "settings.json").read_text())
    said = _done(_code(world))
    assert "hooks" not in json.loads((world.there / "settings.json").read_text())
    assert "Removed there, no longer carried from here: hooks." in said


def test_this_machine_s_plugins_are_installed_by_the_vm_s_own_claude_code(world) -> None:
    _done(_code(world))
    calls = _calls(world)
    assert calls == ["plugin marketplace add octo/plugins", "plugin install lsp@octo-plugins --scope user"]
    assert not any("-y" in call.split() or "--accept-command" in call for call in calls)
    said = _done(_code(world))
    assert _calls(world) == calls and "Plugins installed" not in said


def test_a_claude_the_vm_names_outside_the_places_asked_is_never_run(world, monkeypatch) -> None:
    there = handoff.Handoff.helper_there

    async def elsewhere(self, verb, asked, limits, written=""):
        answer = await there(self, verb, asked, limits, written)
        if asked.get("plugins_there"):
            answer["plugins"] = {**(answer.get("plugins") or {}), "claude": str(world.machine.home / "elsewhere")}
        return answer

    monkeypatch.setattr(handoff.Handoff, "helper_there", elsewhere)
    said = _done(_code(world))
    assert _calls(world) == [] and "Not installed" not in said
    assert "Plugins: delta's Claude Code could not list its own, so none of this machine's was installed" in said


def test_the_prompts_of_the_sessions_copied_join_the_vm_s_history_once(world) -> None:
    _done(_code(world))
    lines = [json.loads(line) for line in (world.there / "history.jsonl").read_text().splitlines()]
    assert [(line["timestamp"], line["project"]) for line in lines] == [(1, str(world.checkout)),
                                                                        (3, str(world.checkout))]  # fmt: skip
    said = _done(_code(world))
    assert "of their prompts added" not in said and len((world.there / "history.jsonl").read_text().splitlines()) == 2


def test_the_auto_memory_goes_whether_or_not_the_sessions_do(world) -> None:
    said = _done(_code(world, "claude_sessions_sync=false"))
    projects = world.there / "projects"
    assert [path.name for path in projects.iterdir()] == [sessions.claude_project_folder(str(world.checkout))]
    assert not (world.ours / "claude-sessions").exists() and not (world.there / "history.jsonl").exists()
    assert "The auto memory of octo/demo is in its folder on delta" in said


def test_a_second_run_writes_nothing(world) -> None:
    _done(_code(world))
    folders = (world.there, world.ours / "claude-config", world.ours / "claude-sessions")
    before, calls = _tree(*folders), _calls(world)
    _done(_code(world))
    assert _tree(*folders) == before and _calls(world) == calls


# What each switch keeps from being read and written: what the reader of this computer is asked of it, and where on
# the VM its part would be.
OFF = {
    "claude_memory_sync": ("memory", lambda w: _memory(w)),
    "claude_instructions_sync": ("instructions", lambda w: w.there / "CLAUDE.md"),
    "claude_settings_sync": ("settings", lambda w: w.there / "settings.json"),
    "claude_plugins_sync": ("plugins", lambda w: w.machine.home / ".local" / "bin" / "plugin-calls"),
    "claude_history_sync": ("history", lambda w: w.there / "history.jsonl"),
    "claude_extensions_sync": ("extensions", lambda w: w.there / "agents"),
    "claude_sessions_sync_subagents": (None, lambda w: w.there / "projects" / w.folder(w.demo).name / ID / "subagents"),
}


@pytest.mark.parametrize("switch", OFF)
def test_with_each_switch_off_nothing_of_its_part_is_read_or_written(world, asked, switch) -> None:
    part, where = OFF[switch]
    said = _done(_code(world, f"{switch}=false"))
    assert not where(world).exists()
    assert f"{switch}: false" not in said
    [reading] = [given for verb, given in asked if verb == "claude_config_info" and given["path"] == str(world.here)]
    for each in ("memory", "instructions", "plugins", "extensions"):
        assert reading[each] is (each != part), each
    assert ("settings" in reading) is (part != "settings")
    assert bool(reading["history"]) is (part != "history")
    assert [given for verb, given in asked if given.get("plugins_there")] == ([] if part == "plugins" else [
        {"path": str(world.there), "plugins_there": True, "claude": handoff.candidates(str(world.there))}])  # fmt: skip
    assert all(place(world).exists() for name, (_, place) in OFF.items() if name != switch)


def test_with_every_switch_off_the_carry_reads_and_writes_nothing(world, asked) -> None:
    _done(_code(world, *(f"{name}=false" for name in carry.SWITCHES.values())))
    assert [verb for verb, _ in asked if verb.startswith("claude_config")] == []
    assert not (world.ours / "claude-config").exists() and not _memory(world).exists()


def test_a_setting_never_carried_is_refused_and_nothing_is_read(world, asked) -> None:
    since = len(world.machine.calls())
    ran = _code(world, "claude_settings_sync_keys=statusLine,env")
    assert ran.failed is not None and ran.failed.refused
    assert ran.failed.sentence.startswith("claude_settings_sync_keys names env, which code never carries to a VM")
    assert asked == [] and world.machine.calls()[since:] == []


def test_a_file_changed_on_the_vm_is_left_and_one_gone_here_is_removed_while_as_written(world) -> None:
    _done(_code(world))
    (_memory(world) / "feedback.md").write_text("mine\n")
    (world.here / "agents" / "reviewer.md").unlink()
    (world.here / "agents" / "helper.md").write_text("Help.\n")
    said = _done(_code(world))
    assert (_memory(world) / "feedback.md").read_text() == "mine\n"
    assert not (world.there / "agents" / "reviewer.md").exists()
    assert (world.there / "agents" / "helper.md").read_text() == "Help.\n"
    assert "Left as delta changed them: feedback.md." in said


def test_a_missing_claude_code_directory_here_carries_and_removes_nothing(world, tmp_path) -> None:
    _done(_code(world))
    before = _tree(_memory(world), world.there / "agents")
    world.here.rename(tmp_path / "gone")
    said = _done(_code(world))
    assert _tree(_memory(world), world.there / "agents") == before
    assert (world.there / "CLAUDE.md").read_text() == "Be brief.\n"
    assert (
        f"Nothing of this machine's Claude Code was carried: {world.here} is not there, so what an earlier run carried"
        " stays on delta as it is."
    ) in said


def test_a_link_where_the_carry_s_directory_goes_is_never_written_through(world, tmp_path) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    world.ours.mkdir()
    (world.ours / "claude-config").symlink_to(elsewhere)
    said = _done(_code(world))
    assert list(elsewhere.iterdir()) == [] and not _memory(world).exists()
    assert not (world.there / "CLAUDE.md").exists() and not (world.there / "settings.json").exists()
    assert f"Nothing was carried: {world.ours}/claude-config on delta, or its mirror, is a link or no folder." in said


def test_a_mirror_that_is_a_link_is_never_written_through(world, tmp_path) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (world.ours / "claude-config").mkdir(parents=True)
    (world.ours / "claude-config" / "mirror").symlink_to(elsewhere)
    said = _done(_code(world))
    assert list(elsewhere.iterdir()) == [] and not _memory(world).exists()
    assert not (world.there / "CLAUDE.md").exists() and not (world.there / "agents").exists()
    assert f"Nothing was carried: {world.ours}/claude-config on delta, or its mirror, is a link or no folder." in said


def test_a_session_left_on_the_vm_keeps_its_new_prompts_here(world) -> None:
    source = world.folder(world.demo) / f"{ID}.jsonl"
    _done(_code(world))
    with world.copy_of().open("ab") as handle:
        handle.write(b'{"type":"user","message":{"role":"user","content":"there"}}\n')
    with source.open("ab") as handle:
        handle.write(b'{"type":"user","message":{"role":"user","content":"here"}}\n')
    line = {"display": "new", "pastedContents": {}, "timestamp": 4, "project": str(world.demo), "sessionId": ID}
    with (world.here / "history.jsonl").open("a") as handle:
        handle.write(json.dumps(line) + "\n")
    before = (world.there / "history.jsonl").read_text()
    said = _done(_code(world))
    assert "Left as they are, changed both there and here since they were copied" in said
    assert (world.there / "history.jsonl").read_text() == before and "of their prompts added" not in said


def test_a_writer_s_answer_code_cannot_read_is_said_and_the_run_goes_on(world, monkeypatch) -> None:
    there = handoff.Handoff.helper_there

    async def malformed(self, verb, asked, limits, written=""):
        answer = await there(self, verb, asked, limits, written)
        return {**answer, "history": "many"} if verb == "claude_config_carry" else answer

    monkeypatch.setattr(handoff.Handoff, "helper_there", malformed)
    said = _done(_code(world))
    assert "What the writer on delta answered is no answer code reads, so what it carried there is not said." in said
    assert "of their prompts added" not in said


def test_every_command_on_the_vm_is_the_helper_rsync_s_server_or_one_the_module_names(world) -> None:
    since = len(world.machine.calls())
    _done(_code(world))
    scripts = set(code.READS.values()) | set(code.WRITES.values()) | {handoff.SESSION_DIR, carry.CONFIG_DIR}
    mirrors = {f"{world.ours}/claude-sessions/mirror/", f"{world.ours}/claude-config/mirror/"}
    plugin = [*carry.COMMANDS["plugin"], handoff.candidates(str(world.there))[0], "plugin"]
    seen = set()
    for words in _vm_words(world.machine, since):
        if words[:2] == ["sh", "-c"]:
            assert words[2] in scripts, words
        elif words[0] == "python3":
            assert words[1:] == bundle.command("python3")[1:], words
        elif words[0] == "rsync":
            assert words[1] == "--server" and words[-1] in mirrors, words
            seen.add(words[-1])
        elif words[: len(plugin)] == plugin:
            assert words[len(plugin) :] in (["marketplace", "add", "octo/plugins"],
                                            ["install", "lsp@octo-plugins", "--scope", "user"]), words  # fmt: skip
        else:
            assert words[:2] == list(code.READS["home"]), words
    assert seen == mirrors
