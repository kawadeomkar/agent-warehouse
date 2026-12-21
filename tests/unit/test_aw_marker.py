"""The adoption marker: its three lines, the fourth that says its first whole configure succeeded (card J7e), and its
read, write and remove by the helper's verbs marker-read, marker-write and marker-remove (lib/claude_vm/guest/marker.py
and guest/helper/marker.py, its read guest/helper/marker_read.py's, which aw status's probe carries too;
docs/architecture/engine/10-guest.md §16.10).

The verbs run as the test's own account against a folder of the test's own that stands for `/`, the expected owner the
account itself (marker.py's `stand_in`, which no code of the product passes): in this process where a table holds the
cases, in a Python of the test's where a case needs a process of its own (what the reader opens, the verb's own time,
the helper's floor), and through F2's `helper` with F30's stand-in machine, ssh and sudo where the person's side is
held. Root's half - the folder made root's, `fchown 0:0`, a character and a block device, readers racing two writers -
is the `marker` Molecule scenario's (molecule/marker/, docs/architecture/testing.md §11.3).

- Reading (M-2's cases): a normal marker; no file; no folder; a link to another fleet's marker, to a file of secrets,
  to itself, to /dev/zero, each `link` and its target never opened; a FIFO, one held open too; a directory, a socket;
  8 MiB, a sparse file, a 5000-byte line; mode 0200 (`permission`); a file of another owner's or one others may write
  (`not-root-only`), the account's own read for root too; a folder the account may not search (`permission`); the
  name replaced or removed between the look and the open (`changed`); every content case `content`.
- Writing: written whole and read back; again, `changed: false`; the folder made at 0755 under a umask of 0077; over a
  link (the link replaced, its target unchanged) and a FIFO; over a directory, refused; the disk full, the old marker
  whole and no temporary file left; a remove of a link refused; the verb's own time, exit 9 and no line, and no
  temporary file left where it ends a write; a folder already there keeps its mode and owner.
- The person's side: each outcome held to its fixed words, whatever a machine answers; with a stand-in python3, endless
  output, one byte a second, endless standard error, a child that keeps the channel open, nesting past the bound, each
  not reached at its bound, and the verb's own exit 9 `NotReached("timeout")`.
- sudo: -n first; the password only after its refusal, in no process's arguments, no event and no file; a wrong one
  tried once; a refusal in sudo's own words.
- V2-10: no module but guest/remote.py sends a program to a machine, and the marker is reached through its helper.
- base-read (card J8): the family os-release names, the first of its two files, uname's machine and the userland's
  bits; its answers held to their words; and `base_refusal`, layer 1's raw base check worded for a machine, by a table.
"""

from __future__ import annotations

import ast
import asyncio
import base64
import datetime
import errno
import functools
import json
import os
import socket
import stat
import struct
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from aw_kit import searched_for
from aw_machine import Machine, filed, machine, ssh_stand_in, target
from harness import REPO, _executable
from test_aw_guest_helper import FLOOR, FLOOR_CHECK, _floor_python, _ran

from claude_vm.fleet import paths
from claude_vm.guest import bundle, marker, remote
from claude_vm.guest.helper import marker as verb
from claude_vm.guest.helper import marker_read as reader
from claude_vm.runs import job as jobs
from claude_vm.secret import Secret
from claude_vm.ssh import runner

FLEET = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
OTHER_FLEET = "0b9e8d7c-6f5a-4b3c-9d2e-1f0a9b8c7d6e"
CONTROLLER = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
DAY = datetime.date(2026, 12, 6)
MARKER = marker.render("alpha", DAY, FLEET)
NEWER = marker.render("alpha", datetime.date(2026, 12, 7), FLEET)
SECRET = b"canary-a-secret-the-reader-never-opens\n"
VERB_FILE = REPO / "lib" / "claude_vm" / "guest" / "helper" / "marker.py"
READER_FILE = REPO / "lib" / "claude_vm" / "guest" / "helper" / "marker_read.py"
WALK_FILE = REPO / "lib" / "claude_vm" / "guest" / "helper" / "walk.py"
# What a Python of the test's own runs first: the verbs' reading half and the walk defined as the helper's script
# defines them, then the verbs' file as marker, which imports them (verb).
LOADED = f"""
import importlib.util, sys
for name in ("ansible", "ansible.module_utils"):
    sys.modules[name] = type(sys)(name)
for name, path in (
    ("ansible.module_utils.marker_read", {str(READER_FILE)!r}),
    ("ansible.module_utils.walk", {str(WALK_FILE)!r}),
    ("marker", {str(VERB_FILE)!r}),
):
    spec = importlib.util.spec_from_file_location(name, path)
    sys.modules[name] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sys.modules[name])
verb = sys.modules["marker"]
"""
LIB = REPO / "lib" / "claude_vm"
OWNER = (os.getuid(), os.getgid())
RIGHT = "the-right-one"
WRONG = "not-the-right-one"
SHORT = runner.Limits(seconds=3)
FLOOR_SAID = "its Python is older than the helper's floor, Python 3.10"
LINES_SAID = "it sent more than 4096 lines"
BRACKETS = "head -c 60000 /dev/zero | tr '\\0' '['\nhead -c 60000 /dev/zero | tr '\\0' ']'\necho\n"


@pytest.fixture
def job(home: Path) -> Iterator[jobs.Job]:
    """A job of this process's own, as a run that starts the runner's children has; dropped after the test."""
    made = jobs.create(
        paths.jobs_dir(paths.home(REPO)), "status", "status alpha", None, ["alpha"], {"kind": "terminal"}, True
    )
    yield made
    jobs.drop(made)


def _slash(tmp_path: Path, folder: bool = True) -> tuple[Path, Path]:
    """A folder of the test's own that stands for /, with var/lib in it and the marker's folder where folder: the
    stand-in root and the marker's name under it."""
    root = tmp_path / "slash"
    (root / "var" / "lib").mkdir(parents=True)
    if folder:
        (root / "var" / "lib" / "agent-warehouse").mkdir(mode=0o755)
    return root, root.joinpath(*reader.FOLDER, reader.NAME)


def _marker(name: Path, data: bytes = MARKER, mode: int = 0o644) -> None:
    name.write_bytes(data)
    name.chmod(mode)


def _present(data: bytes) -> dict:
    return {"state": "present", "data": base64.b64encode(data).decode("ascii")}


def _unreadable(reason: str) -> dict:
    return {"state": "unreadable", "reason": reason}


def _left(name: Path) -> list[str]:
    return sorted(each.name for each in name.parent.iterdir())


# ---------------------------------------------------------------- the three lines ----


def test_render_writes_the_three_lines_and_refuses_a_value_off_its_pattern() -> None:
    assert MARKER == f"adopted as alpha on 2026-12-06\nfleet={FLEET}\ncontroller=none\n".encode()
    assert marker.parse(MARKER) == marker.Fields(FLEET, marker.NONE)
    for name, date, fleet in (
        ("al pha", DAY, FLEET),
        ("-alpha", DAY, FLEET),
        ("alpha\n", DAY, FLEET),
        ("alpha", "2026-12-06", FLEET),
        ("alpha", DAY, FLEET.upper()),
        ("alpha", DAY, f"{FLEET}\ncontroller={CONTROLLER}"),
        ("a" * 5000, DAY, FLEET),
    ):
        with pytest.raises(ValueError, match=r"\Aa marker "):
            marker.render(name, date, fleet)  # type: ignore[arg-type]


def test_parse_takes_the_three_lines_alone_and_anything_else_is_content() -> None:
    first = b"adopted as alpha on 2026-12-06\n"
    fleet, none = f"fleet={FLEET}\n".encode(), b"controller=none\n"
    assert marker.parse(first + fleet + f"controller={CONTROLLER}\n".encode()) == marker.Fields(FLEET, CONTROLLER)
    for data in (
        MARKER[:-1],
        MARKER.replace(b"alpha", b"al\x00pha"),
        first + fleet + fleet + none,
        first + none + fleet,
        fleet + first + none,
        MARKER.replace(b"\n", b"\r\n"),
        MARKER.replace(b"alpha", b"\x1b[31malpha"),
        b"",
        b"\n",
        f"adopted by fleet {FLEET}\n".encode(),
        first + fleet + none + b"\n",
        first + fleet.upper() + none,
        first + fleet + b"controller=\n",
        first + fleet + b"controller=None\n",
        b"adopted as alpha on 2026-12-6\n" + fleet + none,
        b"adopted  as alpha on 2026-12-06\n" + fleet + none,
        b"adopted as alpha on 2026-12-06 \n" + fleet + none,
        first + b"fleet:" + FLEET.encode() + b"\n" + none,
        MARKER.replace(b"alpha", "älpha".encode()),
        MARKER + b"x" * 4096 + b"\n",
    ):
        assert marker.parse(data) == marker.Unreadable(marker.CONTENT), data[:80]
    with pytest.raises(TypeError):
        marker.parse(MARKER.decode())  # type: ignore[arg-type]


def test_a_fourth_line_says_the_first_whole_configure_and_a_marker_of_this_fleet_without_it_is_unfinished() -> None:
    # Card J7e: render's configured day is the fourth line, parse gives both days beside the two fields, which alone
    # are compared; any other fourth line, or a day off the calendar, is content; unfinished is this fleet's marker,
    # controller=none, with no fourth line, whoever wrote it.
    done = datetime.date(2026, 12, 9)
    four = marker.render("alpha", DAY, FLEET, configured=done)
    assert four == MARKER + b"configured=2026-12-09\n"
    read = marker.parse(four)
    assert read == marker.Fields(FLEET, marker.NONE) and (read.adopted, read.configured) == (DAY, done), read
    assert marker.parse(MARKER).configured is None and marker.parse(MARKER).adopted == DAY
    for data in (
        MARKER + b"configured=2026-12-32\n",
        MARKER + b"configured=2026-12-9\n",
        MARKER + b"configured=\n",
        MARKER + b"configured=2026-12-09 \n",
        MARKER + b"finished=2026-12-09\n",
        MARKER + b"configured=2026-12-09\nconfigured=2026-12-09\n",
        MARKER[:-1] + b"\nconfigured=2026-12-09",
    ):
        assert marker.parse(data) == marker.Unreadable(marker.CONTENT), data
    with pytest.raises(ValueError, match=r"\Aa marker "):
        marker.render("alpha", DAY, FLEET, configured="2026-12-09")  # type: ignore[arg-type]
    other = marker.render("alpha", DAY, OTHER_FLEET)
    named = MARKER.replace(b"controller=none", f"controller={CONTROLLER}".encode())
    cases = {MARKER: True, four: False, other: False, named: False, b"": False}
    assert {data: marker.unfinished(FLEET, marker.parse(data)) for data in cases} == cases
    assert not marker.unfinished(FLEET, marker.Absent()) and not marker.unfinished(FLEET, marker.NotReached("x"))


# ---------------------------------------------------------------- the verbs, read ----


def _reading_cases(tmp_path: Path) -> tuple[Path, dict[str, dict], list[int]]:
    """Each reading case of M-2's that stat and open show the account, a stand-in root of its own each: its root, by
    case, to what marker-read answers; and the descriptors the test holds open (a FIFO's reader), to close."""
    expected: dict[str, dict] = {}
    held: list[int] = []
    other = tmp_path / "elsewhere"
    other.mkdir()
    (other / "adopted").write_bytes(marker.render("alpha", DAY, OTHER_FLEET))
    (other / "secrets").write_bytes(SECRET)

    def case(name: str, answer: dict, folder: bool = True) -> Path:
        expected[name] = answer
        return _slash(tmp_path / name, folder)[1]

    _marker(case("a normal marker", _present(MARKER)))
    case("no file", {"state": "absent"})
    case("no folder", {"state": "absent"}, folder=False)
    case("another fleet's marker, linked", _unreadable("link")).symlink_to(other / "adopted")
    case("a file of secrets, linked", _unreadable("link")).symlink_to(other / "secrets")
    looped = case("a link to itself", _unreadable("link"))
    looped.symlink_to(looped)
    case("dev-zero, linked", _unreadable("link")).symlink_to("/dev/zero")
    os.mkfifo(case("a FIFO", _unreadable("fifo")), 0o644)
    fifo = case("a FIFO held open", _unreadable("fifo"))
    os.mkfifo(fifo, 0o644)
    held.append(os.open(fifo, os.O_RDONLY | os.O_NONBLOCK))
    case("a directory", _unreadable("directory")).mkdir()
    _marker(case("8 MiB", _unreadable("too-big")), b"x\n" * (4 * 1024 * 1024))
    sparse = case("a sparse file", _unreadable("too-big"))
    _marker(sparse, b"")
    os.truncate(sparse, 1024 * 1024 * 1024)
    _marker(case("a 5000-byte line", _unreadable("too-big")), b"x" * 4999 + b"\n")
    _marker(case("4096 bytes", _present(b"x" * 4095 + b"\n")), b"x" * 4095 + b"\n")
    _marker(case("mode 0200", _unreadable("permission")), mode=0o200)
    _marker(case("others may write it", _unreadable("not-root-only")), mode=0o666)
    _marker(case("its group may write it", _unreadable("not-root-only")), mode=0o664)
    case("a file where the folder is", _unreadable("not-a-regular-file"), folder=False).parent.write_bytes(MARKER)
    # The socket's own name, shorter than a path to it could be (AF_UNIX's 104 bytes on macOS).
    sock = case("a socket", _unreadable("socket"))
    here = os.getcwd()
    os.chdir(sock.parent)
    try:
        bound = socket.socket(socket.AF_UNIX)
        bound.bind(sock.name)
        bound.close()
    finally:
        os.chdir(here)
    return tmp_path, expected, held


def test_marker_read_answers_each_case_and_opens_nothing_but_a_regular_file_of_the_owner_s(tmp_path) -> None:
    folder, expected, held = _reading_cases(tmp_path)
    # In a Python of its own, an audit hook (PEP 578) set once the verb is loaded: each case's answer, and every open.
    program = f"""
import importlib.util, json, sys
spec = importlib.util.spec_from_file_location("marker_read", {str(READER_FILE)!r})
reader = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reader)
opened = []
sys.addaudithook(lambda event, args: event == "open" and opened.append(str(args[0])))
found = {{}}
for case in {sorted(expected)!r}:
    before = len(opened)
    answer = reader.read(str({str(folder)!r} + "/" + case + "/slash"), {list(OWNER)!r})
    found[case] = [answer, opened[before:]]
print(json.dumps(found))
"""
    try:
        ran = subprocess.run([sys.executable, "-I", "-c", program], capture_output=True, timeout=60, check=False)
    finally:
        for descriptor in held:
            os.close(descriptor)
    assert (ran.returncode, ran.stderr) == (0, b""), ran.stderr.decode()[-3000:]
    found = json.loads(ran.stdout)
    assert {case: answer for case, (answer, _) in found.items()} == expected
    names = {case: str(folder / case / "slash" / "var" / "lib" / "agent-warehouse" / "adopted") for case in expected}
    opens = {case: opened for case, (_, opened) in found.items() if opened}
    assert opens == {case: [names[case]] for case in ("a normal marker", "4096 bytes", "mode 0200")}, opens


def test_the_name_replaced_or_removed_between_the_look_and_the_open_is_changed(tmp_path, monkeypatch) -> None:
    # Review 557's F3 and F5 each fail it: the name gone at the open is no marker absent, and a regular file put in
    # its place is no marker read.
    root, name = _slash(tmp_path)
    looked = os.lstat
    other = name.with_name("other")
    between = {
        "a marker of its own": lambda: (_marker(other), os.replace(other, name)),
        "a link": lambda: (other.symlink_to(tmp_path / "elsewhere"), os.replace(other, name)),
        "nothing": name.unlink,
    }
    now: list[str] = []

    def changed(path, *rest, **named):
        seen = looked(path, *rest, **named)
        if str(path) == str(name):
            between[now[-1]]()
        return seen

    monkeypatch.setattr(os, "lstat", changed)
    answers = {}
    for case in between:
        name.unlink(missing_ok=True)
        _marker(name)
        now.append(case)
        answers[case] = reader.read(str(root), OWNER)
    assert answers == dict.fromkeys(between, _unreadable("changed"))


def test_a_folder_the_account_may_not_search_and_a_marker_not_the_owner_s_are_each_unreadable(tmp_path) -> None:
    # Review 557's F4 and F1 each fail it: lstat refused at the folder is permission, never absent; and the
    # account's own 0644 marker, read for root as the product reads it, is not root's.
    root, name = _slash(tmp_path)
    _marker(name)
    assert reader.read(str(root)) == _unreadable("not-root-only")
    name.parent.chmod(0)
    try:
        assert reader.read(str(root), OWNER) == _unreadable("permission")
    finally:
        name.parent.chmod(0o755)


@pytest.mark.parametrize(
    ("mode", "uid", "size", "reason"),
    [
        (stat.S_IFCHR | 0o644, 0, 0, "char-device"),
        (stat.S_IFBLK | 0o644, 0, 0, "block-device"),
        (stat.S_IFSOCK | 0o755, 0, 0, "socket"),
        (stat.S_IFLNK | 0o777, 0, 9, "link"),
        (stat.S_IFREG | 0o644, 1000, 10, "not-root-only"),
        (stat.S_IFREG | 0o646, 0, 10, "not-root-only"),
        (stat.S_IFREG | 0o644, 0, 4097, "too-big"),
        (stat.S_IFREG | 0o600, 0, 4096, None),
        (stat.S_IFREG | 0o444, 0, 0, None),
        (0o070000 | 0o644, 0, 0, "not-a-regular-file"),
    ],
)
def test_what_stat_shows_is_refused_by_its_kind_its_owner_and_its_size(mode, uid, size, reason) -> None:
    assert reader.refusal(mode, uid, size, 0) == reason
    assert set(reader.REASONS) == marker.REASONS and reader.MOST == marker.MOST


# ---------------------------------------------------------------- the verbs, write and remove ----


def test_marker_write_writes_it_whole_once_and_remove_unlinks_it(tmp_path) -> None:
    root, name = _slash(tmp_path, folder=False)
    mask = os.umask(0o077)
    try:
        wrote = verb.write(MARKER, str(root), OWNER)
    finally:
        os.umask(mask)
    assert wrote == (verb.DONE, {"changed": True})
    assert stat.S_IMODE(name.parent.stat().st_mode) == 0o755 and stat.S_IMODE(name.stat().st_mode) == 0o644
    assert name.read_bytes() == MARKER and verb.read(str(root), OWNER) == _present(MARKER)
    inode = name.stat().st_ino
    assert verb.write(MARKER, str(root), OWNER) == (verb.DONE, {"changed": False}) and name.stat().st_ino == inode
    # The same bytes at another mode are written again, at 0644.
    name.chmod(0o640)
    assert verb.write(MARKER, str(root), OWNER) == (verb.DONE, {"changed": True})
    assert stat.S_IMODE(name.stat().st_mode) == 0o644
    assert verb.write(NEWER, str(root), OWNER) == (verb.DONE, {"changed": True}) and name.read_bytes() == NEWER
    assert _left(name) == ["adopted"]
    assert verb.remove(str(root), OWNER) == (verb.DONE, {"changed": True}) and _left(name) == []
    assert verb.remove(str(root), OWNER) == (verb.DONE, {"changed": False})
    name.parent.rmdir()
    assert verb.remove(str(root), OWNER) == (verb.DONE, {"changed": False})


def test_a_link_or_a_fifo_at_the_name_is_replaced_never_written_through(tmp_path) -> None:
    root, name = _slash(tmp_path)
    target_file = tmp_path / "secrets"
    target_file.write_bytes(SECRET)
    os.utime(target_file, (1_000_000_000, 1_000_000_000))
    name.symlink_to(target_file)
    assert verb.remove(str(root), OWNER) == (verb.IN_THE_WAY, {"error": "link"}) and name.is_symlink()
    assert verb.write(MARKER, str(root), OWNER) == (verb.DONE, {"changed": True})
    assert not name.is_symlink() and name.read_bytes() == MARKER
    assert target_file.read_bytes() == SECRET and target_file.stat().st_mtime == 1_000_000_000
    name.unlink()
    os.mkfifo(name, 0o644)
    assert verb.write(MARKER, str(root), OWNER) == (verb.DONE, {"changed": True}) and name.read_bytes() == MARKER


def test_what_the_write_and_the_remove_refuse(tmp_path) -> None:
    root, name = _slash(tmp_path / "directory")
    name.mkdir()
    (name / "kept").write_bytes(b"kept\n")
    assert verb.write(MARKER, str(root), OWNER) == (verb.IN_THE_WAY, {"error": "directory"})
    assert verb.remove(str(root), OWNER) == (verb.IN_THE_WAY, {"error": "directory"})
    assert (name / "kept").read_bytes() == b"kept\n" and _left(name) == ["adopted"]
    for content in (MARKER[:-1], MARKER.replace(b"alpha", b"al\x00pha"), b"x" * 4096 + b"\n", "x\n".encode("utf-16")):
        assert verb.write(content, str(root), OWNER) == (verb.BAD, {"error": "bad-request"}), content[:20]
    # Where the marker's folder should be: a file, a link, and no /var/lib at all.
    file_root, file_name = _slash(tmp_path / "file", folder=False)
    file_name.parent.write_bytes(b"x\n")
    link_root, link_name = _slash(tmp_path / "link", folder=False)
    link_name.parent.symlink_to(tmp_path / "directory")
    bare = tmp_path / "bare"
    bare.mkdir()
    assert [verb.write(MARKER, str(each), OWNER) for each in (file_root, link_root, bare)] == [
        (verb.IN_THE_WAY, {"error": "not-a-directory"}),
        (verb.IN_THE_WAY, {"error": "link"}),
        (verb.FAILED, {"error": "ENOENT"}),
    ]
    assert verb.remove(str(link_root), OWNER) == (verb.IN_THE_WAY, {"error": "link"})
    assert list(bare.iterdir()) == [] and _left(file_name.parent) == ["agent-warehouse"]


def test_a_full_disk_leaves_the_old_marker_whole_and_no_temporary_file(tmp_path, monkeypatch) -> None:
    root, name = _slash(tmp_path)
    _marker(name)
    written = os.write

    def full(descriptor, data):
        if bytes(data) == NEWER:
            raise OSError(errno.ENOSPC, "No space left on device")
        return written(descriptor, data)

    monkeypatch.setattr(os, "write", full)
    assert verb.write(NEWER, str(root), OWNER) == (verb.FAILED, {"error": "ENOSPC"})
    assert name.read_bytes() == MARKER and _left(name) == ["adopted"]


def test_where_takes_nothing_or_a_test_s_stand_in_and_nothing_else() -> None:
    assert verb.where({}) == verb.ROOT == ("/", (0, 0))
    assert verb.where({"root": "/tmp/x", "owner": [5, 6]}) == ("/tmp/x", (5, 6))
    for asked in (
        None,
        [],
        {"root": "/tmp/x"},
        {"root": "tmp/x", "owner": [5, 6]},
        {"root": "/tmp/x", "owner": [5]},
        {"root": "/tmp/x", "owner": [-1, 6]},
        {"root": "/tmp/x", "owner": [True, 6]},
        {"root": "/tmp/x", "owner": [5, 6], "more": 1},
    ):
        assert verb.where(asked) is None, asked


def test_the_verb_ends_itself_out_of_its_time_with_9_and_no_line(tmp_path) -> None:
    program = f"""
{LOADED}
verb.DEADLINE = 0.3
sys.exit(verb.main("write", {{}}))
"""
    # Its standard input held open and never written: the write waits on it until its own time ends it.
    began = time.monotonic()
    with subprocess.Popen(
        [sys.executable, "-I", "-c", program], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    ) as waiting:
        status = waiting.wait(timeout=30)
        out, err = waiting.stdout.read(), waiting.stderr.read()  # type: ignore[union-attr]
    assert (status, out, err) == (verb.LATE, b"", b"") and time.monotonic() - began < 20


@pytest.mark.parametrize("slow", ["fsync", "fchown"])
def test_the_verb_s_own_time_ending_a_write_leaves_no_temporary_file(tmp_path, slow) -> None:
    """The deadline ends the process with os._exit, past the write's finally: the temporary file, opened and then held
    up in fsync (written, 0644) or in fchown (empty, 0600), is unlinked by the signal's handler, and the old marker
    stands whole beside nothing."""
    root, name = _slash(tmp_path)
    _marker(name)
    asked = json.dumps({"root": str(root), "owner": list(OWNER)})
    program = f"""
import json, os, time
{LOADED}
verb.DEADLINE = 0.3
os.{slow} = lambda *given: time.sleep(10)
sys.exit(verb.main("write", json.loads({asked!r})))
"""
    began = time.monotonic()
    ran = subprocess.run([sys.executable, "-I", "-c", program], input=NEWER, capture_output=True, timeout=30)
    assert (ran.returncode, ran.stdout, ran.stderr) == (verb.LATE, b"", b"") and time.monotonic() - began < 5
    assert name.read_bytes() == MARKER and _left(name) == ["adopted"]


def test_a_folder_that_stands_already_keeps_its_mode_and_owner(tmp_path, monkeypatch) -> None:
    """The folder is made the owner's at FOLDER_MODE only where the write made it: one found at 0700 or 0777 keeps
    its mode, and no fchown or fchmod reaches a folder."""
    root, name = _slash(tmp_path)
    reached = []

    def recorded(call: str):
        real = getattr(os, call)

        def change(descriptor, *rest):
            if stat.S_ISDIR(os.fstat(descriptor).st_mode):
                reached.append(call)
            return real(descriptor, *rest)

        return change

    for call in ("fchown", "fchmod"):
        monkeypatch.setattr(os, call, recorded(call))
    for mode, content in ((0o700, MARKER), (0o777, NEWER)):
        name.parent.chmod(mode)
        assert verb.write(content, str(root), OWNER) == (verb.DONE, {"changed": True})
        assert stat.S_IMODE(name.parent.stat().st_mode) == mode and name.read_bytes() == content
    assert reached == []


def test_the_verbs_run_on_python_3_10(tmp_path) -> None:
    floor, env = _floor_python(tmp_path / "empty")
    packed = bundle.sources(marker.READ)
    read_as, walk_as = "ansible.module_utils.marker_read", "ansible.module_utils.walk"
    assert list(packed) == [read_as, walk_as, "marker", bundle.DISPATCHER]
    assert packed["marker"] == VERB_FILE.read_text() and packed[read_as] == READER_FILE.read_text()
    assert packed[walk_as] == WALK_FILE.read_text()
    assert all(bundle.sources(each) == packed for each in (marker.WRITE, marker.REMOVE, marker.BASE))
    checked = _ran([*floor, "-I", "-B", "-c", FLOOR_CHECK], json.dumps(packed), env)
    assert (checked.returncode, checked.stderr) == (0, b""), checked.stderr.decode()[-3000:]
    assert json.loads(checked.stdout) == {"version": list(FLOOR), "outside": []}
    # Each verb's own path on the floor's Python, in a folder of its own there.
    program = """
import json, os, sys, tempfile
packed = json.loads(sys.stdin.read())
for name in ("ansible", "ansible.module_utils"):
    sys.modules[name] = type(sys)(name)
for name in ("ansible.module_utils.marker_read", "ansible.module_utils.walk", "marker"):
    sys.modules[name] = type(sys)(name)
    exec(compile(packed[name], name, "exec"), sys.modules[name].__dict__)
verb = sys.modules["marker"]
root = tempfile.mkdtemp()
os.makedirs(os.path.join(root, "var", "lib"))
owner = (os.getuid(), os.getgid())
content = b"adopted as alpha on 2026-12-06\\nfleet=6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b\\ncontroller=none\\n"
found = [verb.write(content, root, owner), verb.write(content, root, owner), verb.read(root, owner)]
found += [verb.remove(root, owner), verb.read(root, owner), verb.base(root)["family"]]
print(json.dumps(found))
"""
    ran = _ran([*floor, "-I", "-B", "-c", program], json.dumps(packed), env)
    assert (ran.returncode, ran.stderr) == (0, b""), ran.stderr.decode()[-3000:]
    assert json.loads(ran.stdout) == [
        [0, {"changed": True}],
        [0, {"changed": False}],
        _present(MARKER),
        [0, {"changed": True}],
        {"state": "absent"},
        [],
    ]


# ---------------------------------------------------------------- the person's side, in-process ----


def _answer(line: object, status: int = 0) -> remote.Answer:
    return remote.Answer(status, (line,), "")


def test_marker_read_s_answers_are_its_four_outcomes_and_nothing_raw() -> None:
    big = base64.b64encode(b"x" * 4097).decode()
    cases = [
        (_answer({"state": "absent"}), marker.Absent()),
        (_answer(_present(MARKER)), marker.Fields(FLEET, marker.NONE)),
        (_answer(_present(MARKER[:-1])), marker.Unreadable(marker.CONTENT)),
        (_answer(_unreadable("fifo")), marker.Unreadable("fifo")),
        (remote.NotAnswered(LINES_SAID, reached=True), marker.NotReached(LINES_SAID)),
        (remote.NotRun(FLOOR_SAID, sudo=False), marker.NotReached(FLOOR_SAID)),
        (remote.NotRun("", sudo=False), marker.NotReached(marker.BAD_ANSWER)),
        (remote.Answer(9, (), ""), marker.NotReached(marker.TIMEOUT)),
    ]
    hostile: list[remote.Answer] = [
        remote.Answer(0, ({"state": "absent"}, {"state": "absent"}), ""),
        remote.Answer(0, (), ""),
        remote.Answer(9, ({"state": "absent"},), ""),
        _answer({"state": "absent"}, status=1),
        _answer({"state": "absent", "more": 1}),
        _answer(["state", "absent"]),
        _answer("absent"),
        _answer(_unreadable("\x1b[31mlink")),
        _answer(_unreadable("content")),
        _answer({"state": "unreadable", "reason": ["link"]}),
        _answer({"state": "unreadable", "reason": "link", "data": "x"}),
        _answer({"state": "present", "data": big}),
        _answer({"state": "present", "data": "!" * 10}),
        _answer({"state": "present", "data": "ü"}),
        _answer({"state": "present", "data": 5}),
        _answer({"state": "present", "data": "A" * 5468}),
        _answer({"state": "elsewhere"}),
    ]
    cases += [(answer, marker.NotReached(marker.BAD_ANSWER)) for answer in hostile]
    found = [marker.read_outcome(answer) for answer, _ in cases]
    assert found == [outcome for _, outcome in cases]


def test_base_read_reads_os_release_s_family_and_its_answers_and_refusals_are_held_to_their_words(tmp_path) -> None:
    root = tmp_path / "root"
    (root / "usr" / "lib").mkdir(parents=True)
    assert verb.base(str(root)) == {"family": [], "machine": os.uname().machine, "bits": struct.calcsize("P") * 8}
    (root / "usr" / "lib" / "os-release").write_text('NAME="Raspbian"\nID=raspbian\nID_LIKE="debian"\n')
    assert verb.base(str(root))["family"] == ["raspbian", "debian"]
    (root / "etc").mkdir()
    (root / "etc" / "os-release").write_text("ID='fedora'\nVERSION_ID=45\n")
    assert verb.base(str(root))["family"] == ["fedora"]
    found = {"family": ["debian"], "machine": "aarch64", "bits": 64}
    cases = [
        (_answer(found), marker.Base(("debian",), "aarch64", 64)),
        (
            _answer({**found, "family": ["\x1b[31m", "debian"], "machine": "x86_64; reboot"}),
            marker.Base(("debian",), "", 64),
        ),
        (remote.NotRun(FLOOR_SAID, sudo=False), marker.NotReached(FLOOR_SAID)),
    ]
    hostile = [{**found, "family": "debian"}, {**found, "bits": "64"}, {**found, "bits": True}, {**found, "more": 1}]
    cases += [(_answer(line), marker.NotReached(marker.BAD_ANSWER)) for line in hostile]
    cases += [(_answer(found, status=1), marker.NotReached(marker.BAD_ANSWER))]
    assert [marker.base_outcome(answer) for answer, _ in cases] == [outcome for _, outcome in cases]
    no_family = "pi cannot be configured: its os-release names no Ubuntu or Debian system"
    arch = "it is {}, and Claude Code runs on x86_64 and aarch64 alone"
    bits = "its userland is 32-bit, and Claude Code runs on a 64-bit one alone"
    rows = [
        # Raspberry Pi OS 64-bit is ID=debian (X23); arm64, macOS's word and no Linux's, is refused as layer 1 does.
        (marker.Base(("debian",), "aarch64", 64), ""),
        (marker.Base(("ubuntu", "debian"), "x86_64", 64), ""),
        (marker.Base(("raspbian", "debian"), "arm64", 64), "pi cannot be configured: " + arch.format("arm64")),
        (marker.Base(("fedora",), "x86_64", 64), no_family + " (fedora)"),
        (marker.Base((), "x86_64", 64), no_family),
        (marker.Base(("debian",), "", 64), "pi cannot be configured: " + arch.format("a machine uname does not name")),
        (marker.Base(("raspbian", "debian"), "aarch64", 32), "pi cannot be configured: " + bits),
        (marker.Base(("alpine",), "armv7l", 32), f"{no_family} (alpine); {arch.format('armv7l')}; {bits}"),
    ]
    assert [marker.base_refusal("pi", found) for found, _ in rows] == [said for _, said in rows]


def test_a_change_s_answers_are_its_outcomes_held_to_the_fixed_words() -> None:
    cases = [
        (_answer({"changed": True}), marker.Done(True)),
        (_answer({"changed": False}), marker.Done(False)),
        (_answer({"error": "link"}, 4), marker.Refused(4, "link")),
        (_answer({"error": "directory"}, 4), marker.Refused(4, "directory")),
        (_answer({"error": "not-a-directory"}, 4), marker.Refused(4, "not-a-directory")),
        (_answer({"error": "ENOSPC"}, 5), marker.Refused(5, "ENOSPC")),
        (_answer({"error": "\x1b]0;owned\x07"}, 5), marker.Refused(5, marker.WRITE_FAILED)),
        (_answer({"error": "bad-request"}, 6), marker.Refused(6, "bad-request")),
        (remote.NotRun("sudo: a password is required", sudo=True), marker.SudoRefused("sudo: a password is required")),
        (remote.NotRun("no line of the bootstrap's", sudo=False), marker.NotReached("no line of the bootstrap's")),
        (remote.NotAnswered("timed out", reached=True), marker.NotReached("timed out")),
        (remote.Answer(9, (), ""), marker.NotReached(marker.TIMEOUT)),
    ]
    for answer in (
        _answer({"changed": 1}),
        _answer({"changed": True}, 4),
        _answer({"changed": True, "error": "link"}),
        _answer({"error": "\x1b[31mlink"}, 4),
        _answer({"error": "ENOSPC"}, 4),
        _answer({"error": "nonsense"}, 6),
        _answer({"error": ["ENOSPC"]}, 5),
        _answer({"error": "link"}, 7),
        _answer({"error": "link"}, 0),
        remote.Answer(0, ({"changed": True}, {"changed": True}), ""),
        remote.Answer(5, (), ""),
    ):
        cases.append((answer, marker.NotReached(marker.BAD_ANSWER)))
    assert [marker.changed_outcome(answer) for answer, _ in cases] == [outcome for _, outcome in cases]


def test_write_refuses_bytes_that_are_no_marker_of_render_s_before_anything_starts(monkeypatch) -> None:
    started: list[tuple] = []

    async def helper(*args, **named):
        started.append((args, named))
        return _answer({"changed": True})

    monkeypatch.setattr(remote, "helper", helper)
    for data in (MARKER[:-1], MARKER.replace(b"none", CONTROLLER.encode()), MARKER.decode(), Secret("x")):
        with pytest.raises(runner.Refused, match=r"\Aa marker written is one render made"):
            asyncio.run(marker.write(None, None, data, env={}, password=None))  # type: ignore[arg-type]
    assert started == []
    # What each call sends: its verb, nothing asked, the marker's bytes alone as its input, as root but the read.
    wrote = asyncio.run(marker.write(None, None, MARKER, env={}, password=None))  # type: ignore[arg-type]
    assert wrote == marker.Done(True)
    asyncio.run(marker.remove(None, None, env={}, password=None))  # type: ignore[arg-type]
    asyncio.run(marker.read(None, None, env={}))  # type: ignore[arg-type]
    sent = [
        (args[2], named["asked"], named.get("stdin", b""), named["as_root"], named["limits"]) for args, named in started
    ]
    assert sent == [
        (marker.WRITE, {}, MARKER, True, marker.LIMITS),
        (marker.REMOVE, {}, b"", True, marker.LIMITS),
        (marker.READ, {}, b"", False, marker.LIMITS),
    ]
    assert marker.LIMITS.seconds == 20


# ---------------------------------------------------------------- the rules held by scans ----


@functools.cache
def _trees() -> tuple[tuple[str, ast.AST], ...]:
    """Every module of the product's, parsed once for this file's two scans: its path under lib/claude_vm and its
    tree."""
    paths = sorted(LIB.rglob("*.py"))
    return tuple((str(path.relative_to(LIB)), ast.parse(path.read_text(), str(path))) for path in paths)


def test_no_module_but_remote_py_sends_a_program_and_the_marker_is_reached_through_its_helper() -> None:
    senders = {"script", "command", "frame", "entry", "BOOTSTRAP"}
    found = set()
    for name, tree in _trees():
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "bundle":
                if node.attr in senders:
                    found.add(name)
            if isinstance(node, ast.ImportFrom) and (node.module or "").endswith("bundle"):
                if senders & {alias.name for alias in node.names}:
                    found.add(name)
    # handoff.py's helper_here runs the helper on this computer's own Python, never a machine's; reader.py's sent is
    # what the read job's key takes alone, which its line runs: the pinned probe or the installed program's frame (L14).
    assert found == {"guest/remote.py", "engine/handoff.py", "guest/reader.py"}, found
    tree = ast.parse((LIB / "guest" / "marker.py").read_text())
    calls = {
        f"{node.func.value.id}.{node.func.attr}"
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name)
    }
    starting = {call for call in calls if call.split(".")[0] in ("children", "subprocess", "asyncio", "os")}
    assert calls - starting >= {"remote.helper"} and starting == set(), calls
    assert {call for call in calls if call.startswith("runner.")} == {"runner.Limits", "runner.Refused"}, calls


def test_no_code_of_the_product_passes_a_stand_in_root() -> None:
    passed = [
        name
        for name, tree in _trees()
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and any(keyword.arg == "stand_in" for keyword in node.keywords)
    ]
    assert passed == []


# ---------------------------------------------------------------- through the helper, on a stand-in machine ----


def _reached(tmp_path: Path, engine_guard, **given) -> Machine:
    root = tmp_path / "machines"
    made = machine(root, "alpha", **given)
    filed(made)
    engine_guard.first_on_path(ssh_stand_in(root, [made]))
    return made


def _on() -> dict:
    """What every call on a stand-in names: its python3 by name, and this process's environment."""
    return {"env": dict(os.environ), "python": "python3"}


def _root(tmp_path: Path) -> tuple[tuple[str, int, int], Path]:
    root, name = _slash(tmp_path / "machine", folder=False)
    return (str(root), *OWNER), name


def test_written_read_and_removed_through_the_helper_with_a_sudo_that_asks_nothing(tmp_path, engine_guard, job):
    alpha = _reached(tmp_path, engine_guard)
    stand_in, name = _root(tmp_path)
    on = {**_on(), "stand_in": stand_in}
    changed = {**on, "become_exe": "sudo", "password": remote.Password(lambda: pytest.fail("a password was asked"))}
    assert asyncio.run(marker.read(job, target(alpha), **on)) == marker.Absent()
    assert asyncio.run(marker.write(job, target(alpha), MARKER, **changed)) == marker.Done(True)
    assert asyncio.run(marker.write(job, target(alpha), MARKER, **changed)) == marker.Done(False)
    assert asyncio.run(marker.read(job, target(alpha), **on)) == marker.Fields(FLEET, marker.NONE)
    assert asyncio.run(marker.remove(job, target(alpha), **changed)) == marker.Done(True) and _left(name) == []
    assert [entry["n"] for entry in alpha.sudo_calls()] == [True] * 3 and len(alpha.calls()) == 5


def test_a_password_is_sent_only_after_sudo_n_s_refusal_and_is_in_no_argument_or_file(tmp_path, engine_guard, job):
    alpha = _reached(tmp_path, engine_guard, sudo_password=RIGHT)
    stand_in, name = _root(tmp_path)
    # The machine's python3, as sudo starts it: the process list then, every process's arguments, kept.
    listed = tmp_path / "processes.txt"
    (alpha.bin / "python3").unlink()
    _executable(alpha.bin / "python3", f'#!/bin/sh\nps -e -ww -o args= > "{listed}"\nexec "{sys.executable}" "$@"\n')
    asked: list[int] = []
    password = remote.Password(lambda: asked.append(1) or Secret(RIGHT))
    given = {**_on(), "stand_in": stand_in, "become_exe": "sudo", "password": password}
    assert asyncio.run(marker.write(job, target(alpha), MARKER, **given)) == marker.Done(True)
    assert name.read_bytes() == MARKER and asked == [1]
    assert alpha.sudo_calls() == [
        {"n": True, "S": False, "read": 0, "outcome": "refused: a password is required"},
        {"n": False, "S": True, "read": 1, "outcome": "ran"},
    ]
    words = [word for call in alpha.calls() for word in [*call["argv"], *call["env"]]]
    assert [word for word in words if RIGHT in word or "adopted as" in word] == [], words
    assert "sudo" in listed.read_text()
    assert searched_for([RIGHT], listed, alpha.directory, job.folder, tmp_path / "machine") == []


def test_a_wrong_password_is_tried_once_and_a_refusal_is_said_in_sudo_s_words(tmp_path, engine_guard, job):
    alpha = _reached(tmp_path, engine_guard, sudo_password=RIGHT)
    stand_in, name = _root(tmp_path)
    asked: list[int] = []
    password = remote.Password(lambda: asked.append(1) or Secret(WRONG))
    given = {**_on(), "stand_in": stand_in, "become_exe": "sudo", "limits": runner.Limits(seconds=10, silent=3)}
    wrote = asyncio.run(marker.write(job, target(alpha), MARKER, **given, password=password))
    assert isinstance(wrote, marker.SudoRefused) and wrote.said.endswith(remote.NOT_TAKEN), wrote
    again = asyncio.run(marker.remove(job, target(alpha), **given, password=password))
    none = asyncio.run(marker.remove(job, target(alpha), **given, password=None))
    assert again == none == marker.SudoRefused("sudo: a password is required")
    # The one -S ended at sudo's asking again (card J22): one failure, no end of its own logged.
    assert asked == [1] and [entry["S"] for entry in alpha.sudo_calls()] == [False, False, False]
    assert alpha.failures() == ["wrong"], alpha.failures()
    assert not name.parent.exists()


@pytest.mark.parametrize(
    ("script", "why"),
    [
        (f"printf '%s\\n' '{bundle.STARTED}'\nyes '{{\"state\": \"absent\"}}'\n", "it sent more than"),
        (f"printf '%s\\n' '{bundle.STARTED}'\nwhile :; do printf 1; sleep 1; done\n", "it sent a line with no end"),
        (f"printf '%s\\n' '{bundle.STARTED}'\nexit 9\n", marker.TIMEOUT),
    ],
    ids=["endless output", "one byte a second", "the verb's own time"],
)
def test_a_hostile_python3_is_not_reached_at_its_bound(tmp_path, engine_guard, job, script, why) -> None:
    alpha = _reached(tmp_path, engine_guard)
    (alpha.bin / "python3").unlink()
    _executable(alpha.bin / "python3", f"#!/bin/sh\ncat > /dev/null\n{script}")
    began = time.monotonic()
    found = asyncio.run(marker.read(job, target(alpha), **_on(), limits=SHORT))
    assert isinstance(found, marker.NotReached) and why in found.why, found
    assert time.monotonic() - began < SHORT.seconds + 5


@pytest.mark.parametrize(
    ("script", "why"),
    [
        (f"printf '%s\\n' '{bundle.STARTED}'\nyes 'canary-said' >&2\n", "it took longer than 3 s"),
        (
            f"printf '%s\\n' '{bundle.STARTED}'\nprintf '%s\\n' '{{\"state\": \"absent\"}}'\n(sleep 20 &)\nexit 0\n",
            "it took longer than 3 s",
        ),
        (f"printf '%s\\n' '{bundle.STARTED}'\n{BRACKETS}", "deeper"),
    ],
    ids=["endless standard error", "a child that keeps the channel open", "sixty thousand brackets"],
)
def test_a_hostile_python3_says_nothing_of_its_own_to_a_person(tmp_path, engine_guard, job, script, why) -> None:
    alpha = _reached(tmp_path, engine_guard)
    (alpha.bin / "python3").unlink()
    _executable(alpha.bin / "python3", f"#!/bin/sh\ncat > /dev/null\n{script}")
    began = time.monotonic()
    found = asyncio.run(marker.read(job, target(alpha), **_on(), limits=SHORT))
    assert time.monotonic() - began < SHORT.seconds + 5
    assert isinstance(found, marker.NotReached) and why in found.why, found
    assert "canary-said" not in repr(found)
