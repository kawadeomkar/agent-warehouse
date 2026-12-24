"""The read job's key on a machine, lib/claude_vm/guest/reader.py, and the held probe it runs, guest/helper/held.py
(card L14, X23b; docs/architecture/engine/10-guest.md §16.10).

On an adopted machine the key's line is the gate: it reads a script framed by its length within a bound and a limit,
refuses a command after the host, a terminal and any script but the one it pins, and runs only the release's pinned
probe, whose words are the line's and whose input comes after it. That probe holds its input: only booleans, a timeout,
public keys and apt's answer, every path fixed (X23b's A28: a probe that takes its paths from its input reads whatever
its account reads). On a VM the line runs the installed helper's held probe through `sudo -n` by a rule of plain words,
its shell refusing a command after the host. Status sends either what its line takes alone, with no command, and says a
gate that pins another release's probe as one line naming the deploy that rewrites it.
"""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import os
import pty
import pwd
import shlex
import signal
import struct
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

from claude_vm.cli import status_inputs
from claude_vm.editors.registry import editor_servers
from claude_vm.guest import bundle, reader
from claude_vm.guest import keys as guest_keys
from claude_vm.guest.helper import keylines_read
from claude_vm.guest.layer2 import remote_control
from claude_vm.status import found, model, reach

HELD = Path(bundle.HELPER) / "held.py"
PUBLIC = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGZha2UtcmVhZGVyLWtleS1mb3ItdGhlLXRlc3Rz aw-reader"
WITNESS = b"import json, sys\nprint(json.dumps({'words': sys.argv[1:], 'rest': sys.stdin.read()}))\n"
OTHER = b"print('ran')\n"
FOLDER = "/home/alice/projects"


def _held() -> ModuleType:
    spec = importlib.util.spec_from_file_location("held_under_test", HELD)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _gate(sent: bytes, *, pins: list[str], env: dict[str, str] | None = None, seconds: int = reader.SECONDS):
    argv = [sys.executable, "-I", "-B", "-c", reader.code(pins, seconds), "alice", FOLDER]
    given = {key: value for key, value in os.environ.items() if key != "SSH_ORIGINAL_COMMAND"}
    return subprocess.run(argv, input=sent, capture_output=True, env={**given, **(env or {})}, timeout=30)


def _framed(script: bytes, rest: bytes = b"") -> bytes:
    return f"{len(script)}\n".encode() + script + rest


def _line(kind: str, named: bytes) -> str:
    blob = struct.pack(">I", len(named)) + named + bytes(range(32))
    return f"{kind} {base64.b64encode(blob).decode()}"


# ------------------------------------------------------------------------------------------- the held probe ----


def test_the_held_probe_s_fixed_table_is_status_s_own() -> None:
    held = _held()
    assert list(held.EDITORS) == editor_servers(status_inputs.EDITORS)
    assert held.GH_MARKER == status_inputs.GH_MARKER and held.TAILSCALE_DIR == status_inputs.TAILSCALE_DIR
    assert held.FOREIGN == status_inputs.TAILSCALE_FOREIGN
    assert (held.LIMIT, held.ROOT) == (status_inputs.ASKED_LIMIT, status_inputs.SYSTEM_ROOT)
    assert held.UNIT == remote_control.OPTIONS[remote_control.SERVICE]
    assert held.TAKEN == frozenset(reader.TAKEN)
    assert held.UUID.pattern == keylines_read.UUID
    assert (held.KEY_TYPE, held.KEY_DATA) == (guest_keys._TYPE, guest_keys._DATA)
    # The whole run's bound is past the probe's longest read, apt's upgrades at four times the longest timeout.
    assert held.RUN_MOST > held.TIMEOUT[1] * 4 + 1
    assert (held.ACCOUNT.pattern, held.FOLDER.pattern) == (reader.WORD.pattern, reader.FOLDER.pattern)
    # One limit, X23b's, for the gate's read, the installed program's and the held probe's: 0 would set no alarm.
    assert 0 < bundle.INSTALLED_SECONDS == reader.SECONDS == held.SECONDS


READ_FLEET = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
REFUSALS = [
    ({"user": "root"}, ["alice", FOLDER], "it takes no user"),
    ({"tailscale": {"joined": "/etc/shadow"}}, ["alice", FOLDER], "it takes no tailscale"),
    ({"work": {"dir": "/root"}, "system": {}}, ["alice", FOLDER], "it takes no system, work"),
    ({"timeout": 21}, ["alice", FOLDER], "timeout is 1 to 20 seconds"),
    ({"timeout": True}, ["alice", FOLDER], "timeout is 1 to 20 seconds"),
    ({"npm": "yes"}, ["alice", FOLDER], "npm is true or false"),
    ({"listed": ["/etc/ssh/ssh_host_ed25519_key"]}, ["alice", FOLDER], "a listed key is no public key\\Z"),
    ({"listed": ["foo-bar AAAAC3Nz"]}, ["alice", FOLDER], "a listed key is no public key: foo-bar"),
    ({"listed": "ssh-ed25519 AAAAC3Nz"}, ["alice", FOLDER], "listed is at most 64 public keys"),
    ({"unit": "-help"}, ["alice", FOLDER], "unit is a systemd unit's name"),
    ({"unit": "claude\n"}, ["alice", FOLDER], "unit is a systemd unit's name"),
    ({"listed": [PUBLIC.rsplit(" ", 1)[0]] * 65}, ["alice", FOLDER], "listed is at most 64 public keys"),
    ({"known": {"key": "x", "upgrades": 1, "security": 0}}, ["alice", FOLDER], "known is apt's key"),
    ({"known": {"key": "0" * 64, "upgrades": -1, "security": 0}}, ["alice", FOLDER], "upgrades is a count"),
    ({}, ["root", "/root"], "its words are an account and a projects folder"),
    ({}, ["alice", "/home/alice/../../etc"], "its words are an account and a projects folder"),
    ({}, ["alice"], "its words are an account and a projects folder"),
    ({}, ["alice", FOLDER, "more"], "its words are an account and a projects folder"),
    ([], ["alice", FOLDER], "its input is a JSON object"),
    ({"read": {"fleet": READ_FLEET, "controllers": []}}, ["alice", FOLDER], "read is the fleet's ID, its controllers'"),
    ({"read": {"fleet": "x", "controllers": [], "keys": []}}, ["alice", FOLDER], "read is the fleet's ID"),
    ({"read": {"fleet": READ_FLEET, "controllers": ["../x"], "keys": []}}, ["alice", FOLDER], "read is the fleet's ID"),
    ({"read": {"fleet": READ_FLEET, "controllers": [READ_FLEET] * 65, "keys": []}}, ["alice", FOLDER], "read is the"),
    ({"read": {"fleet": READ_FLEET, "controllers": [], "keys": ["x"]}}, ["alice", FOLDER], "a read key is no public"),
    ({"controllers": ["/etc/ssh/ssh_host_ed25519_key"]}, ["alice", FOLDER], "a controllers key is no public key\\Z"),
    ({"controllers": [PUBLIC.rsplit(" ", 1)[0]] * 65}, ["alice", FOLDER], "controllers is at most 64 public keys"),
]
READ = {
    "fleet": "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b",
    "controllers": ["1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"],
    "keys": [PUBLIC.rsplit(" ", 1)[0]],
}


def test_the_held_probe_takes_its_nine_inputs_alone_and_makes_every_path_itself() -> None:
    held = _held()
    for given, words, said in REFUSALS:
        with pytest.raises(held.Refused, match=said.replace("'", ".")):
            held.hold(given, words)
    known = {"key": "a" * 64, "upgrades": 3, "security": 1}
    listed = [PUBLIC.rsplit(" ", 1)[0]]
    asked = held.hold({"upgrades": False, "timeout": 7, "npm": True, "wanted": True, "listed": listed, "known": known},
                      ["alice", FOLDER])  # fmt: skip
    assert set(asked) == {"user", "limit", "system", "claude", "github", "work", "keys", "tailscale"}
    assert (asked["user"], asked["work"], asked["keys"]) == ("alice", {"dir": FOLDER}, {"listed": listed})
    assert asked["system"] == {"root": "/", "upgrades": False, "timeout": 7, "editors": list(held.EDITORS),
                               "known": known}  # fmt: skip
    assert asked["claude"] == {"unit": held.UNIT, "npm": True} and asked["tailscale"]["wanted"] is True
    # What status asks of a VM, cut to the held probe's inputs, is taken whole: every key type status lists, and
    # Remote Control's unit by the name the settings give.
    every = status_inputs._keys([_line("rsa-sha2-512", b"ssh-rsa"), _line("ssh-dss", b"ssh-dss"), PUBLIC])
    assert len(every) == 3
    status_asked = {
        "system": {"upgrades": True, "timeout": 5, "known": {}},
        "claude": {"unit": "my-remote.control"},
        "keys": {"listed": every},
        "tailscale": {"wanted": False, "joined": "/var/lib/agent-warehouse/tailscale-joined"},
    }
    taken = held.hold(reader.held(status_asked), ["alice", FOLDER])
    assert taken["keys"] == {"listed": every} and taken["claude"] == {"unit": "my-remote.control"}
    # The read job's keys and IDs (card L84), and the controllers' keys (J13a), which status names no line of, come
    # through whole: at the controller's read, its own fleet key's line is never named (review 727's H2).
    keys = {"listed": every, "controllers": every[:1], "read": READ}
    assert held.hold(reader.held({**status_asked, "keys": keys}), ["alice", FOLDER])["keys"] == keys
    # The keys are read where status asks them alone (its access section), as every other read of them (card L84).
    unasked = {key: value for key, value in status_asked.items() if key != "keys"}
    assert "listed" not in reader.held(unasked) and "keys" not in held.hold(reader.held(unasked), ["alice", FOLDER])


# ----------------------------------------------------------------------------------------------- the gate ----


@pytest.mark.parametrize(
    ("sent", "env", "said"),
    [
        # A script the line does not pin: nothing of it runs.
        (_framed(OTHER), None, reader.NOT_PINNED),
        # A command after the host (ssh's SSH_ORIGINAL_COMMAND), whatever comes on standard input.
        (_framed(WITNESS), {"SSH_ORIGINAL_COMMAND": "cat /etc/shadow"}, reader.AFTER_HOST),
        # No length line: the gate reads at most 11 bytes and stops.
        (b"x" * 64, None, "no length line"),
        # A length past the bound: nothing more is read.
        (f"{reader.BOUND + 1}\n".encode(), None, "the script is larger than the bound"),
        # Standard input that ends before the script did.
        (f"{len(WITNESS)}\n".encode() + WITNESS[:-4], None, "standard input ended before the script did"),
    ],
)
def test_the_gate_refuses_with_nothing_run(sent: bytes, env: dict[str, str] | None, said: str) -> None:
    ran = _gate(sent, pins=[hashlib.sha256(WITNESS).hexdigest()], env=env)
    assert ran.returncode == reader.REFUSED and ran.stdout == b""
    assert ran.stderr.decode() == f"{reader.PREFIX}{said}\n" and reader.unpinned(ran.stderr) == (
        said == "not the pinned script"
    )


def test_the_gate_refuses_a_terminal_on_its_standard_input() -> None:
    main, other = pty.openpty()
    try:
        argv = [sys.executable, "-I", "-B", "-c", reader.code([hashlib.sha256(WITNESS).hexdigest()]), "alice", FOLDER]
        ran = subprocess.run(argv, stdin=other, capture_output=True, timeout=30)
    finally:
        os.close(main)
        os.close(other)
    assert (ran.returncode, ran.stdout) == (reader.REFUSED, b"")
    assert ran.stderr.decode() == f"{reader.PREFIX}standard input is a terminal\n"


def test_the_gate_runs_a_pinned_script_its_words_the_line_s_and_its_input_after_it_and_holds_no_wait() -> None:
    pins = [hashlib.sha256(WITNESS).hexdigest(), "0" * 64]
    ran = _gate(_framed(WITNESS, b'{"timeout": 5}'), pins=pins)
    assert ran.returncode == 0, ran.stderr
    assert json.loads(ran.stdout) == {"words": ["alice", FOLDER], "rest": '{"timeout": 5}'}
    # Held open with nothing sent, it ends at its limit (here 1 s, the seam of reader.SECONDS).
    held_open = subprocess.Popen(
        [sys.executable, "-I", "-B", "-c", reader.code(pins, 1), "alice", FOLDER],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )  # fmt: skip
    try:
        assert held_open.wait(10) < 0
    finally:
        held_open.kill()
        held_open.communicate()


def test_the_pinned_probe_runs_through_the_gate_and_holds_its_input(tmp_path: Path) -> None:
    script = bundle.pinned().encode()
    assert hashlib.sha256(script).hexdigest() == bundle.pinned_digest()
    account = pwd.getpwuid(os.getuid()).pw_name
    argv = [sys.executable, "-I", "-B", "-c", reader.code([bundle.pinned_digest()]), account, str(tmp_path)]
    refused = subprocess.run(argv, input=_framed(script, b'{"user": "root"}'), capture_output=True, timeout=30)
    assert refused.returncode == 2 and refused.stdout == b""
    assert refused.stderr.decode() == "helper: probe: refused: it takes no user\n"
    past = subprocess.run(argv, input=_framed(script, b" " * (1 << 20) + b"{}"), capture_output=True, timeout=30)
    assert (past.returncode, past.stdout) == (2, b"")
    assert past.stderr.decode() == "helper: probe: refused: its input is larger than the bound\n"
    sent = reader.sent({"upgrades": False, "timeout": 1}, gate=True).encode()
    assert sent == _framed(script, b'{"upgrades":false,"timeout":1}')
    # No program on its PATH and a home of its own: the probe finds nothing of this computer's to read.
    (tmp_path / "bin").mkdir()
    alone = {"PATH": str(tmp_path / "bin"), "HOME": str(tmp_path), "LANG": "C.UTF-8"}
    ran = subprocess.run(argv, input=sent, capture_output=True, env=alone, timeout=60)
    lines = [json.loads(line) for line in ran.stdout.splitlines()]
    assert ran.returncode == 0 and lines[0] == {"started": True} and set(lines[-1]) == {"user", "root"}, ran.stderr


def test_the_held_probe_s_read_and_its_run_each_end_at_their_limit(tmp_path: Path) -> None:
    """Through the gate, the pinned probe's input held open ends at its limit (1 s here, pinned's seam), and a probe
    that overruns ends at RUN_MOST's (1 s here, main's seam), each by its alarm."""
    script = bundle.pinned(seconds=1).encode()
    argv = [sys.executable, "-I", "-B", "-c", reader.code([hashlib.sha256(script).hexdigest()]), "alice", FOLDER]
    held_open = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    code = (
        "import importlib.util, sys, time, types\n"
        f"spec = importlib.util.spec_from_file_location('held', {str(HELD)!r})\n"
        "held = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(held)\n"
        "sys.modules[held.PROBE] = types.SimpleNamespace(main=lambda asked: time.sleep(30))\n"
        f"sys.exit(held.main(['alice', {FOLDER!r}], {{}}, 1))\n"
    )
    overrun = subprocess.Popen([sys.executable, "-I", "-B", "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        assert held_open.stdin is not None
        held_open.stdin.write(_framed(script))
        held_open.stdin.flush()
        assert (held_open.wait(10), overrun.wait(10)) == (-signal.SIGALRM, -signal.SIGALRM)
    finally:
        for process in (held_open, overrun):
            process.kill()
            process.communicate()


# ----------------------------------------------------------------------------------------------- the lines ----


def _option(line: str) -> str:
    assert line.startswith('restrict,command="') and line.endswith(f'" {PUBLIC}')
    return line[len('restrict,command="') : -len(f'" {PUBLIC}')].replace('\\"', '"')


def test_an_adopted_machine_s_line_is_the_gate_with_its_words_and_a_vm_s_the_held_probe_through_sudo() -> None:
    adopted = _option(reader.adopted_line(PUBLIC, "alice", FOLDER))
    assert shlex.split(adopted) == ["exec", *reader.argv("alice", FOLDER, [bundle.pinned_digest()])]
    both = _option(reader.adopted_line(PUBLIC, "alice", FOLDER, ["b" * 64, "a" * 64]))
    assert '["aaaa' in both and '"bbbb' in both
    vm = _option(reader.vm_line(PUBLIC, "alice", FOLDER))
    assert vm.startswith(reader.SHELL_CHECK)
    assert shlex.split(vm.removeprefix(reader.SHELL_CHECK)) == [
        "exec",
        reader.SUDO,
        "-n",
        *reader.installed_run("alice", FOLDER),
    ]
    assert reader.installed_run("alice", FOLDER) == [
        bundle.PYTHON,
        "-I",
        "-B",
        bundle.INSTALLED,
        "probe",
        "alice",
        FOLDER,
    ]
    rule = reader.sudoers("alice", FOLDER)
    assert rule == f"aw-reader ALL=(root) NOPASSWD: {' '.join(reader.installed_run('alice', FOLDER))}\n"
    assert not set(rule.split(": ", 1)[1].strip()) & set('\\,:="()!*?[]#')
    for refused in (("root", FOLDER), ("alice", "relative"), ("alice", "/a/../b"), ("Al ice", FOLDER)):
        with pytest.raises(ValueError):
            reader.vm_line(PUBLIC, *refused)
    with pytest.raises(ValueError):
        reader.adopted_line(PUBLIC + "\nssh-ed25519 AAAA other", "alice", FOLDER)
    # The comment after the key, one plain word: the product's, naming the fleet and the controller (card L84).
    named = "agent-warehouse:fleet=f:controller=c"
    bare = " ".join(PUBLIC.split()[:2])
    assert reader.adopted_line(PUBLIC, "alice", FOLDER, comment=named).endswith(f'{FOLDER}" {bare} {named}')
    for comment in ("two words", 'a"quote', "x" * 201):
        with pytest.raises(ValueError):
            reader.adopted_line(PUBLIC, "alice", FOLDER, comment=comment)
    with pytest.raises(ValueError):
        reader.code(["not-a-digest"])
    # The line's shell refuses a command after the host before anything runs.
    ran = subprocess.run(["/bin/sh", "-c", vm], env={"SSH_ORIGINAL_COMMAND": "id"}, capture_output=True, timeout=10)
    assert (ran.returncode, ran.stderr.decode()) == (reader.REFUSED, f"{reader.PREFIX}{reader.AFTER_HOST}\n")


# ---------------------------------------------------------------------------------------------- status's read ----


def test_status_sends_a_reader_s_line_what_it_takes_with_no_command_and_says_an_unpinned_gate_in_one_line(
    monkeypatch,
) -> None:
    sent: list[tuple[list[str], str]] = []
    answers = [
        {"started": False, "final": None, "early": None, "silent": False, "rc": 3, "cut": False,
         "errors": f"{reader.PREFIX}{reader.NOT_PINNED}"},
        {"started": True, "final": {"user": {}, "root": {}}, "early": None, "silent": False, "rc": 0, "cut": False,
         "errors": ""},
    ]  # fmt: skip

    def attempt(argv, stdin, early):
        sent.append((argv, stdin))
        return answers[len(sent) - 1]

    monkeypatch.setattr(reach, "_attempt", attempt)
    how = {
        "host": "203.0.113.7",
        "ssh_executable": "ssh",
        "ssh_args": "-F none",
        "control_dir": "/tmp/cp",
        "control_name": "x",
        "user": "alice",
        "python": "/usr/bin/python3",
        "become": False,
        "reader": "gate",
    }
    asked = {"system": {"upgrades": True, "timeout": 5, "known": {}}, "keys": {"listed": []}}
    read = reach.read(how, asked, lambda _: None, lambda: pytest.fail("a reader is never asked a password"))
    assert read == {"unreachable": True, "msg": f"{reader.PREFIX}{reader.NOT_PINNED}"}
    installed = reach.read({**how, "reader": "installed"}, asked, lambda _: None, lambda: "")
    assert installed == {"user": {}, "root": {}}
    for argv, _ in sent:
        assert argv[-3:] == ["-T", "--", "203.0.113.7"] and "/usr/bin/python3" not in " ".join(argv)
    taken = {"upgrades": True, "timeout": 5, "npm": False, "wanted": False, "listed": []}
    assert sent[0][1] == reader.sent(taken, gate=True) and sent[1][1] == bundle.entry([], taken)
    ssh = found.ssh_found(read, {}, "pi", "", ("vms",), False)
    assert ssh["refusal"] == "unpinned"
    vm = {"name": "pi", "address": "203.0.113.7", "kind": "machine"}
    text, command = model._ssh_refusal(vm, ssh, {})
    assert text == "not read: the read job's key on pi pins another release's probe" and command == "aw deploy pi"
    assert model.UNPINNED == f"{reader.PREFIX}{reader.NOT_PINNED}"
