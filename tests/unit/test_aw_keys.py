r"""A person's SSH keys on a machine's account (lib/claude_vm/guest/keys.py; §16.10): added
by layer 1 alone, and one taken out of every file sshd reads by deploy --remove-key (guest/keylines.py; card J19).

What adding does is `common`'s (roles/common/tasks/keys.yml, F6a), held here by its invariant: no task the system play
reaches removes a line of `authorized_keys` or writes the file whole, each task that names the file or `~/.ssh` one of
four kinds that cannot (a read, `~/.ssh` made a folder, a `lineinfile` that adds its line, a `replace` whose pattern
matches within one line and whose replacement is never empty), read through the ratchet's own walk; and a key that is
not in the list is kept through a configure, which the system scenario holds on its container (molecule/system/
side_effect.yml). No module of the new engine sends Proxmox's `sshkeys` but the create's settings call, init
--rekey's write of one VM's keys (card D16) and control's of a fleet VM's, the fleet's key alone (card L19).

Taking one off: a line's key read as sshd reads it (options in front, a quoted one whole, a line commented out no
key's), its fingerprint ssh-keygen's; a key the list names and one this computer's ssh offers (an agent's, an identity
file's, a default identity file's) refused; and `deploy --remove-key` a configure's alone, taking the key out of each
file sshd reads for the account before its system layer, through keylines' verbs with F30's stand-in sudo and a
stand-in `sshd -T`: on a stand-in VM, a key in both files, each file's count said and every other byte kept, then a key
no line holds; on a stand-in listed machine whose sshd says nothing, a key in authorized_keys2 alone from the default
files, said, and the two refusals, nothing changed; on that machine too, the key taken out of the very files the read
listed (an sshd that names a third file and then fails), a file that cannot be read failing it with nothing changed,
and a file left holding a line failing it, said (review 497). 3.0's refusals of a key this computer's ssh offers,
through the real `ssh -G`, are held on `keylines.holding` before the machine is read. The removal's own cases are
test_aw_keylines.py's.
"""

from __future__ import annotations

import ast
import asyncio
import base64
import contextlib
import dataclasses
import errno
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
import yaml
from aw_machine import filed as file_key
from aw_machine import machine, ssh_stand_in, target
from harness import REPO

from claude_vm.engine import configure, deploy, fleet
from claude_vm.fleet import overrides, paths, record
from claude_vm.guest import desired, keylines, keys
from claude_vm.runs import job as jobs
from claude_vm.runs import rundir
from claude_vm.ssh import runner

PLAY_PATH = REPO / "playbooks" / "system.yml"


# ---------------------------------------------------------------- keys made for the test ----


def _string(data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + data


def _blob(seed: int, kind: str = "ssh-ed25519") -> bytes:
    """A public key's blob of kind, its 32 bytes made from seed: a key no one holds the private half of."""
    return _string(kind.encode()) + _string(bytes((seed * 7 + at) % 256 for at in range(32)))


def _key(seed: int, comment: str = "") -> str:
    data = base64.b64encode(_blob(seed)).decode()
    return f"ssh-ed25519 {data}" + (f" {comment}" if comment else "")


def _data(seed: int) -> str:
    return _key(seed).split()[1]


def _fingerprint(seed: int) -> str:
    return keys.fingerprint_of(_blob(seed))


A, B, C = 1, 2, 3


def test_a_fingerprint_is_the_one_ssh_keygen_prints(tmp_path) -> None:
    program = shutil.which("ssh-keygen")
    if program is None:
        pytest.skip("no ssh-keygen here to compare with")
    public = tmp_path / "a.pub"
    public.write_text(_key(A, "a@test") + "\n")
    printed = subprocess.run([program, "-l", "-E", "sha256", "-f", str(public)], capture_output=True, text=True)
    assert printed.returncode == 0, printed.stderr
    assert printed.stdout.split()[1] == _fingerprint(A) == keys.parsed(_key(A)).fingerprint


@pytest.mark.parametrize(
    ("line", "found"),
    [
        (_key(A), A),
        (_key(A, "a@test"), A),
        ("  " + _key(A, "a@test"), A),
        ("\t" + _key(A).replace(" ", "\t") + "\tcomment", A),
        (_key(A, "a@test") + "\r", A),
        ("no-pty " + _key(A, "a@test"), A),
        ('command="echo hello there",no-pty ' + _key(A), A),
        ('command="echo \\" quoted \\" ' + _key(B) + '" ' + _key(A), A),
        # sshd escapes a quote alone: a backslash before a backslash is a plain one, so this quote stays open over A
        # and the line is B's (review 93; ssh-keygen -l and sshd -i read B).
        ('command="true \\\\" ' + _key(A) + ' " ' + _key(B), B),
        ("no-pty\\x " + _key(A), A),
        # Another key named in an option, or in the comment: the line is the key it authorises.
        ('command="echo ' + _key(A) + '" ' + _key(B), B),
        (_key(B, _key(A)), B),
        ("# " + _key(A), None),
        ("  #" + _key(A), None),
        ("", None),
        ("ssh-ed25519 AAAAnotbase64!", None),
        # A blob that names another type than the line does.
        ("ssh-rsa " + _data(A), None),
    ],
)
def test_a_line_s_key_is_read_as_sshd_reads_it(line: str, found: int | None) -> None:
    key = keys.parsed(line)
    assert (key.fingerprint if key else None) == (_fingerprint(found) if found else None)


def test_an_rsa_key_under_a_sha_2_signature_s_name_is_its_key(tmp_path) -> None:
    """sshd reads an RSA key's line under rsa-sha2-256 or rsa-sha2-512 as that key (review 93): parsed does, and only
    where the blob is ssh-rsa's."""
    data = _rsa_data()
    blob = base64.b64decode(data)
    lines = [f"rsa-sha2-512 {data} five-twelve", f"no-pty rsa-sha2-256 {data}", f"ssh-rsa {data} plain"]
    assert [keys.parsed(line).fingerprint for line in lines] == [keys.fingerprint_of(blob)] * 3
    assert keys.parsed(f"rsa-sha2-512 {_data(A)}") is None
    program = shutil.which("ssh-keygen")
    if program is not None:
        public = tmp_path / "rsa.pub"
        public.write_text(lines[0] + "\n")
        printed = subprocess.run([program, "-l", "-E", "sha256", "-f", str(public)], capture_output=True, text=True)
        if printed.returncode == 0:
            assert printed.stdout.split()[1] == keys.fingerprint_of(blob)


def test_a_fingerprint_is_held_to_what_ssh_keygen_prints() -> None:
    assert keys.held(_fingerprint(A)) == _fingerprint(A)
    for wrong in ("", "SHA256:short", "MD5:" + "a" * 43, _fingerprint(A) + "\n", _fingerprint(A)[7:], None, 3):
        with pytest.raises(keys.Refused, match="ssh-keygen -l prints"):
            keys.held(wrong)


# ---------------------------------------------------------------- what this computer's ssh offers ----


def _listing(*blobs: bytes) -> bytes:
    """An agent's answer listing blobs, as the agent protocol frames it."""
    body = bytes([keys.AGENT_ANSWER]) + struct.pack(">I", len(blobs))
    body += b"".join(_string(blob) + _string(b"held") for blob in blobs)
    return struct.pack(">I", len(body)) + body


@contextlib.contextmanager
def _short() -> Iterator[Path]:
    """A folder of the test's own under /tmp, removed after: a path in it is shorter than a socket's address may be on
    every system (104 bytes on macOS), where a test's tmp_path there is not."""
    directory = Path(tempfile.mkdtemp(prefix="aw-agent-", dir="/tmp"))
    try:
        yield directory
    finally:
        shutil.rmtree(directory, ignore_errors=True)


@contextlib.contextmanager
def _agent(
    *blobs: bytes,
    answer: bytes | None = None,
    silent: bool = False,
    step: float = 0.0,
    listening: bool = True,
    mode: int | None = None,
    full: bool = False,
    hurried: bool = False,
) -> Iterator[str]:
    """A stand-in agent holding blobs, at a socket of the test's own in a folder of its own (_short): it answers each
    request of identities as an agent does, or with answer's bytes in its place, a byte each step seconds where step is
    given; silent, it reads the request and keeps the connection, saying nothing; with listening False the socket is
    there and nothing listens at it; mode, the socket's mode made that; and full, it listens with a backlog of none,
    accepts nothing, and the test's own clients fill its backlog."""
    stop = threading.Event()
    asked: list[bytes] = []
    kept: list[socket.socket] = []
    with _short() as folder, socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
        path = str(folder / "agent")
        server.bind(path)

        def serve() -> None:
            while not stop.is_set():
                try:
                    connection, _ = server.accept()
                except (TimeoutError, OSError):
                    continue
                asked.append(connection.recv(5))
                if silent:
                    kept.append(connection)
                    continue
                said = _listing(*blobs) if answer is None else answer
                with connection, contextlib.suppress(OSError):
                    for at in range(0, len(said), 1 if step else max(len(said), 1)):
                        if step and stop.wait(step):
                            break
                        connection.sendall(said[at : at + 1] if step else said)

        thread = threading.Thread(target=serve, daemon=True)
        try:
            if full:
                server.listen(0)
                for _ in range(64):
                    client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                    kept.append(client)
                    client.setblocking(False)
                    try:
                        client.connect(path)
                    except OSError:
                        break
            elif listening:
                server.listen()
                server.settimeout(0.1)
                thread.start()
            if mode is not None:
                os.chmod(path, mode)
            yield path
        finally:
            stop.set()
            if thread.is_alive():
                thread.join(5)
            for each in kept:
                each.close()
    # hurried, the client's deadline cut to WAITING's 0.1 s: a loaded runner can spend it between the connect and the
    # request, so the client gives up having sent nothing, read here as b"" (A69). Any bytes it sent are the request.
    assert all(each == struct.pack(">IB", 1, keys.AGENT_REQUEST) or (hurried and each == b"") for each in asked), asked


def test_the_keys_offered_are_the_agent_s_the_identity_file_s_and_the_default_files(tmp_path) -> None:
    home = tmp_path / "person"
    (home / ".ssh").mkdir(parents=True)
    (home / ".ssh" / "id_ed25519.pub").write_text(_key(A, "default") + "\n")
    named = tmp_path / "elsewhere" / "work"
    named.parent.mkdir()
    named.with_name("work.pub").write_text(_key(B, "named") + "\n")
    with _agent(_blob(C)) as agent, _short() as short:
        env = {"HOME": str(home), "SSH_AUTH_SOCK": agent}
        assert keys.offered(env, named) == {_fingerprint(A), _fingerprint(B), _fingerprint(C)}
        assert keys.offered(env) == {_fingerprint(A), _fingerprint(C)}
        # No agent there, or none named, or no HOME: what is left; a file that is no socket is no agent.
        assert keys.offered_by({"HOME": str(home), "SSH_AUTH_SOCK": str(short / "gone")}) == keys.Offered(
            frozenset({_fingerprint(A)}), ()
        )
        assert keys.offered({}, named) == {_fingerprint(B)}
        (short / "work.pub").write_text(_key(B, "named") + "\n")
        assert keys.agent_keys(str(short / "work.pub")) is None


# Each certificate type's fields between its nonce and its serial, by their names in PROTOCOL.certkeys.
LAYOUTS = {
    "ssh-ed25519-cert-v01@openssh.com": ("pk",),
    "ssh-rsa-cert-v01@openssh.com": ("e", "n"),
    "ssh-dss-cert-v01@openssh.com": ("p", "q", "g", "y"),
    "ecdsa-sha2-nistp256-cert-v01@openssh.com": ("curve", "public_key"),
    "ecdsa-sha2-nistp384-cert-v01@openssh.com": ("curve", "public_key"),
    "ecdsa-sha2-nistp521-cert-v01@openssh.com": ("curve", "public_key"),
    "sk-ecdsa-sha2-nistp256-cert-v01@openssh.com": ("curve", "public_key", "application"),
    "sk-ssh-ed25519-cert-v01@openssh.com": ("pk", "application"),
}


def _certificate(seed: int, authority: int, kind: str = "ssh-ed25519-cert-v01@openssh.com") -> str:
    """A certificate's line of kind, its key's fields made from seed, signed by the key of authority as
    PROTOCOL.certkeys lays one out, its signature made up."""
    fields = b"".join(_string(bytes((seed + at) % 256 for at in range(32)) + name.encode()) for name in LAYOUTS[kind])
    blob = _string(kind.encode()) + _string(bytes(32)) + fields
    blob += struct.pack(">QI", 1, 1) + _string(b"id") + _string(_string(b"dev")) + struct.pack(">QQ", 0, 2**64 - 1)
    blob += _string(b"") * 3 + _string(_blob(authority)) + _string(b"signature")
    return f"{kind} {base64.b64encode(blob).decode()}"


def test_a_certificate_s_authority_is_this_computer_s_own_key(tmp_path, monkeypatch) -> None:
    """J17's review 374, finding 9 (card J19a): a cert-authority line lets this computer in by a certificate its ssh
    offers, so the authority's key is this computer's own, refused as one it offers, the certificate named: an
    identity's -cert.pub, a certificatefile ssh -G names or the agent's; each type's layout read (review 508's L4); a
    key that is no certificate, or one cut short, names none; one there that cannot be read, or named by a token not
    expanded, refuses as an unread identity does (review 508's L5)."""
    home = tmp_path / "person"
    (home / ".ssh").mkdir(parents=True)
    own = home / ".ssh" / "id_ed25519-cert.pub"
    own.write_text(_certificate(A, B) + " me\n")
    named = tmp_path / "work-cert.pub"
    named.write_text(_certificate(A, C) + "\n")
    for kind in LAYOUTS:
        blob = base64.b64decode(_certificate(A, B, kind).split()[1])
        assert keys.signer(blob) == _fingerprint(B), kind
    assert keys.signer(_blob(A)) is None and keys.signer(blob[:-20]) is None
    env = {"HOME": str(home)}
    assert keys.offered(env) == {_fingerprint(B)}
    assert keys.offered(env, shown={"certificatefile": [str(named)]}) == {_fingerprint(C)}
    refused = keys.refusal(_fingerprint(B), [], env)
    assert refused is not None and f"each machine (it signed the certificate {own}, which ssh offers)" in refused
    monkeypatch.setattr(keys, "agent_keys", lambda _path: (base64.b64decode(_certificate(A, 9).split()[1]),))
    assert keys.fingerprint_of(_blob(9)) in keys.offered({"SSH_AUTH_SOCK": "agent"})
    refused = keys.refusal(keys.fingerprint_of(_blob(9)), [], {"SSH_AUTH_SOCK": "agent"})
    assert refused is not None and "(it signed a certificate the agent $SSH_AUTH_SOCK names holds," in refused
    monkeypatch.setattr(keys, "agent_keys", lambda _path: None)
    own.unlink()
    own.mkdir()
    found = keys.offered_by(env, {"identityfile": ["~/.ssh/id_ed25519"], "certificatefile": ["~/.ssh/%C-cert.pub"]})
    assert found.unread == (
        "the certificate file ~/.ssh/%C-cert.pub",
        f"the certificate {own}, which could not be read",
    )
    refused = keys.refusal(_fingerprint(B), [], env)
    assert refused is not None and f"{own}, which could not be read" in refused, refused


def test_the_keys_offered_are_the_ones_ssh_shows_it_uses(tmp_path) -> None:
    """With ssh -G's options: the agent its identityagent names, and each identityfile's public half, ~, %d and the
    tokens of the machine made what ssh makes them; an identity that is there but cannot be read said as unread."""
    home = tmp_path / "person"
    (home / ".ssh").mkdir(parents=True)
    (home / ".ssh" / "id_ed25519.pub").write_text(_key(A, "default") + "\n")
    (home / ".ssh" / "work-dev-10.0.0.9.pub").write_text(_key(B, "by tokens") + "\n")
    public_only = tmp_path / "only.pub"
    public_only.write_text(_key(9, "the file is the public half") + "\n")
    with _agent(_blob(C)) as agent, _short() as short:
        shown = keys.shown_options(
            [
                "hostname 10.0.0.9",
                "user dev",
                "port 22",
                f"identityagent {agent}",
                "identityfile ~/.ssh/id_ed25519",
                "IdentityFile %d/.ssh/work-%r-%h",
                f"identityfile {public_only}",
            ]
        )
        env = {"HOME": str(home), "SSH_AUTH_SOCK": str(short / "not-this-one")}
        found = keys.offered_by(env, shown)
        assert found.fingerprints == {_fingerprint(A), _fingerprint(B), _fingerprint(C), keys.fingerprint_of(_blob(9))}
        assert found.unread == ()
        # The agent named none: no agent; named SSH_AUTH_SOCK, or not at all: the run's.
        assert _fingerprint(C) not in keys.offered(env, shown={**shown, "identityagent": ["none"]})
        theirs = {**env, "SSH_AUTH_SOCK": agent}
        assert _fingerprint(C) in keys.offered(theirs, shown={"identityagent": ["SSH_AUTH_SOCK"]})
        assert _fingerprint(C) in keys.offered(theirs, shown={})
        # ssh's older form, $NAME: the socket the run's environment holds under NAME, and none where it holds none.
        assert _fingerprint(C) in keys.offered({**env, "MY_AGENT": agent}, shown={"identityagent": ["$MY_AGENT"]})
        assert keys.offered_by(env, {"identityagent": ["$MY_AGENT"]}) == keys.Offered(frozenset(), ())
    # A PKCS#11 provider: its token's keys cannot be listed, so the key is refused.
    pkcs11 = keys.offered_by(env, {"pkcs11provider": ["/usr/lib/p11.so"]}).unread
    assert pkcs11 == ("the keys of the PKCS#11 provider /usr/lib/p11.so",), pkcs11
    assert keys.offered_by(env, {"pkcs11provider": ["none"]}).unread == ()
    said = keys.refusal(_fingerprint(9), (), env, None, {"pkcs11provider": ["/usr/lib/p11.so"]})
    assert said is not None and "PKCS#11 provider" in said
    (home / ".ssh" / "id_rsa").write_text("a private key, its public half not beside it")
    unread = keys.offered_by(env, {"identityfile": ["~/.ssh/id_rsa", "~/.ssh/%C", "~/.ssh/gone"]}).unread
    assert unread == (
        "the identity file ~/.ssh/%C",
        f"the identity file {home}/.ssh/id_rsa, whose public half {home}/.ssh/id_rsa.pub could not be read",
    ), unread
    said = keys.refusal(_fingerprint(9), (), env, None, {"identityfile": ["~/.ssh/id_rsa"]})
    assert said is not None and "cannot tell that the key" in said and "id_rsa.pub" in said


# What an agent sent, which no sentence may hold: inside an answer that ends before its strings do.
SENT = b"what-the-agent-sent"
FAILURE = struct.pack(">IB", 1, keys.AGENT_FAILURE)
# Each answer a socket at SSH_AUTH_SOCK gives, by the road it takes through agent_keys: what agent_keys gives for it
# (None, the list, or what it did, said). WAITING, the rows that wait AGENT_SECONDS out, set to 0.1 for them alone.
ANSWERS = {
    "none listening": ({"listening": False}, None),
    "a list": ({}, "listed"),
    # Any other socket error refuses, though ssh takes it for no agent (review 378, M1).
    "mode 000": ({"mode": 0}, f"failed ({os.strerror(errno.EACCES)})"),
    # A connect that would wait is held under AGENT_SECONDS (review 378, L1): Linux refuses it at once, and macOS 26
    # lets it wait, so there it waits AGENT_SECONDS out (A54).
    "a full backlog": (
        {"full": True},
        "did not answer within 0.1 s" if sys.platform == "darwin" else f"failed ({os.strerror(errno.EAGAIN)})",
    ),
    "silence": ({"silent": True}, "did not answer within 0.1 s"),
    "a byte at a time": ({"answer": _listing(_blob(C)), "step": 0.03}, "did not answer within 0.1 s"),
    "closed": ({"answer": b""}, "did not answer"),
    "a failure": ({"answer": FAILURE}, "answered with a failure"),
    "short": ({"answer": b"\0\0"}, "answered malformed"),
    "malformed": (
        {"answer": struct.pack(">IBI", 9 + len(SENT), keys.AGENT_ANSWER, 2) + _string(SENT)},
        "answered malformed",
    ),
    "past AGENT_MOST": ({"answer": struct.pack(">I", keys.AGENT_MOST + 1) + SENT}, "answered malformed"),
}
WAITING = frozenset({"silence", "a byte at a time", *(("a full backlog",) if sys.platform == "darwin" else ())})


def _bounded(call: Callable[..., object], *given: object) -> object:
    """call(*given) in a thread of its own, held to 5 s: one that waits on past AGENT_SECONDS fails the test, never
    hangs it."""
    ended: list[tuple[bool, object]] = []

    def run() -> None:
        try:
            ended.append((True, call(*given)))
        except Exception as error:
            ended.append((False, error))

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(5)
    assert ended, f"{call} still waited after 5 s"
    returned, value = ended[0]
    if not returned:
        raise value
    return value


@pytest.mark.parametrize("case", ANSWERS)
def test_an_agent_is_none_its_list_or_unread_and_only_unread_refuses(case, monkeypatch, tmp_path) -> None:
    """agent_keys tells no agent (nothing listening), its list, and an agent there that did not list its keys apart;
    offered_by says the third as unread, by the variable naming it and what it did, never a byte it sent; and refusal
    refuses a key no identity holds for it alone, with the way out (review 374 of J17, H1)."""
    if case in WAITING:
        monkeypatch.setattr(keys, "AGENT_SECONDS", 0.1)
    if case == "mode 000" and os.geteuid() == 0:
        pytest.skip("root connects through a socket of mode 000")
    given, did = ANSWERS[case]
    with _agent(_blob(C), hurried=case in WAITING, **given) as agent:
        env = {"HOME": str(tmp_path), "SSH_AUTH_SOCK": agent}
        if did is None or did == "listed":
            assert _bounded(keys.agent_keys, agent) == (None if did is None else (_blob(C),))
        else:
            with pytest.raises(keys.Unanswered) as raised:
                _bounded(keys.agent_keys, agent)
            assert str(raised.value) == did
        found = _bounded(keys.offered_by, env)
        said = _bounded(keys.refusal, _fingerprint(9), (), env)
    if did is None or did == "listed":
        assert found.unread == () and found.ways == () and said is None, (found, said)
        return
    assert found.unread == (f"the agent $SSH_AUTH_SOCK names, which {did}",), found
    assert found.fingerprints == frozenset()
    assert found.ways == ("unlock that agent", "run with SSH_AUTH_SOCK unset where the key is in no agent"), found
    assert said == (
        f"this computer's ssh offers each machine {found.unread[0]}, so this run cannot tell that the key"
        f" {_fingerprint(9)} is not the one it is using: unlock that agent, run with SSH_AUTH_SOCK unset where the key"
        " is in no agent, or take the key off from another computer"
    ), said
    assert SENT.decode() not in said


def test_an_agent_at_a_path_longer_than_a_socket_s_address_is_unread_by_its_variable(tmp_path) -> None:
    """A SSH_AUTH_SOCK longer than a socket's address may be (104 bytes on macOS, 108 on Linux) cannot be connected to:
    connect raises an OSError with no errno, which is no absence of an agent, so the agent is refused as unread, said by
    the variable that names it (A54)."""
    path = str(Path("/tmp", "aw-agent-" + "a" * 120, "agent"))
    env = {"HOME": str(tmp_path), "SSH_AUTH_SOCK": path}
    with pytest.raises(keys.Unanswered) as raised:
        keys.agent_keys(path)
    assert str(raised.value) == "failed (its socket could not be used)"
    found = keys.offered_by(env)
    assert found.unread == ("the agent $SSH_AUTH_SOCK names, which failed (its socket could not be used)",), found
    said = keys.refusal(_fingerprint(9), (), env)
    assert said is not None and said.startswith(f"this computer's ssh offers each machine {found.unread[0]}, so"), said


def test_an_agent_unread_is_said_by_what_names_it_with_the_way_to_run_without_it(tmp_path) -> None:
    """ssh -G's identityagent names the agent: SSH_AUTH_SOCK, ssh's older $NAME, or a path; each is said by that name,
    with the way to run without it (review 378, L5), and only an unread identity file adds a .pub's way out (L4)."""
    (tmp_path / ".ssh").mkdir()
    (tmp_path / ".ssh" / "id_rsa").write_text("a private key, its public half not beside it")
    with _agent(answer=FAILURE) as agent:
        env = {"HOME": str(tmp_path), "SSH_AUTH_SOCK": agent, "MY_AGENT": agent}
        for named, said_as, without in (
            ("SSH_AUTH_SOCK", "$SSH_AUTH_SOCK", "run with SSH_AUTH_SOCK unset"),
            ("$MY_AGENT", "$MY_AGENT", "run with MY_AGENT unset"),
            (agent, f"IdentityAgent {agent}", "set IdentityAgent none in ~/.ssh/config or as -o in vm_ssh_options"),
        ):
            found = keys.offered_by(env, {"identityagent": [named]})
            assert found.unread == (f"the agent {said_as} names, which answered with a failure",), found
            assert found.ways == ("unlock that agent", f"{without} where the key is in no agent"), found
        shown = {"identityagent": ["$MY_AGENT"], "identityfile": ["~/.ssh/id_rsa"]}
        said = keys.refusal(_fingerprint(9), (), env, None, shown)
        provider = keys.refusal(_fingerprint(9), (), env, None, {"pkcs11provider": ["/x.so"]})
    assert said is not None and said.endswith(
        ": unlock that agent, run with MY_AGENT unset where the key is in no agent, put that key's .pub beside it, or"
        " take the key off from another computer"
    ), said
    assert provider is not None and provider.endswith(
        ": unlock that agent, run with SSH_AUTH_SOCK unset where the key is in no agent, or take the key off from"
        " another computer"
    ), provider
    assert keys.offered_by({**env, "MY_AGENT": ""}, {"identityagent": ["$MY_AGENT"]}) == keys.Offered(frozenset(), ())


def test_a_key_the_list_names_or_this_computer_offers_is_refused_and_another_is_not(tmp_path) -> None:
    home = tmp_path / "person"
    (home / ".ssh").mkdir(parents=True)
    (home / ".ssh" / "id_ecdsa.pub").write_text(_key(B, "mine") + "\n")
    env = {"HOME": str(home)}
    listed = [_key(A, "listed"), "not a key"]
    assert "is in vm_ssh_public_keys" in keys.refusal(_fingerprint(A), listed, env)
    assert "this computer's ssh offers" in keys.refusal(_fingerprint(B), listed, env)
    with _agent(_blob(C)) as agent:
        assert "this computer's ssh offers" in keys.refusal(_fingerprint(C), listed, {**env, "SSH_AUTH_SOCK": agent})
    assert keys.refusal(_fingerprint(C), listed, env) is None


# ---------------------------------------------------------------- the invariants ----

# What a task that names the keys file or ~/.ssh may be: one of these, each held below to what keeps every line.
READS = frozenset(f"{prefix}{name}" for prefix in ("", "ansible.builtin.") for name in ("assert", "stat"))
FOLDER = frozenset({"file", "ansible.builtin.file"})
ADDS = frozenset({"lineinfile", "ansible.builtin.lineinfile"})
REPLACES = frozenset({"replace", "ansible.builtin.replace"})
# What names the keys: the file, or the folder that holds it.
NAMES_KEYS = re.compile(r"authorized_keys|\.ssh\b")
_JINJA = re.compile(r"\{\{-?\s*(.*?)\s*-?\}\}", re.DOTALL)
_BARE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _mentions(value: object, names: set[str]) -> bool:
    """Whether value, any string of it, names the keys or one of the variables names that do. Given a whole task, every
    key of it is read: its arguments, vars, loop and with_ values, loop_control and when."""
    text = json.dumps(value, default=str)
    return bool(NAMES_KEYS.search(text)) or any(re.search(rf"\b{re.escape(name)}\b", text) for name in names)


def _role_values(found) -> dict[str, object]:
    """Every variable of the roles' defaults and vars the play reaches, by its name."""
    values: dict[str, object] = {}
    for path in found.variables:
        loaded = yaml.safe_load(path.read_text()) if path.is_file() else None
        if isinstance(loaded, dict):
            values.update(loaded)
    return values


def _naming_variables(found) -> set[str]:
    """Every variable of the roles' defaults and vars, and of a task's vars, whose value names the keys, and every
    name a task that names the keys registers (a stat's result holds the file's path), followed through each variable
    and task that names such a variable."""
    values = _role_values(found)
    for _, task in found.entries:
        values.update(task.get("vars") or {})
    names: set[str] = set()
    while True:
        more = {name for name, value in values.items() if name not in names and _mentions(value, names)}
        more |= {
            str(task["register"])
            for _, task in found.entries
            if task.get("register") and str(task["register"]) not in names and _mentions(task, names)
        }
        if not more:
            return names
        names |= more


def _inlined(text: str, variables: dict[str, object]) -> str:
    """text with each template that is one of variables, bare, put in its place, as often as one names another."""
    for _ in range(10):
        changed = _JINJA.sub(lambda found: str(variables[found[1]]) if found[1] in variables else found[0], text)
        if changed == text:
            return text
        text = changed
    raise AssertionError(f"a template names itself: {text}")


def _crosses_a_line(regexp: str) -> list[str]:
    """What of regexp, as Python's re reads it under MULTILINE (as replace compiles it), can match a line's end: each
    escaped value a template gives (regex_escape) read as a literal that cannot."""
    from re import _constants as const
    from re import _parser as parser

    held: list[str] = []
    rest = _JINJA.sub(
        lambda found: "x" if found[1].rstrip().endswith("| regex_escape") else held.append(found[0]) or "x", regexp
    )
    if held:
        return [f"a template whose value is not regex_escape'd: {each}" for each in held]
    tree = parser.parse(rest, re.MULTILINE)
    newline = ord("\n")
    found: list[str] = []

    def in_class(items) -> bool:
        negated = any(op is const.NEGATE for op, _ in items)
        inside = False
        for op, value in items:
            if op is const.LITERAL:
                inside |= value == newline
            elif op is const.RANGE:
                inside |= value[0] <= newline <= value[1]
            elif op is const.CATEGORY:
                inside |= value in (
                    const.CATEGORY_SPACE,
                    const.CATEGORY_NOT_DIGIT,
                    const.CATEGORY_NOT_WORD,
                    const.CATEGORY_LINEBREAK,
                )
        return inside != negated

    def walk(items, flags: int) -> None:
        for op, value in items:
            if op in (const.ASSERT, const.ASSERT_NOT, const.AT):
                continue
            if op is const.LITERAL and value == newline:
                found.append("a literal line's end")
            elif op is const.NOT_LITERAL and value != newline:
                found.append("a character but one, which a line's end is")
            elif op is const.ANY and flags & re.DOTALL:
                found.append("a dot under DOTALL")
            elif op is const.IN and in_class(value):
                found.append("a class that holds a line's end")
            elif op in (const.MAX_REPEAT, const.MIN_REPEAT, const.POSSESSIVE_REPEAT):
                walk(value[2], flags)
            elif op is const.SUBPATTERN:
                walk(value[3], (flags | value[1]) & ~value[2])
            elif op is const.BRANCH:
                for branch in value[1]:
                    walk(branch, flags)
            elif op is const.ATOMIC_GROUP:
                walk(value, flags)
            elif op not in (const.LITERAL, const.NOT_LITERAL, const.ANY, const.IN, const.GROUPREF):
                found.append(f"a part the scan does not read: {op}")

    walk(tree, tree.state.flags)
    return found


# The keys a listed item is rendered for, and the lines of other keys none of a task's patterns may find for it: each
# line one sshd reads as another key's (ssh-keygen -l and a real sshd -i agree, review 93): the other key bare and with
# a comment, its comment or its forced command naming the listed key, a backslash before a quote sshd reads as an
# escaped quote, a base64 that starts with the listed key's, an RSA key under a SHA-2 signature's name, one commented
# out.
LISTED = (_key(A, "listed@test"), _key(C))


def _others(item: str) -> list[str]:
    listed = keys.parsed(item)
    assert listed is not None
    other = _key(B, "other@test")
    return [
        _key(B),
        other,
        f"{other} names {item}",
        f'command="echo {item} x" {other}',
        f'command="true \\\\" {item} " {other}',
        f"no-pty {other} {item}",
        f"{listed.type} {listed.data}Zz longer",
        f"rsa-sha2-512 {_rsa_data()} other",
        f"ssh-rsa {_rsa_data()} old@laptop",
        f"ecdsa-sha2-nistp256 {_ecdsa_data()} old@laptop",
        f"sk-ssh-ed25519@openssh.com {_sk_data()} old@laptop",
        f"# {other}",
    ]


def _ecdsa_data() -> str:
    point = b"\x04" + bytes(range(1, 65))
    return base64.b64encode(_string(b"ecdsa-sha2-nistp256") + _string(b"nistp256") + _string(point)).decode()


def _sk_data() -> str:
    blob = _string(b"sk-ssh-ed25519@openssh.com") + _string(bytes(range(32))) + _string(b"ssh:")
    return base64.b64encode(blob).decode()


def _keys_form(item: str, replacing: bool) -> str:
    """The one pattern keys.yml's tasks may render for item: its type and base64, escaped, where sshd reads a line's
    key, at the line's start or after one word of options (keys._OPTIONS) and a blank, within one line; a replace's
    with the listed line itself left out."""
    key = keys.parsed(item)
    assert key is not None
    core = rf"[ \t]*(?!#)(?:{keys._OPTIONS}[ \t]+)?{re.escape(key.type)}[ \t]+{re.escape(key.data)}(?:[ \t].*)?$"
    return f"^(?!{re.escape(item)}$){core}" if replacing else f"^{core}"


def _rsa_data() -> str:
    """An RSA public key's base64, its modulus 1024 bits: a key no one holds the private half of."""
    modulus = b"\x00" + bytes([0xC5]) * 127 + b"\x01"
    return base64.b64encode(_string(b"ssh-rsa") + _string(b"\x01\x00\x01") + _string(modulus)).decode()


def _filters() -> dict[str, object]:
    """The filters a keys task's templates use, as Ansible's core filters give them: re.escape and re.findall."""

    def regex_findall(value: object, regex: str, multiline: bool = False, ignorecase: bool = False) -> list:
        return re.findall(regex, str(value), (re.MULTILINE if multiline else 0) | (re.IGNORECASE if ignorecase else 0))

    return {"regex_escape": lambda value, re_type="python": re.escape(str(value)), "regex_findall": regex_findall}


def _rendered(text: str, variables: dict[str, object], item: str) -> str:
    """text rendered as Ansible renders a task's argument for one item: each variable of the role's and the task's
    rendered first, a template that is one expression to its value (a list stays a list), any other to text."""
    import jinja2

    environment = jinja2.Environment(undefined=jinja2.StrictUndefined, keep_trailing_newline=True)
    environment.filters.update(_filters())
    one = re.compile(r"\s*\{\{(.*)\}\}\s*", re.DOTALL)

    def render(value: object, context: dict[str, object]) -> object:
        if not isinstance(value, str) or "{{" not in value:
            return value
        whole = one.fullmatch(value)
        if whole and "}}" not in whole[1]:
            found = environment.compile_expression(whole[1].strip(), undefined_to_none=False)(**context)
            if isinstance(found, jinja2.Undefined):
                raise jinja2.UndefinedError(f"{whole[1].strip()} is not defined yet")
            return found
        return environment.from_string(value).render(**context)

    plain = {name: value for name, value in variables.items() if not (isinstance(value, str) and "{{" in value)}
    context: dict[str, object] = {**plain, "item": item}
    waiting = {name: value for name, value in variables.items() if name not in plain}
    while waiting:
        done = {}
        for name, value in waiting.items():
            # A variable the keys' tasks do not need may use what this renderer has not (a fact, a filter of
            # Ansible's alone): it is left out, and a task that needs it fails to render below.
            try:
                done[name] = render(value, context)
            except Exception:
                continue
        if not done:
            break
        context.update(done)
        for name in done:
            del waiting[name]
    return str(render(text, context))


def _finds_another_key(action: str, args: dict, variables: dict[str, object]) -> str | None:
    """Why a task's pattern, rendered for each item of LISTED, could take another key's line, or the listed line is
    not what it writes; None where neither."""
    import jinja2

    regexp = str(args.get("regexp") or "")
    written = "line" if action in ADDS else "replace"
    for item in LISTED:
        try:
            pattern = re.compile(_rendered(regexp, variables, item), re.MULTILINE)
            value = _rendered(str(args.get(written) or ""), variables, item)
        except (jinja2.TemplateError, re.error, TypeError, IndexError) as error:
            return f"a pattern the scan cannot render: {error}"
        if action in REPLACES:
            try:
                value = re.sub(r"\A", value, "", count=1)
            except (re.error, IndexError) as error:
                return f"a replacement that is not the listed line: {error}"
        if value != item:
            return f"it writes {value!r}, not the listed line, over what it finds"
        for line in _others(item):
            if pattern.search(line + "\n"):
                return f"a pattern that finds another key's line: {line}"
        # And none but keys.yml's own form, which finds the listed key alone, wherever another key's line could be
        # one this list of lines holds no kind of (review 93b).
        if pattern.pattern != _keys_form(item, action in REPLACES):
            return f"a pattern that is not the keys' own form: {pattern.pattern}"
    return None


def _takes_a_line(action: str, args: dict, variables: dict[str, object]) -> str | None:
    """Why a task that names the keys could take a key off authorized_keys or write it whole, or None. variables are
    the role's and the task's."""
    if action in READS:
        return None
    if action in FOLDER:
        return None if args.get("state") == "directory" else f"file with state {args.get('state')!r}"
    if action in ADDS:
        if args.get("state", "present") != "present" or not str(args.get("line") or ""):
            return "a lineinfile that takes a line away, or adds none"
        if args.get("search_string") is not None or args.get("backrefs"):
            return "a lineinfile with search_string or backrefs, which rewrites any line it finds"
        if args.get("regexp") is None:
            return None
    elif action in REPLACES:
        if not str(args.get("replace") or "").strip():
            return "a replace with no replacement, which takes what it matches away"
    else:
        return f"{action}, which may write the file whole or take a line away"
    crossing = _crosses_a_line(_inlined(str(args.get("regexp") or ""), variables))
    if crossing:
        return f"a pattern that can reach over a line's end: {', '.join(crossing)}"
    return _finds_another_key(action, args, variables)


def _keys_tasks(play: Path = PLAY_PATH) -> dict[tuple[str, str], str | None]:
    """Each task the play reaches that names the keys, by its file and name: why it could take a key off, or None."""
    import test_aw_layer1_ratchet as ratchet

    found = ratchet.walk(play, REPO)
    names = _naming_variables(found)
    values = _role_values(found)
    tasks = {}
    for path, task in found.entries:
        if any(key in task for key in ratchet.BLOCK):
            continue
        action, args, _ = ratchet._parsed(task)
        if _mentions(task, names):
            variables = {**values, **(task.get("vars") or {})}
            tasks[(str(path.relative_to(REPO)), task.get("name", ""))] = _takes_a_line(action, args, variables)
    return tasks


def test_no_task_the_system_play_reaches_takes_a_line_of_authorized_keys_or_writes_it_whole() -> None:
    found = _keys_tasks()
    # The keys' tasks are reached, so the scan reads them.
    assert {name for _, name in found} >= {
        "keys | Make ~/.ssh, its target where it is a link",
        "keys | Make every line of a listed key its listed form",
        "keys | Authorise each SSH key",
    }, found
    assert {key: why for key, why in found.items() if why is not None} == {}


@pytest.mark.parametrize(
    ("task", "why"),
    [
        (
            {"ansible.builtin.lineinfile": {"path": "~/.ssh/authorized_keys", "regexp": "x", "state": "absent"}},
            "takes a line away",
        ),
        ({"ansible.builtin.replace": {"path": "~/.ssh/authorized_keys", "regexp": "^x.*$\\n"}}, "no replacement"),
        (
            {"ansible.builtin.replace": {"path": "~/.ssh/authorized_keys", "regexp": "^x.*$", "replace": ""}},
            "no replacement",
        ),
        (
            {"ansible.builtin.replace": {"path": "~/.ssh/authorized_keys", "regexp": "^x\\s+y$", "replace": "z"}},
            "a class that holds a line's end",
        ),
        (
            {"ansible.builtin.replace": {"path": "~/.ssh/authorized_keys", "regexp": "^x[^#]*y$", "replace": "z"}},
            "a character but one",
        ),
        (
            {"ansible.builtin.replace": {"path": "~/.ssh/authorized_keys", "regexp": "(?s)^x.*y$", "replace": "z"}},
            "DOTALL",
        ),
        (
            {"ansible.builtin.replace": {"path": "~/.ssh/authorized_keys", "regexp": "^{{ v }}$", "replace": "z"}},
            "not regex_escape'd",
        ),
        ({"ansible.builtin.copy": {"dest": "~/.ssh/authorized_keys", "content": "x", "mode": "0600"}}, "whole"),
        ({"ansible.builtin.file": {"path": "~/.ssh", "state": "absent"}}, "state 'absent'"),
        ({"ansible.builtin.command": {"argv": ["sed", "-i", "/x/d", "{{ common_keys_path }}"]}}, "take a line away"),
        # Review 93's three: the file named in a loop alone; a lineinfile whose regexp finds any key; every key
        # commented out by a replace within one line.
        (
            {"ansible.builtin.copy": {"dest": "{{ item }}", "content": ""}, "loop": ["~/.ssh/authorized_keys"]},
            "whole",
        ),
        (
            {"ansible.builtin.lineinfile": {"path": "~/.ssh/authorized_keys", "regexp": "^ssh-", "line": "# gone"}},
            "not the listed line",
        ),
        (
            {
                "ansible.builtin.lineinfile": {
                    "path": "~/.ssh/authorized_keys",
                    "regexp": "^ssh-",
                    "line": "{{ item }}",
                },
                "loop": ["{{ common_user_ssh_public_keys }}"],
            },
            "finds another key's line",
        ),
        (
            {"ansible.builtin.replace": {"path": "~/.ssh/authorized_keys", "regexp": "^(ssh-.*)$", "replace": "# \\1"}},
            "not the listed line",
        ),
        (
            {"ansible.builtin.lineinfile": {"path": "~/.ssh/authorized_keys", "search_string": "ssh-", "line": "x"}},
            "search_string",
        ),
        # Review 93b's four: another person's RSA key, an ECDSA key and a line by its comment written over with the
        # listed one; the file emptied by its path in a stat's register alone.
        (
            {
                "ansible.builtin.replace": {
                    "path": "~/.ssh/authorized_keys",
                    "regexp": "^ssh-rsa[ \\t].*$",
                    "replace": "{{ item }}",
                },
                "loop": "{{ common_user_ssh_public_keys }}",
            },
            "finds another key's line",
        ),
        (
            {
                "ansible.builtin.lineinfile": {
                    "path": "~/.ssh/authorized_keys",
                    "regexp": "^ecdsa-sha2-nistp256[ \\t]",
                    "line": "{{ item }}",
                },
                "loop": "{{ common_user_ssh_public_keys }}",
            },
            "finds another key's line",
        ),
        (
            {
                "ansible.builtin.replace": {
                    "path": "~/.ssh/authorized_keys",
                    "regexp": "^.*[ \\t]new@laptop$",
                    "replace": "{{ item }}",
                },
                "loop": "{{ common_user_ssh_public_keys }}",
            },
            "not the keys' own form",
        ),
        (
            [
                {"name": "look", "ansible.builtin.stat": {"path": "~/.ssh/authorized_keys"}, "register": "found_keys"},
                {"ansible.builtin.copy": {"dest": "{{ found_keys.stat.path }}", "content": ""}},
            ],
            "whole",
        ),
    ],
)
def test_the_scan_refuses_each_task_that_could_take_a_line_away(tmp_path, task, why) -> None:
    """Each planted in a role of the test's own, which a play of the test's own runs: the scan says why."""
    role = tmp_path / "roles" / "planted"
    (role / "tasks").mkdir(parents=True)
    (role / "defaults").mkdir()
    (role / "defaults" / "main.yml").write_text(yaml.safe_dump({"common_keys_path": "~/.ssh/authorized_keys"}))
    *before, task = task if isinstance(task, list) else [task]
    (role / "tasks" / "main.yml").write_text(yaml.safe_dump([*before, {"name": "planted", **task}]))
    (tmp_path / "playbooks").mkdir()
    play = tmp_path / "playbooks" / "play.yml"
    play.write_text(yaml.safe_dump([{"name": "p", "hosts": "all", "roles": ["planted"]}]))
    import test_aw_layer1_ratchet as ratchet

    found = ratchet.walk(play, tmp_path)
    names = _naming_variables(found)
    [(path, entry)] = [(path, each) for path, each in found.entries if each.get("name") == "planted"]
    action, args, _ = ratchet._parsed(entry)
    assert _mentions(entry, names)
    said = _takes_a_line(action, args, {**_role_values(found), **(entry.get("vars") or {})})
    assert said is not None and why in said, said


def _keys_yml() -> tuple[list[dict], dict[str, object]]:
    tasks = yaml.safe_load((REPO / "roles" / "common" / "tasks" / "keys.yml").read_text())
    values = yaml.safe_load((REPO / "roles" / "common" / "vars" / "main.yml").read_text())
    return tasks, values


def test_the_scan_takes_the_keys_replace_as_it_is_and_reads_its_variables() -> None:
    """F6a's replace, its pattern made of its task's and its role's variables and escaped values alone, matches within
    one line."""
    tasks, values = _keys_yml()
    [replace] = [each for each in tasks if "ansible.builtin.replace" in each]
    regexp = _inlined(replace["ansible.builtin.replace"]["regexp"], {**values, **replace["vars"]})
    assert "{{ common_key_line }}" not in regexp and "common_ssh_key_options" not in regexp
    assert _crosses_a_line(regexp) == []
    assert _crosses_a_line(regexp.replace("[ \\t]", "\\s")) != []


@pytest.mark.parametrize("item", LISTED)
def test_the_keys_patterns_rendered_find_the_listed_key_s_lines_and_no_other_s(item: str) -> None:
    """keys.yml's two patterns, rendered for a listed key as Ansible renders them: each finds that key's lines, at the
    line's start or after its options, and no line sshd reads as another key's (review 93: a comment or a forced
    command that names the listed key, a backslash before a quote)."""
    tasks, values = _keys_yml()
    key = keys.parsed(item)
    own = [
        f"{key.type}  {key.data}",
        f"  {key.type} {key.data} another comment",
        f'no-pty,command="echo two words" {key.type} {key.data} with options',
        f'command="a \\" quoted" {key.type}\t{key.data}',
    ]
    for task in tasks:
        module = task.get("ansible.builtin.replace") or task.get("ansible.builtin.lineinfile")
        if not module or "regexp" not in module:
            continue
        pattern = re.compile(_rendered(module["regexp"], {**values, **task["vars"]}, item), re.MULTILINE)
        assert [line for line in own if pattern.search(line + "\n")] == own, (task["name"], pattern.pattern)
        assert [line for line in _others(item) if pattern.search(line + "\n")] == [], (task["name"], pattern.pattern)
        # The listed line itself: the replace leaves it as it is, lineinfile finds it.
        assert bool(pattern.search(item + "\n")) is ("ansible.builtin.lineinfile" in task), task["name"]


def test_the_role_reads_a_key_s_options_as_keys_py_does() -> None:
    _, values = _keys_yml()
    assert values["common_ssh_key_options"] == keys._OPTIONS


# Each module of the new engine that names Proxmox's sshkeys, with why: the create's settings call and init --rekey's
# write of one VM's keys alone send it.
SSHKEYS = {
    "lib/claude_vm/engine/create.py": "settings_call: the create's settings call, before the VM's first start",
    "lib/claude_vm/pve/client.py": "how the client encodes the value a write is given, percent-encoded whole",
    "lib/claude_vm/pve/privileges.py": "the privilege a settings call needs, in the one table",
    "lib/claude_vm/engine/rekey.py": "_one and planned: init --rekey's write of one VM's keys, with its digest, after"
    " reading them (card D16)",
    "lib/claude_vm/control/bootstrap.py": "wanted: control's write of the control VM's bootstrap key, after reading"
    " its configuration (card L18): never a VM of the fleet's",
    "lib/claude_vm/cli/status_inputs.py": "status's own read of what a VM should hold, compared and never written",
    "lib/claude_vm/engine/golden.py": "the build VM's settings call, and the keys a golden is stripped of before it is"
    " a template (card E18): never a VM of the fleet's",
    "lib/claude_vm/pve/outside.py": "machine_keys: control's write of a fleet VM's keys to the fleet key's line alone,"
    " in the product's form, as the administrator, after reading them (cards L19 and L46n)",
    "lib/claude_vm/control/job/keyed.py": "edit: the retire's key job's write of a fleet VM's keys to the person's, the"
    " fleet key's line out by its key, held to its read (card L68b)",
}
NEW_ENGINE = ("schema", "cli", "engine", "pve", "ssh", "vendors", "runs", "fleet", "guest", "control")


def _naming_sshkeys(source: str) -> list[tuple[int, str]]:
    """Each place source names sshkeys in a string but a docstring, with the function it is in ("" at the module's
    level)."""
    tree = ast.parse(source)
    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef)
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
    }
    found = []

    def visit(node: ast.AST, function: str) -> None:
        for child in ast.iter_child_nodes(node):
            inner = child.name if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef) else function
            if isinstance(child, ast.Constant) and isinstance(child.value, str) and id(child) not in docstrings:
                if "sshkeys" in child.value:
                    found.append((child.lineno, function))
            visit(child, inner)

    visit(tree, "")
    return found


def test_no_workflow_sends_sshkeys_but_the_create_s_settings_call() -> None:
    found = {}
    for package in NEW_ENGINE:
        for path in sorted((REPO / "lib" / "claude_vm" / package).rglob("*.py")):
            if where := _naming_sshkeys(path.read_text()):
                found[str(path.relative_to(REPO))] = where
    assert set(found) <= set(SSHKEYS), set(found) - set(SSHKEYS)
    # In the create, inside its settings call alone; and that call made once, by the create's own provision.
    create = found["lib/claude_vm/engine/create.py"]
    assert create and {function for _, function in create if function} == {"settings_call"}, create
    rekey = found["lib/claude_vm/engine/rekey.py"]
    assert {function for _, function in rekey} == {"planned", "_one"}, rekey
    handing = found["lib/claude_vm/pve/outside.py"]
    assert {function for _, function in handing} == {"edit"}, handing
    retiring = found["lib/claude_vm/control/job/keyed.py"]
    assert {function for _, function in retiring} == {"edit"}, retiring
    calls = [
        str(path.relative_to(REPO))
        for package in NEW_ENGINE
        for path in (REPO / "lib" / "claude_vm" / package).rglob("*.py")
        if re.search(r"\bsettings_call\(", path.read_text()) and path.name != "create.py"
    ]
    assert calls == [], calls


def test_the_scan_sees_sshkeys_named_in_a_workflow() -> None:
    assert _naming_sshkeys('def f(c):\n    c.write_config(o, {"sshkeys": k})\n') == [(2, "f")]
    assert _naming_sshkeys('KEY = "sshkeys"\n') == [(1, "")]


# ---------------------------------------------------------------- deploy --remove-key ----


def test_remove_key_is_a_configure_s_alone_and_its_fingerprint_is_held() -> None:
    fingerprint = _fingerprint(A)
    for values in ({"only": "provision"}, {"names": ["delta"]}, {"only": "template"}):
        sentence = deploy.refusal({**values, "remove_key": fingerprint})
        assert sentence is not None and "--remove-key takes a key off" in sentence and "--only configure" in sentence
        assert fingerprint not in sentence
    assert deploy.refusal({"only": "configure", "remove_key": fingerprint}) is None
    assert deploy.refusal({"names": ["delta"], "tags": "common", "remove_key": fingerprint}) is None
    assert configure.Plan.read(None, False, fingerprint).remove_key == fingerprint
    assert configure.Plan.read().remove_key == ""
    with pytest.raises(ValueError, match="ssh-keygen -l prints"):
        configure.Plan.read(None, False, "SHA256:x")


D, E = 4, 7
# The owner's files on an account: the lines of A and of D among the owner's own, edited by hand (options, a comment
# of bytes of no encoding, CRLF, a blank line, the last line with no newline), and the indices each key holds.
FIRST = (
    b"# the owner's note\n",
    _key(A, "first").encode() + b"\n",
    b'no-pty,command="echo hi there" ' + _key(A, "edited by the owner").encode() + b"\n",
    _key(B, "b@test").encode() + b"\r\n",
    b"restrict " + _key(C).encode() + b" caf\xe9 edited\n",
    f"ssh-ed25519 {_data(A)}Zz longer\n".encode(),
    ("# " + _key(A, "commented, kept") + "\n").encode(),
    b"\n",
    _key(B, "last, no newline").encode(),
)
SECOND = (
    _key(A, "a copy").encode() + b"\n",
    b'from="10.0.0.0/8" ' + _key(B, "edited").encode() + b"\n",
    _key(D, "here alone").encode() + b"\n",
    b"\n",
)


def _owner_s(home: Path, first: tuple[bytes, ...] = FIRST) -> tuple[Path, Path]:
    """The account's authorized_keys and authorized_keys2, first and SECOND, each 0600 in a .ssh of 0700."""
    folder = home / ".ssh"
    folder.mkdir(mode=0o700, exist_ok=True)
    made = []
    for name, lines in (("authorized_keys", first), ("authorized_keys2", SECOND)):
        path = folder / name
        path.write_bytes(b"".join(lines))
        path.chmod(0o600)
        made.append(path)
    return made[0], made[1]


def _without(lines: tuple[bytes, ...], *taken: int) -> bytes:
    return b"".join(line for at, line in enumerate(lines) if at not in taken)


def _stood(monkeypatch, sshd: Path) -> None:
    """keylines' reads and removals through F30's stand-in sudo, the machine's python3 and an sshd -T of the test's
    (keylines' stand_in, the test's alone to give): holding reads through list."""
    for verb in ("list", "remove"):
        real = getattr(keylines, verb)

        async def stood(*args, _real=real, **more):
            more.update(stand_in=str(sshd), python="python3", become_exe="sudo")
            return await _real(*args, **more)

        monkeypatch.setattr(keylines, verb, stood)


def test_a_configure_takes_the_key_out_of_every_file_sshd_reads_before_its_system_layer(
    made_fleet, fleet_job, fleet_heard, swapped, tmp_path, monkeypatch
) -> None:
    """Card J19 on a stand-in VM: the key's lines taken out of each file its sshd -T names, each file's count said and
    every other byte kept, the owner's edited lines among them; then a key no line holds, said, with no layer 1 (review
    409, L1: as a configure without the flag decides), the VM going on. A key in authorized_keys2 alone is the listed
    machine's case (review 497, L5)."""
    from test_aw_configure import _configured, _provisioned, _reports
    from test_aw_keylines import _sshd

    [(_, delta)] = _provisioned(made_fleet, "delta").values()
    swapped.machines[delta.identity] = delta
    # What the helper reads stays the same, so only a reason of the run's own runs layer 1.
    swapped.found = desired.Found({"common": {"paths": {}}}, ())
    _stood(monkeypatch, _sshd(tmp_path, "authorizedkeysfile .ssh/authorized_keys .ssh/authorized_keys2")[0])
    first, second = _owner_s(delta.home)
    [done] = _configured(("delta",), configure.Plan.read(None, False, _fingerprint(A)), fleet_job)
    assert done.outcome == "succeeded", _reports(fleet_heard)
    assert (first.read_bytes(), second.read_bytes()) == (_without(FIRST, 1, 2), _without(SECOND, 0))
    taken = "(2 lines of ~/.ssh/authorized_keys, 1 line of ~/.ssh/authorized_keys2)."
    assert f"delta: the key {_fingerprint(A)} was taken off its account {taken}" in _reports(fleet_heard)
    assert f"delta: {keylines.STILL_OPEN}." in _reports(fleet_heard)
    [again] = _configured(("delta",), configure.Plan.read(None, False, _fingerprint(A)), fleet_job)
    assert again.outcome == "succeeded" and [call["play"] for call in swapped.calls] == [swapped.play]
    assert (first.read_bytes(), second.read_bytes()) == (_without(FIRST, 1, 2), _without(SECOND, 0))
    files = "~/.ssh/authorized_keys or ~/.ssh/authorized_keys2"
    held_none = f"delta: no line of {files} holds the key {_fingerprint(A)}: there was nothing to take off."
    assert held_none in _reports(fleet_heard)
    steps = [event.text for event in fleet_heard if event.kind == "step"]
    assert [text for text in steps if text.startswith("delta: layer 1 did not")], steps


def test_a_listed_machine_s_key_in_authorized_keys2_alone_is_taken_out_and_each_refusal_changes_nothing(
    made_fleet, pi_job, swapped, tmp_path, monkeypatch, home
) -> None:
    """Card J19 on F30's stand-in machine, listed: its sshd -T says nothing, so the two default files are read, and the
    run says so; a key in authorized_keys2 alone taken out, its count said, every other byte kept. A key
    vm_ssh_public_keys lists and one this computer's ssh offers are refused as in 3.0, nothing changed."""
    from test_aw_adopt import _fleet_id, _listed
    from test_aw_configure import _configured, _ends, _reports
    from test_aw_keylines import _sshd

    from claude_vm.engine import adoption
    from claude_vm.guest import marker

    heard: list[jobs.Event] = []
    pi_job.listen(heard.append)
    pi = _listed(made_fleet, "pi")["pi"]
    swapped.machines[runner.listed_identity("pi")] = pi
    _stood(monkeypatch, _sshd(tmp_path, "")[0])
    first, second = _owner_s(pi.home, FIRST[3:])
    # The run's start decided to adopt pi (deploy.py's adopting), as deploy --adopt pi --only configure does.
    decided = adoption.Decided(record.first(_fleet_id()), {"pi": marker.Absent()}, {"pi": adoption.Asked.ADOPT})

    def plan(seed: int) -> configure.Plan:
        return dataclasses.replace(configure.Plan.read(None, False, _fingerprint(seed)), decided=decided)

    [done] = _configured(("pi",), plan(D), pi_job)
    assert done.outcome == "succeeded", _reports(heard)
    assert (first.read_bytes(), second.read_bytes()) == (b"".join(FIRST[3:]), _without(SECOND, 2))
    alone = f"pi: the key {_fingerprint(D)} was taken off its account (1 line of ~/.ssh/authorized_keys2)."
    defaulted = keylines.DEFAULTS_ONLY.format(files=" and ".join(keylines.DEFAULT), name="pi")
    assert alone in _reports(heard) and f"pi: {defaulted}." in _reports(heard), _reports(heard)
    played = len(swapped.calls)
    where = paths.home(REPO)
    overrides.set(where, "vm_ssh_public_keys", [_key(B, "listed")], None, overrides.read(where, None).fleet.digest)
    (home / ".ssh").mkdir(mode=0o700, exist_ok=True)
    (home / ".ssh" / "id_ecdsa").write_text("")
    (home / ".ssh" / "id_ecdsa.pub").write_text(_key(C, "this computer's") + "\n")
    for seed, why in ((B, "is in vm_ssh_public_keys"), (C, "this computer's ssh offers")):
        [refused] = _configured(("pi",), plan(seed), pi_job)
        assert refused.outcome == "failed" and why in _ends(heard)[-1][1], _ends(heard)
    assert (first.read_bytes(), second.read_bytes()) == (b"".join(FIRST[3:]), _without(SECOND, 2))
    assert len(swapped.calls) == played


def test_a_stopped_vm_with_remove_key_runs_its_start_and_its_key_both_drawn_as_run(
    made_fleet, fleet_job, fleet_heard, swapped, tmp_path, monkeypatch
) -> None:
    # Card C60: a plan that starts a stopped VM and takes a key off it declares both steps, and runs both as before:
    # neither passed over, every event taken by the model of what the run declares.
    from harness import _pve
    from test_aw_configure import _configured, _provisioned
    from test_aw_keylines import _sshd

    from claude_vm.runs import model

    [(vmid, delta)] = _provisioned(made_fleet, "delta").values()
    swapped.machines[delta.identity] = delta
    swapped.found = desired.Found({"common": {"paths": {}}}, ())
    _stood(monkeypatch, _sshd(tmp_path, "authorizedkeysfile .ssh/authorized_keys .ssh/authorized_keys2")[0])
    first, second = _owner_s(delta.home)
    _pve(made_fleet.base, "POST", f"nodes/pve/qemu/{vmid}/status/stop")
    plan = configure.Plan.read(None, True, _fingerprint(A))
    [done] = _configured(("delta",), plan, fleet_job)
    assert done.outcome == "succeeded" and made_fleet.status(vmid) == "running", done
    assert (first.read_bytes(), second.read_bytes()) == (_without(FIRST, 1, 2), _without(SECOND, 0))
    run = model.Run(configure.declared(plan), 0.0)
    for event in fleet_heard:
        run.feed(event, 1.0)
    for key in ("start", "key"):
        assert run.state(configure.STAGE, key) == "done" and not run.progress(configure.STAGE, key).passed, key
    staged = [event for event in fleet_heard if event.kind == "step" and event.data.get("stage")]
    begun = [event.text for event in staged if "outcome" not in event.data]
    assert begun[:3] == ["start", "reach", "key"], begun


def test_a_listed_machine_s_key_is_taken_from_the_files_its_read_listed_and_a_line_that_stays_fails_it(
    made_fleet, pi_job, swapped, tmp_path, monkeypatch
) -> None:
    """Review 497 on F30's stand-in machine, listed, its sshd -T a stand-in that answers once and fails after: the key
    taken out of the very files holding read, a third file sshd names among them, and its AuthorizedKeysCommand said
    (H1, L6); a file that cannot be read fails the machine with nothing changed (M2: holding's Failed); and a file
    left holding a line fails it, said, after what was taken; each failure's end names its line to run again, keeping
    --remove-key (M2; review 502's M1: KEY_UNREAD, KEY_STAYED)."""
    from test_aw_adopt import _fleet_id, _listed
    from test_aw_configure import _configured, _ends, _reports

    from claude_vm.engine import adoption
    from claude_vm.guest import marker

    heard: list[jobs.Event] = []
    pi_job.listen(heard.append)
    pi = _listed(made_fleet, "pi")["pi"]
    swapped.machines[runner.listed_identity("pi")] = pi
    said, asked = tmp_path / "sshd-said", tmp_path / "sshd-asked"
    sshd = tmp_path / "sshd"
    sshd.write_text(
        f"#!/bin/sh\necho asked >> '{asked}'\n[ \"$(wc -l < '{asked}')\" -gt 1 ] && exit 1\nprintf 'port 22\\n'\n"
        f"cat '{said}'\n"
    )
    sshd.chmod(0o755)
    _stood(monkeypatch, sshd)
    configuring: list[configure.Configuring] = []
    real = configure.Configuring._remove_key

    async def remove_key(self, *given, **named):
        configuring.append(self)
        return await real(self, *given, **named)

    monkeypatch.setattr(configure.Configuring, "_remove_key", remove_key)
    first, second = _owner_s(pi.home, FIRST[3:])
    third = pi.home / ".ssh" / "third"
    third.write_bytes(_key(E, "in the third alone").encode() + b"\n" + FIRST[3])
    third.chmod(0o600)
    decided = adoption.Decided(record.first(_fleet_id()), {"pi": marker.Absent()}, {"pi": adoption.Asked.ADOPT})

    def run(seed: int, files: str) -> configure.Configured:
        said.write_text(f"authorizedkeysfile {files}\n")
        asked.unlink(missing_ok=True)
        options = {"names": ["pi"], "only": "configure", "remove_key": _fingerprint(seed)}
        plan = configure.Plan.read(None, False, _fingerprint(seed))
        plan = dataclasses.replace(plan, decided=decided, asked=options)
        [done] = _configured(("pi",), plan, pi_job)
        assert asked.read_text() == "asked\n", "sshd -T was asked more than once"
        return done

    said_command = "authorizedkeyscommand /usr/local/bin/keys-of %u"
    done = run(E, f".ssh/authorized_keys .ssh/authorized_keys2 .ssh/third\n{said_command}")
    assert done.outcome == "succeeded", _reports(heard)
    assert (first.read_bytes(), second.read_bytes(), third.read_bytes()) == (
        b"".join(FIRST[3:]),
        b"".join(SECOND),
        FIRST[3],
    )
    alone = f"pi: the key {_fingerprint(E)} was taken off its account (1 line of ~/.ssh/third)."
    assert alone in _reports(heard) and f"pi: {keylines.COMMAND.format(name='pi')}." in _reports(heard), _reports(heard)
    assert "remove_key" not in configuring[-1].line().values
    defaults = ".ssh/authorized_keys .ssh/authorized_keys2"
    first.write_bytes(b"".join(FIRST[3:]) + b"\n" + _key(D, "in the first too").encode() + b"\n")
    before = first.read_bytes()
    second.unlink()
    os.mkfifo(second)
    done = run(D, defaults)
    assert done.outcome == "failed" and first.read_bytes() == before, _ends(heard)
    assert "authorized_keys2 (fifo) on pi could not be read" in _ends(heard)[-1][1], _ends(heard)
    assert f"--only configure --remove-key {_fingerprint(D)} tries it again" in _ends(heard)[-1][1], _ends(heard)
    second.unlink()
    _owner_s(pi.home, FIRST[3:])
    first.write_bytes(before)
    os.link(second, tmp_path / "second-name")
    done = run(D, defaults)
    assert done.outcome == "failed", _ends(heard)
    assert (first.read_bytes(), second.read_bytes()) == (b"".join(FIRST[3:]) + b"\n", b"".join(SECOND)), _ends(heard)
    left = f"the key {_fingerprint(D)} was not taken out of every file sshd reads: .ssh/authorized_keys2 on pi"
    assert left in _ends(heard)[-1][1] and "(hard-links)" in _ends(heard)[-1][1], _ends(heard)
    assert f"--only configure --remove-key {_fingerprint(D)} tries it again" in _ends(heard)[-1][1], _ends(heard)


@pytest.fixture
def job(home: Path) -> Iterator[jobs.Job]:
    """A job of this process's own with its run's directory; both gone after."""
    made = jobs.create(
        paths.jobs_dir(paths.home(REPO)), "deploy", "deploy alpha", "pve", ["alpha"], {"kind": "terminal"}, True
    )
    rundir.make(made)
    yield made
    rundir.remove(made)
    jobs.drop(made)


def test_holding_refuses_a_key_listed_or_one_ssh_offers_before_the_machine_is_read(job, tmp_path, engine_guard) -> None:
    """3.0's refusals, moved onto keylines.holding (review 497, L1): a key vm_ssh_public_keys lists, and one this
    computer's ssh offers by the run's environment or by what ssh -G says (an agent vm_ssh_options names, one that
    answers with a failure, an identity file the person's ~/.ssh/config names, ssh's $NAME agent, a PKCS#11 provider),
    each refused before anything reads the machine."""
    root = tmp_path / "machines"
    alpha = machine(root, "alpha")
    file_key(alpha)
    engine_guard.first_on_path(ssh_stand_in(root, [alpha]))

    def holding(fingerprint: str, env: dict[str, str] | None = None, listed=(), **over) -> keylines.Holding:
        base = {name: value for name, value in os.environ.items() if name != "SSH_AUTH_SOCK"}
        call = keylines.holding(
            job, target(alpha, **over), fingerprint, name="alpha", env={**base, **(env or {})}, listed=listed
        )
        return asyncio.run(call)

    offers = "this computer's ssh offers"
    with pytest.raises(keys.Refused, match="is in vm_ssh_public_keys"):
        holding(_fingerprint(A), listed=[_key(A, "listed")])
    with pytest.raises(ValueError, match="ssh-keygen -l prints"):
        holding("SHA256:nope")
    with _agent(_blob(A)) as agent, pytest.raises(keys.Refused, match=offers):
        holding(_fingerprint(A), {"SSH_AUTH_SOCK": agent})
    identity = tmp_path / "id_work"
    identity.write_text("")
    identity.with_name("id_work.pub").write_text(_key(A, "work") + "\n")
    with pytest.raises(keys.Refused, match=offers):
        holding(_fingerprint(A), identity_file=identity)
    with _agent(_blob(A)) as agent, pytest.raises(keys.Refused, match=offers):
        holding(_fingerprint(A), given=(("IdentityAgent", agent),))
    with _agent(answer=FAILURE) as agent, pytest.raises(keys.Refused, match="which answered with a failure"):
        holding(_fingerprint(A), given=(("IdentityAgent", agent),))
    configured = tmp_path / "configured" / "id_configured"
    configured.parent.mkdir()
    configured.write_text("")
    configured.with_name("id_configured.pub").write_text(_key(A, "configured") + "\n")
    config = Path(os.environ["HOME"]) / ".ssh" / "config"
    config.parent.mkdir(exist_ok=True)
    config.write_text(f"Host *\n  IdentityFile {configured}\n")
    try:
        with pytest.raises(keys.Refused, match=offers):
            holding(_fingerprint(A))
        with _agent(_blob(A)) as agent:
            config.write_text("Host *\n  IdentityAgent $AW_TEST_AGENT\n")
            with pytest.raises(keys.Refused, match=offers):
                holding(_fingerprint(A), {"AW_TEST_AGENT": agent})
            config.unlink()
            with pytest.raises(keys.Refused, match=offers):
                holding(_fingerprint(A), {"AW_TEST_AGENT": agent}, given=(("IdentityAgent", "$AW_TEST_AGENT"),))
        config.write_text("Host *\n  PKCS11Provider /nonexistent/p11.so\n")
        with pytest.raises(keys.Refused, match="PKCS#11 provider /nonexistent/p11.so"):
            holding(_fingerprint(A))
    finally:
        config.unlink(missing_ok=True)
    assert [call for call in alpha.calls() if call["outcome"] == "ran"] == []


@pytest.fixture
def made_fleet(home, tmp_path):
    from pki import proxmox_pki
    from test_aw_create import _making

    # aw init per test, no worker_fleet (card A49): one test makes a fleet here; a worker's template is an init too
    yield from _making(home, tmp_path, proxmox_pki(tmp_path / "pki", key_usage=True), True, None)


@pytest.fixture
def fleet_job(made_fleet):
    job = jobs.create(
        paths.jobs_dir(paths.home(REPO)), "deploy", "deploy delta", "pve", ["delta"], {"kind": "terminal"}, True
    )
    rundir.make(job)
    yield job
    rundir.remove(job)
    jobs.drop(job)


@pytest.fixture
def pi_job(made_fleet):
    job = jobs.create(
        paths.jobs_dir(paths.home(REPO)), "deploy", "deploy pi", fleet.LISTED, ["pi"], {"kind": "terminal"}, True
    )
    rundir.make(job)
    yield job
    rundir.remove(job)
    jobs.drop(job)


@pytest.fixture
def fleet_heard(fleet_job) -> list[jobs.Event]:
    found: list[jobs.Event] = []
    fleet_job.listen(found.append)
    return found


@pytest.fixture
def swapped(monkeypatch, tmp_path, made_fleet, engine_guard):
    from aw_machine import SSH_FOLDER
    from test_aw_configure import Swapped

    engine_guard.first_on_path(made_fleet.root / SSH_FOLDER)
    return Swapped(monkeypatch, tmp_path / "play", True)
