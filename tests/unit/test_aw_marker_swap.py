"""The add-on's compare-and-write of the adoption marker (card L20): the helper's marker-look, marker-swap and
marker-drop (lib/claude_vm/guest/helper/marker.py) and the person's side, guest/marker.py's token, look, swap and drop
(docs/architecture/engine/10-guest.md §16.10; experiment X75).

The verbs run as the test's own account against a folder of the test's own that stands for `/`, the expected owner the
account itself, in this process where a table holds the cases, and through F2's `helper` on F30's stand-in machine
where the person's side is held, as test_aw_marker.py runs the base's verbs.

- The walk from the stand-in root a folder at a time: a link, a file and a folder others may write on the way each
  refused, by name; the marker's folder made at 0755 under a umask of 0077, and one another writer made first between
  the look and the mkdir taken as found (X75's B3 to B5).
- The token of what stands at the name, as root sees it, for each kind of thing there; an honest replace looked at
  again.
- The compare and the change under the folder's flock: a second writer that started with the same token waits for the
  first and is refused with what stands there now (X75's B1, B2); without the lock both would pass.
- A temporary file a killed writer left (X75's C1): swept by the next compare-and-write where its process is gone, kept
  where it lives, and nothing of another shape touched.
- The remove: a regular file the comparison accepted alone.
- The person's side: a token held to its words; `any` only after a read the account could not make for its
  permissions, root's token said first; any other token refused before anything is sent.
- No module of control/ writes or removes a marker, or reads it but by guest/marker.py's read (a scan).
"""

from __future__ import annotations

import ast
import asyncio
import hashlib
import os
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from aw_machine import target
from test_aw_marker import DAY, FLEET, MARKER, NEWER, OWNER, _left, _marker, _on, _reached
from test_aw_marker import _root as _their_root
from test_aw_marker import _slash as _their_slash
from test_aw_marker import job as job

from claude_vm.guest import marker, remote
from claude_vm.guest.helper import marker as verb
from claude_vm.ssh import runner

CONTROLLER = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
HANDED = marker.render("alpha", DAY, FLEET, controller=CONTROLLER)


def _kept(root: Path) -> None:
    """root and the folders _slash made under it, no group's or other's to write, whatever the umask: the walk refuses
    them otherwise (a lane's umask is 0002)."""
    for folder in (root, root / "var", root / "var" / "lib", root / "var" / "lib" / "agent-warehouse"):
        if folder.is_dir() and not folder.is_symlink():
            folder.chmod(0o755)


def _slash(tmp_path: Path, folder: bool = True) -> tuple[Path, Path]:
    root, name = _their_slash(tmp_path, folder)
    _kept(root)
    return root, name


def _root(tmp_path: Path) -> tuple[tuple[str, int, int], Path]:
    stand_in, name = _their_root(tmp_path)
    _kept(Path(stand_in[0]))
    return stand_in, name


def _digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _swap(root: Path, content: bytes, expect: str) -> tuple[int, dict]:
    return verb.swap(content, expect, str(root), OWNER)


# ---------------------------------------------------------------- the machine's side ----


def test_swap_writes_only_over_what_the_read_saw_and_says_what_stands_there_now(tmp_path) -> None:
    root, name = _slash(tmp_path, folder=False)
    mask = os.umask(0o077)
    try:
        assert _swap(root, MARKER, "absent") == (verb.DONE, {"changed": True})
    finally:
        os.umask(mask)
    assert stat.S_IMODE(name.parent.stat().st_mode) == 0o755 and stat.S_IMODE(name.stat().st_mode) == 0o644
    assert name.read_bytes() == MARKER and _left(name) == ["adopted"]
    assert _swap(root, HANDED, "absent") == (verb.DIFFERS, {"error": "differs", "now": _digest(MARKER)})
    assert name.read_bytes() == MARKER
    assert _swap(root, HANDED, _digest(MARKER)) == (verb.DONE, {"changed": True}) and name.read_bytes() == HANDED
    assert _swap(root, HANDED, _digest(HANDED)) == (verb.DONE, {"changed": False})
    assert verb.look(str(root), OWNER) == (verb.DONE, {"now": _digest(HANDED)})


def test_root_s_token_names_each_thing_at_the_name(tmp_path) -> None:
    root, name = _slash(tmp_path)
    cases = {
        "absent": lambda: None,
        _digest(MARKER): lambda: _marker(name),
        _digest(b"not a marker\n"): lambda: _marker(name, b"not a marker\n"),
        "unreadable:not-root-only": lambda: _marker(name, mode=0o666),
        "unreadable:too-big": lambda: _marker(name, b"x" * 5000),
        "unreadable:link": lambda: name.symlink_to(tmp_path / "elsewhere"),
        "unreadable:fifo": lambda: os.mkfifo(name),
        "unreadable:directory": lambda: name.mkdir(),
    }
    for token, make in cases.items():
        make()
        assert verb.look(str(root), OWNER) == (verb.DONE, {"now": token}), token
        assert marker.is_token(token), token
        if name.is_dir() and not name.is_symlink():
            name.rmdir()
        elif name.exists() or name.is_symlink():
            name.unlink()


def test_an_honest_replace_between_the_look_and_the_open_is_looked_at_again(tmp_path, monkeypatch) -> None:
    root, name = _slash(tmp_path)
    _marker(name)
    opened = os.open
    replaced: list[int] = []

    def replacing(path, flags, *args, **kwargs):
        if path == verb.NAME and len(replaced) < 2:
            replaced.append(1)
            (name.parent / "next").write_bytes(NEWER)
            (name.parent / "next").chmod(0o644)
            os.replace(name.parent / "next", name)
        return opened(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", replacing)
    assert verb.look(str(root), OWNER) == (verb.DONE, {"now": _digest(NEWER)}) and len(replaced) == 2
    replaced.clear()
    monkeypatch.setattr(verb, "LOOKS", 2)
    assert verb.look(str(root), OWNER) == (verb.DONE, {"now": "unreadable:changed"})


def test_the_walk_refuses_a_link_a_file_and_a_folder_others_may_write_on_the_way(tmp_path) -> None:
    def made(case: str) -> Path:
        root, name = _slash(tmp_path / case, folder=False)
        lib = name.parent.parent
        if case == "link":
            name.parent.symlink_to(tmp_path)
        elif case == "file":
            name.parent.write_bytes(b"x\n")
        elif case == "writable":
            name.parent.mkdir(mode=0o755)
            name.parent.chmod(0o775)
        elif case == "writable-lib":
            lib.chmod(0o777)
        elif case == "bare":
            (root / "var" / "lib").rmdir()
        return root

    refused = {
        "link": (verb.IN_THE_WAY, {"error": "link"}),
        "file": (verb.IN_THE_WAY, {"error": "not-a-directory"}),
        "writable": (verb.IN_THE_WAY, {"error": "unsafe-path"}),
        "writable-lib": (verb.IN_THE_WAY, {"error": "unsafe-path"}),
        "bare": (verb.FAILED, {"error": "ENOENT"}),
    }
    for case, answer in refused.items():
        root = made(case)
        assert _swap(root, MARKER, "absent") == answer, case
        assert verb.drop("absent", str(root), OWNER) == (answer if case != "bare" else (verb.DONE, {"changed": False}))
        looked = (verb.DONE, {"now": f"unreadable:{answer[1]['error']}" if case != "bare" else "absent"})
        assert verb.look(str(root), OWNER) == looked, case
    assert list((tmp_path / "bare" / "slash" / "var").iterdir()) == []


def test_a_folder_another_writer_made_first_is_taken_as_found(tmp_path, monkeypatch) -> None:
    root, name = _slash(tmp_path, folder=False)
    made = os.mkdir

    def beaten(path, mode=0o777, *, dir_fd=None):
        made(path, 0o755, dir_fd=dir_fd)
        raise FileExistsError(17, "File exists")

    monkeypatch.setattr(os, "mkdir", beaten)
    assert _swap(root, MARKER, "absent") == (verb.DONE, {"changed": True}) and name.read_bytes() == MARKER


def test_the_comparison_and_the_change_hold_the_folder_s_lock(tmp_path, monkeypatch) -> None:
    """X75's B1 and B2: two writers that read the same token. The first stops between its comparison and its change;
    the second, started then, waits on the folder's flock, and is refused with what the first wrote."""
    root, name = _slash(tmp_path)
    _marker(name)
    compared, go = threading.Event(), threading.Event()
    tokened = verb._token

    def held(folder, owner):
        now = tokened(folder, owner)
        if threading.current_thread().name == "first":
            compared.set()
            go.wait(10)
        return now

    monkeypatch.setattr(verb, "_token", held)
    answers: dict[str, tuple[int, dict]] = {}

    def writer(content: bytes) -> None:
        answers[threading.current_thread().name] = _swap(root, content, _digest(MARKER))

    first = threading.Thread(target=writer, args=(NEWER,), name="first")
    second = threading.Thread(target=writer, args=(HANDED,), name="second")
    first.start()
    assert compared.wait(10)
    second.start()
    second.join(0.3)
    waited = second.is_alive()
    go.set()
    first.join(10)
    second.join(10)
    assert waited, "the second writer did not wait for the first's lock"
    assert answers == {
        "first": (verb.DONE, {"changed": True}),
        "second": (verb.DIFFERS, {"error": "differs", "now": _digest(NEWER)}),
    }
    assert name.read_bytes() == NEWER and _left(name) == ["adopted"]


def test_a_dead_writer_s_temporary_file_is_swept_and_nothing_else(tmp_path) -> None:
    root, name = _slash(tmp_path)
    _marker(name)
    gone = subprocess.run([sys.executable, "-c", "import os; print(os.getpid())"], capture_output=True, check=True)
    dead = int(gone.stdout)
    left = {
        f".adopted.{dead}.0123456789abcdef": False,
        f".adopted.{os.getppid()}.0123456789abcdef": True,
        f".adopted.{dead}.tmp": True,
        "adopted.old": True,
    }
    for each in left:
        (name.parent / each).write_bytes(b"x\n")
    assert _swap(root, NEWER, _digest(MARKER)) == (verb.DONE, {"changed": True})
    assert _left(name) == sorted(["adopted", *(each for each, kept in left.items() if kept)])
    (name.parent / f".adopted.{dead}.fedcba9876543210").write_bytes(b"x\n")
    assert verb.drop(_digest(NEWER), str(root), OWNER) == (verb.DONE, {"changed": True})
    assert f".adopted.{dead}.fedcba9876543210" not in _left(name) and "adopted" not in _left(name)


def test_drop_removes_only_a_regular_file_the_comparison_accepted(tmp_path) -> None:
    root, name = _slash(tmp_path)
    _marker(name)
    assert verb.drop("absent", str(root), OWNER) == (verb.DIFFERS, {"error": "differs", "now": _digest(MARKER)})
    assert verb.drop(_digest(MARKER), str(root), OWNER) == (verb.DONE, {"changed": True}) and _left(name) == []
    assert verb.drop("absent", str(root), OWNER) == (verb.DONE, {"changed": False})
    name.symlink_to(tmp_path)
    assert verb.drop("unreadable:link", str(root), OWNER) == (verb.IN_THE_WAY, {"error": "link"}) and name.is_symlink()
    name.unlink()
    name.parent.rmdir()
    assert verb.drop(_digest(MARKER), str(root), OWNER) == (verb.DIFFERS, {"error": "differs", "now": "absent"})


def test_what_the_verbs_take_and_refuse_as_bad_requests(tmp_path, monkeypatch, capsys) -> None:
    root, _name = _slash(tmp_path)
    for expect in ("any", "sha256:" + "0" * 63, "sha256:" + "G" * 64, "unreadable:nope", "", 3, None):
        assert not verb.valid(expect), expect
        assert _swap(root, MARKER, expect) == (verb.BAD, {"error": "bad-request"}), expect  # type: ignore[arg-type]
        assert verb.drop(expect, str(root), OWNER) == (verb.BAD, {"error": "bad-request"}), expect
    assert _swap(root, MARKER[:-1], "absent") == (verb.BAD, {"error": "bad-request"})
    for token in ("absent", _digest(MARKER), "unreadable:unsafe-path", "unreadable:not-a-directory"):
        assert verb.valid(token) and marker.is_token(token), token
    monkeypatch.setattr(verb.signal, "setitimer", lambda *given: None)
    stand_in = {"root": str(root), "owner": list(OWNER)}
    assert verb.main("swap", stand_in) == verb.BAD
    assert verb.main("look", {**stand_in, "expect": "absent"}) == verb.BAD
    assert verb.main("drop", {**stand_in, "expect": "absent"}) == verb.DONE
    assert verb.main("look", stand_in) == verb.DONE
    assert capsys.readouterr().out.splitlines() == [
        '{"error": "bad-request"}',
        '{"error": "bad-request"}',
        '{"changed": false}',
        '{"now": "absent"}',
    ]


# ---------------------------------------------------------------- the person's side ----


def _answer(line: object, status: int = 0) -> remote.Answer:
    return remote.Answer(status, (line,), "")


def test_a_token_is_the_read_s_and_an_answer_is_held_to_its_words() -> None:
    read = marker.parse(MARKER)
    assert marker.token(marker.Absent()) == "absent" and marker.token(read) == _digest(MARKER)  # type: ignore[arg-type]
    assert marker.token(marker.parse(b"x\n")) == _digest(b"x\n")
    assert marker.token(marker.Unreadable("permission")) == "unreadable:permission"
    with pytest.raises(ValueError, match="SHA-256"):
        marker.token(marker.Fields(FLEET, marker.NONE))
    assert [marker.is_token(each) for each in ("absent", "any", "unreadable:content", "sha256:", 1)] == [
        True,
        False,
        False,
        False,
        False,
    ]
    assert marker.swapped_outcome(_answer({"error": "differs", "now": "absent"}, 3)) == marker.Differs("absent")
    assert marker.swapped_outcome(_answer({"changed": True})) == marker.Done(True)
    for line, status in (
        ({"error": "differs", "now": "\x1b[31m"}, 3),
        ({"error": "differs"}, 3),
        ({"error": "differs", "now": "absent", "more": 1}, 3),
    ):
        assert marker.swapped_outcome(_answer(line, status)) == marker.NotReached(marker.BAD_ANSWER), line
    assert marker.seen_outcome(_answer({"now": "unreadable:link"})) == marker.Seen("unreadable:link")
    assert marker.seen_outcome(_answer({"error": "EIO"}, 5)) == marker.Refused(5, "EIO")
    assert marker.seen_outcome(_answer({"now": "canary"})) == marker.NotReached(marker.BAD_ANSWER)
    assert marker.seen_outcome(_answer({"changed": True})) == marker.NotReached(marker.BAD_ANSWER)
    assert marker.described("absent") == "no marker"
    assert "permission" in marker.described("unreadable:permission")


def test_any_is_sent_only_after_a_read_the_account_could_not_make_and_a_token_only_of_the_read_shown(job) -> None:
    shown = marker.parse(MARKER)
    for expect, read in (
        ("any", shown),
        ("any", marker.Unreadable("link")),
        ("any", marker.Absent()),
        ("absent", shown),
        (_digest(NEWER), shown),
        ("absent", marker.NotReached("timeout")),
    ):
        with pytest.raises(runner.Refused):
            marker._expected(expect, read)
    assert marker._expected("any", marker.Unreadable("not-root-only")) == "any"
    assert marker._expected(_digest(MARKER), shown) == _digest(MARKER)
    nowhere: runner.Target = object()  # type: ignore[assignment]
    hidden = marker.Unreadable("permission")
    with pytest.raises(runner.Refused, match="says first"):
        asyncio.run(marker.drop(job, nowhere, "any", shown=hidden, env={}, password=None))
    with pytest.raises(runner.Refused, match="render made"):
        asyncio.run(marker.swap(job, nowhere, b"x\n", "absent", shown=marker.Absent(), env={}, password=None))


def test_swapped_and_dropped_through_the_helper_and_a_typed_name_says_what_root_sees_first(
    tmp_path, engine_guard, job
) -> None:
    alpha = _reached(tmp_path, engine_guard)
    stand_in, name = _root(tmp_path)
    on = {**_on(), "stand_in": stand_in}
    changed = {**on, "become_exe": "sudo", "password": None}
    first = asyncio.run(marker.read(job, target(alpha), **on))
    assert first == marker.Absent()
    assert asyncio.run(marker.swap(job, target(alpha), MARKER, "absent", shown=first, **changed)) == marker.Done(True)
    read = asyncio.run(marker.read(job, target(alpha), **on))
    assert isinstance(read, marker.Fields)
    stale = asyncio.run(marker.swap(job, target(alpha), HANDED, "absent", shown=first, **changed))
    assert stale == marker.Differs(_digest(MARKER)) and name.read_bytes() == MARKER
    name.chmod(0o200)
    hidden = asyncio.run(marker.read(job, target(alpha), **on))
    assert hidden == marker.Unreadable("permission")
    said: list[str] = []
    began = time.monotonic()
    typed = asyncio.run(marker.swap(job, target(alpha), HANDED, "any", shown=hidden, said=said.append, **changed))
    assert typed == marker.Done(True) and said == ["unreadable:permission"], (typed, said)
    assert name.read_bytes() == HANDED and time.monotonic() - began < 15
    read = asyncio.run(marker.read(job, target(alpha), **on))
    assert isinstance(read, marker.Fields)
    dropped = asyncio.run(marker.drop(job, target(alpha), marker.token(read), shown=read, **changed))
    assert dropped == marker.Done(True)
    assert _left(name) == []
    assert [entry["n"] for entry in alpha.sudo_calls()] == [True] * 5


# ---------------------------------------------------------------- the controller writes no marker ----

CONTROL = Path(__file__).resolve().parents[2] / "lib" / "claude_vm" / "control"
# Modules of control/ that run at the person's computer, where its hand-over's compare-and-write may stand: none yet.
AT_THE_COMPUTER: frozenset[str] = frozenset()


def _marker_uses(tree: ast.AST) -> set[str]:
    """Each way a module reaches the marker other than guest/marker.py's read: a call of any other function of it by
    its module's name, a verb of the helper's or the marker's path by its words, an import of the helper's files."""
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "marker":
            if node.attr in ("write", "remove", "swap", "drop", "look", "read_outcome", "read_line"):
                found.add(f"marker.{node.attr}")
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if node.value.startswith("marker-") or marker.PATH in node.value or "agent-warehouse/adopted" in node.value:
                found.add(repr(node.value))
        if isinstance(node, ast.ImportFrom) and "helper" in (node.module or "").split("."):
            found.add(f"from {node.module}")
    return found


def test_no_module_of_the_controller_writes_or_removes_a_marker_or_reads_it_but_by_j5_s_read() -> None:
    """card L20: the controller's step is a read of the marker by guest/marker.py's read and sudo -n true; the person's
    computer rewrites it, through swap alone, from a module of AT_THE_COMPUTER."""
    found = {}
    for path in sorted(CONTROL.rglob("*.py")):
        name = str(path.relative_to(CONTROL.parent))
        uses = _marker_uses(ast.parse(path.read_text(), name))
        if name in AT_THE_COMPUTER:
            uses -= {"marker.swap", "marker.drop"}
        if uses:
            found[name] = sorted(uses)
    assert found == {}, found
    planted = ast.parse("from claude_vm.guest import marker\nmarker.write(job, at, data)\nmarker.read(job, at)\n")
    assert _marker_uses(planted) == {"marker.write"}
    planted = ast.parse("from claude_vm.guest.helper import marker_read\nx = 'marker-read'\n")
    assert _marker_uses(planted) == {"from claude_vm.guest.helper", "'marker-read'"}
