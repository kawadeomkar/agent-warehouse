"""A save of what of a machine's Claude Code sessions exists only there: the helper's verb export
(lib/claude_vm/guest/helper/export.py) lists it, the machine's own tar sends those names, and the receiver
(lib/claude_vm/guest/export.py) unpacks them here (docs/architecture/engine/10-guest.md §16.10).

Every machine is F30's stand-in (tests/unit/aw_machine.py), reached through B3's runner and the stand-in ssh: its tar is
this system's GNU tar, the one Debian's machines have, or a stand-in in its bin/ that sends what a machine could make
up. test_release.py and test_session_handoff.py are unchanged and still hold today's save.
- test_release.py's save: a session begun there and a copy continued there saved with their folders and the auto
  memory, as they were, 0700 and 0600, with sessions.json beside them; a copy still as just code wrote it and a
  transcript with no message left; a link the machine holds never followed nor kept, the file it names unchanged; a
  folder no Claude Code names so left out; the manifest read where editor_files_dir puts it; a machine with none of its
  own makes no folder; past destroy_sessions_max_size the save fails and keeps what arrived.
- The receiver, whatever the machine sends: a FIFO and a link left out; a huge header, a global one, a sparse file and
  more than the bound in all stop it, and so does a long header after another (a chain tarfile would recurse into),
  but GNU tar's long name and long link; a name outside the folder never written; silence past idle and a save past
  its whole time end it; a name that did not arrive, an exit of tar's but 0 and 1, ssh's 255 and a stream that is no
  whole archive fail it, a sparse number that is no number among them; neither tarfile's errors nor any other of
  reading the stream ever escapes, and save answers NotSaved; the machine's home is never changed.
- The copies: unpack gives the stream today's module is given the same result, and the same files; the verb's list
  is today's module's on the keys a save reads; the utilities it carries are today's, word for word.
- The verb's script: its own file, Python 3.10, refusing what it is not asked, starting, writing and reaching nothing.
"""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest
from ansible.module_utils import agent_warehouse as shared
from aw_machine import Machine, filed, machine, ssh_stand_in, target
from harness import REPO, _executable, load_module
from test_aw_guest_helper import (
    FLOOR,
    FLOOR_CHECK,
    WRITE_FLAGS,
    _audited,
    _events,
    _floor_python,
    _ran,
    _reaches,
    _starting_functions,
)

from claude_vm import sessions
from claude_vm.fleet import paths
from claude_vm.guest import bundle, export, remote
from claude_vm.guest.helper import export as verb
from claude_vm.runs import job as jobs
from claude_vm.ssh import runner

VERB = REPO / "lib" / "claude_vm" / "guest" / "helper" / "export.py"
fetch = load_module("playbooks/library/claude_sessions_fetch.py", "claude_sessions_fetch_for_export")
info = load_module("playbooks/library/claude_sessions_info.py", "claude_sessions_info_for_export")

STARTED = "0a608ad8-1b2c-4d3e-8f90-123456789abc"
COPIED = "bc0e637b-2c3d-4e4f-9a01-23456789abcd"
CONTINUED = "c1d2e3f4-5a6b-4c7d-8e9f-0a1b2c3d4e5f"
EMPTY = "d4e5f6a7-8b9c-4d0e-9f1a-2b3c4d5e6f70"
VM_FOLDER = "-home-dev-projects-demo"
MAC_FOLDER = "-Users-me-demo"
ODD_FOLDER = "-home-dev-projects-a b"
ODD = "e5f6a7b8-9c0d-4e1f-8a2b-3c4d5e6f7a81"
LINKED = "f6a7b8c9-0d1e-4f2a-9b3c-4d5e6f7a8b92"
OTHER_FOLDER = "-home-dev-projects-other"
ASKED = [f"{VM_FOLDER}/{STARTED}.jsonl", f"{VM_FOLDER}/{STARTED}", f"{VM_FOLDER}/memory"]
SAVED = [
    f"projects/{MAC_FOLDER}/{CONTINUED}.jsonl",
    f"projects/{VM_FOLDER}/{STARTED}.jsonl",
    f"projects/{VM_FOLDER}/{STARTED}/subagents/agent-1.jsonl",
    f"projects/{VM_FOLDER}/memory/MEMORY.md",
]


def _gnu_tar() -> bool:
    found = shutil.which("tar")
    return bool(found) and b"GNU tar" in subprocess.run([found, "--version"], capture_output=True, check=False).stdout


GNU = pytest.mark.skipif(not _gnu_tar(), reason="a machine's tar is Debian's GNU tar, and this system's is another")


def _transcript(sid: str, cwd: str, conversation: bool = True) -> bytes:
    base = {"cwd": cwd, "sessionId": sid, "version": "2.1.308", "gitBranch": "main"}
    entries = (
        [{**base, "type": "user", "message": {"role": "user", "content": "run it"}}]
        if conversation
        else [{**base, "type": "summary", "summary": "nothing"}]
    )
    return "".join(json.dumps(entry, separators=(",", ":")) + "\n" for entry in entries).encode()


def _sessions(home: Path, manifest_dir: Path | None = None) -> Path:
    """test_release.py's machine: ~/.claude/projects/ as just code and the machine's own sessions leave it, with a link
    to a file outside the home and a session in a folder no Claude Code names so, and just code's manifest. The file
    outside."""
    projects = home / ".claude" / "projects"
    (projects / VM_FOLDER / STARTED / "subagents").mkdir(parents=True)
    (projects / VM_FOLDER / STARTED / "subagents" / "agent-1.jsonl").write_text("{}\n")
    outside = home.parent / f"{home.name}-outside.txt"
    outside.write_text("this machine's\n")
    outside.chmod(0o644)
    (projects / VM_FOLDER / STARTED / "subagents" / "link").symlink_to(outside)
    (projects / ODD_FOLDER).mkdir()
    (projects / ODD_FOLDER / f"{ODD}.jsonl").write_bytes(_transcript(ODD, "/home/dev/projects/a b"))
    (projects / VM_FOLDER / f"{STARTED}.jsonl").write_bytes(_transcript(STARTED, "/home/dev/projects/demo"))
    (projects / VM_FOLDER / f"{EMPTY}.jsonl").write_bytes(_transcript(EMPTY, "/home/dev/projects/demo", False))
    (projects / VM_FOLDER / "memory").mkdir()
    (projects / VM_FOLDER / "memory" / "MEMORY.md").write_text("- a note\n")
    (projects / MAC_FOLDER).mkdir()
    copied = _transcript(COPIED, "/Users/me/demo")
    (projects / MAC_FOLDER / f"{COPIED}.jsonl").write_bytes(copied)
    written = _transcript(CONTINUED, "/Users/me/demo")
    (projects / MAC_FOLDER / f"{CONTINUED}.jsonl").write_bytes(
        written + _transcript(CONTINUED, "/home/dev/projects/demo")
    )
    manifest = (manifest_dir or home / "projects" / ".agent-warehouse") / "claude-sessions" / "manifest.json"
    manifest.parent.mkdir(parents=True)
    copies = {
        f"{MAC_FOLDER}/{COPIED}.jsonl": hashlib.sha256(copied).hexdigest(),
        f"{MAC_FOLDER}/{CONTINUED}.jsonl": hashlib.sha256(written).hexdigest(),
    }
    manifest.write_text(json.dumps({"format": 1, "sessions": copies}))
    return outside


def _tree(path: Path) -> dict[str, tuple]:
    """Every name under path, with its mode and what it holds: a file's bytes, a link's target."""
    found = {}
    for item in sorted(path.rglob("*")):
        mode = item.lstat().st_mode
        held = os.readlink(item) if stat.S_ISLNK(mode) else item.read_bytes() if stat.S_ISREG(mode) else None
        found[str(item.relative_to(path))] = (stat.S_IFMT(mode), stat.S_IMODE(mode), held)
    return found


def _member(name, kind=tarfile.REGTYPE, data=b"", **fields):
    member = tarfile.TarInfo(name)
    member.type, member.size, member.mtime = kind, len(data), 1_700_000_000
    for key, value in fields.items():
        setattr(member, key, value)
    return member, io.BytesIO(data) if kind in (tarfile.REGTYPE, tarfile.AREGTYPE) else None


def _archive(*members, fmt=tarfile.PAX_FORMAT, **given) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w", format=fmt, **given) as archive:
        for member, data in members:
            archive.addfile(member, data)
    return out.getvalue()


def _asked_archive() -> bytes:
    return _archive(
        _member(f"./{VM_FOLDER}/{STARTED}.jsonl", data=b'{"type":"user"}\n'),
        _member(f"./{VM_FOLDER}/{STARTED}", tarfile.DIRTYPE),
        _member(f"./{VM_FOLDER}/{STARTED}/subagents/agent-1.jsonl", data=b"{}\n"),
        _member(f"./{VM_FOLDER}/memory", tarfile.DIRTYPE),
        _member(f"./{VM_FOLDER}/memory/MEMORY.md", data=b"- a note\n"),
    )


def _header(kind=tarfile.XHDTYPE, fmt=tarfile.PAX_FORMAT, size=2 << 20) -> bytes:
    member = tarfile.TarInfo("././@LongLink")
    member.type, member.size = kind, size
    return member.tobuf(fmt) + b"\0" * size


def _sparse_pax(headers) -> bytes:
    member, data = _member(f"./{VM_FOLDER}/memory/MEMORY.md", data=b"x" * 10)
    member.pax_headers = headers
    return _archive((member, data))


def _sparse_gnu() -> bytes:
    member = tarfile.TarInfo(f"./{VM_FOLDER}/memory/MEMORY.md")
    member.type = tarfile.GNUTYPE_SPARSE
    return member.tobuf(tarfile.GNU_FORMAT) + b"\0" * 1024


def _chain(fmt: int, count: int) -> bytes:
    """count long headers of fmt's kind, one after another, each a whole one of its own (a pax header's records, a GNU
    long name), before one entry: what tarfile reads by recursion, a level a header."""
    name = f"./{VM_FOLDER}/memory/" + "m" * 150
    member, data = _member(name, data=b"x")
    whole = _archive((member, data), fmt=fmt)
    return whole[:1024] * (count - 1) + whole


def _long_link() -> bytes:
    """A link with a long name and a long target, as GNU tar writes it: a long link and a long name before it."""
    memory = f"./{VM_FOLDER}/memory"
    link, _ = _member(f"{memory}/" + "l" * 150, tarfile.SYMTYPE, linkname="/" + "t" * 150)
    members = (_member(memory, tarfile.DIRTYPE), (link, None), _member(f"{memory}/MEMORY.md", data=b"x"))
    return _archive(*members, fmt=tarfile.GNU_FORMAT)


UNREAD = "what came back is not a whole archive (unread: ValueError)"
CHAINED = "the VM sent a header after a header, which its tar never writes; what arrived before is in"
NOT_NUMBERS = {
    "sparse-size-not-a-number": {"GNU.sparse.size": "x"},
    "realsize-not-a-number": {"GNU.sparse.realsize": "x"},
    "sparse-map-not-numbers": {"GNU.sparse.map": "a,b"},
}


@pytest.fixture
def job(home: Path):
    """A job of this process's own, as a run that starts the runner's children has; dropped after the test."""
    made = jobs.create(
        paths.jobs_dir(paths.home(REPO)), "deploy", "deploy alpha", None, ["alpha"], {"kind": "terminal"}, True
    )
    yield made
    jobs.drop(made)


@pytest.fixture
def reach(tmp_path, engine_guard):
    """A maker of stand-in machines, each reached through the stand-in ssh, first on this test's PATH."""
    root = tmp_path / "machines"
    made: list[Machine] = []
    engine_guard.first_on_path(ssh_stand_in(root, made))

    def make(name: str = "alpha") -> Machine:
        one = machine(root, name)
        filed(one)
        made.append(one)
        ssh_stand_in(root, made)
        return one

    return make


def _sends(made: Machine, data: bytes, then: str = "") -> None:
    """A stand-in tar first on made's PATH: it reads the names to their end, sends data, then runs then."""
    sent = made.directory / "sent.tar"
    sent.write_bytes(data)
    _executable(made.bin / "tar", f'#!/bin/sh\ncat >/dev/null\ncat "{sent}"\n{then}\n')


def _save(job, made: Machine, folder: Path, **over) -> export.Saved | export.NotSaved:
    given = {"vm": made.name, "manifest": export.manifest(), "env": dict(os.environ), "python": "python3", **over}
    return asyncio.run(export.save(job, target(made), folder, **given))


def _receive(job, made: Machine, dest: Path, names=ASKED, **over) -> export.Received:
    return asyncio.run(export.receive(job, target(made), dest, names, env=dict(os.environ), **over))


# ------------------------------------------------------------------------------ the save, on a machine ----


@GNU
def test_what_only_the_machine_has_of_its_sessions_is_saved_as_it_was(job, reach, tmp_path):
    """test_release.py's first: begun there, and a copy continued there, each with its folder, and the auto memory;
    never a copy still as just code wrote it, which this computer has, nor a transcript without a message. A link the
    machine holds is never followed, and a folder no Claude Code names so is left out: the two entries left out."""
    alpha = reach()
    outside = _sessions(alpha.home)
    before = _tree(alpha.home), outside.read_bytes(), stat.S_IMODE(outside.stat().st_mode)
    folder = tmp_path / "saved" / "alpha-1"
    saved = _save(job, alpha, folder, host="pve1")
    assert isinstance(saved, export.Saved), saved
    assert (saved.folder, saved.files, saved.left_out) == (folder, 4, 2)
    assert (saved.started, saved.continued, saved.newest) == (1, 1, "2.1.308")
    here = sorted(str(path.relative_to(folder)) for path in folder.rglob("*") if path.is_file())
    assert here == [*SAVED, "sessions.json"]
    machines = alpha.home / ".claude"
    for name in SAVED:
        assert (folder / name).read_bytes() == (machines / name).read_bytes(), name
    for path in [folder.parent, folder, *folder.rglob("*")]:
        assert not path.is_symlink() and stat.S_IMODE(path.stat().st_mode) == (0o700 if path.is_dir() else 0o600)
    assert not any(ODD in str(path) for path in folder.rglob("*"))
    assert (_tree(alpha.home), outside.read_bytes(), stat.S_IMODE(outside.stat().st_mode)) == before
    listed = json.loads((folder / "sessions.json").read_text())
    assert set(listed) == {"vm", "host", "note", "newest_version", "sessions", "memory"}
    assert (listed["vm"], listed["host"], listed["newest_version"]) == ("alpha", "pve1", "2.1.308")
    assert listed["note"].startswith("Written on alpha and saved as it sent them, plain files only")
    assert [(item["id"], item["started_on_the_vm"], item["cwd"]) for item in listed["sessions"]] == [
        (CONTINUED, False, "/Users/me/demo"),
        (STARTED, True, "/home/dev/projects/demo"),
    ]
    started = listed["sessions"][1]
    assert started["transcript"] == str(folder / "projects" / VM_FOLDER / f"{STARTED}.jsonl")
    assert started["resume"] == f"claude --resume {started['transcript']}"
    assert listed["memory"] == [str(folder / "projects" / VM_FOLDER / "memory")]
    assert list(saved.sessions) == listed["sessions"] and list(saved.memory) == [VM_FOLDER]


@GNU
def test_a_link_where_a_transcript_or_a_memory_folder_is_is_never_listed_nor_followed(job, reach, tmp_path):
    """The verb lists a transcript that is a file and a memory folder that is a folder, never one reached through a
    link: a link the machine holds at either place is neither listed nor saved, and what it names is never read."""
    alpha = reach()
    _sessions(alpha.home)
    projects = alpha.home / ".claude" / "projects"
    linked = alpha.home.parent / "linked.jsonl"
    linked.write_bytes(_transcript(LINKED, "/home/dev/projects/demo"))
    (projects / VM_FOLDER / f"{LINKED}.jsonl").symlink_to(linked)
    remembered = alpha.home.parent / "remembered"
    remembered.mkdir()
    (remembered / "MEMORY.md").write_text("- not the machine's own\n")
    (projects / OTHER_FOLDER).mkdir()
    (projects / OTHER_FOLDER / "memory").symlink_to(remembered)
    folder = tmp_path / "saved" / "alpha-1"
    saved = _save(job, alpha, folder)
    assert isinstance(saved, export.Saved), saved
    assert (saved.started, saved.continued, saved.memory, saved.files) == (1, 1, (VM_FOLDER,), 4)
    here = sorted(str(path.relative_to(folder)) for path in folder.rglob("*") if path.is_file())
    assert here == [*SAVED, "sessions.json"]
    assert not any(LINKED in str(path) or OTHER_FOLDER in str(path) for path in folder.rglob("*"))


@GNU
def test_the_manifest_is_read_where_editor_files_dir_puts_just_code_s_directory(job, reach, tmp_path):
    """Read from the projects folder instead, every copy just code made would be saved as begun there."""
    alpha = reach()
    _sessions(alpha.home, alpha.home / "workspaces")
    saved = _save(job, alpha, tmp_path / "there", manifest=export.manifest("", "~/workspaces"))
    assert isinstance(saved, export.Saved) and (saved.started, saved.continued) == (1, 1), saved
    assert sorted(path.name for path in (tmp_path / "there" / "projects" / MAC_FOLDER).iterdir()) == [
        f"{CONTINUED}.jsonl"
    ]
    elsewhere = _save(job, alpha, tmp_path / "elsewhere")
    assert isinstance(elsewhere, export.Saved) and (elsewhere.started, elsewhere.continued) == (3, 0), elsewhere
    assert export.manifest() == "~/projects/.agent-warehouse/claude-sessions/manifest.json"
    assert export.manifest("/srv/p") == "/srv/p/.agent-warehouse/claude-sessions/manifest.json"
    assert export.manifest("/srv/p", "/w") == "/w/claude-sessions/manifest.json"


def test_a_machine_with_none_of_its_own_saves_nothing_and_makes_no_folder(job, reach, tmp_path):
    """A save that has nothing of the machine's own makes nothing here: no folder, no sessions.json."""
    alpha = reach()
    projects = alpha.home / ".claude" / "projects" / MAC_FOLDER
    projects.mkdir(parents=True)
    copied = _transcript(COPIED, "/Users/me/demo")
    (projects / f"{COPIED}.jsonl").write_bytes(copied)
    manifest = alpha.home / "projects" / ".agent-warehouse" / "claude-sessions" / "manifest.json"
    manifest.parent.mkdir(parents=True)
    key = f"{MAC_FOLDER}/{COPIED}.jsonl"
    manifest.write_text(json.dumps({"format": 1, "sessions": {key: hashlib.sha256(copied).hexdigest()}}))
    saved = _save(job, alpha, tmp_path / "saved" / "alpha-1")
    assert saved == export.Saved(None, (), (), 0, 0, "", 0, 0)
    assert not (tmp_path / "saved").exists()


@GNU
def test_a_stream_tarfile_cannot_read_is_a_save_not_made_never_an_error(job, reach, tmp_path):
    """A pax header's sparse number that is no number is tarfile's ValueError: the save answers NotSaved, in the
    receiver's words, and never the error's own, which hold the machine's text."""
    alpha = reach()
    _sessions(alpha.home)
    _sends(alpha, _sparse_pax(NOT_NUMBERS["sparse-size-not-a-number"]))
    saved = _save(job, alpha, tmp_path / "saved" / "alpha-1")
    assert saved == export.NotSaved(UNREAD, True)


def test_one_long_name_and_one_long_link_are_read_and_a_third_header_is_not(tmp_path):
    """GNU tar writes a link with a long name and a long target as a long link and a long name before it: the pair
    is read, and the link left out as any link is; a third long header after them ends the save."""
    (tmp_path / "pair").mkdir()
    files, left_out, count, arrived = export.unpack(io.BytesIO(_long_link()), str(tmp_path / "pair"), ASKED)
    assert (files, count, sorted(arrived)) == (1, 1, [f"{VM_FOLDER}/memory"]) and left_out[0]["why"] == "a link"
    link = _long_link()
    third = _chain(tarfile.GNU_FORMAT, 2)[:1024]
    at = link.index(b"././@LongLink")
    (tmp_path / "three").mkdir()
    with pytest.raises(export.Stopped, match="^the VM sent a header after a header"):
        export.unpack(io.BytesIO(link[:at] + third + link[at:]), str(tmp_path / "three"), ASKED)


@pytest.mark.parametrize("kinds", ["L,L", "L,X", "X,L", "X,X"])
def test_two_long_headers_but_a_long_name_and_a_long_link_are_refused(tmp_path, kinds):
    """Of two long headers in a row, only GNU tar's long name and long link are read: a GNU long name (L) or a pax
    header (X) after either is refused, as tarfile would read a chain of them by recursion."""
    first, then = (tarfile.GNU_FORMAT if kind == "L" else tarfile.PAX_FORMAT for kind in kinds.split(","))
    stream = _chain(first, 2)[:1024] + _chain(then, 1)
    with pytest.raises(export.Stopped, match="^the VM sent a header after a header"):
        export.unpack(io.BytesIO(stream), str(tmp_path), ASKED)


@GNU
def test_past_the_most_a_save_may_hold_it_fails_and_keeps_what_arrived(job, reach, tmp_path):
    """destroy_sessions_max_size bounds the files: past it the save fails whole, says where what arrived is, and writes
    no sessions.json, so nothing calls it saved."""
    alpha = reach()
    _sessions(alpha.home)
    folder = tmp_path / "saved" / "alpha-1"
    saved = _save(job, alpha, folder, most=10)
    assert saved == export.NotSaved(
        "the VM sent more than the 10 bytes of files destroy_sessions_max_size allows; what arrived before is in"
        f" {folder / 'projects'}",
        True,
    )
    assert not (folder / "sessions.json").exists()


@pytest.mark.parametrize(
    ("answer", "why", "reached"),
    [
        (remote.NotAnswered("no route", reached=False), "its sessions could not be read: no route", False),
        (remote.NotRun("python3: not found", sudo=False), "its sessions could not be read: python3: not found", True),
        (remote.Answer(0, ({"error": "refused"},), ""), "its sessions could not be read: refused", True),
        (
            remote.Answer(0, ({"sessions": {}},), "odd"),
            "its sessions could not be read: the helper's export answered with no list: odd",
            True,
        ),
        (
            remote.Answer(0, ({"sessions": [], "memory": [1]},), ""),
            "its sessions could not be read: the helper's export answered with no list",
            True,
        ),
        (
            remote.Answer(2, (), "bad"),
            "its sessions could not be read: the helper's export answered with no list: bad",
            True,
        ),
    ],
)
def test_a_list_that_did_not_come_saves_nothing_and_says_whether_the_machine_was_reached(
    monkeypatch, tmp_path, answer, why, reached
):
    """The list is the helper's whole document: anything less is no list, and nothing is made."""
    asked = []

    async def helper(job, target, verb, words=(), **given):
        asked.append((verb, given["asked"], given["as_root"]))
        return answer

    monkeypatch.setattr(remote, "helper", helper)
    saved = asyncio.run(export.save(None, None, tmp_path / "saved", vm="alpha", manifest="~/m.json", env={}))
    assert saved == export.NotSaved(why, reached)
    assert asked == [("export", {"manifest": "~/m.json"}, False)] and not (tmp_path / "saved").exists()


# --------------------------------------------------------------------------- the receiver, on a machine ----


@GNU
def test_the_machine_s_tar_sends_a_fifo_and_a_link_and_both_are_left_out(job, reach, tmp_path):
    """The machine's own tar sends what is there, a FIFO and a link as themselves: neither is written here."""
    alpha = reach()
    _sessions(alpha.home)
    os.mkfifo(alpha.home / ".claude" / "projects" / VM_FOLDER / "memory" / "pipe")
    received = _receive(job, alpha, tmp_path / "saved" / "projects")
    assert (received.files, received.left_out_count) == (3, 2)
    assert sorted((one["name"], one["why"]) for one in received.left_out) == [
        (f"./{VM_FOLDER}/{STARTED}/subagents/link", "a link"),
        (f"./{VM_FOLDER}/memory/pipe", "not a plain file or folder"),
    ]
    written = _tree(tmp_path / "saved")
    assert all(kind in (stat.S_IFDIR, stat.S_IFREG) for kind, _, _ in written.values()), written


def _outside(_: Path) -> bytes:
    return _archive(
        *(_member(name, data=b"x") for name in ("../outside", "/tmp/outside", f"./{VM_FOLDER}/memory/../../../x")),
        _member(f"./{VM_FOLDER}/memory", tarfile.DIRTYPE),
        _member(f"./{VM_FOLDER}/memory/MEMORY.md", data=b"- a note\n"),
        _member(f"./{VM_FOLDER}/memory/link", tarfile.SYMTYPE, linkname="../../../outside"),
    )


@pytest.mark.parametrize(
    ("sent", "then", "over", "why"),
    [
        (lambda _: _header(), "", {}, "the VM sent a header of 2M, more than the 1M one needs; what arrived before"),
        (
            lambda _: _archive(_member(f"./{VM_FOLDER}/memory/MEMORY.md", data=b"x"), pax_headers={"comment": "x"}),
            "",
            {},
            "the VM sent a global header, which its tar writes only when asked to; what arrived before is in",
        ),
        (lambda _: _sparse_gnu(), "", {}, "the VM sent a sparse file, which its tar makes only when asked to;"),
        (
            lambda _: _archive(*(_member(f"./{VM_FOLDER}/x{n}", data=b"x" * 600) for n in range(40))),
            "",
            {"room": 0, "most": 4096},
            "the VM sent more than 8K in all; what arrived before is in",
        ),
        (lambda _: _asked_archive()[:2048], "exec sleep 5", {"idle": 1}, "the VM sent nothing for 1 s;"),
        (lambda _: _asked_archive()[:2048], "exec sleep 5", {"idle": 30, "whole": 2}, "the save took more than 2 s;"),
        (lambda _: b"not a tar " * 100, "", {}, "what came back is not a whole archive ("),
        (lambda _: b"", "", {}, "what came back is not a whole archive ("),
        (lambda _: _asked_archive()[:1300], "", {}, "what came back is not a whole archive ("),
        (lambda _: _asked_archive() + b"\0" * 100, "", {}, "what came back is not a whole archive (it stops part way"),
        (lambda _: _asked_archive() + b"\0" * (2 << 20), "", {}, "the VM sent more than the archive"),
        (lambda _: _archive(*_unremembered()), "", {}, f"{VM_FOLDER}/memory did not arrive"),
        (lambda _: _asked_archive(), "echo 'tar: gone' >&2; exit 2", {}, "tar exited 2: tar: gone"),
        (lambda _: _asked_archive(), "exit 255", {}, "its ssh exited 255"),
        (_outside, "", {}, f"{VM_FOLDER}/{STARTED}, {VM_FOLDER}/{STARTED}.jsonl did not arrive"),
        *((lambda _, headers=headers: _sparse_pax(headers), "", {}, UNREAD) for headers in NOT_NUMBERS.values()),
        (lambda _: _chain(tarfile.GNU_FORMAT, 400), "", {}, CHAINED),
        (lambda _: _chain(tarfile.PAX_FORMAT, 400), "", {}, CHAINED),
        (lambda _: _chain(tarfile.PAX_FORMAT, 2), "", {}, CHAINED),
    ],
    ids=[
        "huge-header",
        "global-header",
        "sparse",
        "past-the-whole",
        "silent",
        "whole-time",
        "junk",
        "nothing",
        "cut",
        "part-block",
        "more-after",
        "missing",
        "tar-2",
        "ssh-255",
        "outside",
        *NOT_NUMBERS,
        "longname-chain-400",
        "pax-chain-400",
        "pax-twice",
    ],
)
def test_whatever_the_machine_sends_the_receiver_fails_in_its_own_words(
    job, reach, tmp_path, monkeypatch, sent, then, over, why
):
    """A stand-in tar sends what a machine could make up: each bound ends the save in one sentence of the receiver's,
    never an error of tarfile's, some of which its reader takes for the archive's end; a name outside the folder is
    never written; and the machine's home is unchanged."""
    alpha = reach()
    _sends(alpha, sent(tmp_path), then)
    given = dict(over)
    if "room" in given:
        monkeypatch.setattr(export, "ROOM", given.pop("room"))
    before = _tree(alpha.home)
    with pytest.raises(export.Failed) as failed:
        _receive(job, alpha, tmp_path / "saved" / "projects", **given)
    assert str(failed.value).startswith(why), str(failed.value)
    assert _tree(alpha.home) == before
    assert not (tmp_path / "outside").exists() and not Path("/tmp/outside").exists()
    written = _tree(tmp_path / "saved")
    assert all(kind in (stat.S_IFDIR, stat.S_IFREG) for kind, _, _ in written.values()), written


def _unremembered():
    return [
        _member(f"./{VM_FOLDER}/{STARTED}.jsonl", data=b'{"type":"user"}\n'),
        _member(f"./{VM_FOLDER}/{STARTED}", tarfile.DIRTYPE),
    ]


def test_a_name_a_save_never_asks_for_is_refused_before_anything_starts(tmp_path):
    """The names go to the machine's tar on its standard input: each is one the list could have given, and a bound
    on what is saved is a number of bytes, or nothing starts and nothing is made here."""
    for names in (["../x"], [f"{VM_FOLDER}/{STARTED}.jsonl\n"], [f"{VM_FOLDER}/other"], ["a b/memory"], ["/memory"]):
        with pytest.raises(export.Failed, match="is not a Claude Code transcript"):
            asyncio.run(export.receive(None, None, tmp_path / "dest", names, env={}))
    for most in (0, True, 1.5):
        with pytest.raises(export.Failed, match="the most a save may hold"):
            asyncio.run(export.receive(None, None, tmp_path / "dest", ASKED, most=most, env={}))
    assert not (tmp_path / "dest").exists()


def test_a_held_child_s_read_takes_a_number_of_bytes_and_ends_at_the_child_s_end(job, reach):
    """Held.read is a save's alone, its tar's bytes: a size of 1 or more, b"" at the end, the child's result after."""
    alpha = reach()

    async def go():
        held = await runner.hold(job, target(alpha), ["printf", "ab"], dict(os.environ))
        try:
            for size in (0, -1, True, 1.5):
                with pytest.raises(runner.Refused, match="a read takes a number of bytes"):
                    await held.read(size)
            got = b""
            while block := await held.read(1):
                got += block
            return got, await held.result()
        finally:
            await held.end()

    got, result = asyncio.run(go())
    assert got == b"ab" and isinstance(result, runner.Done) and result.status == 0, result


# ------------------------------------------------------------------------------- the copies, held alike ----


def _alike_cases() -> dict[str, tuple[bytes, int]]:
    def plain(name, data=b"x"):
        return _member(name, data=data)

    memory = f"./{VM_FOLDER}/memory"
    mixed = _archive(
        plain(f"./{VM_FOLDER}/{STARTED}.jsonl", b'{"type":"user"}\n'),
        _member(f"./{VM_FOLDER}/{STARTED}", tarfile.DIRTYPE),
        plain(f"./{VM_FOLDER}/{STARTED}/subagents/agent-1.jsonl", b"{}\n"),
        plain(f"{memory}/MEMORY.md", b"- a note\n"),
        _member(f"{memory}/link", tarfile.SYMTYPE, linkname="/etc/passwd"),
        _member(f"{memory}/hard", tarfile.LNKTYPE, linkname=f"{memory}/MEMORY.md"),
        _member(f"{memory}/fifo", tarfile.FIFOTYPE),
        _member(f"{memory}/device", tarfile.CHRTYPE),
        *(plain(f"{memory}/{name}") for name in (".git/config", "HEAD", "head", "a\x01b", "a" * 256)),
        plain(f"{memory}/" + "/".join(["d"] * 20)),
        *(plain(name) for name in ("../outside", "/tmp/outside", f"{memory}/../../x", f"./{VM_FOLDER}/other")),
        plain(f"./{VM_FOLDER}/{STARTED}.jsonl/inside"),
        plain(f"{memory}/MEMORY.md", b"twice"),
        plain(memory),
        _member(f"./{VM_FOLDER}/{STARTED}.jsonl", tarfile.DIRTYPE),
    )
    return {
        "mixed": (mixed, export.MOST_BYTES),
        "past-most": (mixed, 20),
        "global": (_archive(plain(f"{memory}/MEMORY.md"), pax_headers={"comment": "x" * 100}), export.MOST_BYTES),
        "pax-header": (_header(), export.MOST_BYTES),
        "long-name": (_header(tarfile.GNUTYPE_LONGNAME, tarfile.GNU_FORMAT), export.MOST_BYTES),
        "header-bound": (_header(size=export.MOST_HEADER), export.MOST_BYTES),
        "sparse-gnu": (_sparse_gnu(), export.MOST_BYTES),
        "sparse-0.1": (_sparse_pax({"GNU.sparse.map": "0,10", "GNU.sparse.realsize": "10"}), export.MOST_BYTES),
        "sparse-1.0": (_sparse_pax({"GNU.sparse.major": "1", "GNU.sparse.minor": "0"}), export.MOST_BYTES),
        "cut": (mixed[:1300], export.MOST_BYTES),
        "junk": (b"not a tar " * 100, export.MOST_BYTES),
        "empty": (b"", export.MOST_BYTES),
        "entries": (_archive(*(plain(f"./{VM_FOLDER}/x{n}") for n in range(5))), export.MOST_BYTES),
        "long-link": (_long_link(), export.MOST_BYTES),
        **{name: (_sparse_pax(headers), export.MOST_BYTES) for name, headers in NOT_NUMBERS.items()},
    }


ALIKE = _alike_cases()


def _unpacked(module, data: bytes, dest: Path, most: int):
    dest.mkdir(mode=0o700)
    try:
        files, left_out, count, arrived = module.unpack(io.BytesIO(data), str(dest), ASKED, most)
    except Exception as error:
        return (type(error).__name__, str(error)), _tree(dest)
    return (files, left_out, count, sorted(arrived)), _tree(dest)


@pytest.mark.parametrize("case", sorted(ALIKE))
def test_unpack_gives_a_stream_what_today_s_module_gives_it(tmp_path, monkeypatch, case):
    """unpack is claude_sessions_fetch.py's, copied: the same stream, today's module and the copy, the same result or
    the same error in the same words, and the same files with the same modes and bytes."""
    data, most = ALIKE[case]
    if case == "entries":
        monkeypatch.setattr(fetch, "MOST_ENTRIES", 3)
        monkeypatch.setattr(export, "MOST_ENTRIES", 3)
    today = _unpacked(fetch, data, tmp_path / "today", most)
    copied = _unpacked(export, data, tmp_path / "copied", most)
    assert copied == today
    assert not (tmp_path / "outside").exists() and not Path("/tmp/outside").exists()


def test_the_verb_s_list_is_today_s_module_s_on_what_a_save_reads(tmp_path):
    """The verb reads in one process what claude_sessions_info.py reads in forked parts: the same sessions, on every
    key claude_sessions_saved reads, and the same memory folders."""
    home = tmp_path / "home"
    _sessions(home)
    with (home / ".claude" / "projects" / VM_FOLDER / f"{STARTED}.jsonl").open("ab") as unended:
        unended.write(b'{"type":"user","cwd":"/x"')
    claude = str(home / ".claude")
    manifest = str(home / "projects" / ".agent-warehouse" / "claude-sessions" / "manifest.json")
    mine = verb.list_sessions(claude, verb.read_manifest(manifest))
    today = info.list_sessions(claude, 0, [], every=True, manifest=shared.read_manifest(manifest), opened={})
    keys = {"id", "folder", "mtime", "dir", "recorded", "copied", "cwd", "version", "branch", "conversation"}
    assert all(set(one) == keys for one in mine), mine
    assert mine == [{key: one[key] for key in keys} for one in today]
    assert len(mine) == 5 and verb.memory_folders(claude) == info.memory_folders(claude) == [VM_FOLDER]
    assert sessions.claude_sessions_saved(mine, [VM_FOLDER], "/d") == sessions.claude_sessions_saved(
        today, [VM_FOLDER], "/d"
    )


@pytest.mark.parametrize(
    "name", ["manifest_key", "read_manifest", "file_digest", "transcript_entry", "folders", "version_key"]
)
def test_the_utilities_the_verb_carries_are_today_s_word_for_word(name):
    """The verb carries copies of agent_warehouse.py's utilities, so that its script holds nothing that starts a
    program (that module's ps): each is today's, and so are the ID and the manifest's format."""
    assert inspect.getsource(getattr(verb, name)) == inspect.getsource(getattr(shared, name))
    assert verb.SESSION_ID.pattern == shared.SESSION_ID.pattern and verb.MANIFEST_FORMAT == shared.MANIFEST_FORMAT
    assert export.SESSION_ID == shared.SESSION_ID.pattern


# --------------------------------------------------------------------------------------- the verb's script ----


def test_the_export_script_carries_its_own_file_on_python_3_10_and_refuses_what_it_is_not_asked(tmp_path):
    """export's script packs its file and the dispatcher alone, neither the probe's nor clones' writer, and nothing in
    it starts a program or reaches past the machine's files; it runs on the floor, and refuses an ask it does not
    take in its one document."""
    packed = bundle.sources("export")
    assert list(packed) == ["export", bundle.DISPATCHER] and packed["export"] == VERB.read_text()
    assert "export" not in bundle.sources() and "export" not in bundle.sources("clones")
    assert _starting_functions(packed["export"]) == set() and _reaches(packed["export"]) == []
    floor, env = _floor_python(tmp_path / "empty")
    checked = _ran([*floor, "-I", "-B", "-c", FLOOR_CHECK], json.dumps(packed), env)
    assert (checked.returncode, checked.stderr) == (0, b""), checked.stderr.decode()[-3000:]
    assert json.loads(checked.stdout) == {"version": list(FLOOR), "outside": []}
    on_floor = [*floor, *bundle.command("python3")[1:]]
    ran = _ran(on_floor, bundle.script(["export"], {"manifest": ""}), env)
    assert ran.returncode == 0, ran.stderr.decode()[-3000:]
    assert json.loads(ran.stdout.decode().splitlines()[-1]) == {"sessions": [], "memory": []}
    refusal = {"error": "export is asked manifest alone, a path on the machine or none"}
    for asked in ({}, {"manifest": 1}, {"manifest": "a\0b"}, {"manifest": "", "more": 1}):
        refused = _ran(on_floor, bundle.script(["export"], asked), env)
        assert json.loads(refused.stdout.decode().splitlines()[-1]) == refusal, asked


def test_the_export_s_run_opens_every_file_to_read_and_starts_and_reaches_nothing(tmp_path):
    """Run with an audit hook (PEP 578) on a home of sessions: every open a read, no program started, nothing written,
    nothing reached, and the home as it was."""
    home = tmp_path / "home"
    _sessions(home)
    (tmp_path / "empty").mkdir()
    record = tmp_path / "audit.log"
    before = _tree(home)
    script = bundle.script(["export"], {"manifest": export.manifest()})
    env = {"HOME": str(home), "PATH": str(tmp_path / "empty")}
    ran = _ran([sys.executable, "-I", "-B", "-c", _audited(record)], script, env)
    assert (ran.returncode, ran.stderr) == (0, b""), ran.stderr.decode()[-3000:]
    document = json.loads(ran.stdout.decode().splitlines()[-1])
    assert sorted(one["id"] for one in document["sessions"]) == sorted([STARTED, COPIED, CONTINUED, EMPTY, ODD])
    assert [one["copied"] for one in document["sessions"] if one["id"] == COPIED] == [True]
    events = _events(record)
    opened = [str(args[0]) for event, args in events if event == "open"]
    assert any(path.startswith(str(home / ".claude" / "projects")) for path in opened), opened
    assert [(event, args) for event, args in events if event != "open"] == []
    writes = [
        args for event, args in events if event == "open" and (not isinstance(args[2], int) or args[2] & WRITE_FLAGS)
    ]
    assert writes == []
    assert _tree(home) == before
