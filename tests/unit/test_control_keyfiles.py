"""The key files the service keeps for sshd, lib/claude_vm/control/service/keyfiles.py (docs/architecture/engine.md
§16.11).

sshd looks nothing up at a login: the bridge's account reads a file with one line for each device not revoked, its key
forced to the bridge with the device's name and nothing else allowed, and the jump's a file with one line for each
editor device, a forward to port 22 of each machine and no session. sshd takes the first line whose key matches, so an
editor's machines are all on its one line, and an editor with no machine has none: a line with no permitopen would
forward anywhere. Every name, key and address is held to its form before a line is made, a part outside it refusing the
whole and sending nothing; the check holds a line to its one form, which the updater runs again before it writes. A
revoked device's next login fails when its file is rewritten, not at a live look-up: the weaker of the owner's B's two
points for item 13. At the service's start the files that differ from the device table are found and sent again.
"""

from __future__ import annotations

import base64
import contextlib
import json
import sqlite3
import struct
import subprocess
import sys
from collections.abc import AsyncIterator, Sequence
from pathlib import Path

import pytest
from harness import REPO

from claude_vm.control.service import admission, api, keyfiles, store
from claude_vm.control.service.keyfiles import Key

BRIDGE = "/etc/agent-warehouse/authorized_keys"
JUMP = "/etc/agent-warehouse/jump_authorized_keys"
KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAABAgMEBQYHCAkKCwwNDg8QERITFBUWFxgZGhscHR4f"


def _key(seed: int, kind: str = "ssh-ed25519", label: str | None = None, size: int = 32) -> str:
    named = (label or kind).encode()
    blob = struct.pack(">I", len(named)) + named + struct.pack(">I", size) + bytes([seed]) * size
    return f"{kind} {base64.b64encode(blob).decode()}"


def _uncanonical() -> str:
    """A key of 31 bytes, whose base64 ends with one = and a character of two bits it does not use, set here."""
    key = _key(6, size=31)
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
    return key[:-2] + alphabet[alphabet.index(key[-2]) | 1] + "="


EDITOR = _key(2)
AGENT = _key(3)
DEVICES = (Key("laptop1", "computer", KEY), Key("editor1", "editor", EDITOR), Key("agent1", "agent", AGENT))
LINES = {
    BRIDGE: (
        f'restrict,command="/usr/lib/agent-warehouse/bridge agent1" {AGENT}',
        f'restrict,command="/usr/lib/agent-warehouse/bridge editor1" {EDITOR}',
        f'restrict,command="/usr/lib/agent-warehouse/bridge laptop1" {KEY}',
    ),
    JUMP: (
        'restrict,port-forwarding,permitopen="192.0.2.3:22",permitopen="192.0.2.20:22",'
        f'command="/usr/sbin/nologin" {EDITOR}',
    ),
}


def test_a_device_s_line_in_its_exact_form_for_each_file() -> None:
    made = keyfiles.files(DEVICES, ["192.0.2.20", "192.0.2.3", "192.0.2.20"])
    assert dict(made) == LINES
    assert all(keyfiles.check(path, line) for path, lines in made.items() for line in lines)
    assert keyfiles.text(made[BRIDGE]) == "".join(f"{line}\n" for line in LINES[BRIDGE])
    assert dict(keyfiles.files(DEVICES, [])) == {BRIDGE: LINES[BRIDGE], JUMP: ()}
    with pytest.raises(keyfiles.Refused):
        keyfiles.jump_line(EDITOR, [])


def _put(devices: Sequence[tuple[str, str, str, int | None]], connection: sqlite3.Connection) -> None:
    for name, kind, key, revoked in devices:
        connection.execute(
            "INSERT INTO devices (name, kind, public_key, fingerprint, added_at, revoked_at) VALUES (?, ?, ?, ?, 0, ?)",
            (name, kind, key, f"SHA256:{name}", revoked),
        )


@contextlib.asynccontextmanager
async def _store(tmp_path: Path) -> AsyncIterator[store.Store]:
    rows = [(device.name, device.kind, device.public_key, None) for device in DEVICES]
    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        await opened.write(lambda connection: _put([*rows, ("gone1", "editor", _key(4), 10)], connection))
        yield opened


@pytest.mark.anyio
async def test_a_revoked_device_s_line_is_gone_at_the_rewrite(tmp_path: Path) -> None:
    sent: list[keyfiles.Files] = []

    async def send(files: keyfiles.Files) -> None:
        sent.append(files)

    writer = keyfiles.Keyfiles(send, lambda: ["192.0.2.3", "192.0.2.20"])
    async with _store(tmp_path) as opened:
        assert await admission.Admission(api.Api("3.1.0"), opened, {}, writer).revoke("editor1")
    assert dict(sent[0]) == {BRIDGE: (LINES[BRIDGE][0], LINES[BRIDGE][2]), JUMP: ()}
    assert len(sent) == 1


@pytest.mark.parametrize(
    ("device", "addresses"),
    [
        pytest.param(Key("Laptop1", "computer", KEY), ["192.0.2.3"], id="name-upper-case"),
        pytest.param(Key("l" * 41, "computer", KEY), ["192.0.2.3"], id="name-too-long"),
        pytest.param(Key("", "computer", KEY), ["192.0.2.3"], id="name-empty"),
        pytest.param(Key("laptop1\n", "computer", KEY), ["192.0.2.3"], id="name-newline"),
        pytest.param(Key('l" x', "computer", KEY), ["192.0.2.3"], id="name-quote"),
        pytest.param(Key("laptop1", "computer", f"{KEY} me@laptop"), ["192.0.2.3"], id="key-comment"),
        pytest.param(Key("laptop1", "computer", f"{KEY}\n"), ["192.0.2.3"], id="key-newline"),
        pytest.param(Key("laptop1", "computer", _key(5, "ssh-dss")), ["192.0.2.3"], id="key-type-unknown"),
        pytest.param(Key("laptop1", "computer", _key(5, "ssh-rsa", "ssh-ed25519")), [], id="key-type-not-its-blob"),
        pytest.param(Key("laptop1", "computer", _uncanonical()), [], id="key-not-canonical"),
        pytest.param(Key("laptop1", "computer", f"{KEY}="), [], id="key-padding-past-its-end"),
        pytest.param(Key("laptop1", "computer", "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5"), [], id="key-type-alone"),
        pytest.param(Key("laptop1", "computer", "ssh-ed25519 !!!!"), [], id="key-not-base64"),
        pytest.param(Key("editor1", "editor", EDITOR), ["192.0.2.010"], id="address-leading-zero"),
        pytest.param(Key("editor1", "editor", EDITOR), ["2001:db8::1"], id="address-ipv6"),
        pytest.param(Key("editor1", "editor", EDITOR), ["build.example.net"], id="address-name"),
        pytest.param(Key("editor1", "editor", EDITOR), ["192.0.2.3\n"], id="address-newline"),
        pytest.param(Key("laptop1", "computer", KEY), ["192.0.2.3:2222"], id="address-port"),
    ],
)
@pytest.mark.anyio
async def test_a_name_key_or_address_outside_its_form_is_refused_and_nothing_written(
    device: Key, addresses: list[str]
) -> None:
    sent: list[keyfiles.Files] = []

    async def send(files: keyfiles.Files) -> None:
        sent.append(files)

    taken = [Key("agent1", "agent", AGENT), Key("laptop1", "computer", _key(6, size=31))]
    await keyfiles.Keyfiles(send, lambda: ["192.0.2.3"])(taken)
    with pytest.raises(keyfiles.Refused):
        await keyfiles.Keyfiles(send, lambda: addresses)([Key("agent1", "agent", AGENT), device])
    assert len(sent) == 1


OPENS = 'permitopen="192.0.2.3:22",permitopen="192.0.2.20:22"'


@pytest.mark.parametrize(
    ("path", "line"),
    [
        pytest.param(BRIDGE, f'restrict,pty,command="/usr/lib/agent-warehouse/bridge laptop1" {KEY}', id="pty"),
        pytest.param(BRIDGE, f'command="/usr/lib/agent-warehouse/bridge laptop1" {KEY}', id="no-restrict"),
        pytest.param(BRIDGE, f'restrict,command="/usr/lib/agent-warehouse/bridge laptop1",pty {KEY}', id="after"),
        pytest.param(BRIDGE, f'restrict,command="/bin/sh laptop1" {KEY}', id="another-command"),
        pytest.param(BRIDGE, f'restrict,command="/usr/lib/agent-warehouse/bridge laptop1 x" {KEY}', id="two-words"),
        pytest.param(BRIDGE, f'restrict,command="/usr/lib/agent-warehouse/bridge Laptop1" {KEY}', id="device-form"),
        pytest.param(BRIDGE, f'restrict,command="/usr/lib/agent-warehouse/bridge laptop1" {KEY} me', id="comment"),
        pytest.param(BRIDGE, f'restrict,command="/usr/lib/agent-warehouse/bridge laptop1" {KEY}\n', id="newline"),
        pytest.param(BRIDGE, f'restrict,command="/usr/lib/agent-warehouse/bridge laptop1"  {KEY}', id="two-spaces"),
        pytest.param(BRIDGE, f"{KEY}", id="key-alone"),
        pytest.param(BRIDGE, "", id="empty"),
        pytest.param(BRIDGE, LINES[JUMP][0], id="jump-line-in-bridge-file"),
        pytest.param(JUMP, LINES[BRIDGE][0], id="bridge-line-in-jump-file"),
        pytest.param("/etc/agent-warehouse/other", LINES[BRIDGE][0], id="another-file"),
        pytest.param(JUMP, f'restrict,port-forwarding,command="/usr/sbin/nologin" {EDITOR}', id="no-permitopen"),
        pytest.param(JUMP, f'port-forwarding,{OPENS},command="/usr/sbin/nologin" {EDITOR}', id="no-restrict-jump"),
        pytest.param(
            JUMP,
            f'restrict,port-forwarding,permitopen="192.0.2.20:22",permitopen="192.0.2.3:22",'
            f'command="/usr/sbin/nologin" {EDITOR}',
            id="out-of-order",
        ),
        pytest.param(
            JUMP,
            f'restrict,port-forwarding,permitopen="192.0.2.3:22",permitopen="192.0.2.3:22",'
            f'command="/usr/sbin/nologin" {EDITOR}',
            id="address-twice",
        ),
        pytest.param(
            JUMP,
            f'restrict,port-forwarding,permitopen="192.0.2.3:2222",command="/usr/sbin/nologin" {EDITOR}',
            id="another-port",
        ),
        pytest.param(
            JUMP, f'restrict,port-forwarding,permitopen="192.0.2.3:22",command="/bin/sh" {EDITOR}', id="a-shell"
        ),
        pytest.param(
            JUMP, f'restrict,port-forwarding,permitopen="*:22",command="/usr/sbin/nologin" {EDITOR}', id="any-host"
        ),
        pytest.param(
            JUMP,
            f'restrict,port-forwarding,agent-forwarding,permitopen="192.0.2.3:22",command="/usr/sbin/nologin" {EDITOR}',
            id="agent-forwarding",
        ),
        pytest.param(
            JUMP,
            f'restrict,port-forwarding,permitopen="192.0.2.3:22",command="/usr/sbin/nologin" {EDITOR} me',
            id="jump-comment",
        ),
    ],
)
def test_a_line_of_any_other_form_is_refused_by_the_check(path: str, line: str) -> None:
    assert all(keyfiles.check(made, kept) for made, lines in LINES.items() for kept in lines)
    assert not keyfiles.check(path, line)


@pytest.mark.parametrize(
    ("present", "stale"),
    [
        pytest.param({BRIDGE: "same", JUMP: "same"}, (), id="both-as-the-table"),
        pytest.param({BRIDGE: "same", JUMP: ""}, (JUMP,), id="jump-empty"),
        pytest.param({JUMP: "same"}, (BRIDGE,), id="bridge-unreadable"),
        pytest.param({BRIDGE: "more", JUMP: "same"}, (BRIDGE,), id="a-line-more"),
    ],
)
@pytest.mark.anyio
async def test_a_file_that_differs_from_the_device_table_is_found_at_start(
    tmp_path: Path, present: dict[str, str], stale: tuple[str, ...]
) -> None:
    sent: list[keyfiles.Files] = []
    texts = {path: keyfiles.text(lines) for path, lines in LINES.items()}
    more = f"{LINES[BRIDGE][0]}\n"

    async def send(files: keyfiles.Files) -> None:
        sent.append(files)

    def read(path: str) -> str | None:
        found = present.get(path)
        return {"same": texts[path], "more": texts[path] + more}.get(found, found) if found is not None else None

    async with _store(tmp_path) as opened:
        writer = keyfiles.Keyfiles(send, lambda: ["192.0.2.20", "192.0.2.3"], read)
        assert await writer.start(opened) == stale
    assert [dict(files) for files in sent] == ([LINES] if stale else [])


LOAD = """
import importlib.util, json, sys
spec = importlib.util.spec_from_file_location("updater_keyfiles", sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
lines = json.loads(sys.argv[2])
print(json.dumps([[module.check(path, line) for line in kept] for path, kept in lines.items()]))
print(json.dumps(sorted(name for name in sys.modules if name.startswith("claude_vm"))))
"""


def test_the_updater_reads_the_check_by_its_path_with_no_package_but_names() -> None:
    """The updater runs as python3 -I -S, imports nothing of the package and reads this module by its path, as it reads
    names.py: the check works so, and nothing of the package is loaded but names.py."""
    lines = {**LINES, JUMP: (*LINES[JUMP], LINES[BRIDGE][0])}
    path = REPO / "lib/claude_vm/control/service/keyfiles.py"
    ran = subprocess.run(
        [sys.executable, "-I", "-S", "-c", LOAD, str(path), json.dumps(lines)],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    checked, loaded = (json.loads(line) for line in ran.stdout.splitlines())
    assert checked == [[True, True, True], [True, False]]
    assert loaded == ["claude_vm", "claude_vm.control", "claude_vm.control.names"]
