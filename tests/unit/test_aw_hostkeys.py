"""Host keys by identity (lib/claude_vm/ssh/hostkeys.py; docs/architecture/engine/6-ssh.md §16.6).

Keys are made two ways: blobs written here for every type OpenSSH files, the security keys' among them, which no
ssh-keygen makes without a device; and real keys of the types ssh-keygen makes, by this machine's own ssh-keygen run by
its path, which reads and writes only the test's own directory and dials nothing: to check a fingerprint, a name as ssh
reads one (ssh-keygen -F) and a name as ssh hashes one (ssh-keygen -H). Every known-hosts file is in the test's own
directory, and HOME is the test's own (engine_guard), so the person's own files the module refuses are the test's. The
rules with a test of their own: no function takes an address, by its signatures, but keys_in, which reads a text it is
handed for a name as ssh looks a host up; the person's own known-hosts files are never opened; nothing here removes a
line, a deleted machine's above all, and replace puts a listed machine's new key in place of the old alone, only where
the file still holds the keys shown, never a VM's (card J8, review 493's F2 and F7). A machine
machines.yml lists has an identity of its own shape (card J3), runner.py's one constant, filed and found as a VM's is,
and a shape with a dot, a capital, a comma or a pattern character is refused by both modules.
"""

from __future__ import annotations

import base64
import dataclasses
import hashlib
import hmac
import inspect
import os
import re
import shutil
import stat
import struct
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import pytest
from harness import REPO
from hypothesis import example, given, settings
from hypothesis import strategies as st

from claude_vm import checks
from claude_vm.fleet import paths
from claude_vm.runs import locks
from claude_vm.ssh import hostkeys, runner

IDENTITY = "agent-warehouse-0f0e0d0c-0b0a-4908-8706-050403020100"
OTHER = "agent-warehouse-1f1e1d1c-1b1a-4918-9716-151413121110"
DELETED = "agent-warehouse-2f2e2d2c-2b2a-4928-a726-252423222120"
ADDRESS = "192.0.2.9"
CONTROL = Path("/aw-test/cp")


def _blob(kind: str, fill: bytes = b"\x01" * 32) -> str:
    """The base64 of a key blob of kind, as OpenSSH writes one: its type's name as an SSH string, then the key."""
    name = kind.encode()
    return base64.b64encode(struct.pack(">I", len(name)) + name + struct.pack(">I", len(fill)) + fill).decode()


def _key(kind: str = "ssh-ed25519", fill: bytes = b"\x01" * 32) -> hostkeys.Key:
    return hostkeys.Key(kind, _blob(kind, fill))


ONE = _key()
TWO = _key(fill=b"\x02" * 32)
RSA = _key("ssh-rsa", b"\x03" * 64)
P256 = _key("ecdsa-sha2-nistp256", b"\x04" * 65)
P384 = _key("ecdsa-sha2-nistp384", b"\x05" * 97)


def _keygen() -> str:
    found = shutil.which("ssh-keygen", path=os.defpath)
    if found is None:
        pytest.skip("this machine has no ssh-keygen")
    return found


def _ssh_keygen(*words: str | Path, check: bool = True) -> subprocess.CompletedProcess[str]:
    """This machine's own ssh-keygen, by its path: it reads and writes only the files it is named."""
    return subprocess.run(
        [_keygen(), *map(str, words)], capture_output=True, text=True, stdin=subprocess.DEVNULL, check=check
    )


def _hashed(name: str, salt: bytes = b"\x07" * 20) -> str:
    """name as ssh hashes one (HashKnownHosts), written out here: |1|, the salt, |, HMAC-SHA1 of name under it."""
    digest = hmac.new(salt, name.encode(), "sha1").digest()
    return f"|1|{base64.b64encode(salt).decode()}|{base64.b64encode(digest).decode()}"


def _product(tmp_path: Path) -> Path:
    return tmp_path / "ssh" / "agent-warehouse.known_hosts"


def _state() -> Path:
    """The state folder of the test's own fleet home, whose locks/ holds the file's short lock."""
    return paths.state(paths.home(REPO))


# ---------------------------------------------------------------- a key line ----


@pytest.mark.parametrize("kind", sorted(checks.KNOWN_KEY_TYPES))
def test_a_key_of_each_known_type_is_parsed_and_its_comment_left_off(kind) -> None:
    body = _blob(kind)
    for text in (f"{kind} {body}", f"{kind} {body} root@alpha", f"{kind}  {body}  a comment of words "):
        key = hostkeys.parse(text)
        assert (key.type, key.body, key.text) == (kind, body, f"{kind} {body}")
    assert hostkeys.line(IDENTITY, key) == f"{IDENTITY} {kind} {body}"


@pytest.mark.parametrize(
    ("kind", "bits"), [("ed25519", None), ("ecdsa", 256), ("ecdsa", 384), ("ecdsa", 521), ("rsa", 2048)]
)
def test_a_real_key_is_parsed_and_its_fingerprint_is_the_one_ssh_keygen_shows(tmp_path, kind, bits) -> None:
    made = tmp_path / "key"
    _ssh_keygen("-q", "-t", kind, *(["-b", str(bits)] if bits else []), "-N", "", "-C", "root@alpha", "-f", made)
    key = hostkeys.parse(made.with_suffix(".pub").read_text().removesuffix("\n"))
    shown = _ssh_keygen("-l", "-E", "sha256", "-f", made.with_suffix(".pub")).stdout.split()
    assert key.fingerprint == shown[1]
    assert key.text == " ".join(made.with_suffix(".pub").read_text().split()[:2])


ED = f"ssh-ed25519 {_blob('ssh-ed25519')}"


@st.composite
def _changed_line(draw) -> tuple[str, bool]:
    """A key's line changed one way, and whether no key may be read from it: a word before its type, a line break or
    a control character put anywhere, a type of another or of none OpenSSH files, its body cut, padded or a character
    of it changed, or any text at all."""
    kind = draw(st.sampled_from(sorted(checks.KNOWN_KEY_TYPES)))
    body = _blob(kind, draw(st.binary(min_size=1, max_size=40)))
    line = f"{kind} {body}" + draw(st.sampled_from(["", " root@alpha", "  a comment of words "]))
    how = draw(st.sampled_from(["a word before", "a control character", "another type", "the body", "any text"]))
    if how == "a word before":
        word = draw(st.sampled_from(["no-pty", 'command="true"', IDENTITY, "@cert-authority *", "ssh-dss"]))
        return f"{word} {line}", True
    if how == "a control character":
        at = draw(st.integers(0, len(line)))
        return line[:at] + draw(st.sampled_from(["\n", "\r", "\x1b]0;a title\x07", "\x00", "\x7f", "\u2028"])) + line[
            at:
        ], True
    if how == "another type":
        other = draw(st.sampled_from(["ssh-dss", "ssh-ed25519-cert-v01@openssh.com", *sorted(checks.KNOWN_KEY_TYPES)]))
        return f"{other} {body}", other != kind
    if how == "the body":
        at = draw(st.integers(0, len(body) - 1))
        changed = draw(
            st.sampled_from(
                [body[:at], "=" + body, body + "==", body[:at] + "!" + body[at + 1 :], body[:at] + "A" + body[at + 1 :]]
            )
        )
        return f"{kind} {changed}", False
    return draw(st.text(max_size=40)), False


def _named(body: str) -> str:
    """The type a key blob names in its first field, as OpenSSH writes one, read here: "" where it names none."""
    blob = base64.b64decode(body + "==")
    size = struct.unpack(">I", blob[:4])[0] if len(blob) >= 4 else 0
    return blob[4 : 4 + size].decode("ascii", "replace")


@given(changed=_changed_line())
@example(changed=(f"{ED} \x1b]0;a title\x07", True))
@example(changed=(f"ssh-rsa {_blob('ssh-ed25519')}", True))
def test_a_line_that_is_no_public_key_is_refused(changed) -> None:
    """A line is a key only where it is one printable line of a type OpenSSH files and the base64 of a blob naming
    that type; a refusal says back no run of 8 characters of the line but a type's name: a machine may have supplied
    it."""
    text, refused = changed
    try:
        key = hostkeys.parse(text)
    except hostkeys.Refused as error:
        said = str(error)
        echoed = {text[at : at + 8] for at in range(len(text) - 7)} & {said[at : at + 8] for at in range(len(said) - 7)}
        types = " " + " ".join(sorted(checks.KNOWN_KEY_TYPES)) + " "
        assert not [run for run in echoed if run not in types], (text, said)
        return
    assert not refused, text
    assert text.isprintable() and key.text == " ".join(text.split()[:2]) and _named(key.body) == key.type, text


@pytest.mark.parametrize(
    ("text", "why"),
    [
        (f"no-pty {ED}", "starts with its type"),
        (f'command="true" {ED}', "starts with its type"),
        (f"{IDENTITY} {ED}", "starts with its type"),
        (f"@cert-authority * {ED}", "starts with its type"),
        (f"{ED} me\nssh-rsa {_blob('ssh-rsa')}", "line break or a control character"),
        (f"{ED} me\r", "line break or a control character"),
        (f"{ED}\n", "line break or a control character"),
        (f"{ED} \x1b]0;a title\x07", "line break or a control character"),
        (f"ssh-dss {_blob('ssh-dss')}", "starts with its type"),
        (f"ssh-ed25519-cert-v01@openssh.com {_blob('ssh-ed25519-cert-v01@openssh.com')}", "starts with its type"),
        ("ssh-ed25519 AAAA!!!!", "base64 of a ssh-ed25519 key"),
        ("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5A", "base64 of a ssh-ed25519 key"),
        (f"ssh-ed25519 ={_blob('ssh-ed25519')}", "base64 of a ssh-ed25519 key"),
        (f"ssh-ed25519 {_blob('ssh-ed25519')}==", "base64 of a ssh-ed25519 key"),
        (f"ssh-rsa {_blob('ssh-ed25519')}", "base64 of a ssh-rsa key"),
        (f"ecdsa-sha2-nistp384 {_blob('ecdsa-sha2-nistp256')}", "base64 of a ecdsa-sha2-nistp384 key"),
        ("ssh-ed25519 " + base64.b64encode(struct.pack(">I", 11) + b"ssh-ed25519").decode(), "base64 of a"),
        ("ssh-ed25519", "its type and its body"),
        ("", "its type and its body"),
    ],
)
def test_each_line_the_property_is_drawn_from_is_refused_with_its_reason(text, why) -> None:
    with pytest.raises(hostkeys.Refused, match=re.escape(why)) as refused:
        hostkeys.parse(text)
    # Nothing of the line is said back: a machine may have supplied it.
    assert "AAAA" not in str(refused.value) and "title" not in str(refused.value)


def test_a_key_is_refused_unless_it_is_text() -> None:
    for text in (None, b"ssh-ed25519 AAAA", 1):
        with pytest.raises(hostkeys.Refused):
            hostkeys.parse(text)  # type: ignore[arg-type]
    with pytest.raises(hostkeys.Refused, match="made by parse"):
        hostkeys.line(IDENTITY, ED)  # type: ignore[arg-type]


# ---------------------------------------------------------------- filed under the identity ----


def test_a_key_is_filed_once_under_the_identity_and_found(tmp_path) -> None:
    product = _product(tmp_path)
    assert hostkeys.kept(product, IDENTITY) == ()
    assert hostkeys.file(product, IDENTITY, ONE, _state()) is True
    assert product.read_text() == f"{IDENTITY} {ONE.text}\n"
    assert stat.S_IMODE(product.stat().st_mode) == 0o600 and stat.S_IMODE(product.parent.stat().st_mode) == 0o700
    assert hostkeys.kept(product, IDENTITY) == (ONE,)
    assert hostkeys.kept(product, OTHER) == ()
    # Filed again, the same key changes nothing.
    before = product.read_bytes()
    assert hostkeys.file(product, IDENTITY, ONE, _state()) is False
    assert product.read_bytes() == before


LISTED = runner.listed_identity("Pi")


def test_a_listed_machine_s_identity_is_one_constant_both_read_and_its_key_is_filed_under_it(tmp_path) -> None:
    # Card J3: one shape, LISTED_IDENTITY, that the runner's Target and every function here take.
    assert LISTED == "agent-warehouse-machine-pi" and runner.LISTED_IDENTITY.fullmatch(LISTED)
    product = _product(tmp_path)
    assert hostkeys.file(product, LISTED, ONE, _state()) is True
    assert hostkeys.kept(product, LISTED) == (ONE,) and hostkeys.kept(product, IDENTITY) == ()
    assert product.read_text() == f"{LISTED} {ONE.text}\n"


@pytest.mark.parametrize(
    "identity",
    [
        "agent-warehouse-machine-pi.lan",
        "agent-warehouse-machine-Pi",
        "agent-warehouse-machine-pi,192.0.2.9",
        "agent-warehouse-machine-*",
        "agent-warehouse-machine-",
        "agent-warehouse-machine-" + "a" * 64,
    ],
)
def test_a_listed_identity_with_a_dot_a_capital_a_comma_or_a_pattern_is_refused(tmp_path, identity) -> None:
    with pytest.raises(hostkeys.Refused, match="not a machine's identity"):
        hostkeys.kept(_product(tmp_path), identity)
    with pytest.raises(runner.Refused, match="not a machine's identity"):
        runner.machine(identity, "192.0.2.9", "dev", Path("/aw-test/cp"), known_hosts=tmp_path / "known_hosts")


def test_a_key_of_another_type_is_filed_beside_the_first(tmp_path) -> None:
    product = _product(tmp_path)
    for key in (ONE, RSA, P256):
        assert hostkeys.file(product, IDENTITY, key, _state()) is True
    assert hostkeys.kept(product, IDENTITY) == (ONE, RSA, P256)
    assert product.read_text().splitlines() == [hostkeys.line(IDENTITY, key) for key in (ONE, RSA, P256)]


@pytest.mark.parametrize(("first", "second"), [(ONE, TWO), (P256, P384)], ids=["ed25519", "ecdsa-another-curve"])
def test_a_second_key_of_a_type_raises_and_the_file_is_unchanged_byte_for_byte(tmp_path, first, second) -> None:
    product = _product(tmp_path)
    hostkeys.file(product, IDENTITY, first, _state())
    hostkeys.file(product, OTHER, second, _state())
    before, written = product.read_bytes(), product.stat().st_mtime_ns
    with pytest.raises(hostkeys.Changed) as changed:
        hostkeys.file(product, IDENTITY, second, _state())
    assert product.read_bytes() == before and product.stat().st_mtime_ns == written
    assert (changed.value.identity, changed.value.filed, changed.value.offered) == (IDENTITY, (first,), second)
    said = str(changed.value)
    assert first.fingerprint in said and second.fingerprint in said
    assert f"on the line that begins {IDENTITY} in {product}" in said
    assert first.body not in said and second.body not in said
    assert hostkeys.kept(product, IDENTITY) == (first,)


def test_the_way_out_of_a_changed_key_names_the_product_s_file_as_a_person_types_it(tmp_path, home) -> None:
    hostkeys.file(runner.KNOWN_HOSTS, IDENTITY, ONE, _state())
    with pytest.raises(hostkeys.Changed, match=re.escape(f"begins {IDENTITY} in ~/.ssh/agent-warehouse")):
        hostkeys.file(runner.KNOWN_HOSTS, IDENTITY, TWO, _state())
    spaced = tmp_path / "a folder" / "known hosts"
    hostkeys.file(spaced, IDENTITY, ONE, _state())
    with pytest.raises(hostkeys.Changed, match=re.escape(f"in '{spaced}'")):
        hostkeys.file(spaced, IDENTITY, TWO, _state())


def test_a_line_is_added_after_a_last_line_with_no_end(tmp_path) -> None:
    product = _product(tmp_path)
    product.parent.mkdir()
    product.write_text(f"{OTHER} {RSA.text}")
    hostkeys.file(product, IDENTITY, ONE, _state())
    assert product.read_text() == f"{OTHER} {RSA.text}\n{IDENTITY} {ONE.text}\n"


def test_a_file_that_is_not_there_files_nothing(tmp_path) -> None:
    assert hostkeys.kept(tmp_path / "none", IDENTITY) == ()
    assert not (tmp_path / "none").exists()


def test_a_key_ssh_filed_under_a_hashed_name_is_found_and_never_filed_twice(tmp_path) -> None:
    product = _product(tmp_path)
    product.parent.mkdir()
    product.write_text(f"{IDENTITY} {ONE.text}\n{OTHER} {RSA.text}\n")
    # ssh-keygen hashes every name in the file as ssh does under HashKnownHosts, keeping the original beside it.
    _ssh_keygen("-H", "-f", product)
    assert IDENTITY not in product.read_text() and product.read_text().startswith("|1|")
    assert hostkeys.kept(product, IDENTITY) == (ONE,) and hostkeys.kept(product, OTHER) == (RSA,)
    before = product.read_bytes()
    assert hostkeys.file(product, IDENTITY, ONE, _state()) is False
    with pytest.raises(hostkeys.Changed):
        hostkeys.file(product, IDENTITY, TWO, _state())
    assert product.read_bytes() == before


@st.composite
def _pattern(draw) -> str:
    """One name of a known-hosts line's list: the identity or another, in capitals, with a character of it a * or a ?,
    something before or after it, in brackets with a port, an address, a pattern alone, each maybe negated with a !."""
    at = draw(st.integers(0, len(IDENTITY) - 1))
    name = draw(
        st.sampled_from(
            [
                IDENTITY,
                IDENTITY.upper(),
                OTHER,
                ADDRESS,
                "*",
                "agent-warehouse-*",
                f"[{IDENTITY}]:22",
                f"{IDENTITY}x",
                f"x{IDENTITY}",
                IDENTITY[:at] + "*" + IDENTITY[at + 1 :],
                IDENTITY[:at] + "?" + IDENTITY[at + 1 :],
                IDENTITY[:at] + "*",
                IDENTITY[:at] + "?",
            ]
        )
    )
    return draw(st.sampled_from(["", "!"])) + name


_HOSTS_NAME = st.one_of(
    st.lists(_pattern(), min_size=1, max_size=3).map(",".join),
    st.sampled_from([IDENTITY, OTHER]).flatmap(
        lambda named: st.binary(min_size=19, max_size=21).map(lambda salt: _hashed(named, salt))
    ),
    st.sampled_from([_hashed(IDENTITY) + "x", "|1|!!!!|AAAA", _hashed(IDENTITY)[:-1]]),
)


@given(name=_HOSTS_NAME)
@example(name=IDENTITY)
@example(name=IDENTITY.upper())
@example(name=f"{ADDRESS},{IDENTITY}")
@example(name=f"{IDENTITY},{ADDRESS}")
@example(name="agent-warehouse-*")
@example(name="agent-warehouse-0f0e0d0?-*")
@example(name="*")
@example(name=_hashed(IDENTITY))
@example(name=f"!{IDENTITY},agent-warehouse-*")
@example(name=f"agent-warehouse-*,!{IDENTITY}")
@example(name=f"[{IDENTITY}]:22")
@example(name=f"{IDENTITY}x")
@example(name=f"x{IDENTITY}")
@example(name="agent-warehouse-0f0e0d0?")
@example(name=OTHER)
@example(name=ADDRESS)
@example(name=_hashed(OTHER))
@example(name=_hashed(IDENTITY) + "x")
@example(name=_hashed(IDENTITY, b"\x07" * 19))
@example(name="|1|!!!!|AAAA")
@settings(max_examples=30)
def test_a_name_is_read_as_ssh_reads_it(name) -> None:
    """A known-hosts line's names name the identity exactly where this machine's own ssh-keygen -F finds the line by
    it, the same function of OpenSSH's as ssh's own check."""
    with tempfile.TemporaryDirectory() as folder:
        product = _product(Path(folder))
        product.parent.mkdir()
        product.write_text(f"{name} {ONE.text}\n")
        found = _ssh_keygen("-F", IDENTITY, "-f", product, check=False).returncode == 0
        assert hostkeys.kept(product, IDENTITY) == ((ONE,) if found else ()), name


def test_comments_marks_markers_and_lines_of_no_key_are_passed_over(tmp_path) -> None:
    product = _product(tmp_path)
    product.parent.mkdir()
    product.write_text(
        f"# {IDENTITY} {ONE.text}\n"
        f"# agent-warehouse carried {IDENTITY}\n"
        f"@revoked {IDENTITY} {TWO.text}\n"
        f"@cert-authority {IDENTITY} {RSA.text}\n"
        f"{IDENTITY} ssh-dss {_blob('ssh-dss')}\n"
        f"{IDENTITY} ssh-ed25519 AAAA!!!!\n"
        f"{IDENTITY}\n"
        "\n"
        f"{IDENTITY} {P256.text} a comment\n"
        f"{IDENTITY}\t{RSA.text}\n"
    )
    assert hostkeys.kept(product, IDENTITY) == (P256, RSA)
    # A key of a type passed over is not filed, so one of that type is filed beside it.
    assert hostkeys.file(product, IDENTITY, ONE, _state()) is True


# ---------------------------------------------------------------- two writers ----


def test_a_writer_reads_the_file_only_once_it_holds_its_short_lock(tmp_path) -> None:
    product = _product(tmp_path)
    product.parent.mkdir()
    outcome: list[object] = []

    def writer() -> None:
        try:
            outcome.append(hostkeys.file(product, IDENTITY, ONE, _state()))
        except hostkeys.Changed as changed:
            outcome.append(changed)

    with locks.short(_state(), product):
        thread = threading.Thread(target=writer)
        thread.start()
        time.sleep(0.5)
        assert outcome == [] and not product.exists()
        # What another writer filed while it held the lock: the waiting writer reads it once the lock is its own.
        product.write_text(hostkeys.line(IDENTITY, TWO) + "\n")
    thread.join(10)
    assert not thread.is_alive() and len(outcome) == 1 and isinstance(outcome[0], hostkeys.Changed)
    assert product.read_text() == hostkeys.line(IDENTITY, TWO) + "\n"


def _at_once(*calls) -> list[object]:
    """Each call run in a thread of its own, all let go at once: what each returned or raised."""
    start = threading.Barrier(len(calls))
    results: list[object] = [None] * len(calls)

    def run(at: int) -> None:
        start.wait()
        try:
            results[at] = calls[at]()
        except Exception as error:
            results[at] = error

    threads = [threading.Thread(target=run, args=(at,)) for at in range(len(calls))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    return results


def test_two_writers_at_once_lose_neither_line(tmp_path) -> None:
    identities = [f"agent-warehouse-{n:08x}-0b0a-4908-8706-050403020100" for n in range(16)]
    keys = [_key(fill=bytes([n + 1]) * 32) for n in range(16)]
    for attempt in range(5):
        product = tmp_path / str(attempt) / "agent-warehouse.known_hosts"
        product.parent.mkdir()
        calls = [
            lambda p=product, i=i, k=k: hostkeys.file(p, i, k, _state()) for i, k in zip(identities, keys, strict=True)
        ]
        assert _at_once(*calls) == [True] * 16
        assert sorted(product.read_text().splitlines()) == sorted(
            hostkeys.line(i, k) for i, k in zip(identities, keys, strict=True)
        )


def test_two_writers_of_one_identity_at_once_file_one_key_and_the_other_is_told(tmp_path) -> None:
    for attempt in range(10):
        product = tmp_path / str(attempt) / "agent-warehouse.known_hosts"
        product.parent.mkdir()
        results = _at_once(*(lambda p=product, k=key: hostkeys.file(p, IDENTITY, k, _state()) for key in (ONE, TWO)))
        assert sorted(type(result).__name__ for result in results) == ["Changed", "bool"]
        [filed] = [key for key, result in zip((ONE, TWO), results, strict=True) if result is True]
        assert product.read_text() == hostkeys.line(IDENTITY, filed) + "\n"


# ---------------------------------------------------------------- a deleted machine's line ----


def test_a_deleted_machine_s_line_is_still_there_after_every_call(tmp_path) -> None:
    product = _product(tmp_path)
    product.parent.mkdir()
    kept = (
        f"# filed by hand\n{DELETED} {ONE.text}\n{_hashed(DELETED)} {RSA.text}\n# agent-warehouse carried {DELETED}\n"
        f"{OTHER} {P256.text}"
    )
    product.write_text(kept)

    def still_there() -> None:
        assert product.read_text().startswith(kept)
        assert hostkeys.kept(product, DELETED) == (ONE, RSA)

    still_there()
    assert hostkeys.file(product, DELETED, ONE, _state()) is False
    still_there()
    with pytest.raises(hostkeys.Changed):
        hostkeys.file(product, DELETED, TWO, _state())
    still_there()
    with pytest.raises(hostkeys.Changed):
        hostkeys.file(product, OTHER, P384, _state())
    still_there()
    scratch = hostkeys.fresh(tmp_path, IDENTITY)
    scratch.write_text(f"{IDENTITY} {TWO.text}\n")
    assert hostkeys.file(product, IDENTITY, hostkeys.taken(scratch, IDENTITY), _state()) is True
    still_there()
    assert product.read_text() == f"{kept}\n{IDENTITY} {TWO.text}\n"
    with pytest.raises(hostkeys.Refused, match="a VM's identity, whose key is never replaced"):
        hostkeys.replace(product, DELETED, (ONE, RSA), TWO, _state())
    still_there()


def test_a_listed_machine_s_key_is_replaced_only_where_the_file_holds_the_keys_shown(tmp_path) -> None:
    # Card J8 (review 493's F2): a listed machine keeps its name when it is installed again, so the key it answers with
    # is put in place of the old on a person's yes to both: its own lines, by name or hashed, go and the new one is
    # added; every other line stays; the file is written whole, 0600. Where the file holds other keys under it than
    # the ones shown, or files one of them under more names (a pattern), nothing is written.
    product, nas, box = _product(tmp_path), runner.listed_identity("nas"), runner.listed_identity("box")
    product.parent.mkdir()
    others = f"# kept\n{DELETED} {ONE.text}\n"
    product.write_text(f"{others}{LISTED} {ONE.text}\n{_hashed(nas)} {ONE.text}\n{box},{nas}x {RSA.text}")
    product.chmod(0o644)
    assert hostkeys.replace(product, LISTED, (ONE,), TWO, _state()) is True
    assert hostkeys.replace(product, LISTED, (ONE,), TWO, _state()) is False
    assert hostkeys.replace(product, nas, (ONE,), RSA, _state()) is True
    assert hostkeys.kept(product, LISTED) == (TWO,) and hostkeys.kept(product, nas) == (RSA,)
    assert product.read_text() == f"{others}{box},{nas}x {RSA.text}\n{LISTED} {TWO.text}\n{nas} {RSA.text}\n"
    assert stat.S_IMODE(product.stat().st_mode) == 0o600 and sorted(os.listdir(product.parent)) == [product.name]
    before = product.read_bytes()
    with pytest.raises(hostkeys.Refused, match=f"files other keys under {LISTED} than the ones shown"):
        hostkeys.replace(product, LISTED, (ONE,), RSA, _state())
    with pytest.raises(hostkeys.Refused, match=f"files {box}'s key under more names: change it by hand"):
        hostkeys.replace(product, box, (RSA,), TWO, _state())
    assert product.read_bytes() == before


def test_replace_reads_the_file_as_ssh_does_and_writes_every_other_line_back_byte_for_byte(tmp_path) -> None:
    # Review 498's L2: ssh reads a known-hosts file as bytes split at a newline alone, so a byte that is no UTF-8, a
    # form feed or a carriage return is part of its own line, which is written back as it was read; neither ever
    # makes a line of the identity's out of another name's. Its fields are split at spaces and tabs alone (review
    # 511's F6), so a form feed, a vertical tab or a no-break space between them files no key.
    product = _product(tmp_path)
    product.parent.mkdir()
    others = b"# caf\xe9\n" + f"foo\x0c{LISTED} {ONE.text}\nbaz\r{LISTED} {ONE.text}\nbar {RSA.text}\r\n".encode()
    three = _key(fill=b"\x04" * 32)
    for between in ("\x0c", "\x0b", "\u00a0"):
        others += f"{LISTED}{between}{three.text}\n{LISTED} {three.type}{between}{three.body}\n".encode()
    product.write_bytes(others + f"{LISTED} {ONE.text}\n".encode())
    assert hostkeys.kept(product, LISTED) == (ONE,)
    assert hostkeys.replace(product, LISTED, (ONE,), TWO, _state()) is True
    assert product.read_bytes() == others + f"{LISTED} {TWO.text}\n".encode()


# ---------------------------------------------------------------- a first use ----


@pytest.mark.parametrize("hashed", [False, True], ids=["by-name", "hashed"])
def test_a_first_use_takes_the_one_line_ssh_wrote_and_it_is_filed_by_name(tmp_path, hashed) -> None:
    run = tmp_path / "run"
    run.mkdir()
    old = os.umask(0o277)
    try:
        scratch = hostkeys.fresh(run, IDENTITY)
    finally:
        os.umask(old)
    assert scratch.parent == run.resolve() and scratch.read_bytes() == b""
    assert stat.S_IMODE(scratch.stat().st_mode) == 0o600
    # The runner takes it as a first use's file, and names it as the one ssh may add a line to: a Target marked as a
    # route settled straight at the machine marks one (connections.target_for), which the runner connects to alone.
    target = runner.machine(IDENTITY, ADDRESS, "dev", CONTROL, known_hosts=scratch, first_use=True)
    target = dataclasses.replace(target, routed_as="direct", routed_from=runner.decided_from(target))
    assert f'UserKnownHostsFile="{scratch}"' in runner.argv(target, ["true"])
    # As ssh writes one under HostKeyAlias: appended, the name or its hash, the key, a line end.
    with scratch.open("a") as stream:
        stream.write(f"{IDENTITY} {ONE.text}\n")
    if hashed:
        _ssh_keygen("-H", "-f", scratch)
        assert scratch.read_text().startswith("|1|") and len(scratch.read_text().splitlines()) == 1
    key = hostkeys.taken(scratch, IDENTITY)
    assert key == ONE
    product = _product(tmp_path)
    assert hostkeys.file(product, IDENTITY, key, _state()) is True
    # Filed under the identity by name, never the hash ssh wrote and never an address.
    assert product.read_text() == f"{IDENTITY} {ONE.text}\n"


def test_a_scratch_file_is_made_fresh_or_refused(tmp_path) -> None:
    hostkeys.fresh(tmp_path, IDENTITY)
    with pytest.raises(hostkeys.Refused, match="there already"):
        hostkeys.fresh(tmp_path, IDENTITY)
    # A link planted at its name is never followed.
    target = tmp_path / "elsewhere"
    (tmp_path / "linked").mkdir()
    (tmp_path / "linked" / f"known_hosts-{IDENTITY}").symlink_to(target)
    with pytest.raises(hostkeys.Refused, match="there already"):
        hostkeys.fresh(tmp_path / "linked", IDENTITY)
    assert not target.exists()
    assert hostkeys.fresh(tmp_path, OTHER).name == f"known_hosts-{OTHER}"
    with pytest.raises(hostkeys.Refused, match="no absolute path"):
        hostkeys.fresh("relative", IDENTITY)


def test_a_scratch_file_seeded_holds_the_key_and_a_kept_file_is_never_seeded(tmp_path) -> None:
    scratch = hostkeys.fresh(tmp_path, IDENTITY)
    hostkeys.seeded(scratch, IDENTITY, _key())
    assert hostkeys.taken(scratch, IDENTITY) == _key()
    with pytest.raises(hostkeys.Refused, match="never a first use's scratch"):
        hostkeys.seeded(runner.KNOWN_HOSTS, IDENTITY, _key())


@pytest.mark.parametrize(
    ("written", "why"),
    [
        ("", "wrote no host key"),
        (f"{IDENTITY} {ONE.text}\n{IDENTITY} {RSA.text}\n", "holds 2 lines"),
        (f"{IDENTITY} {ONE.text}\n\n", "holds 2 lines"),
        (f"\n{IDENTITY} {ONE.text}\n", "holds 2 lines"),
        (f"{OTHER} {ONE.text}\n", "under another name"),
        (f"{ADDRESS} {ONE.text}\n", "under another name"),
        (f"{IDENTITY},{ADDRESS} {ONE.text}\n", "under another name"),
        (f"agent-warehouse-* {ONE.text}\n", "under another name"),
        (f"{IDENTITY.upper()} {ONE.text}\n", "under another name"),
        (f"{_hashed(OTHER)} {ONE.text}\n", "under another name"),
        (f"@cert-authority {IDENTITY} {ONE.text}\n", "not a known-hosts line"),
        (f"{IDENTITY} {ONE.text} a comment\n", "not a known-hosts line"),
        (f"{IDENTITY}  {ONE.text}\n", "not a known-hosts line"),
        (f"{IDENTITY}\t{ONE.text}\n", "not a known-hosts line"),
        (f"{IDENTITY} ssh-ed25519 AAAA!!!!\n", "holds no key OpenSSH files"),
        (f"{IDENTITY} ssh-dss {_blob('ssh-dss')}\n", "holds no key OpenSSH files"),
        (f"{IDENTITY} {ONE.text}é\n", "never writes"),
        (f"{IDENTITY} {ONE.text}\n" + "#" * hostkeys.SCRATCH_MOST, "more than a first connection writes"),
    ],
)
def test_a_scratch_file_that_is_not_one_line_under_the_identity_is_refused_and_nothing_filed(
    tmp_path, written, why
) -> None:
    scratch = hostkeys.fresh(tmp_path, IDENTITY)
    scratch.write_text(written)
    with pytest.raises(hostkeys.Refused, match=re.escape(why)) as refused:
        hostkeys.taken(scratch, IDENTITY)
    assert scratch.read_text() == written
    assert not (tmp_path / "ssh").exists() and not runner.KNOWN_HOSTS.expanduser().exists()
    assert "AAAA" not in str(refused.value)


def test_a_scratch_file_that_is_not_there_or_is_a_link_is_refused(tmp_path) -> None:
    with pytest.raises(hostkeys.Refused, match="is not there"):
        hostkeys.taken(tmp_path / f"known_hosts-{IDENTITY}", IDENTITY)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.write_text(f"{IDENTITY} {ONE.text}\n")
    (tmp_path / f"known_hosts-{IDENTITY}").symlink_to(elsewhere)
    with pytest.raises(hostkeys.Refused, match="cannot be read as a scratch file"):
        hostkeys.taken(tmp_path / f"known_hosts-{IDENTITY}", IDENTITY)


def test_a_kept_file_is_never_a_first_use_s_scratch_file(tmp_path, home) -> None:
    ssh = home / ".ssh"
    ssh.mkdir()
    for kept in (runner.KNOWN_HOSTS, *runner.PERSONS_KNOWN_HOSTS):
        kept.expanduser().write_text(f"{IDENTITY} {ONE.text}\n")
        with pytest.raises(hostkeys.Refused, match="never a first use's scratch file"):
            hostkeys.taken(kept, IDENTITY)
    (tmp_path / "linked").symlink_to(ssh / "agent-warehouse.known_hosts")
    with pytest.raises(hostkeys.Refused, match="never a first use's scratch file"):
        hostkeys.taken(tmp_path / "linked", IDENTITY)


# ---------------------------------------------------------------- the rules ----


def test_the_person_s_own_known_hosts_files_are_never_read_or_written(tmp_path, home) -> None:
    ssh = home / ".ssh"
    ssh.mkdir()
    for persons in runner.PERSONS_KNOWN_HOSTS:
        own = persons.expanduser()
        own.write_text(f"{IDENTITY} {ONE.text}\n")
        before = own.read_bytes()
        for path in (persons, own):
            with pytest.raises(hostkeys.Refused, match="your own known-hosts file"):
                hostkeys.kept(path, IDENTITY)
            with pytest.raises(hostkeys.Refused, match="your own known-hosts file"):
                hostkeys.file(path, OTHER, RSA, _state())
            with pytest.raises(hostkeys.Refused, match="never writes, and reads only to show what it holds beside"):
                hostkeys.replace(path, LISTED, (), RSA, _state())
        assert own.read_bytes() == before
    # Nor through a link to one.
    (tmp_path / "linked").symlink_to(ssh / "known_hosts")
    with pytest.raises(hostkeys.Refused, match="your own known-hosts file"):
        hostkeys.file(tmp_path / "linked", OTHER, RSA, _state())
    assert (ssh / "known_hosts").read_text() == f"{IDENTITY} {ONE.text}\n"


# What the functions here take: none is an address, a host or a name that could be one, but keys_in's name.
PARAMETERS = {"text", "identity", "key", "path", "directory"}


def test_no_function_here_takes_an_address_by_its_signatures(tmp_path) -> None:
    public = {
        name: value
        for name, value in vars(hostkeys).items()
        if inspect.isfunction(value) and value.__module__ == hostkeys.__name__ and not name.startswith("_")
    }
    named = {"keys_in", "marked_in"}
    filing = {"kept", "file", "replace", "fresh", "seeded", "taken"}
    assert set(public) == {"parse", "line", *filing, "changed", "met", *named}
    # keys_in and marked_in alone take a name that may be an address: they read the text a caller read of the person's
    # own file, for the comparison beside a first use's fingerprint (deploy.py's _own) and an export's hops' keys
    # (export.py's hop_keys, review 649's L1), and file nothing (review 493's F7).
    assert list(inspect.signature(hostkeys.keys_in).parameters) == ["text", "name"]
    assert list(inspect.signature(hostkeys.marked_in).parameters) == ["text", "name", "marker"]
    signatures = {name: inspect.signature(function) for name, function in public.items() if name not in named}
    signatures["Key"] = inspect.signature(hostkeys.Key)
    signatures["Changed"] = inspect.signature(hostkeys.Changed)
    for name, signature in signatures.items():
        for parameter in signature.parameters.values():
            known = PARAMETERS | {"type", "body", "filed", "offered", "state", "kind", "said", "old", "new", "way"}
            assert parameter.name in known, (name, parameter.name)
            assert not re.search(r"(?i)address|ipv4|host", str(parameter.annotation)), (name, parameter)
    # And an address where an identity goes is refused by each that takes one, before anything is read or written.
    where = tmp_path / "keys"
    where.mkdir()
    product = _product(where)
    for call in (
        lambda: hostkeys.line(ADDRESS, ONE),
        lambda: hostkeys.kept(product, ADDRESS),
        lambda: hostkeys.file(product, ADDRESS, ONE, _state()),
        lambda: hostkeys.replace(product, ADDRESS, (), ONE, _state()),
        lambda: hostkeys.fresh(where, ADDRESS),
        lambda: hostkeys.taken(where / "scratch", ADDRESS),
        lambda: hostkeys.changed(product, ADDRESS, ()),
        lambda: hostkeys.met(product, ADDRESS, ""),
    ):
        with pytest.raises(hostkeys.Refused, match="not a machine's identity"):
            call()
    assert list(where.iterdir()) == []


def _warned(offered: hostkeys.Key, kind: str = "ED25519") -> str:
    """ssh's words for a host key other than the one filed, as OpenSSH 9.6 prints them (X42's configure saw them)."""
    return "\n".join(
        [
            "@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@",
            "@    WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED!     @",
            "@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@",
            "IT IS POSSIBLE THAT SOMEONE IS DOING SOMETHING NASTY!",
            f"The fingerprint for the {kind} key sent by the remote host is",
            f"{offered.fingerprint}.",
            f"{kind} host key for {IDENTITY} has changed and you have requested strict checking.",
            "Host key verification failed.",
        ]
    )


def test_a_key_ssh_refused_as_changed_is_said_in_changed_s_sentence_with_both_fingerprints(tmp_path) -> None:
    """Card G49: a configure's reach ends at once at a changed host key, in the product's words (runner.ended_at_once
    given the file and the identity), never ssh's; the key offered as ssh's own words name it, or none where they do
    not, and the filed one from the file."""
    product = _product(tmp_path)
    hostkeys.file(product, IDENTITY, ONE, _state())
    held = (product, IDENTITY)
    for said, offered in (
        (_warned(TWO), True),
        (" ".join(_warned(TWO).split()), True),
        ("Host key verification failed.", False),
    ):
        sentence = hostkeys.met(product, IDENTITY, said)
        assert ONE.fingerprint in sentence and (TWO.fingerprint in sentence) is offered, sentence
        assert "WARNING" not in sentence and sentence.endswith(f"on the line that begins {IDENTITY} in {product}")
    told = runner.ended_at_once("delta", ADDRESS, _warned(TWO), held)
    assert (
        told == f"delta at {ADDRESS}: the ED25519 host key of {IDENTITY} is {TWO.fingerprint}, where {product} holds"
        f" {ONE.fingerprint} for it: nothing was filed. A machine's key changes when it is made again, or renamed"
        " before a configure or its image set it to keep its keys, or when something else answers at its address; if"
        f" you know why it changed, put the new key in place of the old on the line that begins {IDENTITY} in {product}"
    )
    # Review 304's finding 5: the filed keys of the offered key's family alone, as file's Changed names them; where
    # none of it is filed (OpenSSH says "changed" then too), every one filed.
    hostkeys.file(product, IDENTITY, P256, _state())
    sentence = hostkeys.met(product, IDENTITY, _warned(TWO))
    assert ONE.fingerprint in sentence and P256.fingerprint not in sentence, sentence
    sentence = hostkeys.met(product, IDENTITY, _warned(P384, "ECDSA"))
    assert P256.fingerprint in sentence and ONE.fingerprint not in sentence, sentence
    sentence = hostkeys.met(product, IDENTITY, _warned(RSA, "RSA"))
    assert ONE.fingerprint in sentence and P256.fingerprint in sentence, sentence
    # Without the file and identity, or for other words, ended_at_once says nothing of a host key.
    assert runner.ended_at_once("delta", ADDRESS, _warned(TWO)) == ""
    assert runner.ended_at_once("delta", ADDRESS, "Connection refused", held) == ""
    # A listed machine's, given the way that replaces its key on a person's yes (card J8): that way, never the line.
    hostkeys.file(product, LISTED, ONE, _state())
    sentence = hostkeys.met(product, LISTED, _warned(TWO), "run aw deploy pi at a terminal")
    assert ONE.fingerprint in sentence and TWO.fingerprint in sentence and "installed again" in sentence, sentence
    assert sentence.endswith("if you know why it changed, run aw deploy pi at a terminal") and "line" not in sentence
    # Changed's own sentence is the same function's.
    with pytest.raises(hostkeys.Changed) as raised:
        hostkeys.file(product, IDENTITY, TWO, _state())
    assert str(raised.value) == hostkeys.changed(product, IDENTITY, (ONE.fingerprint,), TWO.fingerprint, "ssh-ed25519")


def test_keys_in_reads_a_name_as_ssh_looks_a_host_up_lowercased_and_files_nothing() -> None:
    # Review 493's F8: ssh lowercases a host's name before it looks it up or hashes it, so an address listed with
    # capitals is found in the person's own file as ssh finds it.
    text = f"pi.local {ONE.text}\n{_hashed('pi.local')} {RSA.text}\n[pi.local]:2222 {TWO.text}\n"
    text += f"@revoked pi.local {P256.text}\n"
    data = text.encode()
    assert hostkeys.keys_in(data, "Pi.Local") == (ONE, RSA)
    assert hostkeys.keys_in(data, "[PI.local]:2222") == (TWO,) and hostkeys.keys_in(data, "nas.local") == ()


def test_a_fingerprint_is_sha256_of_the_key_s_blob_as_ssh_shows_one() -> None:
    blob = base64.b64decode(ONE.body)
    assert ONE.fingerprint == "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")
