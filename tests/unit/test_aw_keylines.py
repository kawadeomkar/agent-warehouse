"""An account's key lines on a machine: listed by fingerprint and removed by key from every file sshd reads for the
account, under a lock on each file's folder (lib/claude_vm/guest/keylines.py and guest/helper/keylines.py;
docs/architecture/engine/10-guest.md §16.10; card J17, experiments M-4, M-5 and M-9).

The verbs run as the test's own account in a home of the test's own: in this process where a table holds the cases, in
a Python of the test's where a case needs a process of its own (the verb's own time, the helper's floor), and through
F2's `helper` with F30's stand-in machine, ssh, sudo and a stand-in `sshd -T` (keylines.py's `stand_in`, which no code
of the product passes: test_aw_marker.py's scan) where the person's side is held.

- M-5's case 4, each: comments and blank lines kept; mode 0644 kept; the line last with no newline; `~/.ssh` a link;
  `authorized_keys` a link; options and a new comment in front, removed by the key; the comment removed; the line
  twice; another key carrying the controller's comment, kept; a FIFO, refused at once. Every byte of every other line
  kept, CRLF and bytes of no encoding among them.
- Point 19: a copy in `authorized_keys2` removed as well; an `AuthorizedKeysFile` set elsewhere, read from `sshd -T`
  for the account's own connection (SSH_CONNECTION, read as the account and held to its form), a real `sshd`'s
  `Match Address`, `LocalAddress` and `LocalPort` blocks among them; the default files where sudo refuses; a file
  root owns holding the line, refused and named, the line still there.
- Point 20: this computer's key refused by fingerprint even under the product's comment, and kept by the verb whatever
  it is asked; a stripped comment, listed by its fingerprint as not this computer's, removed only by that fingerprint
  with the machine's typed name.
- The add (card L19): the line in the product's form put at the end of the first file, a newline given to a last line
  first, the file made 0600 and `~/.ssh` 0700 where missing; held where any file holds a line of the key, declined
  where a copy commented out stands (its owner's no); refused as a removal is; once through a stand-in machine.
- The read job's line (card L84): guest/reader.py's, the product's comment after it, held only as it stands, a line of
  its key under other words replaced, a copy commented out the owner's no, any other shape refused; once through a
  stand-in machine, then found by read_lines and taken out by its fingerprint.
- The lock: two removals at once lose no line. The replace: a file of another of the account's groups keeps it; a
  write that fails, or a file changed under it, leaves the file whole and no temporary file; so does the verb's own
  time. `AuthorizedKeysFile none` names no file; a CRLF line with no comment is removed; the engine sends its keep.
"""

from __future__ import annotations

import ast
import asyncio
import base64
import dataclasses
import errno
import hashlib
import json
import os
import pwd
import re
import shlex
import shutil
import socket
import stat
import struct
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from aw_machine import Machine, filed, machine, ssh_stand_in, target
from harness import REPO, _executable
from test_aw_guest_helper import FLOOR, FLOOR_CHECK, _floor_python, _ran

from claude_vm.fleet import paths
from claude_vm.guest import bundle, keylines, keys, remote
from claude_vm.guest import reader as gate
from claude_vm.guest.helper import keylines as verb
from claude_vm.guest.helper import keylines_read as read_half
from claude_vm.guest.helper import keylines_read as reader
from claude_vm.runs import job as jobs
from claude_vm.schema import patterns
from claude_vm.ssh import runner

FLEET = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
CONTROLLER = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
PRODUCT = f"agent-warehouse:fleet={FLEET}:controller={CONTROLLER}"
VERB_FILE = REPO / "lib" / "claude_vm" / "guest" / "helper" / "keylines.py"
READER_FILE = REPO / "lib" / "claude_vm" / "guest" / "helper" / "keylines_read.py"
ENGINE_FILE = REPO / "lib" / "claude_vm" / "guest" / "keylines.py"
ACCOUNT = "dev"
WORD = ".ssh/authorized_keys"
# The controller's key, the person's own, another's, and the read job's (the probe key).
CTL, PERSON, OTHER, PROBE = 1, 2, 3, 4
PROJECTS = "/home/dev/projects"


def _string(data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + data


def _blob(seed: int, kind: str = "ssh-ed25519") -> bytes:
    """A public key's blob of kind, its 32 bytes made from seed: a key no one holds the private half of."""
    return _string(kind.encode()) + _string(bytes((seed * 7 + at) % 256 for at in range(32)))


def _key(seed: int, comment: str = "", options: str = "") -> str:
    line = f"ssh-ed25519 {base64.b64encode(_blob(seed)).decode()}"
    return (f"{options} " if options else "") + line + (f" {comment}" if comment else "")


def _fp(seed: int) -> str:
    return keys.fingerprint_of(_blob(seed))


def _public(seed: int) -> keys.Key:
    found = keys.parsed(_key(seed))
    assert found is not None
    return found


C, P = _key(CTL, PRODUCT), _key(PERSON, "me@laptop")


@pytest.fixture
def job(home: Path) -> Iterator[jobs.Job]:
    """A job of this process's own, as a run that starts the runner's children has; dropped after the test."""
    made = jobs.create(
        paths.jobs_dir(paths.home(REPO)), "status", "status alpha", None, ["alpha"], {"kind": "terminal"}, True
    )
    yield made
    jobs.drop(made)


def _home(tmp_path: Path, content: bytes | None = None, mode: int = 0o600) -> tuple[Path, Path]:
    """A home of the test's own with .ssh/ in it at 0700, and authorized_keys holding content where given."""
    home = tmp_path / "home"
    (home / ".ssh").mkdir(parents=True, mode=0o700)
    path = home / ".ssh" / "authorized_keys"
    if content is not None:
        path.write_bytes(content)
        path.chmod(mode)
    return home, path


def _left(folder: Path) -> list[str]:
    return sorted(each.name for each in folder.iterdir())


def _removed(
    home: Path, *seeds: int, word: str = WORD, keep: frozenset[str] = frozenset(), newline: bool = False
) -> dict:
    return verb.removed(word, str(home), ACCOUNT, frozenset(_fp(seed) for seed in seeds), keep, newline)


# ---------------------------------------------------------------- a line, read as sshd reads it ----


LINES = [
    _key(CTL),
    C,
    "  \t" + C,
    C + "\r",
    _key(CTL) + "\r",
    _key(CTL, "a comment with  spaces\tand tabs"),
    _key(CTL, options='no-pty,from="10.0.0.0/8,*.lan",command="echo \\"x y\\""'),
    _key(CTL, options="restrict"),
    'command="echo ' + _key(CTL) + ' x" ' + _key(OTHER, "names CTL in an option"),
    "# " + C,
    "#" + C,
    "",
    "   ",
    "ssh-ed25519",
    "ssh-ed25519 AAAAnotbase64!!",
    "ssh-rsa " + base64.b64encode(_blob(CTL)).decode(),
    "rsa-sha2-256 " + base64.b64encode(_blob(OTHER, "ssh-rsa")).decode() + " sha2 under rsa",
    "ssh-ed25519 " + base64.b64encode(_blob(CTL)).decode() + "Zz longer",
    "ecdsa-sha2-nistp256 " + base64.b64encode(_blob(OTHER, "ecdsa-sha2-nistp256")).decode(),
    "sk-ssh-ed25519@openssh.com " + base64.b64encode(_blob(OTHER, "sk-ssh-ed25519@openssh.com")).decode(),
]


def test_a_line_s_key_is_read_as_keys_py_reads_it_and_the_helper_s_patterns_are_the_engine_s() -> None:
    """The helper has no claude_vm on a machine, so it carries keys.py's reading of a line, and the patterns of an ID
    and an account: each held equal here, line by line."""
    for line in LINES:
        theirs, ours = keys.parsed(line), verb.parsed(line)
        assert (theirs is None) == (ours is None), line
        if theirs is not None and ours is not None:
            assert verb.fingerprint(ours[0]) == theirs.fingerprint, line
    assert verb.parsed(C) == (_blob(CTL), False, PRODUCT)
    assert verb.parsed(_key(CTL, PRODUCT, "restrict")) == (_blob(CTL), True, PRODUCT)
    assert (reader._TYPE, reader._DATA, reader._OPTIONS, reader.RSA_SHA2) == (
        keys._TYPE,
        keys._DATA,
        keys._OPTIONS,
        keys.RSA_SHA2,
    )
    assert verb.FINGERPRINT.pattern == keys.FINGERPRINT.pattern
    assert reader.UUID == patterns.PATTERNS["fleet_id"].text
    assert verb.ACCOUNT.pattern == patterns.PATTERNS["account"].text
    assert reader.COMMENT.fullmatch(PRODUCT) and not reader.COMMENT.fullmatch(PRODUCT.upper())
    assert verb.lines_of(b"a\n\nb") == [b"a\n", b"\n", b"b"] and verb.lines_of(b"a\r\n") == [b"a\r\n"]


def test_a_file_s_name_is_expanded_as_sshd_expands_it() -> None:
    home = "/home/dev"
    for word, path in (
        (".ssh/authorized_keys", "/home/dev/.ssh/authorized_keys"),
        ("%h/.ssh/keys", "/home/dev/.ssh/keys"),
        ("/etc/ssh/keys.d/%u", "/etc/ssh/keys.d/dev"),
        ("/etc/ssh/keys.d/%U", "/etc/ssh/keys.d/1000"),
        ("keys%%d", "/home/dev/keys%d"),
        ("%h/%k", None),
        ("keys%", None),
    ):
        assert reader.expanded(word, home, ACCOUNT, 1000) == path, word


# ---------------------------------------------------------------- M-5's case 4, in this process ----


# The removal of CTL's lines: what the file held, what it holds after, how many lines went.
CONTENTS = {
    "comments and blank lines kept": (
        f"# the owner's keys\n\n{P}\n{C}\n\n# end\n",
        f"# the owner's keys\n\n{P}\n\n# end\n",
        1,
    ),
    "the line last with no newline": (f"{P}\n{C}", f"{P}\n", 1),
    "the line before one last with no newline": (f"{C}\n{P}", P, 1),
    "options and a new comment in front": (
        f'{P}\nno-pty,from="10.0.0.0/8,*.lan" {_key(CTL)} the owner\'s note\n',
        f"{P}\n",
        1,
    ),
    "the comment removed": (f"{_key(CTL)}\n{P}\n", f"{P}\n", 1),
    "a CRLF line with no comment": (f"{P}\r\n{_key(CTL)}\r\n", f"{P}\r\n", 1),
    "the line twice": (f"{C}\n{P}\n{C}\n", f"{P}\n", 2),
    "another key carrying the controller's comment": (f"{_key(OTHER, PRODUCT)}\n{C}\n", f"{_key(OTHER, PRODUCT)}\n", 1),
    "a commented-out copy and one named in an option": (
        f'# {C}\ncommand="echo {_key(CTL)}" {P}\n{C}\n',
        f'# {C}\ncommand="echo {_key(CTL)}" {P}\n',
        1,
    ),
}


@pytest.mark.parametrize("case", CONTENTS)
def test_remove_takes_out_each_line_of_the_key_alone(tmp_path, case) -> None:
    before, after, count = CONTENTS[case]
    home, path = _home(tmp_path, before.encode())
    assert _removed(home, CTL) == {"file": WORD, "state": "removed", "removed": count}
    assert path.read_bytes() == after.encode() and _left(path.parent) == ["authorized_keys"]


def test_every_byte_of_every_other_line_is_kept_and_mode_0644_too(tmp_path) -> None:
    parts = [b"\xff\xfe not utf-8 \x00\r\n", P.encode() + b"\r\n", b"\t# a comment\r\n", b"  \n", b"\xe2\x82"]
    home, path = _home(tmp_path, parts[0] + C.encode() + b"\n" + b"".join(parts[1:]), mode=0o644)
    assert _removed(home, CTL)["state"] == "removed"
    assert path.read_bytes() == b"".join(parts) and stat.S_IMODE(path.stat().st_mode) == 0o644


@pytest.mark.parametrize("linked", ["~/.ssh", "authorized_keys"])
def test_a_link_is_followed_its_target_replaced_and_the_link_kept(tmp_path, linked) -> None:
    home = tmp_path / "home"
    dotfiles = tmp_path / "dotfiles"
    dotfiles.mkdir(mode=0o700)
    (dotfiles / "authorized_keys").write_text(f"{P}\n{C}\n")
    (dotfiles / "authorized_keys").chmod(0o640)
    if linked == "~/.ssh":
        home.mkdir()
        (home / ".ssh").symlink_to(dotfiles)
    else:
        (home / ".ssh").mkdir(parents=True)
        (home / ".ssh" / "authorized_keys").symlink_to(dotfiles / "authorized_keys")
    assert _removed(home, CTL) == {"file": WORD, "state": "removed", "removed": 1}
    assert (home / ".ssh" / "authorized_keys").read_text() == f"{P}\n"
    link = home / ".ssh" if linked == "~/.ssh" else home / ".ssh" / "authorized_keys"
    assert link.is_symlink() and stat.S_IMODE((dotfiles / "authorized_keys").stat().st_mode) == 0o640
    assert _left(dotfiles) == ["authorized_keys"]


def test_what_is_not_a_regular_file_of_the_account_s_own_is_refused_and_a_missing_one_absent(
    tmp_path, monkeypatch
) -> None:
    """A FIFO is refused at once, never opened; a file of more than one hard link or over 1 MiB is refused; one root
    owns keeps the line, named with how many lines are left; nothing at a name is absent."""
    home, path = _home(tmp_path)
    os.mkfifo(path)
    began = time.monotonic()
    assert _removed(home, CTL) == {"file": WORD, "state": "refused", "why": "fifo"}
    assert verb.listed(WORD, str(home), ACCOUNT) == {"file": WORD, "state": "refused", "why": "fifo"}
    assert time.monotonic() - began < 2
    path.unlink()
    assert _removed(home, CTL) == {"file": WORD, "state": "absent"}
    assert _removed(home, CTL, word="%h/nowhere/keys") == {"file": "%h/nowhere/keys", "state": "absent"}
    path.write_text(f"{C}\n{P}\n")
    os.link(path, tmp_path / "second-name")
    assert _removed(home, CTL) == {"file": WORD, "state": "refused", "why": "hard-links", "left": 1}
    (tmp_path / "second-name").unlink()
    path.write_bytes(C.encode() + b"\n" + b"#" * reader.MOST)
    assert _removed(home, CTL) == {"file": WORD, "state": "refused", "why": "too-big"}
    path.write_text(f"{C}\n{P}\n")
    monkeypatch.setattr(os, "getuid", lambda: os.geteuid() + 1)
    assert _removed(home, CTL) == {"file": WORD, "state": "refused", "why": verb.NOT_THE_ACCOUNTS, "left": 1}
    assert _removed(home, OTHER) == {"file": WORD, "state": "unchanged"}
    assert path.read_text() == f"{C}\n{P}\n"
    assert verb.listed(WORD, str(home), ACCOUNT)["account"] is False


def _added(home: Path, *words: str) -> dict:
    return verb.added(list(words or (WORD,)), str(home), ACCOUNT, C)


ADDS = {
    "after the last line": (f"{P}\n", f"{P}\n{C}\n", "added"),
    "a newline given to a last line first": (f"{P}", f"{P}\n{C}\n", "added"),
    "into an empty file": ("", f"{C}\n", "added"),
    "held under another comment, options in front": (f"{_key(CTL, 'mine', 'restrict')}\n", None, "held"),
    "a copy commented out, its owner's no": (f"#{C}\n{P}\n", None, "declined"),
}


@pytest.mark.parametrize("case", ADDS)
def test_add_puts_the_line_on_once_and_takes_a_copy_commented_out_as_the_owner_s_no(tmp_path, case) -> None:
    before, after, state = ADDS[case]
    home, path = _home(tmp_path, before.encode(), mode=0o644)
    given = {"newline": True} if state == "added" and before and not before.endswith("\n") else {}
    assert _added(home) == {"file": WORD, "state": state, **given}
    assert path.read_text() == (before if after is None else after)
    assert stat.S_IMODE(path.stat().st_mode) == 0o644 and _left(path.parent) == ["authorized_keys"]


UNDONE = {
    "a last line with no newline": f"# the owner's\n{P}",
    "a last line with its newline": f"# the owner's\n{P}\n",
    "a last line ending in a CR alone": f"{P}\r",
}


def test_the_add_taken_out_again_leaves_the_file_byte_for_byte_newline_or_none(tmp_path) -> None:
    """Card L89 (M-4's C5): the add's line taken out by a removal told the newline the add gave (newline) leaves the
    file byte for byte; a line put on after the add's keeps that newline, which it needs; one not told keeps it."""
    for number, (case, before) in enumerate(UNDONE.items()):
        home, path = _home(tmp_path / str(number), before.encode())
        added = _added(home)
        assert added == {"file": WORD, "state": "added", **({} if before.endswith("\n") else {"newline": True})}
        removed = _removed(home, CTL, newline=bool(added.get("newline")))
        assert removed == {"file": WORD, "state": "removed", "removed": 1}, case
        assert path.read_bytes() == before.encode(), case
    home, path = _home(tmp_path / "after", P.encode())
    assert _added(home)["newline"] is True
    path.write_bytes(path.read_bytes() + f"{_key(OTHER)}\n".encode())
    assert _removed(home, CTL, newline=True)["state"] == "removed"
    assert path.read_bytes() == f"{P}\n{_key(OTHER)}\n".encode()
    home, path = _home(tmp_path / "untold", P.encode())
    _added(home)
    assert _removed(home, CTL)["state"] == "removed" and path.read_bytes() == f"{P}\n".encode()


def test_add_makes_a_missing_file_finds_a_line_in_any_file_and_refuses_what_remove_refuses(tmp_path, monkeypatch):
    """A missing ~/.ssh is made 0700 and the file 0600; a line of the key in authorized_keys2 is held; a folder
    elsewhere missing is absent; a file of two hard links, or of another account, is not changed."""
    home = tmp_path / "home"
    home.mkdir()
    assert _added(home) == {"file": WORD, "state": "added"}
    path, second = home / WORD, home / ".ssh" / "authorized_keys2"
    assert (stat.S_IMODE(path.parent.stat().st_mode), stat.S_IMODE(path.stat().st_mode)) == (0o700, 0o600)
    assert path.read_text() == f"{C}\n"
    path.write_text(f"{P}\n")
    second.write_text(f"{_key(CTL)}\n")
    assert _added(home, WORD, ".ssh/authorized_keys2") == {"file": ".ssh/authorized_keys2", "state": "held"}
    assert _added(home, "%h/nowhere/keys") == {"file": "%h/nowhere/keys", "state": "absent"}
    second.unlink()
    os.link(path, tmp_path / "second-name")
    assert _added(home) == {"file": WORD, "state": "refused", "why": "hard-links"}
    (tmp_path / "second-name").unlink()
    monkeypatch.setattr(os, "getuid", lambda: os.geteuid() + 1)
    assert _added(home) == {"file": WORD, "state": "refused", "why": verb.NOT_THE_ACCOUNTS}
    assert path.read_text() == f"{P}\n" and _left(path.parent) == ["authorized_keys"]


def test_add_takes_one_key_s_line_in_the_product_s_form_and_nothing_else() -> None:
    good = {"account": ACCOUNT, "files": [WORD], "line": C}
    assert verb.adding(good) == (ACCOUNT, [WORD], C)
    for bad in (
        {**good, "line": P},
        {**good, "line": _key(CTL, PRODUCT, "restrict")},
        {**good, "line": f"{C}\n{P}"},
        {**good, "line": f" {C}"},
        {**good, "files": []},
        {**good, "account": "../root"},
        {**good, "remove": []},
    ):
        assert verb.adding(bad) is None, bad


def test_add_takes_a_person_s_line_by_its_own_comment_never_the_product_s_or_options() -> None:
    """The retire's step 6 puts the person's own lines on (card L68b): person true takes a key with no options and its
    own comment; the product's comment under person, person false or not a flag, and options in front are refused, at
    the verb and before anything is asked at the engine (keylines.person_line); so is a line of a character neither
    printable nor a tab, which sshd reads as one line where Python and YAML split it (review 697's L4), and the
    product's own line asked with person false (L3), which the verb takes with no person named."""
    good = {"account": ACCOUNT, "files": [WORD], "line": P, "person": True}
    assert verb.adding(good) == (ACCOUNT, [WORD], P) and keylines.person_line(P) == P
    bare = _key(PERSON)
    assert verb.adding({**good, "line": bare}) == (ACCOUNT, [WORD], bare) and keylines.person_line(bare) == bare
    for line in (C, _key(PERSON, "me", "restrict"), f"{P}\n{C}", f" {P}"):
        assert verb.adding({**good, "line": line}) is None and keylines.person_line(line) is None, line
    for flag in (False, "yes", 1):
        assert verb.adding({**good, "person": flag}) is None, flag
    product = {"account": ACCOUNT, "files": [WORD], "line": C}
    assert verb.adding(product) == (ACCOUNT, [WORD], C) and verb.adding({**product, "person": False}) is None
    tabbed = f"{bare}\tme@desk"
    assert verb.adding({**good, "line": tabbed}) is not None and keylines.person_line(tabbed) == tabbed
    for split in ("\v", "\f", "\0", "\x85", "\u2028", "\u2029", "\x1b"):
        line = f"{P}{split}{C}"
        assert verb.adding({**good, "line": line}) is None and keylines.person_line(line) is None, repr(split)
    with pytest.raises(keylines.Refused):
        asyncio.run(keylines.add_person(None, None, C, env={}))  # type: ignore[arg-type]


def _read(account: str = ACCOUNT, comment: str = PRODUCT, pins: tuple[str, ...] = ()) -> str:
    return gate.adopted_line(_key(PROBE), account, PROJECTS, pins, comment=comment)


def test_add_takes_the_read_job_s_line_as_it_stands_its_key_s_other_lines_out_and_no_other_shape(tmp_path) -> None:
    """Card L84: reader true takes guest/reader.py's line for the account asked, its gate's own text with one or two
    pins, the product's comment after the key: held where it stands as it is, else appended, the key's other lines in
    the file taken out and those no read job's line (an owner's change) counted; a copy commented out the owner's no;
    another account, comment, option, folder or program, or person beside it, refused (review 718's M2, L2)."""
    line = _read()
    good = {"account": ACCOUNT, "files": [WORD], "line": line, "reader": True}
    assert verb.adding(good) == (ACCOUNT, [WORD], line)
    text = gate.code(["a" * 64]).replace('"', '\\"')
    assert hashlib.sha256(read_half.PINS.sub("[]", text).encode()).hexdigest() == read_half.GATE
    assert verb.adding({**good, "line": _read(pins=("1" * 64, "2" * 64))}) is not None
    for bad in (
        {**good, "line": re.sub(r"-c '[^']*'", "-c 'exec(input())'", line)},
        {**good, "line": _read(pins=("1" * 64, "2" * 64, "3" * 64))},
        {**good, "reader": False},
        {**good, "person": True},
        {**good, "line": C},
        {**good, "line": _read(account="other")},
        {**good, "line": _read(comment="me@laptop")},
        {**good, "line": line.replace("restrict,", "")},
        {**good, "line": f'from="*",{line}'},
        {**good, "line": line.replace(f' {PROJECTS}"', ' /home/../etc"')},
        {**good, "line": line.replace(f"{_key(PROBE)}", f"{_key(PROBE)} {_key(OTHER)}")},
    ):
        assert verb.adding(bad) is None, bad
    stale = _read(pins=("0" * 64,))
    for before, after, state, narrowed in (
        (f"{P}\n", f"{P}\n{line}\n", "added", 0),
        (f"{P}\n{line}\n", None, "held", 0),
        (f"{stale}\n{P}\n", f"{P}\n{line}\n", "added", 0),
        (f"{stale}\n{P}\n{_key(PROBE, 'bare')}\n", f"{P}\n{line}\n", "added", 1),
        (f'from="192.0.2.1",{line}\n{P}\n', f"{P}\n{line}\n", "added", 1),
        (f"{stale}\n{line}\n{P}\n", f"{line}\n{P}\n", "added", 0),
        (f"#{line}\n{P}\n", None, "declined", 0),
    ):
        home, path = _home(tmp_path / state / str(len(before)), before.encode())
        answer = {"file": WORD, "state": state, **({"narrowed": narrowed} if narrowed else {})}
        assert verb.added([WORD], str(home), ACCOUNT, line, True) == answer, before
        assert path.read_text() == (before if after is None else after)


def test_the_read_job_s_line_is_held_only_where_sshd_reads_it_before_any_other_line_of_its_key(tmp_path) -> None:
    """Review 718's L1: sshd takes the first line of a key in its files' order, so the read job's line is held only
    where it is that line: where a stale one stands in the first file before it in the second, the line goes on the
    first, the stale one taken out, the second left as it is."""
    line, stale, second = _read(), _read(pins=("0" * 64,)), ".ssh/authorized_keys2"
    for first, then, state, after in (
        (f"{P}\n", f"{line}\n", "held", f"{P}\n"),
        (f"{line}\n", f"{stale}\n", "held", f"{line}\n"),
        (f"{stale}\n{P}\n", f"{line}\n", "added", f"{P}\n{line}\n"),
    ):
        home, path = _home(tmp_path / str(len(first + then)) / state, first.encode())
        (home / ".ssh" / "authorized_keys2").write_text(then)
        answered = verb.added([WORD, second], str(home), ACCOUNT, line, True)
        assert answered == {"file": second if (state, first) == ("held", f"{P}\n") else WORD, "state": state}
        assert (path.read_text(), (home / ".ssh" / "authorized_keys2").read_text()) == (after, then)


def test_only_leaves_the_kept_key_s_lines_alone_and_changes_nothing_where_no_file_holds_one(tmp_path) -> None:
    """L19c: keylines-only takes every other key's line out of each file, comments and blank lines kept, once a file
    holds a line of the key to keep; where none does (none at all, or a copy commented out), nothing changes."""
    home, path = _home(tmp_path, f"# keys\n{P}\n{C}\n\n{_key(OTHER, 'x', 'restrict')}\n".encode())
    second = home / ".ssh" / "authorized_keys2"
    second.write_text(f"{P}\n")
    words = [WORD, ".ssh/authorized_keys2", "%h/nowhere/keys"]
    assert verb.only(words, str(home), ACCOUNT, _fp(CTL)) == {
        "files": [
            {"file": WORD, "state": "removed", "removed": 2},
            {"file": ".ssh/authorized_keys2", "state": "removed", "removed": 1},
            {"file": "%h/nowhere/keys", "state": "absent"},
        ]
    }
    assert (path.read_text(), second.read_text()) == (f"# keys\n{C}\n\n", "")
    for before in (f"{P}\n", f"#{C}\n{P}\n"):
        path.write_text(before)
        assert verb.only([WORD], str(home), ACCOUNT, _fp(CTL)) == {"unkept": True}
        assert path.read_text() == before and _left(path.parent) == ["authorized_keys", "authorized_keys2"]
    good = {"account": ACCOUNT, "files": [WORD], "keep": _fp(CTL)}
    assert verb.keeping(good) == (ACCOUNT, [WORD], _fp(CTL))
    for bad in ({**good, "keep": [_fp(CTL)]}, {**good, "keep": "SHA256:x"}, {**good, "files": []}, {**good, "line": C}):
        assert verb.keeping(bad) is None, bad


def test_the_group_is_kept_where_the_file_s_is_another_of_the_account_s(tmp_path) -> None:
    others = sorted(set(os.getgroups()) - {os.getegid()})
    if not others:
        pytest.skip("the account here has no second group: a lane's has")
    home, path = _home(tmp_path, f"{P}\n{C}\n".encode(), mode=0o640)
    os.chown(path, -1, others[0])
    assert _removed(home, CTL)["state"] == "removed"
    assert (path.stat().st_gid, stat.S_IMODE(path.stat().st_mode), path.read_text()) == (others[0], 0o640, f"{P}\n")


def test_authorized_keys_file_none_names_no_file_and_a_command_sshd_names_is_said(tmp_path) -> None:
    """AuthorizedKeysFile none names no file; an AuthorizedKeysCommand other than none is said as command, whose
    program may still give a key the run took out (review 497, L6)."""
    for said, found in (
        ("authorizedkeysfile none\\nauthorizedkeyscommand none", {"files": []}),
        (
            "authorizedkeyscommand /usr/bin/keys-of %u\\nauthorizedkeysfile .ssh/k",
            {"files": [".ssh/k"], "command": True},
        ),
    ):
        sshd = _executable(tmp_path / "sshd", f"#!/bin/sh\nprintf 'port 22\\n{said}\\n'\n")
        assert verb.files(ACCOUNT, str(sshd)) == found, said
    assert keylines.files_outcome(_answer({"files": []})) == ((), keylines.SSHD, False)


def test_a_copy_in_authorized_keys2_and_in_a_file_sshd_names_elsewhere_are_each_removed(tmp_path) -> None:
    home, path = _home(tmp_path, f"{C}\n{P}\n".encode())
    (home / ".ssh" / "authorized_keys2").write_text(f"{_key(CTL, 'a copy')}\n")
    (home / ".config" / "keys").mkdir(parents=True)
    (home / ".config" / "keys" / ACCOUNT).write_text(f"{P}\n{C}\n")
    words = [WORD, ".ssh/authorized_keys2", "%h/.config/keys/%u"]
    assert [_removed(home, CTL, word=word) for word in words] == [
        {"file": word, "state": "removed", "removed": 1} for word in words
    ]
    assert [path.read_text(), (home / ".config" / "keys" / ACCOUNT).read_text()] == [f"{P}\n"] * 2
    assert (home / ".ssh" / "authorized_keys2").read_text() == ""


def test_a_line_is_listed_by_its_fingerprint_and_its_product_form_never_its_text(tmp_path) -> None:
    home, _ = _home(
        tmp_path, f"# {_key(OTHER)}\n{C}\n\n{_key(CTL, PRODUCT, 'restrict')}\n{_key(OTHER)}\n{P}\n".encode()
    )
    found = verb.listed(WORD, str(home), ACCOUNT)
    line = {"options": False, "fleet": None, "controller": None}
    assert found == {
        "file": WORD,
        "state": "read",
        "account": True,
        "lines": [
            {"line": 2, "fingerprint": _fp(CTL), "options": False, "fleet": FLEET, "controller": CONTROLLER},
            {"line": 4, "fingerprint": _fp(CTL), "options": True, "fleet": FLEET, "controller": CONTROLLER},
            {"line": 5, "fingerprint": _fp(OTHER), **line},
            {"line": 6, "fingerprint": _fp(PERSON), **line},
        ],
    }
    said = json.dumps(found)
    assert "me@laptop" not in said and not [seed for seed in (CTL, PERSON, OTHER) if _key(seed).split()[1] in said]


def test_the_product_s_line_names_both_ids_and_the_same_key_bare_is_told_by_its_fingerprint_alone(tmp_path) -> None:
    """Card L46n: product_line's line, which control's hand-over puts on the account and in Proxmox's sshkeys alike,
    read by keylines_read with the fleet's and the controller's IDs; the same key's line with its comment lost, read
    by the same fingerprint and no IDs."""
    key = keys.parsed(_key(CTL))
    assert key is not None and keylines.product_line(key, FLEET, CONTROLLER) == C
    home, _ = _home(tmp_path, f"{C}\n{_key(CTL)}\n".encode())
    found = reader.listed(WORD, str(home), ACCOUNT)["lines"]
    assert isinstance(found, list)
    named = [(each["fingerprint"], each["fleet"], each["controller"]) for each in found]
    assert named == [(_fp(CTL), FLEET, CONTROLLER), (_fp(CTL), None, None)]


def test_this_computer_s_key_is_kept_by_the_verb_whatever_it_is_asked_and_its_comment(tmp_path) -> None:
    home, path = _home(tmp_path, f"{_key(PERSON, PRODUCT)}\n{C}\n".encode())
    assert _removed(home, PERSON, keep=frozenset({_fp(PERSON)})) == {"file": WORD, "state": "unchanged"}
    assert _removed(home, PERSON, CTL, keep=frozenset({_fp(PERSON)}))["removed"] == 1
    assert path.read_text() == f"{_key(PERSON, PRODUCT)}\n"


def test_two_removals_at_once_lose_no_line(tmp_path, monkeypatch) -> None:
    """The first removal, its file read, holds until the second has read it too or a half second has passed: with the
    lock on the folder the second waits for the first's rename and reads what it wrote, so both lines go."""
    home, path = _home(tmp_path, f"{C}\n{P}\n{_key(OTHER)}\n".encode())
    real, second_read, answers = verb.read, threading.Event(), {}
    first = threading.current_thread()

    def second() -> None:
        answers["second"] = _removed(home, OTHER)

    other = threading.Thread(target=second)

    def read(folder, base):
        found = real(folder, base)
        if threading.current_thread() is first and not other.is_alive() and "second" not in answers:
            other.start()
            ends = time.monotonic() + 0.5
            while not second_read.is_set() and time.monotonic() < ends:
                time.sleep(0.01)
        else:
            second_read.set()
        return found

    monkeypatch.setattr(verb, "read", read)
    answers["first"] = _removed(home, CTL)
    other.join(timeout=10)
    assert answers == {
        "first": {"file": WORD, "state": "removed", "removed": 1},
        "second": {"file": WORD, "state": "removed", "removed": 1},
    }
    assert path.read_text() == f"{P}\n" and _left(path.parent) == ["authorized_keys"]


def test_a_write_that_fails_or_a_file_changed_under_it_leaves_the_file_whole_and_no_temporary_file(
    tmp_path, monkeypatch
) -> None:
    before = f"{C}\n{P}\n".encode()
    home, path = _home(tmp_path, before)
    written = os.write

    def full(descriptor, data):
        if bytes(data) == f"{P}\n".encode():
            raise OSError(errno.ENOSPC, "No space left on device")
        return written(descriptor, data)

    monkeypatch.setattr(os, "write", full)
    assert _removed(home, CTL) == {"file": WORD, "state": "failed", "error": "ENOSPC", "left": 1}
    assert path.read_bytes() == before and _left(path.parent) == ["authorized_keys"]
    monkeypatch.undo()
    synced = os.fsync

    def edited(descriptor):
        synced(descriptor)
        if stat.S_ISREG(os.fstat(descriptor).st_mode):
            with open(path, "ab") as appended:
                appended.write(b"# the owner's edit\n")

    monkeypatch.setattr(os, "fsync", edited)
    assert _removed(home, CTL) == {"file": WORD, "state": "refused", "why": "changed", "left": 1}
    assert path.read_bytes() == before + b"# the owner's edit\n" and _left(path.parent) == ["authorized_keys"]


GIVEN = {"addr": "192.0.2.7", "laddr": "2001:db8::3", "lport": "2222"}


@pytest.mark.parametrize(
    ("value", "found"),
    [
        ("192.0.2.7 50000 2001:db8::3 2222", GIVEN),
        ("::ffff:192.0.2.7 1 198.51.100.3 22", {"addr": "::ffff:192.0.2.7", "laddr": "198.51.100.3", "lport": "22"}),
        (None, None),
        ("", None),
        ("192.0.2.7 50000 198.51.100.3", None),
        ("192.0.2.7 50000 198.51.100.3 22 x", None),
        ("192.0.2.7,laddr=10.0.0.1 50000 198.51.100.3 22", None),
        ("192.0.2.7 50000 198.51.100.3 22\nMatch", None),
        ("192.0.2.7\n 50000 198.51.100.3 22", None),
        ("fe80::1%eth0 50000 fe80::2 22", None),
        ("192.0.2.7 50000 198.51.100.3 65536", None),
        ("192.0.2.7 50000 198.51.100.3 0", None),
        ("192.0.2.7 x 198.51.100.3 22", None),
        ("192.0.2.300 50000 198.51.100.3 22", None),
        ("host.example 50000 198.51.100.3 22", None),
    ],
)
def test_the_account_s_connection_is_read_from_ssh_connection_and_held_to_its_form(value, found) -> None:
    assert verb.connection(value) == {"connection": found}
    if found is not None:
        assert verb.held_connection(found) == found


def test_where_takes_each_verb_s_shape_and_nothing_else() -> None:
    files, remove = {"account": ACCOUNT, "files": [WORD]}, {"remove": [_fp(CTL)], "keep": []}
    none: tuple[list[str], frozenset[str], frozenset[str], None] = ([], frozenset(), frozenset(), None)
    assert verb.where("files", {"account": ACCOUNT}) == (ACCOUNT, verb.SSHD, *none)
    assert verb.where("files", {"account": ACCOUNT, "sshd": "/t/sshd"}) == (ACCOUNT, "/t/sshd", *none)
    assert verb.where("files", {"account": ACCOUNT, "connection": GIVEN}) == (ACCOUNT, verb.SSHD, *none[:3], GIVEN)
    assert verb.where("list", files) == (ACCOUNT, verb.SSHD, [WORD], frozenset(), frozenset(), None)
    assert verb.where("remove", {**files, **remove}) == (ACCOUNT, verb.SSHD, [WORD], {_fp(CTL)}, frozenset(), None)
    told = {**files, **remove, "newline": WORD}
    assert verb.where("remove", told) == (ACCOUNT, verb.SSHD, [WORD], {_fp(CTL)}, frozenset(), None)
    assert verb.spec_for(ACCOUNT, None) == f"user={ACCOUNT},host=127.0.0.1,addr=127.0.0.1"
    assert verb.spec_for(ACCOUNT, GIVEN) == f"user={ACCOUNT},host=192.0.2.7,addr=192.0.2.7,laddr=2001:db8::3,lport=2222"
    for name, asked in (
        ("connection", {"account": ACCOUNT}),
        ("files", {"account": ACCOUNT, "connection": None}),
        ("files", {"account": ACCOUNT, "connection": {**GIVEN, "addr": "192.0.2.7,laddr=10.0.0.1"}}),
        ("files", {"account": ACCOUNT, "connection": {**GIVEN, "lport": "22\n"}}),
        ("files", {"account": ACCOUNT, "connection": {**GIVEN, "user": "root"}}),
        ("list", {**files, "connection": GIVEN}),
        ("files", {"account": "dev,addr=1.2.3.4"}),
        ("files", {"account": ACCOUNT, "sshd": "sshd"}),
        ("files", {"account": ACCOUNT, "files": [WORD]}),
        ("list", {"account": ACCOUNT, "files": ["a b"]}),
        ("list", {"account": ACCOUNT, "files": ["\x1b[2J"]}),
        ("list", {"account": ACCOUNT, "files": [WORD] * 17}),
        ("list", {"account": ACCOUNT, "files": [WORD], "sshd": "/t/sshd"}),
        ("list", [ACCOUNT]),
        ("remove", files),
        ("remove", {**files, **remove, "newline": ".ssh/authorized_keys2"}),
        ("list", {**files, "newline": WORD}),
        ("remove", {**files, "remove": ["SHA256:short"], "keep": []}),
        ("remove", {**files, "remove": [_fp(CTL)], "keep": None}),
        ("probe", files),
    ):
        assert verb.where(name, asked) is None, (name, asked)
    # Review 514's L4: a file status names, whatever its letters, is one the verbs take.
    assert verb.where("list", {"account": ACCOUNT, "files": ["%h/.ssh/clés"]})[2] == ["%h/.ssh/clés"]


def test_a_key_file_s_word_is_held_to_one_rule_by_status_the_engine_and_the_verbs() -> None:
    """Review 514's L4: status's found.py and the engine's files_outcome (guest/keys.py's file_word) and the verbs
    (keylines_read.py's) take the same words of AuthorizedKeysFile, so a file status names, --remove-key reads."""
    for word, held in (
        ("%h/.ssh/clés", True),
        (".ssh/authorized_keys", True),
        ("x" * 1024, True),
        ("x" * 1025, False),
        ("", False),
        ("a b", False),
        ("a\tb", False),
        ("\x1b[2J", False),
        ("a\u202eb", False),
        ("a\u00a0b", False),
        (None, False),
    ):
        assert keys.file_word(word) is held and reader.file_word(word) is held, word


# ---------------------------------------------------------------- the verbs' own processes ----


def test_the_verb_s_own_time_ending_a_removal_leaves_no_temporary_file(tmp_path) -> None:
    """The deadline ends the process with os._exit, past the write's finally: the temporary file, held up in fsync,
    is unlinked by the signal's handler, and the old file stands whole beside nothing."""
    before = f"{C}\n{P}\n".encode()
    home, path = _home(tmp_path, before)
    asked = json.dumps({"account": ACCOUNT, "files": [WORD], "remove": [_fp(CTL)], "keep": []})
    program = f"""
import importlib.util, json, os, sys, time
for name in ("ansible", "ansible.module_utils"):
    sys.modules[name] = type(sys)(name)
for name, path in (("ansible.module_utils.keylines_read", {str(READER_FILE)!r}), ("keylines", {str(VERB_FILE)!r})):
    spec = importlib.util.spec_from_file_location(name, path)
    sys.modules[name] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sys.modules[name])
verb = sys.modules["keylines"]
verb.DEADLINE = 0.3
os.fsync = lambda *given: time.sleep(10)
sys.exit(verb.main("remove", json.loads({asked!r}), {str(home)!r}))
"""
    began = time.monotonic()
    ran = subprocess.run([sys.executable, "-I", "-c", program], capture_output=True, timeout=30)
    assert (ran.returncode, ran.stdout, ran.stderr) == (verb.LATE, b"", b"") and time.monotonic() - began < 5
    assert path.read_bytes() == before and _left(path.parent) == ["authorized_keys"]


def test_the_verbs_run_on_python_3_10(tmp_path) -> None:
    floor, env = _floor_python(tmp_path / "empty")
    packed = bundle.sources(keylines.LIST)
    read_as = "ansible.module_utils.keylines_read"
    assert list(packed) == [read_as, "keylines", bundle.DISPATCHER] and packed["keylines"] == VERB_FILE.read_text()
    assert packed[read_as] == READER_FILE.read_text()
    assert all(bundle.sources(each) == packed for each in (keylines.CONNECTION, keylines.FILES, keylines.REMOVE))
    checked = _ran([*floor, "-I", "-B", "-c", FLOOR_CHECK], json.dumps(packed), env)
    assert (checked.returncode, checked.stderr) == (0, b""), checked.stderr.decode()[-3000:]
    assert json.loads(checked.stdout) == {"version": list(FLOOR), "outside": []}
    content = f"{C}\n{P}\n"
    program = f"""
import json, os, sys, tempfile
packed = json.loads(sys.stdin.read())
for name in ("ansible", "ansible.module_utils"):
    sys.modules[name] = type(sys)(name)
for name in ("ansible.module_utils.keylines_read", "keylines"):
    sys.modules[name] = type(sys)(name)
    exec(compile(packed[name], name, "exec"), sys.modules[name].__dict__)
verb = sys.modules["keylines"]
home = tempfile.mkdtemp()
os.makedirs(os.path.join(home, ".ssh"))
with open(os.path.join(home, ".ssh", "authorized_keys"), "w") as made:
    made.write({content!r})
found = [verb.removed(".ssh/authorized_keys", home, "dev", frozenset([{_fp(CTL)!r}]), frozenset())]
found += [verb.listed(".ssh/authorized_keys", home, "dev"), verb.files("dev", "/nonexistent/sshd", {GIVEN!r})]
found += [verb.connection("192.0.2.7 50000 2001:db8::3 2222")]
print(json.dumps(found))
"""
    ran = _ran([*floor, "-I", "-B", "-c", program], json.dumps(packed), env)
    assert (ran.returncode, ran.stderr) == (0, b""), ran.stderr.decode()[-3000:]
    removed, listed, files, connection = json.loads(ran.stdout)
    assert removed == {"file": WORD, "state": "removed", "removed": 1}
    assert [line["fingerprint"] for line in listed["lines"]] == [_fp(PERSON)] and files == {"error": "sshd"}
    assert connection == {"connection": GIVEN}


# ---------------------------------------------------------------- the person's side, in-process ----


def _answer(line: object, status: int = 0) -> remote.Answer:
    return remote.Answer(status, (line,), "")


OWN = keys.Offered(frozenset({_fp(PERSON)}))


def test_the_add_s_answer_is_held_to_its_shape_and_an_id_that_is_none_refused() -> None:
    bad, both = keylines.NotReached(keylines.BAD_ANSWER), (keylines.SSHD, False, True, 1)
    for line, found in (
        ({"file": WORD, "state": "added"}, keylines.Added(WORD, "added", keylines.SSHD)),
        ({"file": WORD, "state": "held"}, keylines.Added(WORD, "held", keylines.SSHD)),
        ({"file": WORD, "state": "added", "newline": True}, keylines.Added(WORD, "added", keylines.SSHD, newline=True)),
        ({"file": WORD, "state": "added", "newline": False}, bad),
        ({"file": WORD, "state": "held", "newline": True}, bad),
        ({"file": WORD, "state": "added", "narrowed": 2}, keylines.Added(WORD, "added", keylines.SSHD, narrowed=2)),
        ({"file": WORD, "state": "added", "newline": True, "narrowed": 1}, keylines.Added(WORD, "added", *both)),
        ({"file": WORD, "state": "added", "narrowed": 0}, bad),
        ({"file": WORD, "state": "added", "narrowed": True}, bad),
        ({"file": WORD, "state": "added", "newline": False, "narrowed": 1}, bad),
        ({"file": WORD, "state": "held", "narrowed": 1}, bad),
        ({"file": WORD, "state": "declined"}, keylines.File(WORD, "declined")),
        ({"file": WORD, "state": "refused", "why": "fifo"}, keylines.File(WORD, "refused", "fifo")),
        ({"file": WORD, "state": "failed", "error": "ENOSPC"}, keylines.File(WORD, "failed", "ENOSPC")),
        ({"file": ".ssh/elsewhere", "state": "added"}, bad),
        ({"file": WORD, "state": "added", "line": C}, bad),
        ({"file": WORD, "state": "removed", "removed": 1}, bad),
    ):
        assert keylines.added_outcome(_answer(line), (WORD,), keylines.SSHD) == found, line
    with pytest.raises(keylines.Refused):
        asyncio.run(keylines.add(None, None, _public(CTL), fleet="none", controller=CONTROLLER, env={}))


def test_each_answer_is_held_to_its_shape_and_nothing_raw_reaches_a_person() -> None:
    words = (WORD, ".ssh/authorized_keys2")
    good = {"line": 1, "fingerprint": _fp(CTL), "options": False, "fleet": FLEET, "controller": CONTROLLER}
    mine = {"line": 2, "fingerprint": _fp(PERSON), "options": False, "fleet": None, "controller": None}
    read = {"file": WORD, "state": "read", "account": True, "lines": [good, mine]}
    absent = {"file": words[1], "state": "absent"}
    listed = keylines.listed_outcome(_answer({"files": [read, absent]}), words, keylines.SSHD, OWN)
    assert listed == keylines.Listed(
        (keylines.File(WORD, "read", account=True), keylines.File(words[1], "absent")),
        (
            keylines.KeyLine(WORD, 1, _fp(CTL), True, FLEET, CONTROLLER, False),
            keylines.KeyLine(WORD, 2, _fp(PERSON), False, None, None, True),
        ),
        keylines.SSHD,
        (),
    )
    bad = keylines.NotReached(keylines.BAD_ANSWER)
    for line in (
        {"files": [read]},
        {"files": [absent, read]},
        {"files": [{**read, "lines": [{**good, "fingerprint": "\x1b[31mred"}]}, absent]},
        {"files": [{**read, "lines": [{**good, "fleet": FLEET.upper()}]}, absent]},
        {"files": [{**read, "lines": [{**good, "controller": None}]}, absent]},
        {"files": [{**read, "lines": [{**good, "line": 0}]}, absent]},
        {"files": [{**read, "lines": [{**good, "text": C}]}, absent]},
        {"files": [{**read, "account": "yes"}, absent]},
        {"files": [{"file": WORD, "state": "refused", "why": "it is \x1b[2J"}, absent]},
        {"files": [{"file": WORD, "state": "removed", "removed": 1}, absent]},
        {"files": [read, absent], "more": 1},
    ):
        assert keylines.listed_outcome(_answer(line), words, keylines.SSHD, OWN) == bad, line
    assert keylines.listed_outcome(remote.Answer(9, (), ""), words, keylines.SSHD, OWN) == keylines.NotReached(
        "timeout"
    )
    assert keylines.listed_outcome(remote.NotAnswered("not reached", False), words, "", OWN) == keylines.NotReached(
        "not reached"
    )
    gone = {"file": WORD, "state": "removed", "removed": 2}
    held = {"file": words[1], "state": "refused", "why": keylines.NOT_THE_ACCOUNTS, "left": 1}
    removed = keylines.removed_outcome(_answer({"files": [gone, held]}), words, keylines.DEFAULTED)
    assert removed == keylines.Removed(
        (
            keylines.File(WORD, "removed", count=2),
            keylines.File(words[1], "refused", keylines.NOT_THE_ACCOUNTS, count=1),
        ),
        keylines.DEFAULTED,
    )
    defaulted = (
        "only .ssh/authorized_keys and .ssh/authorized_keys2 were read on alpha, since its sshd did not say which files"
        " it reads: a file its sshd_config names elsewhere may still hold a line of the key"
    )
    assert removed.said("alpha") == (
        defaulted,
        ".ssh/authorized_keys2 on alpha is not the account's own, so it was not changed: its 1 line(s) of the key still"
        " log in",
        keylines.STILL_OPEN,
    )
    assert dataclasses.replace(removed, source=keylines.SSHD).said("alpha")[0] != defaulted
    assert keylines.Listed((), (), keylines.DEFAULTED, ()).said("alpha") == (defaulted,)
    assert keylines.Listed((), (), keylines.SSHD, ()).said("alpha") == ()
    command = keylines.COMMAND.format(name="alpha")
    assert keylines.Listed((), (), keylines.SSHD, (), True).said("alpha") == (command,)
    assert dataclasses.replace(removed, command=True).said("alpha")[:2] == (defaulted, command)
    for line in (
        {"files": [{**gone, "removed": 0}, held]},
        {"files": [{"file": WORD, "state": "failed", "error": "no space"}, held]},
        {"files": [{"file": WORD, "state": "unchanged", "left": 3}, held]},
        {"files": [{**gone, "file": "/etc/shadow"}, held]},
    ):
        assert keylines.removed_outcome(_answer(line), words, "") == bad, line


def test_the_files_are_sshd_s_or_the_default_where_sudo_refuses_or_sshd_says_nothing() -> None:
    sshd = ((".ssh/keys.d/%u",), keylines.SSHD)
    assert keylines.files_outcome(_answer({"files": [".ssh/keys.d/%u"]})) == (*sshd, False)
    assert keylines.files_outcome(_answer({"files": [".ssh/keys.d/%u"], "command": True})) == (*sshd, True)
    assert keylines.files_outcome(_answer({"files": []})) == ((), keylines.SSHD, False)
    assert keylines.files_outcome(_answer({"files": ["%h/.ssh/clés"]})) == (("%h/.ssh/clés",), keylines.SSHD, False)
    defaulted = ((WORD, ".ssh/authorized_keys2"), keylines.DEFAULTED, False)
    assert keylines.files_outcome(remote.NotRun("sudo: a password is required", True)) == defaulted
    assert keylines.files_outcome(_answer({"error": "sshd"})) == defaulted
    bad = keylines.NotReached(keylines.BAD_ANSWER)
    for line in (
        {"files": ["a b"]},
        {"files": ["x"] * 17},
        {"files": ["\x1b[2J"]},
        {"files": "x"},
        {"error": "x"},
        {"files": [], "command": False},
        {"files": [], "command": 1},
        {"command": True},
    ):
        assert keylines.files_outcome(_answer(line)) == bad, line
    assert keylines.files_outcome(remote.NotRun("python3: not found", False)) == keylines.NotReached(
        "python3: not found"
    )


def test_the_connection_is_taken_only_in_its_form() -> None:
    assert keylines.connection_outcome(_answer({"connection": GIVEN})) == GIVEN
    assert keylines.connection_outcome(_answer({"connection": None})) is None
    bad = keylines.NotReached(keylines.BAD_ANSWER)
    for line in (
        {"connection": {**GIVEN, "addr": "192.0.2.7,laddr=10.0.0.1"}},
        {"connection": {**GIVEN, "laddr": "198.51.100.3\nMatch"}},
        {"connection": {**GIVEN, "lport": "70000"}},
        {"connection": {**GIVEN, "lport": 22}},
        {"connection": {**GIVEN, "user": "root"}},
        {"connection": "192.0.2.7 50000 198.51.100.3 22"},
        {"connection": None, "files": []},
        [GIVEN],
    ):
        assert keylines.connection_outcome(_answer(line)) == bad, line
    assert keylines.connection_outcome(_answer({"connection": None}, 6)) == bad


def test_the_engine_asks_the_verb_to_keep_this_computer_s_keys(monkeypatch, job) -> None:
    sent: list[tuple[str, object]] = []

    async def offered(*given) -> keys.Offered:
        return keys.Offered(frozenset({_fp(PERSON), _fp(OTHER)}))

    async def helper(job, target, verb, *, asked=None, **named) -> remote.Outcome:
        sent.append((verb, asked))
        answers = {
            keylines.CONNECTION: {"connection": None},
            keylines.FILES: {"files": [WORD]},
            keylines.REMOVE: {"files": [{"file": WORD, "state": "removed", "removed": 1}]},
        }
        return _answer(answers[verb])

    monkeypatch.setattr(keylines, "_offered", offered)
    monkeypatch.setattr(remote, "helper", helper)
    alpha = runner.machine("agent-warehouse-machine-alpha", "192.0.2.1", ACCOUNT, Path("/nonexistent"))
    removed = asyncio.run(keylines.remove(job, alpha, [_public(CTL)], name="alpha", env={}))
    assert removed == keylines.Removed((keylines.File(WORD, "removed", count=1),), keylines.SSHD)
    assert sent[-1] == (
        keylines.REMOVE,
        {"account": ACCOUNT, "files": [WORD], "remove": [_fp(CTL)], "keep": sorted({_fp(PERSON), _fp(OTHER)})},
    )
    # Review 497, H1: given the listing holding read, the removal works from its files and asks sshd -T nothing.
    sent.clear()
    files = (keylines.File(WORD, "read", account=True), keylines.File(".ssh/third", "absent"))
    listed = keylines.Listed(files, (), keylines.DEFAULTED, (), True)
    answers = {"files": [{"file": WORD, "state": "removed", "removed": 1}, {"file": ".ssh/third", "state": "absent"}]}
    monkeypatch.setattr(remote, "helper", lambda *given, asked=None, **named: _sent(sent, given[2], asked, answers))
    removed = asyncio.run(
        keylines.remove(job, alpha, given=keylines.Given((_fp(CTL),)), listed=listed, name="a", env={}, newline=WORD)
    )
    assert removed == keylines.Removed(
        (keylines.File(WORD, "removed", count=1), keylines.File(".ssh/third", "absent")), keylines.DEFAULTED, True
    )
    assert [verb for verb, _ in sent] == [keylines.REMOVE] and sent[0][1]["files"] == [WORD, ".ssh/third"], sent
    # Card L89: the file the add gave a newline is named to the verb, never one it does not read.
    assert sent[0][1]["newline"] == WORD
    sent.clear()
    given = keylines.Given((_fp(CTL),))
    asyncio.run(keylines.remove(job, alpha, given=given, listed=listed, name="a", env={}, newline=".ssh/other"))
    assert "newline" not in sent[0][1], sent


def test_only_is_refused_on_the_person_s_account_and_its_answer_held_to_its_shape(monkeypatch, job) -> None:
    """L19c: the engine's only asks keylines-only to keep the key's fingerprint on an automation account, never on
    vm_user's (the person's) nor where no vm_user is given, and takes its answer as removed's, or Unkept, and nothing
    else; where sshd did not say its files, or names an AuthorizedKeysCommand, it asks nothing (Unproven, review 645's
    M2), since no file's state could show the one key left."""
    sent: list[tuple[str, object]] = []
    answers: dict[str, object] = {keylines.CONNECTION: {"connection": None}, keylines.FILES: {"files": [WORD]}}

    async def helper(job, target, verb, *, asked=None, **named) -> remote.Outcome:
        sent.append((verb, asked))
        return _answer(answers[verb])

    monkeypatch.setattr(remote, "helper", helper)
    auto = runner.machine("agent-warehouse-machine-alpha", "192.0.2.1", "aw-auto", Path("/nonexistent"))
    for person in ("aw-auto", ""):
        with pytest.raises(keylines.Refused, match="the person's own"):
            asyncio.run(keylines.only(job, auto, _public(CTL), person=person, env={}))
    assert sent == []
    unproven = []
    for files in ({"error": "sshd"}, {"files": [WORD], "command": True}):
        answers[keylines.FILES] = files
        unproven.append(asyncio.run(keylines.only(job, auto, _public(CTL), person=ACCOUNT, env={})))
    assert unproven == [keylines.Unproven(keylines.DEFAULTED), keylines.Unproven(keylines.SSHD, True)]
    assert keylines.ONLY not in [verb for verb, _ in sent]
    answers[keylines.FILES] = {"files": [WORD]}
    said = []
    for answer in (
        {"files": [{"file": WORD, "state": "removed", "removed": 2}]},
        {"unkept": True},
        {"unkept": False},
    ):
        answers[keylines.ONLY] = answer
        said.append(asyncio.run(keylines.only(job, auto, _public(CTL), person=ACCOUNT, env={})))
    assert said == [
        keylines.Removed((keylines.File(WORD, "removed", count=2),), keylines.SSHD),
        keylines.Unkept(),
        keylines.NotReached(keylines.BAD_ANSWER),
    ]
    assert sent[-1] == (keylines.ONLY, {"account": "aw-auto", "files": [WORD], "keep": _fp(CTL)})


async def _sent(sent: list, verb: str, asked: object, answer: object) -> remote.Outcome:
    sent.append((verb, asked))
    return _answer(answer)


def test_holding_fails_where_ssh_g_or_the_machine_gives_no_answer_or_a_file_could_not_be_read(monkeypatch, job):
    """Review 497, M2: holding, past 3.0's refusals, fails with nothing changed where this computer's ssh -G does not
    answer, where the machine's listing gave no answer, and where a file of it could not be read."""
    alpha = runner.machine("agent-warehouse-machine-alpha", "192.0.2.1", ACCOUNT, Path("/nonexistent"))
    env = {"HOME": str(Path(os.environ["HOME"]))}
    shown: list[runner.Result] = [runner.Done(255, (), "ssh: bad   option")]

    async def ssh_g(*given) -> runner.Result:
        return shown[0]

    found: list[object] = [keylines.NotReached(keylines.TIMEOUT)]

    async def listing(*given, **named) -> object:
        return found[0]

    monkeypatch.setattr(runner, "shown", ssh_g)
    monkeypatch.setattr(keylines, "list", listing)

    def holding() -> keylines.Holding:
        return asyncio.run(keylines.holding(job, alpha, _fp(CTL), name="alpha", env=env))

    with pytest.raises(keylines.Failed, match=r"could not say which keys it offers alpha \(ssh -G\): ssh: bad option"):
        holding()
    shown[0] = runner.Done(0, (), "")
    with pytest.raises(keylines.Failed, match="the key lines of dev on alpha could not be read: timeout"):
        holding()
    refused = keylines.File(".ssh/authorized_keys2", "refused", "fifo")
    found[0] = keylines.Listed((keylines.File(WORD, "read", account=True), refused), (), keylines.SSHD, ())
    with pytest.raises(
        keylines.Failed, match=r"authorized_keys2 \(fifo\) on alpha could not be read, so .* nothing was"
    ):
        holding()
    found[0] = dataclasses.replace(found[0], files=(keylines.File(WORD, "read", account=True),))
    assert holding().listed == found[0]


def test_only_configure_gives_a_fingerprint_as_given_and_only_the_command_line_s() -> None:
    """Review 497, L7: Given passes a fingerprint without a typed name, so only engine/configure.py makes one, from
    Plan.remove_key, the fingerprint the person typed on deploy's command line; and the retire's step 8 (card L25c),
    from the lines that VM's own listing shows naming the fleet and the retired controller (machines.by_record), on an
    adopted machine too (card L25e)."""
    made = []
    for path in sorted((REPO / "lib" / "claude_vm").rglob("*.py")):
        text = path.read_text()
        for node in ast.walk(ast.parse(text)) if "keylines" in text else ():
            if isinstance(node, ast.Call) and ast.unparse(node.func).split(".")[-1] == "Given":
                made.append((path.relative_to(REPO).as_posix(), ast.unparse(node)))
    assert made == [
        ("lib/claude_vm/control/machines.py", "keylines.Given(recorded)"),
        ("lib/claude_vm/control/retire_machines.py", "keylines.Given(recorded)"),
        ("lib/claude_vm/engine/configure.py", "keylines.Given((self.plan.remove_key,))"),
    ], made


def test_a_removal_is_refused_before_anything_changes(monkeypatch, job) -> None:
    """A typed name not the target's (whatever name the caller gives, and on a machine with no listed name), a
    fingerprint that is not one, no key, this computer's own key (by its key or its fingerprint, whatever its comment),
    and an identity this run cannot read: each Refused, nothing sent."""

    async def offered(*given) -> keys.Offered:
        return OWN

    async def sent(*given, **named):
        pytest.fail("a removal refused sent its verb")

    monkeypatch.setattr(keylines, "_offered", offered)
    monkeypatch.setattr(remote, "helper", sent)
    alpha = runner.machine("agent-warehouse-machine-alpha", "192.0.2.1", ACCOUNT, Path("/nonexistent"))

    def remove(*given, **named) -> object:
        return asyncio.run(keylines.remove(job, alpha, *given, name="alpha", env={}, **named))

    with pytest.raises(keylines.Refused, match="with beta's name typed"):
        asyncio.run(keylines.remove(job, alpha, typed=keylines.Typed("beta", (_fp(CTL),)), name="beta", env={}))
    vm = dataclasses.replace(alpha, identity=f"agent-warehouse-{FLEET}")
    with pytest.raises(keylines.Refused, match="with alpha's name typed"):
        asyncio.run(keylines.remove(job, vm, typed=keylines.Typed("alpha", (_fp(CTL),)), name="alpha", env={}))
    for given, named, said in (
        ((), {"typed": keylines.Typed("beta", (_fp(CTL),))}, "with alpha's name typed"),
        ((), {"typed": keylines.Typed("alpha,", (_fp(CTL),))}, "with alpha's name typed"),
        ((), {"typed": keylines.Typed("alpha", ("SHA256:short",))}, "ssh-keygen -l prints"),
        ((), {}, "no key was given"),
        (([_key(CTL)],), {}, "a Key"),
        (([_public(PERSON)],), {}, "this computer's own key is never removed"),
        ((), {"typed": keylines.Typed("alpha", (_fp(PERSON),))}, "this computer's own key is never removed"),
    ):
        with pytest.raises(keylines.Refused, match=said):
            remove(*given, **named)

    async def unread(*given) -> keys.Offered:
        return keys.Offered(frozenset(), ("the identity file /x/id_work",))

    monkeypatch.setattr(keylines, "_offered", unread)
    with pytest.raises(keylines.Refused, match="cannot tell that no key to remove is its own"):
        remove([_public(CTL)])


def test_the_engine_s_side_reaches_a_machine_through_remote_helper_alone() -> None:
    tree = ast.parse(ENGINE_FILE.read_text())
    calls = {
        f"{node.func.value.id}.{node.func.attr}"
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name)
    }
    assert {call for call in calls if call.split(".")[0] in ("children", "subprocess", "asyncio", "os")} == set()
    assert {call for call in calls if call.startswith(("runner.", "remote."))} == {
        "runner.Limits",
        "runner.listed_identity",
        "runner.shown",
        "remote.helper",
    }, calls


# ---------------------------------------------------------------- through the helper, on a stand-in machine ----


def _reached(tmp_path: Path, engine_guard, **given) -> Machine:
    root = tmp_path / "machines"
    made = dataclasses.replace(machine(root, "alpha", **given), identity=runner.listed_identity("alpha"))
    filed(made)
    engine_guard.first_on_path(ssh_stand_in(root, [made]))
    return made


def _env() -> dict[str, str]:
    """The run's environment, with no agent of this computer's in it."""
    return {name: value for name, value in os.environ.items() if name != "SSH_AUTH_SOCK"}


def _sshd(tmp_path: Path, said: str) -> tuple[Path, Path]:
    """A stand-in sshd that keeps its arguments and says AuthorizedKeysFile as said: its path and its log."""
    log = tmp_path / "sshd-args.txt"
    program = _executable(
        tmp_path / "sshd", f"#!/bin/sh\nprintf '%s\\n' \"$@\" > '{log}'\nprintf 'port 22\\n{said}\\n'\n"
    )
    return program, log


def _keys_in(alpha: Machine, name: str, text: str) -> Path:
    path = alpha.home / name
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.write_text(text)
    path.chmod(0o600)
    return path


def test_listed_and_removed_in_the_files_sshd_names_for_the_account(tmp_path, engine_guard, job) -> None:
    alpha = _reached(tmp_path, engine_guard)
    with (alpha.home / ".bashrc").open("a") as bashrc:
        bashrc.write("export SSH_CONNECTION='192.0.2.7 50000 2001:db8::3 2222'\n")
    sshd, log = _sshd(tmp_path, "authorizedkeysfile .ssh/keys.d/%%u .ssh/authorized_keys2")
    named = _keys_in(alpha, f".ssh/keys.d/{alpha.account}", f"{P}\n{C}\n")
    second = _keys_in(alpha, ".ssh/authorized_keys2", f"{_key(CTL, 'a copy')}\n")
    unread = _keys_in(alpha, ".ssh/authorized_keys", f"{C}\n")
    on = {"env": _env(), "python": "python3", "become_exe": "sudo", "stand_in": str(sshd)}
    listed = asyncio.run(keylines.list(job, target(alpha), **on))
    assert isinstance(listed, keylines.Listed) and listed.source == keylines.SSHD, listed
    assert [(each.file, each.state, each.account) for each in listed.files] == [
        (".ssh/keys.d/%u", "read", True),
        (".ssh/authorized_keys2", "read", True),
    ]
    assert [(line.file, line.line, line.fingerprint, line.form, line.own) for line in listed.lines] == [
        (".ssh/keys.d/%u", 1, _fp(PERSON), False, False),
        (".ssh/keys.d/%u", 2, _fp(CTL), True, False),
        (".ssh/authorized_keys2", 1, _fp(CTL), False, False),
    ]
    removed = asyncio.run(keylines.remove(job, target(alpha), [_public(CTL)], name="alpha", **on))
    assert removed == keylines.Removed(
        (
            keylines.File(".ssh/keys.d/%u", "removed", count=1),
            keylines.File(".ssh/authorized_keys2", "removed", count=1),
        ),
        keylines.SSHD,
    )
    assert removed.said("alpha") == (keylines.STILL_OPEN,)
    assert (named.read_text(), second.read_text(), unread.read_text()) == (f"{P}\n", "", f"{C}\n")
    assert log.read_text().splitlines() == ["-T", "-C", verb.spec_for(alpha.account, GIVEN)]
    assert [entry["n"] for entry in alpha.sudo_calls()] == [True, True]


def test_add_puts_the_fleet_s_line_beside_the_person_s_once(tmp_path, engine_guard, job) -> None:
    alpha = _reached(tmp_path, engine_guard)
    path = _keys_in(alpha, WORD, f"{P}\n")
    sshd, _ = _sshd(tmp_path, "authorizedkeysfile .ssh/authorized_keys")
    on = {"env": _env(), "python": "python3", "become_exe": "sudo", "stand_in": str(sshd)}
    for state in ("added", "held"):
        found = asyncio.run(keylines.add(job, target(alpha), _public(CTL), fleet=FLEET, controller=CONTROLLER, **on))
        assert found == keylines.Added(WORD, state, keylines.SSHD), found
    assert path.read_text() == f"{P}\n{C}\n"


def test_add_person_puts_the_person_s_own_line_beside_the_fleet_s_once(tmp_path, engine_guard, job) -> None:
    alpha = _reached(tmp_path, engine_guard)
    path = _keys_in(alpha, WORD, f"{C}\n")
    sshd, _ = _sshd(tmp_path, "authorizedkeysfile .ssh/authorized_keys")
    on = {"env": _env(), "python": "python3", "become_exe": "sudo", "stand_in": str(sshd)}
    for state in ("added", "held"):
        found = asyncio.run(keylines.add_person(job, target(alpha), P, **on))
        assert found == keylines.Added(WORD, state, keylines.SSHD), found
    assert path.read_text() == f"{C}\n{P}\n"


def test_add_reader_puts_the_read_job_s_line_on_and_read_lines_finds_it_for_a_release_to_take_out(
    tmp_path, engine_guard, job
) -> None:
    """Card L84: keylines.add_reader writes guest/reader.py's line for the account by keylines-add, once; list then
    reports it with options and the fleet and controller its comment names, read_lines gives its fingerprint for those
    alone, and remove takes it out by that fingerprint, the person's line kept."""
    alpha = _reached(tmp_path, engine_guard)
    path = _keys_in(alpha, WORD, f"{P}\n")
    sshd, _ = _sshd(tmp_path, "authorizedkeysfile .ssh/authorized_keys")
    on = {"env": _env(), "python": "python3", "become_exe": "sudo", "stand_in": str(sshd)}
    folder = f"{alpha.home}/projects"
    named = {"fleet": FLEET, "controller": CONTROLLER, "folder": folder}
    for state in ("added", "held"):
        found = asyncio.run(keylines.add_reader(job, target(alpha), _public(PROBE), **named, **on))
        assert found == keylines.Added(WORD, state, keylines.SSHD), found
    line = gate.adopted_line(_key(PROBE), alpha.account, folder, comment=PRODUCT)
    assert path.read_text() == f"{P}\n{line}\n"
    listed = asyncio.run(keylines.list(job, target(alpha), **on))
    assert isinstance(listed, keylines.Listed), listed
    read = keylines.read_lines(listed, FLEET, [CONTROLLER])
    assert read == keylines.Read((_fp(PROBE),))
    none = keylines.Read(())
    assert keylines.read_lines(listed, FLEET, [FLEET]) == none == keylines.read_lines(listed, CONTROLLER, [CONTROLLER])
    removed = asyncio.run(keylines.remove(job, target(alpha), name="alpha", read=read, listed=listed, **on))
    assert isinstance(removed, keylines.Removed) and path.read_text() == f"{P}\n", removed
    with pytest.raises(keylines.Refused):
        asyncio.run(keylines.add_reader(job, target(alpha), _public(PROBE), **{**named, "controller": "c"}, **on))


def test_only_leaves_the_fleet_s_line_alone_on_the_account(tmp_path, engine_guard, job) -> None:
    """L19c: on a machine, keylines-only takes the person's line off the account its sshd reads keys for, the fleet's
    kept; run again it takes nothing more."""
    alpha = _reached(tmp_path, engine_guard)
    path = _keys_in(alpha, WORD, f"{P}\n{C}\n")
    sshd, _ = _sshd(tmp_path, "authorizedkeysfile .ssh/authorized_keys")
    on = {"env": _env(), "python": "python3", "become_exe": "sudo", "stand_in": str(sshd)}
    found = [asyncio.run(keylines.only(job, target(alpha), _public(CTL), person="nobody", **on)) for _ in range(2)]
    assert found == [
        keylines.Removed((keylines.File(WORD, "removed", count=1),), keylines.SSHD),
        keylines.Removed((keylines.File(WORD, "unchanged"),), keylines.SSHD),
    ], found
    assert path.read_text() == f"{C}\n"


def test_where_sudo_refuses_the_default_files_are_read_and_sshd_never_run(tmp_path, engine_guard, job) -> None:
    alpha = _reached(tmp_path, engine_guard, sudo_password="the-right-one")
    sshd, log = _sshd(tmp_path, "authorizedkeysfile .ssh/elsewhere")
    first = _keys_in(alpha, ".ssh/authorized_keys", f"{C}\n{P}\n")
    _keys_in(alpha, ".ssh/authorized_keys2", f"{C}\n")
    on = {"env": _env(), "python": "python3", "become_exe": "sudo", "stand_in": str(sshd)}
    removed = asyncio.run(keylines.remove(job, target(alpha), [_public(CTL)], name="alpha", **on))
    assert removed == keylines.Removed(
        tuple(keylines.File(word, "removed", count=1) for word in (WORD, ".ssh/authorized_keys2")), keylines.DEFAULTED
    )
    assert first.read_text() == f"{P}\n" and not log.exists()
    assert removed.said("alpha")[0].startswith("only .ssh/authorized_keys and .ssh/authorized_keys2 were read on alpha")
    assert [(entry["n"], entry["S"]) for entry in alpha.sudo_calls()] == [(True, False)]


def test_a_stripped_comment_is_removed_only_by_its_fingerprint_with_the_typed_name(tmp_path, engine_guard, job):
    """The machine's root stripped the controller's comment and put it on the person's own key: the listing names the
    stripped line by its fingerprint as not this computer's, and this computer's key as its own whatever its comment;
    the line goes by that fingerprint with alpha's name typed, and this computer's key never."""
    alpha = _reached(tmp_path, engine_guard)
    identity = tmp_path / "id_work"
    identity.write_text("")
    identity.with_name("id_work.pub").write_text(_key(PERSON, "work") + "\n")
    path = _keys_in(alpha, ".ssh/authorized_keys", f"{_key(PERSON, PRODUCT)}\n{_key(CTL)}\n{_key(OTHER)}\n")
    at = target(alpha, identity_file=identity)
    sshd, log = _sshd(tmp_path, "")
    on = {"env": _env(), "python": "python3", "become_exe": "sudo", "stand_in": str(sshd)}
    listed = asyncio.run(keylines.list(job, at, **on))
    assert isinstance(listed, keylines.Listed) and listed.source == keylines.DEFAULTED, listed
    assert log.read_text().splitlines() == ["-T", "-C", f"user={alpha.account},host=127.0.0.1,addr=127.0.0.1"]
    assert [(line.line, line.fingerprint, line.form, line.own) for line in listed.lines] == [
        (1, _fp(PERSON), True, True),
        (2, _fp(CTL), False, False),
        (3, _fp(OTHER), False, False),
    ]
    with pytest.raises(keylines.Refused, match="this computer's own key is never removed"):
        asyncio.run(keylines.remove(job, at, typed=keylines.Typed("alpha", (_fp(PERSON),)), name="alpha", **on))
    removed = asyncio.run(keylines.remove(job, at, typed=keylines.Typed("alpha", (_fp(CTL),)), name="alpha", **on))
    assert isinstance(removed, keylines.Removed) and removed.files[0] == keylines.File(WORD, "removed", count=1)
    assert path.read_text() == f"{_key(PERSON, PRODUCT)}\n{_key(OTHER)}\n"


# ---------------------------------------------------------------- a real sshd, on a lane ----

SSHD_HERE = Path(verb.SSHD)
SSH_HERE, KEYGEN_HERE = shutil.which("ssh", path=os.defpath), shutil.which("ssh-keygen", path=os.defpath)
MATCHED = {
    "Address": "Match Address 10.9.9.9\n  AuthorizedKeysFile .ssh/not-this\nMatch Address 127.0.0.3\n",
    "LocalAddress": "Match LocalAddress 127.0.0.2\n",
    "LocalPort": "Match LocalPort {port}\n",
}


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.2", 0))
        return probe.getsockname()[1]


def _listening(port: int) -> bool:
    with socket.socket() as probe:
        return probe.connect_ex(("127.0.0.2", port)) == 0


@pytest.mark.skipif(
    not (sys.platform == "linux" and SSHD_HERE.is_file() and SSH_HERE and KEYGEN_HERE),
    reason="no OpenSSH server here: a lane has one",
)
def test_a_real_sshd_s_match_blocks_resolve_for_the_connection_the_account_came_in_on(tmp_path) -> None:
    """The account logs in to a real sshd at 127.0.0.2 from 127.0.0.3; keylines-connection reads its SSH_CONNECTION,
    and sshd -T, asked for it, takes each kind of Match block's AuthorizedKeysFile, where the loopback alone gave the
    global one or failed."""
    account, port = pwd.getpwuid(os.getuid()).pw_name, _free_port()
    for name in ("host", "client"):
        subprocess.run([str(KEYGEN_HERE), "-q", "-t", "ed25519", "-N", "", "-f", str(tmp_path / name)], check=True)
    common = f"HostKey {tmp_path / 'host'}\nPidFile none\nUsePAM no\nStrictModes no\nLogLevel ERROR\n"
    served = tmp_path / "sshd_config"
    keys_file = tmp_path / "client.pub"
    served.write_text(f"Port {port}\nListenAddress 127.0.0.2\n{common}AuthorizedKeysFile {keys_file}\n")
    with (tmp_path / "sshd.log").open("wb") as said:
        started = [str(SSHD_HERE), "-D", "-e", "-f", str(served)]
        server = subprocess.Popen(started, stdin=subprocess.DEVNULL, stderr=said)
    try:
        until = time.monotonic() + 10
        while not _listening(port):
            assert time.monotonic() < until and server.poll() is None, (tmp_path / "sshd.log").read_text()
            time.sleep(0.05)
        options = ["-F", "/dev/null", "-i", str(tmp_path / "client"), "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes"]
        options += ["-o", "IdentityAgent=none", "-o", "UserKnownHostsFile=/dev/null", "-o", "StrictHostKeyChecking=no"]
        command = shlex.join(bundle.command("python3", None, keylines.CONNECTION))
        ran = subprocess.run(
            [str(SSH_HERE), *options, "-b", "127.0.0.3", "-p", str(port), f"{account}@127.0.0.2", command],
            input=bundle.script([keylines.CONNECTION], {}).encode(),
            capture_output=True,
            timeout=30,
            check=False,
        )
    finally:
        server.terminate()
        server.wait(timeout=10)
    assert ran.returncode == 0, (ran.stdout + ran.stderr).decode()[-2000:] + (tmp_path / "sshd.log").read_text()
    found = json.loads(ran.stdout.decode().splitlines()[-1])["connection"]
    assert found == {"addr": "127.0.0.3", "laddr": "127.0.0.2", "lport": str(port)}, found
    for kind, block in MATCHED.items():
        config = tmp_path / f"sshd_config.{kind}"
        config.write_text(f"{common}AuthorizedKeysFile .ssh/global\n{block.format(port=port)}")
        config.write_text(f"{config.read_text()}  AuthorizedKeysFile .ssh/{kind}\n")
        sshd = _executable(tmp_path / f"sshd.{kind}", f'#!/bin/sh\nexec {SSHD_HERE} -f {config} "$@"\n')
        assert verb.files(account, str(sshd), found) == {"files": [f".ssh/{kind}"]}, kind
        loopback = {"error": "sshd"} if kind == "LocalPort" else {"files": [".ssh/global"]}
        assert verb.files(account, str(sshd)) == loopback, kind
