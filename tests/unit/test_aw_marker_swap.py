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
import functools
import hashlib
import importlib
import os
import shutil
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
from claude_vm.guest.helper import runlock as hold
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


WALKED_TO = {"marker": verb.FOLDER, "run-lock": hold.FOLDER}
MODES = {"group": 0o775, "other": 0o757, "open": 0o777}


def _planted(base: Path, folders: tuple[str, ...], case: str) -> tuple[Path, Path]:
    """A stand-in / under base, with folders but the last made at 0755 and case planted on the way: a link at a folder
    (into a tree of base's elsewhere/ that mirrors what lies below it), a file at the last, a folder at a mode of
    MODES, one there to be seen as another's (owned), / at 0757, or the folder before the last missing (bare)."""
    root, elsewhere = base / "slash", base / "elsewhere"
    for depth in range(len(folders)):
        root.joinpath(*folders[:depth]).mkdir(parents=True, exist_ok=True)
        root.joinpath(*folders[:depth]).chmod(0o755)
    elsewhere.mkdir()
    elsewhere.chmod(0o755)
    kind, _, name = case.partition("-")
    if kind == "link":
        depth = folders.index(name) + 1
        to = elsewhere / "to"
        for below in range(depth, max(depth + 1, len(folders))):
            to.joinpath(*folders[depth:below]).mkdir(parents=True, exist_ok=True)
            to.joinpath(*folders[depth:below]).chmod(0o755)
        at = root.joinpath(*folders[:depth])
        if at.exists():
            shutil.rmtree(at)
        at.symlink_to(to)
    elif case == "file":
        root.joinpath(*folders).write_bytes(b"x\n")
    elif case == "other-root":
        root.chmod(0o757)
    elif kind in (*MODES, "owned"):
        at = root.joinpath(*folders[: folders.index(name) + 1])
        at.mkdir(exist_ok=True)
        at.chmod(MODES.get(kind, 0o755))
    elif case == "bare":
        root.joinpath(*folders[:-1]).rmdir()
    return root, elsewhere


def _another_s(folder: Path):
    """os.fstat, but folder seen as one past the test's own uid's."""
    seeing, inode = os.fstat, folder.stat().st_ino

    def fstat(descriptor: int) -> os.stat_result:
        seen = seeing(descriptor)
        return os.stat_result((*seen[:4], seen.st_uid + 1, *seen[5:10])) if seen.st_ino == inode else seen

    return fstat


def _walk_answers(walk: str, root: Path, owner: tuple[int, int]) -> list[object]:
    if walk == "run-lock":
        found = hold.opened(str(root), owner)
        if isinstance(found, int):
            os.close(found)
        return [found]
    swapped, dropped = verb.swap(MARKER, "absent", str(root), owner), verb.drop("absent", str(root), owner)
    return [swapped, dropped, verb.look(str(root), owner)]


@pytest.mark.parametrize("walk", WALKED_TO)
def test_the_walk_refuses_a_link_a_file_and_a_folder_another_may_write_or_own_on_the_way(
    tmp_path, monkeypatch, walk
) -> None:
    """Review 616's H1 and 624's L4, over both walks of walk.py (review 625's H2): a link at each folder; a folder at
    0757 (other's bit alone) at /, at each folder, and one at 0775 or 0777; / not the expected owner's, and each folder
    seen as another's by its fstat; each refused, nothing written. The marker's verbs answer alike; the lock's open."""
    folders = WALKED_TO[walk]
    linked, unsafe = (verb.IN_THE_WAY, {"error": "linked-folder"}), (verb.IN_THE_WAY, {"error": "unsafe-path"})
    refused = {f"link-{name}": linked for name in folders} | {f"other-{name}": unsafe for name in folders}
    refused |= {f"owned-{name}": unsafe for name in folders}
    refused |= {
        "file": (verb.IN_THE_WAY, {"error": "not-a-directory"}),
        f"group-{folders[-1]}": unsafe,
        f"open-{folders[-2]}": unsafe,
        "other-root": unsafe,
        "another-owner": unsafe,
        "bare": (verb.FAILED, {"error": "ENOENT"}),
    }
    for case, answer in refused.items():
        root, elsewhere = _planted(tmp_path / case, folders, case)
        before = sorted(elsewhere.rglob("*"))
        owner = (OWNER[0] + 1, OWNER[1]) if case == "another-owner" else OWNER
        if walk == "marker" and case == "bare":
            expected = [answer, (verb.DONE, {"changed": False}), (verb.DONE, {"now": "absent"})]
        elif walk == "marker":
            expected = [answer, answer, (verb.DONE, {"now": f"unreadable:{answer[1]['error']}"})]
        else:
            expected = [answer]
        with monkeypatch.context() as seeing:
            if case.startswith("owned-"):
                seeing.setattr(os, "fstat", _another_s(root.joinpath(*folders[: folders.index(case[6:]) + 1])))
            assert _walk_answers(walk, root, owner) == expected, case
        assert sorted(elsewhere.rglob("*")) == before, (case, "nothing is written through it")
        if case in ("bare", "another-owner"):
            assert not root.joinpath(*folders).exists(), case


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


@pytest.mark.parametrize("plain", ["write", "remove"])
def test_a_plain_write_or_remove_waits_out_a_swap_s_comparison_and_change(tmp_path, monkeypatch, plain) -> None:
    """Review 616's L1: marker-write and marker-remove take the folder's flock as a swap does, so neither lands
    between a swap's comparison and its change, where the swap would write over it uncompared."""
    root, name = _slash(tmp_path)
    _marker(name)
    compared, go = threading.Event(), threading.Event()
    tokened = verb._token

    def held(folder, owner):
        now = tokened(folder, owner)
        compared.set()
        go.wait(10)
        return now

    monkeypatch.setattr(verb, "_token", held)
    answers: dict[str, tuple[int, dict]] = {}
    swapping = threading.Thread(target=lambda: answers.__setitem__("swap", _swap(root, NEWER, _digest(MARKER))))
    doing = verb.write if plain == "write" else verb.remove
    given = (HANDED,) if plain == "write" else ()
    plainly = threading.Thread(target=lambda: answers.__setitem__(plain, doing(*given, str(root), OWNER)))
    swapping.start()
    assert compared.wait(10)
    plainly.start()
    plainly.join(0.3)
    waited = plainly.is_alive()
    go.set()
    swapping.join(10)
    plainly.join(10)
    assert waited, f"a plain {plain} did not wait for the swap's lock"
    assert answers == {"swap": (verb.DONE, {"changed": True}), plain: (verb.DONE, {"changed": True})}
    assert (name.read_bytes() == HANDED) if plain == "write" else not name.exists()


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


def test_a_sweep_that_fails_is_answered_and_a_change_whose_folder_fsync_fails_is_made(tmp_path, monkeypatch) -> None:
    """Review 616's L2 and L3: listdir's OSError answers 5 with its errno, as drop's; a failed fsync of the folder after
    the rename or unlink answers the change made, which it is."""
    root, name = _slash(tmp_path)
    _marker(name)
    listed = os.listdir

    def failing(*_args):
        raise OSError(5, "EIO")

    monkeypatch.setattr(os, "listdir", failing)
    assert _swap(root, NEWER, _digest(MARKER)) == (verb.FAILED, {"error": "EIO"})
    assert verb.drop(_digest(MARKER), str(root), OWNER) == (verb.FAILED, {"error": "EIO"})
    monkeypatch.setattr(os, "listdir", listed)
    synced = os.fsync

    def folder_fails(descriptor: int) -> None:
        if stat.S_ISDIR(os.fstat(descriptor).st_mode):
            raise OSError(5, "EIO")
        synced(descriptor)

    monkeypatch.setattr(os, "fsync", folder_fails)
    assert _swap(root, NEWER, _digest(MARKER)) == (verb.DONE, {"changed": True}) and name.read_bytes() == NEWER
    assert verb.drop(_digest(NEWER), str(root), OWNER) == (verb.DONE, {"changed": True}) and _left(name) == []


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
    assert verb.TOKEN_REASONS == marker.REASONS | marker.WALKED, "review 616's L7: both sides' token words are one"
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
# Modules of control/ that run at the person's computer, where its hand-over's compare-and-write may stand (card L20b),
# and the retire's rewrite of a machine's marker to none, after a take-over too, which writes no marker (card L25e).
AT_THE_COMPUTER: frozenset[str] = frozenset({"control/adopted.py", "control/retire_machines.py"})
# Modules of control/ that may import the hand-over, and so reach its swap (review 617's M3): card L20f's two, and
# card L44b's adoption at a client.
ADOPTED_BY: frozenset[str] = frozenset(
    {"control/bootstrap.py", "control/client/handing.py", "control/client/adopting.py"}
)


MARKER_MODULE, HELPER, ADOPTED = "claude_vm.guest.marker", "claude_vm.guest.helper", "claude_vm.control.adopted"
REACHING = frozenset(
    {"write", "remove", "swap", "drop", "look", "read_outcome", "read_line", "_changed", "_compared"}
    | {"WRITE", "REMOVE", "SWAP", "DROP", "LOOK", "READ", "PATH"}
)


@functools.cache
def _reaches(whole: str) -> str | None:
    """The name of REACHING a dotted name reaches the marker's module by, resolved in this process: whatever module
    binds guest/marker.py under its own name (review 624's L1); None where it reaches none."""
    parts = whole.split(".")
    for cut in range(len(parts), 0, -1):
        try:
            found: object = importlib.import_module(".".join(parts[:cut]))
        except Exception:
            continue
        for part in parts[cut:]:
            if found is marker:
                return part if part in REACHING else None
            found = getattr(found, part, None)
        return None
    return None


def _docstrings(tree: ast.AST) -> set[int]:
    return {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Module | ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
    }


def _the_path(text: str) -> bool:
    """Whether text names the marker by its path or a part of it: the path, its folder, or adopted as a file's name."""
    folder, _, name = marker.PATH.rpartition("/")
    return folder in text or "agent-warehouse/adopted" in text or text.rpartition("/")[2] == name


def _absolute(node: ast.ImportFrom, module: str) -> str:
    if not node.level:
        return node.module or ""
    base = module.split(".")[: -node.level]
    return ".".join([*base, node.module] if node.module else base)


def _dotted(node: ast.expr) -> list[str] | None:
    names = []
    while isinstance(node, ast.Attribute):
        names.append(node.attr)
        node = node.value
    return [node.id, *reversed(names)] if isinstance(node, ast.Name) else None


def _marker_uses(tree: ast.AST, module: str = "claude_vm.control.planted") -> set[str]:
    """Each way a module (its dotted name, __init__ kept) reaches the marker but by guest/marker.py's read: a name of
    REACHING by any name an import binds, an import of the helper's files or of the hand-over (ADOPTED), a verb of the
    helper's or the path by its words or path (never a docstring's prose), as J6's and J18's scans resolve imports and
    aliases; marker.<REACHING> whatever binds marker."""
    found, bound, prose = set(), {"marker": MARKER_MODULE}, _docstrings(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                head = alias.name.split(".")[0]
                bound[alias.asname or head] = alias.name if alias.asname else head
                if f"{alias.name}.".startswith(f"{HELPER}."):
                    found.add(f"import {alias.name}")
                if f"{alias.name}.".startswith(f"{ADOPTED}."):
                    found.add(f"import {ADOPTED}")
        elif isinstance(node, ast.ImportFrom):
            whole = _absolute(node, module)
            for alias in node.names:
                bound[alias.asname or alias.name] = f"{whole}.{alias.name}"
                if f"{whole}.{alias.name}.".startswith(f"{HELPER}."):
                    found.add(f"import {whole}.{alias.name}")
                if f"{whole}.{alias.name}.".startswith(f"{ADOPTED}."):
                    found.add(f"import {ADOPTED}")
                if whole == MARKER_MODULE and (alias.name in REACHING or alias.name == "*"):
                    found.add(f"marker.{alias.name}")
    for node in ast.walk(tree):
        names = _dotted(node) if isinstance(node, ast.Attribute) else None
        if names and names[0] == "marker" and len(names) > 1 and names[1] in REACHING:
            found.add(f"marker.{names[1]}")
        if names and names[0] in bound:
            whole = ".".join([bound[names[0]], *names[1:]])
            if reached := _reaches(whole):
                found.add(f"marker.{reached}")
            if f"{whole}.".startswith(f"{ADOPTED}."):
                found.add(f"import {ADOPTED}")
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in prose:
            if node.value.startswith("marker-") or _the_path(node.value):
                found.add(repr(node.value))
    return found


def test_no_module_of_the_controller_writes_or_removes_a_marker_or_reads_it_but_by_j5_s_read() -> None:
    """card L20: the controller's step is a read of the marker by guest/marker.py's read and sudo -n true; the person's
    computer rewrites it, through swap alone, from a module of AT_THE_COMPUTER, which no module of control/ but those of
    ADOPTED_BY imports."""
    found = {}
    for path in sorted(CONTROL.rglob("*.py")):
        name = str(path.relative_to(CONTROL.parent))
        module = ".".join(path.relative_to(CONTROL.parents[1]).with_suffix("").parts)
        uses = _marker_uses(ast.parse(path.read_text(), name), module)
        if name in AT_THE_COMPUTER:
            uses -= {"marker.swap"}
        if name in ADOPTED_BY:
            uses -= {f"import {ADOPTED}"}
        if uses:
            found[name] = sorted(uses)
    assert found == {}, found
    planted = {
        "from claude_vm.guest import marker\nmarker.write(job, at, data)\nmarker.read(job, at)\n": {"marker.write"},
        "from claude_vm.guest.marker import write\nwrite(job, at, data)\n": {"marker.write"},
        "from claude_vm.guest.marker import remove as gone, read\n": {"marker.remove"},
        "from claude_vm.guest import marker as m\nm.write(job, at, data)\n": {"marker.write"},
        "from ..guest import marker as m\nm.drop(job, at, token)\n": {"marker.drop"},
        "from .. import guest\nguest.marker.swap(job, at, data, token)\n": {"marker.swap"},
        "import claude_vm.guest.marker\nclaude_vm.guest.marker.remove(job, at)\n": {"marker.remove"},
        "import claude_vm.guest.marker as m\nm.LOOK\n": {"marker.LOOK"},
        "from claude_vm.guest import marker, remote\nremote.helper(job, at, marker.WRITE, stdin=data)\n": {
            "marker.WRITE"
        },
        "import claude_vm.guest.helper.marker\n": {"import claude_vm.guest.helper.marker"},
        "from claude_vm.guest import helper\n": {"import claude_vm.guest.helper"},
        "from ..guest.helper import marker_read\nx = 'marker-read'\n": {
            "import claude_vm.guest.helper.marker_read",
            "'marker-read'",
        },
        "from claude_vm.guest import marker\ncommand = f'sudo rm -f {marker.PATH}'\n": {"marker.PATH"},
        "import os\nos.unlink(os.path.join('/var/lib/agent-warehouse', 'adopted'))\n": {
            "'/var/lib/agent-warehouse'",
            "'adopted'",
        },
        "from claude_vm.engine.adoption import marker\nmarker.write(job, at, data)\n": {"marker.write"},
        "from claude_vm.engine import deploy\ndeploy.marker.remove(job, at)\n": {"marker.remove"},
        "from claude_vm.guest import marker, remote\nremote.helper(job, at, marker.READ)\n": {"marker.READ"},
        "import os\nfrom claude_vm.control import names\nos.unlink(os.path.join(names.STATE, 'adopted'))\n": {
            "'adopted'"
        },
        "import os\nos.path.join('/var/lib', 'agent-warehouse', 'adopted')\n": {"'adopted'"},
        "from pathlib import Path\nPath('/var/lib') / 'agent-warehouse' / 'adopted'\n": {"'adopted'"},
        '"""agent-warehouse hands each adopted machine over."""\n': set(),
        "unit = 'Description=agent-warehouse: the hand-over of adopted machines'\n": set(),
        "from claude_vm.guest import marker\nmarker._changed('marker-remove', job, at)\n": {
            "marker._changed",
            "'marker-remove'",
        },
        "from claude_vm.guest import marker\nmarker.read(job, at)\nmarker.Fields\n": set(),
        # Review 627's L3: the floor rule, marker.<REACHING> whatever binds marker: a parameter's, and a name another
        # module's import binds, which no rule of the bindings reaches.
        "def f(marker):\n    marker.write(b'')\n": {"marker.write"},
        "from claude_vm.control import planted as marker\nmarker.remove(job, at)\n": {"marker.remove"},
        "async def f(over):\n    from . import adopted\n\n    await adopted.Over.swap(over, b'', 'absent', None)\n": {
            f"import {ADOPTED}"
        },
        "from claude_vm.control.adopted import handed\n": {f"import {ADOPTED}"},
        "import claude_vm.control.adopted\n": {f"import {ADOPTED}"},
        "from .. import control\ncontrol.adopted.one\n": {f"import {ADOPTED}"},
    }
    for code, uses in planted.items():
        assert _marker_uses(ast.parse(code), "claude_vm.control.planted") == uses, code
