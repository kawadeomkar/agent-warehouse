"""The key files the service keeps for sshd, lib/claude_vm/control/service/keyfiles.py
(docs/architecture/engine/11-control.md §16.11).

sshd looks nothing up at a login: the bridge's account reads a file with one line for each device not revoked, its key
forced to the bridge with the device's name and nothing else allowed, and the jump's a file with one line for each
editor device, a forward to port 22 of each machine it holds, at the address known for it, and no session. sshd takes
the first line whose key matches, so an editor's machines are all on its one line, and an editor with no machine has
none: a line with no permitopen would forward anywhere. A name, key or address outside its form is left out of the
files and said, never the whole kept: an allow list fails closed by leaving a line out, so one bad row cannot keep a
revoked device's lines (review 362's H1). The files are made from the store at send time under one lock, so a later
rewrite never sends older files (review 352's L5). The check holds a line to its one form, which the updater runs again
before it writes. A revoked device's next login fails when its file is rewritten, not at a live look-up: the weaker of
the owner's B's two points for item 13. At the service's start the files that differ from the device table are found
and sent again.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import ipaddress
import json
import re
import shutil
import sqlite3
import string
import struct
import subprocess
import sys
from collections.abc import AsyncIterator, Callable, Iterable, Mapping, Sequence
from pathlib import Path

import pytest
from harness import REPO
from hypothesis import given
from hypothesis import strategies as st
from test_control_approvals import BY_COMPUTER

from claude_vm.control import names
from claude_vm.control.service import admission, api, keyfiles, store
from claude_vm.control.service.keyfiles import ADDRESS, KEY, NAME, Key, Left

BRIDGE = "/etc/agent-warehouse/authorized_keys"
JUMP = "/etc/agent-warehouse/jump_authorized_keys"
LAPTOP = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAABAgMEBQYHCAkKCwwNDg8QERITFBUWFxgZGhscHR4f"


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
SECOND = _key(8)
THIRD = _key(9)
PASTED = ("pasted1", "computer", f"{_key(7)} me@laptop", None)
DEVICES = (
    Key("laptop1", "computer", LAPTOP, ("epsilon",)),
    Key("editor1", "editor", EDITOR, ("alpha", "beta", "gamma")),
    Key("agent1", "agent", AGENT),
    Key("editor2", "editor", SECOND, ("delta",)),
    Key("editor3", "editor", THIRD),
)
MACHINES: Mapping[str, object] = {
    "alpha": "192.0.2.20",
    "beta": "192.0.2.3",
    "gamma": "192.0.2.20",
    "delta": "198.51.100.30",
    "epsilon": "192.0.2.9",
}
OUT_OF_FORM: Mapping[str, object] = {**MACHINES, "gamma": "2001:db8::1"}
SAID = [Left("editor1", ADDRESS, "2001:db8::1"), Left("pasted1", KEY, PASTED[2])]
LINES = {
    BRIDGE: (
        f'restrict,command="/usr/lib/agent-warehouse/bridge agent1" {AGENT}',
        f'restrict,command="/usr/lib/agent-warehouse/bridge editor1" {EDITOR}',
        f'restrict,command="/usr/lib/agent-warehouse/bridge editor2" {SECOND}',
        f'restrict,command="/usr/lib/agent-warehouse/bridge editor3" {THIRD}',
        f'restrict,command="/usr/lib/agent-warehouse/bridge laptop1" {LAPTOP}',
    ),
    JUMP: (
        'restrict,port-forwarding,permitopen="192.0.2.3:22",permitopen="192.0.2.20:22",'
        f'command="/usr/sbin/nologin" {EDITOR}',
        f'restrict,port-forwarding,permitopen="198.51.100.30:22",command="/usr/sbin/nologin" {SECOND}',
    ),
}


def _machines(name: str) -> object:
    return MACHINES.get(name)


def test_a_device_s_line_in_its_exact_form_for_each_file() -> None:
    """Each editor opens its own machines alone, at the addresses known for them; a computer's machines open nothing,
    an editor with none has no line, and none whose machines have no address known."""
    made = keyfiles.files(DEVICES, _machines)
    assert (dict(made.files), made.left) == (LINES, ())
    assert all(keyfiles.check(path, line) for path, lines in made.files.items() for line in lines)
    assert keyfiles.text(made.files[BRIDGE]) == "".join(f"{line}\n" for line in LINES[BRIDGE])
    unknown = keyfiles.files(DEVICES, lambda _: None)
    assert dict(unknown.files) == {BRIDGE: LINES[BRIDGE], JUMP: ()}
    held = [Left(device.name, ADDRESS, machine) for device in DEVICES[1::2] for machine in device.machines]
    assert unknown.left == tuple(held)
    with pytest.raises(keyfiles.Refused):
        keyfiles.jump_line(EDITOR, [])


def _put(
    devices: Iterable[tuple[str, str, str | None, int | None]],
    connection: sqlite3.Connection,
    held: Iterable[Key] = (),
) -> None:
    for name, kind, key, revoked in devices:
        fingerprint, node = (f"SHA256:{name}", None) if key is not None else (None, f"n{name}")
        connection.execute(
            "INSERT INTO devices (name, kind, public_key, fingerprint, node, added_at, revoked_at, enrolled_by) "
            f"VALUES (?, ?, ?, ?, ?, 0, ?, {BY_COMPUTER})",
            (name, kind, key, fingerprint, node, revoked),
        )
    for device in held:
        connection.executemany(
            "INSERT INTO editor_machines (device, machine) SELECT id, ? FROM devices WHERE name = ?",
            [(machine, device.name) for machine in device.machines],
        )


@contextlib.asynccontextmanager
async def _store(
    tmp_path: Path, more: Sequence[tuple[str, str, str | None, int | None]] = ()
) -> AsyncIterator[store.Store]:
    rows = [(device.name, device.kind, device.public_key, None) for device in DEVICES]
    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        gone = Key("gone1", "editor", _key(4), ("beta",))
        held = [*DEVICES, gone]
        await opened.write(lambda connection: _put([*rows, ("gone1", "editor", _key(4), 10), *more], connection, held))
        yield opened


def _writer(
    opened: store.Store,
    sent: list[dict[str, tuple[str, ...]]],
    said: list[Left],
    machines: Mapping[str, object] = MACHINES,
    read: Callable[[str], str | None] | None = None,
) -> keyfiles.Keyfiles:
    async def send(files: keyfiles.Files) -> None:
        sent.append(dict(files))

    async def left(part: Left) -> None:
        said.append(part)

    if read is None:
        return keyfiles.Keyfiles(opened, send, machines.get, left)
    return keyfiles.Keyfiles(opened, send, machines.get, left, read)


def _bridge(*gone: str) -> tuple[str, ...]:
    return tuple(line for line in LINES[BRIDGE] if not any(f' {name}" ' in line for name in gone))


@pytest.mark.anyio
async def test_a_revoked_device_and_one_with_no_key_have_no_lines_at_the_rewrite(tmp_path: Path) -> None:
    sent: list[dict[str, tuple[str, ...]]] = []
    said: list[Left] = []
    async with _store(tmp_path, [("phone1", "computer", None, None)]) as opened:
        assert await admission.Admission(api.Api("3.1.0"), opened, {}, _writer(opened, sent, said)).revoke("editor1")
    assert sent == [{BRIDGE: _bridge("editor1"), JUMP: (LINES[JUMP][1],)}]
    assert said == []


@pytest.mark.anyio
async def test_a_revoke_sends_both_files_without_its_device_while_another_row_is_out_of_form(tmp_path: Path) -> None:
    """Review 362's P2 and P2b: another device's key carries its comment, and an editor's machine has an IPv6
    address. Each revoke still sends both files without the revoked device, the jump's line included, the row and the
    address left out and said."""
    sent: list[dict[str, tuple[str, ...]]] = []
    said: list[Left] = []
    async with _store(tmp_path, [PASTED]) as opened:
        served = admission.Admission(api.Api("3.1.0"), opened, {}, _writer(opened, sent, said, OUT_OF_FORM))
        assert await served.revoke("laptop1")
        assert await served.revoke("editor2")
    assert sent == [
        {BRIDGE: _bridge("laptop1"), JUMP: LINES[JUMP]},
        {BRIDGE: _bridge("laptop1", "editor2"), JUMP: (LINES[JUMP][0],)},
    ]
    assert said == SAID * 2


UNREAD = KeyError("editor2")


def _raising(name: str) -> object:
    if name == "delta":
        raise UNREAD
    return _machines(name)


@pytest.mark.parametrize(
    ("machines", "given"),
    [
        pytest.param(_raising, UNREAD, id="raises"),
        pytest.param(lambda name: None if name == "delta" else _machines(name), "delta", id="unknown"),
        pytest.param(
            lambda name: ["198.51.100.30"] if name == "delta" else _machines(name), ["198.51.100.30"], id="a-list"
        ),
    ],
)
@pytest.mark.anyio
async def test_a_revoke_sends_both_files_without_its_device_while_an_editor_s_machines_cannot_be_read(
    tmp_path: Path, machines: keyfiles.Address, given: object
) -> None:
    """Review 365's M1: another editor's machine's address raises, is not known (its name said) or is no string. Its
    jump line is left out and said, as a bad address is, and the revoke still sends both files without the revoked
    device."""
    sent: list[dict[str, tuple[str, ...]]] = []
    said: list[Left] = []

    async def send(files: keyfiles.Files) -> None:
        sent.append(dict(files))

    async def left(part: Left) -> None:
        said.append(part)

    async with _store(tmp_path) as opened:
        served = admission.Admission(api.Api("3.1.0"), opened, {}, keyfiles.Keyfiles(opened, send, machines, left))
        assert await served.revoke("editor1")
    assert sent == [{BRIDGE: _bridge("editor1"), JUMP: ()}]
    assert said == [Left("editor2", ADDRESS, given)]


@pytest.mark.anyio
async def test_a_report_that_fails_never_keeps_the_old_files(tmp_path: Path) -> None:
    """Review 365's M2: the writer sends the files first and gives each part left out to its report after, so a report
    that raises (the audit row's write) still leaves both files sent without the revoked device."""
    sent: list[dict[str, tuple[str, ...]]] = []

    async def send(files: keyfiles.Files) -> None:
        sent.append(dict(files))

    async def left(part: Left) -> None:
        raise RuntimeError(part)

    async with _store(tmp_path, [PASTED]) as opened:
        writer = keyfiles.Keyfiles(opened, send, OUT_OF_FORM.get, left)
        with pytest.raises(RuntimeError):
            await admission.Admission(api.Api("3.1.0"), opened, {}, writer).revoke("laptop1")
    assert sent == [{BRIDGE: _bridge("laptop1"), JUMP: LINES[JUMP]}]


@pytest.mark.anyio
async def test_a_later_rewrite_never_sends_older_files(tmp_path: Path) -> None:
    """Review 352's L5 and review 362's P2c: the first revoke's send is held until the second revoke has marked its
    device. The files are made from the store under the writer's lock, so the files sent last hold neither device,
    where the first revoke's own snapshot, sent last, would put the second device back."""
    sent: list[dict[str, tuple[str, ...]]] = []
    entered, released = asyncio.Event(), asyncio.Event()

    async def send(files: keyfiles.Files) -> None:
        if not entered.is_set():
            entered.set()
            await released.wait()
        sent.append(dict(files))

    async def left(part: Left) -> None:
        raise AssertionError(part)

    def revoked(connection: sqlite3.Connection) -> object:
        return connection.execute("SELECT revoked_at FROM devices WHERE name = 'agent1'").fetchone()[0]

    async with _store(tmp_path) as opened:
        served = admission.Admission(api.Api("3.1.0"), opened, {}, keyfiles.Keyfiles(opened, send, _machines, left))
        first = asyncio.create_task(served.revoke("laptop1"))
        await asyncio.wait_for(entered.wait(), 10)
        second = asyncio.create_task(served.revoke("agent1"))
        for _ in range(1000):
            if await opened.read(revoked) is not None:
                break
            await asyncio.sleep(0.01)
        released.set()
        assert await asyncio.gather(first, second) == [True, True]
    assert sent[-1] == {BRIDGE: _bridge("laptop1", "agent1"), JUMP: LINES[JUMP]}
    assert len(sent) == 2


@pytest.mark.parametrize(
    ("device", "address", "part"),
    [
        pytest.param(Key("Editor1", "editor", EDITOR), None, NAME, id="name-upper-case"),
        pytest.param(Key("e" * 41, "editor", EDITOR), None, NAME, id="name-too-long"),
        pytest.param(Key("", "editor", EDITOR), None, NAME, id="name-empty"),
        pytest.param(Key("editor1\n", "editor", EDITOR), None, NAME, id="name-newline"),
        pytest.param(Key('e" x', "editor", EDITOR), None, NAME, id="name-quote"),
        pytest.param(Key("editor1", "editor", f"{EDITOR} me@laptop"), None, KEY, id="key-comment"),
        pytest.param(Key("editor1", "editor", f"{EDITOR}\n"), None, KEY, id="key-newline"),
        pytest.param(Key("editor1", "editor", _key(5, "ssh-dss")), None, KEY, id="key-type-unknown"),
        pytest.param(
            Key("editor1", "editor", _key(5, "ssh-rsa", "ssh-ed25519")), None, KEY, id="key-type-not-its-blob"
        ),
        pytest.param(Key("editor1", "editor", _uncanonical()), None, KEY, id="key-not-canonical"),
        pytest.param(Key("editor1", "editor", f"{EDITOR}="), None, KEY, id="key-padding-past-its-end"),
        pytest.param(Key("editor1", "editor", "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5"), None, KEY, id="key-type-alone"),
        pytest.param(Key("editor1", "editor", "ssh-ed25519 !!!!"), None, KEY, id="key-not-base64"),
        pytest.param(None, "192.0.2.010", ADDRESS, id="address-leading-zero"),
        pytest.param(None, "2001:db8::1", ADDRESS, id="address-ipv6"),
        pytest.param(None, "build.example.net", ADDRESS, id="address-name"),
        pytest.param(None, "192.0.2.3\n", ADDRESS, id="address-newline"),
        pytest.param(None, " 192.0.2.3", ADDRESS, id="address-space"),
        pytest.param(None, "192.0.2.3:2222", ADDRESS, id="address-port"),
        pytest.param(None, "192.0.2.0/24", ADDRESS, id="address-prefix"),
        pytest.param(None, "", ADDRESS, id="address-empty"),
        pytest.param(None, "127.0.0.1", ADDRESS, id="address-loopback"),
        pytest.param(None, "0.0.0.0", ADDRESS, id="address-unspecified"),
        pytest.param(None, "255.255.255.255", ADDRESS, id="address-broadcast"),
        pytest.param(None, "224.0.0.1", ADDRESS, id="address-multicast"),
        pytest.param(None, "169.254.1.1", ADDRESS, id="address-link-local"),
        pytest.param(None, "240.0.0.1", ADDRESS, id="address-reserved"),
        pytest.param(None, 3221226012, ADDRESS, id="address-an-int"),
        pytest.param(None, b"\xc0\x00\x02\x1c", ADDRESS, id="address-bytes"),
        pytest.param(None, ipaddress.IPv4Address("192.0.2.28"), ADDRESS, id="address-not-a-string"),
        pytest.param(None, None, ADDRESS, id="address-none"),
    ],
)
def test_a_name_key_or_address_outside_its_form_is_left_out_and_said(
    device: Key | None, address: object, part: str
) -> None:
    """A device whose name or key is outside its form loses both its lines; an address outside its form leaves its
    editor's line with the machines in form. Each is said in left, as the part was."""
    agent = Key("agent1", "agent", AGENT)
    editor = Key("editor1", "editor", EDITOR, ("alpha", "beta"))
    held = keyfiles.files([agent, device or editor], {"alpha": "192.0.2.27", "beta": address}.get)
    if device is None:
        assert dict(held.files) == {
            BRIDGE: (LINES[BRIDGE][0], LINES[BRIDGE][1]),
            JUMP: (f'restrict,port-forwarding,permitopen="192.0.2.27:22",command="/usr/sbin/nologin" {EDITOR}',),
        }
        assert held.left == (Left("editor1", part, "beta" if address is None else address),)
    else:
        assert dict(held.files) == {BRIDGE: (LINES[BRIDGE][0],), JUMP: ()}
        assert held.left == (Left(device.name, part, device.name if part == NAME else device.public_key),)


NOT_IN_A_NAME = st.characters().filter(lambda character: character not in string.ascii_lowercase + string.digits + "_")
NOT_IN_BASE64 = st.sampled_from(list(' \n\t"!@#$%&*(),;:'))
REFUSED_NETWORKS = ("127.0.0.0/8", "0.0.0.0/32", "224.0.0.0/4", "169.254.0.0/16", "240.0.0.0/4")


def _reachable(address: ipaddress.IPv4Address) -> bool:
    return not (
        address.is_loopback
        or address.is_unspecified
        or address.is_multicast
        or address.is_link_local
        or address.is_reserved
    )


@st.composite
def _keys(draw: st.DrawFn) -> str:
    """A key of a type the files take, its blob naming that type, a payload after it, in canonical base64."""
    kind = draw(st.sampled_from(sorted(keyfiles.KEY_TYPES)))
    named = kind.encode()
    blob = struct.pack(">I", len(named)) + named + draw(st.binary(min_size=1, max_size=64))
    return f"{kind} {base64.b64encode(blob).decode()}"


@st.composite
def _unkeyed(draw: st.DrawFn, key: str) -> str:
    """key out of its form: a comment, a character base64 has not got, another type, a blob of another type's or of no
    payload, padding past its end, or bits base64 does not use set."""
    kind, _, blob = key.partition(" ")
    raw = base64.b64decode(blob)
    how = draw(st.sampled_from(["comment", "character", "type", "label", "bare", "padding", "uncanonical"]))
    if how == "comment":
        return f"{key} {draw(st.text(min_size=1, max_size=8))}"
    if how == "character":
        at = draw(st.integers(0, len(key)))
        return key[:at] + draw(NOT_IN_BASE64) + key[at:]
    if how == "type":
        return f"{draw(st.text(max_size=20).filter(lambda text: text not in keyfiles.KEY_TYPES))} {blob}"
    if how == "label":
        label = draw(st.text(max_size=20).filter(lambda text: text != kind)).encode()
        return f"{kind} {base64.b64encode(struct.pack('>I', len(label)) + label + raw[4 + len(kind) :]).decode()}"
    if how == "bare":
        return f"{kind} {base64.b64encode(raw[: 4 + len(kind)]).decode()}"
    if how == "padding":
        return f"{key}="
    if len(raw) % 3 == 0:
        raw += b"\0"
    canonical = base64.b64encode(raw).decode().rstrip("=")
    alphabet = string.ascii_uppercase + string.ascii_lowercase + string.digits + "+/"
    unused = alphabet[alphabet.index(canonical[-1]) | 1]
    return f"{kind} {canonical[:-1]}{unused}{'=' * (-len(canonical) % 4)}"


@st.composite
def _unnamed(draw: st.DrawFn, name: str) -> str:
    """name out of its form: a character outside it, none, or a character past the 40th."""
    how = draw(st.sampled_from(["character", "empty", "long"]))
    if how == "character":
        at = draw(st.integers(0, len(name)))
        return name[:at] + draw(NOT_IN_A_NAME) + name[at:]
    return "" if how == "empty" else name + "_" * (41 - len(name))


def _unaddressed() -> st.SearchStrategy[object]:
    """An address outside its form: of a network nothing is reached at, IPv6, written another way, or no string."""
    written = st.ip_addresses(v=4).map(str)
    return st.one_of(
        *(st.ip_addresses(network=network).map(str) for network in REFUSED_NETWORKS),
        st.ip_addresses(v=6).map(str),
        st.builds(
            lambda address, how: how.format(address), written, st.sampled_from([" {}", "{}\n", "{}:22", "{}/24"])
        ),
        written.map(lambda address: "0" + address),
        st.ip_addresses(v=4).map(int),
        st.ip_addresses(v=4).map(lambda address: address.packed),
        st.ip_addresses(v=4),
        st.none(),
    )


ADDRESSED = st.ip_addresses(v=4).filter(_reachable).map(str)


@st.composite
def _editors(draw: st.DrawFn, part: str | None) -> tuple[Key, dict[str, object], list[object]]:
    """An editor device and the addresses of its machines, part (its name or key, or neither) out of its form and any
    of the addresses: the device, the addresses by machine, and the addresses left out."""
    name, key = draw(st.from_regex(keyfiles.DEVICE, fullmatch=True)), draw(_keys())
    name = draw(_unnamed(name)) if part == NAME else name
    key = draw(_unkeyed(key)) if part == KEY else key
    addresses = draw(st.lists(st.tuples(st.booleans(), ADDRESSED, _unaddressed()), max_size=4))
    machines = {f"m{at}": good if kept else bad for at, (kept, good, bad) in enumerate(addresses)}
    left = [bad for kept, _, bad in addresses if not kept]
    return Key(name, "editor", key, tuple(machines)), machines, left


@pytest.mark.parametrize("part", [None, NAME, KEY])
@given(data=st.data())
def test_a_device_s_lines_are_kept_exactly_when_its_name_key_and_addresses_are_of_their_form(
    part: str | None, data: st.DataObject
) -> None:
    """keyfiles.files keeps a device's lines exactly when its name and key are of their form, and an editor's address
    exactly when it is a string IPv4Address parses outside loopback, unspecified, multicast, link-local and reserved:
    each part left out is said in left, the rest of the device's lines kept."""
    device, machines, left = data.draw(_editors(part))
    held = keyfiles.files([device], machines.get)
    if part is not None:
        assert (dict(held.files), held.left) == (
            {BRIDGE: (), JUMP: ()},
            (Left(device.name, part, getattr(device, "name" if part == NAME else "public_key")),),
        )
        return
    opened = [
        str(each) for each in sorted({ipaddress.IPv4Address(value) for value in machines.values() if value not in left})
    ]
    assert held.files[BRIDGE] == (keyfiles.bridge_line(device.name, device.public_key),)
    assert held.files[JUMP] == ((keyfiles.jump_line(device.public_key, opened),) if opened else ())
    said = [
        Left(device.name, ADDRESS, machine if value is None else value)
        for machine, value in machines.items()
        if value in left
    ]
    assert list(held.left) == said


OPENS = 'permitopen="192.0.2.3:22",permitopen="192.0.2.20:22"'


@pytest.mark.parametrize(
    ("path", "line"),
    [
        pytest.param(BRIDGE, f'restrict,pty,command="/usr/lib/agent-warehouse/bridge laptop1" {LAPTOP}', id="pty"),
        pytest.param(BRIDGE, f'command="/usr/lib/agent-warehouse/bridge laptop1" {LAPTOP}', id="no-restrict"),
        pytest.param(BRIDGE, f'restrict,command="/usr/lib/agent-warehouse/bridge laptop1",pty {LAPTOP}', id="after"),
        pytest.param(BRIDGE, f'restrict,command="/bin/sh laptop1" {LAPTOP}', id="another-command"),
        pytest.param(BRIDGE, f'restrict,command="/usr/lib/agent-warehouse/bridge laptop1 x" {LAPTOP}', id="two-words"),
        pytest.param(BRIDGE, f'restrict,command="/usr/lib/agent-warehouse/bridge Laptop1" {LAPTOP}', id="device-form"),
        pytest.param(BRIDGE, f'restrict,command="/usr/lib/agent-warehouse/bridge laptop1" {LAPTOP} me', id="comment"),
        pytest.param(BRIDGE, f'restrict,command="/usr/lib/agent-warehouse/bridge laptop1" {LAPTOP}\n', id="newline"),
        pytest.param(BRIDGE, f'restrict,command="/usr/lib/agent-warehouse/bridge laptop1"  {LAPTOP}', id="two-spaces"),
        pytest.param(BRIDGE, f"{LAPTOP}", id="key-alone"),
        pytest.param(BRIDGE, "", id="empty"),
        pytest.param(BRIDGE, None, id="line-none"),
        pytest.param(BRIDGE, 5, id="line-a-number"),
        pytest.param(BRIDGE, LINES[BRIDGE][0].encode(), id="line-bytes"),
        pytest.param(None, LINES[BRIDGE][0], id="path-none"),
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
            JUMP,
            f'restrict,port-forwarding,permitopen="127.0.0.1:22",command="/usr/sbin/nologin" {EDITOR}',
            id="loopback",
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
def test_a_line_of_any_other_form_is_refused_by_the_check(path: object, line: object) -> None:
    assert all(keyfiles.check(made, kept) for made, lines in LINES.items() for kept in lines)
    assert keyfiles.check(path, line) is False


def _made_again(path: str, line: str) -> bool:
    """Whether line is the line files makes at path for the name, key and addresses read back out of it."""
    if path == BRIDGE:
        found = re.fullmatch(rf'restrict,command="{re.escape(names.BRIDGE_COMMAND)} ([^"]*)" (.*)', line, re.S)
        if found is None:
            return False
        made = keyfiles.files([Key(found[1], "computer", found[2])], lambda _: None)
        return made.files[BRIDGE] == (line,)
    jump = rf'restrict,port-forwarding,((?:permitopen="[^"]*",)+)command="{re.escape(keyfiles.NOLOGIN)}" (.*)'
    found = re.fullmatch(jump, line, re.S)
    if found is None:
        return False
    machines = dict(enumerate(re.findall(r'permitopen="([^"]*):22",', found[1])))
    made = keyfiles.files([Key("editor", "editor", found[2], tuple(map(str, machines)))], lambda at: machines[int(at)])
    return made.files[JUMP] == (line,)


@st.composite
def _changed_lines(draw: st.DrawFn, how: str) -> tuple[str, str]:
    """A line files makes for a drawn device, at its path, with a character inserted, deleted or changed as how says,
    or a jump line's forwards in the reverse order."""
    name, key = draw(st.from_regex(keyfiles.DEVICE, fullmatch=True)), draw(_keys())
    addresses = draw(st.lists(ADDRESSED, min_size=1, max_size=3))
    machines = {f"m{at}": address for at, address in enumerate(addresses)}
    made = keyfiles.files([Key(name, "editor", key, tuple(machines))], machines.get)
    path = JUMP if how == "reorder" else draw(st.sampled_from([BRIDGE, JUMP]))
    line = made.files[path][0]
    assert keyfiles.check(path, line) and not keyfiles.check(JUMP if path == BRIDGE else BRIDGE, line)
    at = draw(st.integers(0, len(line) - 1))
    character = draw(st.sampled_from(list(',"=:. \n/0123456789aA+*')) | st.characters())
    if how == "reorder":
        opens = re.findall(r'permitopen="[^"]*",', line)
        return path, line.replace("".join(opens), "".join(reversed(opens)), 1)
    changed = {"insert": line[:at] + character + line[at:], "delete": line[:at] + line[at + 1 :]}
    return path, changed.get(how, line[:at] + character + line[at + 1 :])


@pytest.mark.parametrize("how", ["insert", "delete", "change", "reorder"])
@given(data=st.data())
def test_the_check_takes_exactly_the_lines_files_makes(how: str, data: st.DataObject) -> None:
    """keyfiles.check(path, line) is true exactly when line is the bridge's line files makes at the bridge's file, or an
    editor's jump line with its addresses sorted at the jump's file: a character inserted, deleted or changed in one, or
    its forwards in another order, is refused unless it makes another such line."""
    path, line = data.draw(_changed_lines(how))
    assert keyfiles.check(path, line) is _made_again(path, line)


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
async def test_a_file_that_differs_from_the_device_table_is_found_and_sent_at_start(
    tmp_path: Path, present: dict[str, str], stale: tuple[str, ...]
) -> None:
    """The store holds a row out of form and an editor's machine has an IPv6 address: start sends all the same, the row
    and the address left out and said."""
    sent: list[dict[str, tuple[str, ...]]] = []
    said: list[Left] = []
    texts = {path: keyfiles.text(lines) for path, lines in LINES.items()}
    more = f"{LINES[BRIDGE][0]}\n"

    def read(path: str) -> str | None:
        found = present.get(path)
        return {"same": texts[path], "more": texts[path] + more}.get(found, found) if found is not None else None

    async with _store(tmp_path, [PASTED]) as opened:
        assert await _writer(opened, sent, said, OUT_OF_FORM, read).start() == stale
    assert sent == ([LINES] if stale else [])
    assert said == SAID


WIDER = 'restrict,port-forwarding,permitopen="192.0.2.3:22",permitopen="192.0.2.20:22",permitopen="192.0.2.21:22",'


@pytest.mark.parametrize(
    ("after", "taken"),
    [
        pytest.param(LINES[JUMP], (), id="the-same"),
        pytest.param(LINES[JUMP][1:], (EDITOR,), id="a-line-gone"),
        pytest.param((), (EDITOR, SECOND), id="both-gone"),
        pytest.param((LINES[JUMP][0].replace('permitopen="192.0.2.3:22",', ""), LINES[JUMP][1]), (EDITOR,), id="fewer"),
        pytest.param((LINES[JUMP][0].replace("192.0.2.3:", "192.0.2.4:"), LINES[JUMP][1]), (EDITOR,), id="moved"),
        pytest.param((f'{WIDER}command="/usr/sbin/nologin" {EDITOR}', LINES[JUMP][1]), (), id="more"),
        pytest.param((LINES[JUMP][1], LINES[JUMP][0]), (), id="reordered"),
    ],
)
def test_lost_names_each_key_whose_jump_line_a_rewrite_takes_an_address_from(
    after: tuple[str, ...], taken: tuple[str, ...]
) -> None:
    """A session's permitopen is the line its login read, so the updater ends the jump's sessions of each key that lost
    names: its line gone or forwarding to an address the new one does not, never one that keeps or gains each. A key's
    first line of the jump's shape, out of its one form or not, is read as sshd reads it; one of no such shape, or whose
    key has no fingerprint, names none."""
    assert keyfiles.lost(LINES[JUMP], after) == {keyfiles.fingerprint(key) for key in taken}
    unsorted = LINES[JUMP][0].replace("192.0.2.3:", "192.0.2.30:")
    assert keyfiles.lost((*LINES[JUMP], unsorted.replace(EDITOR, THIRD)), LINES[JUMP]) == {keyfiles.fingerprint(THIRD)}
    assert keyfiles.lost((*LINES[JUMP], f'{WIDER}command="/bin/sh" {THIRD}'), LINES[JUMP]) == frozenset()
    unprinted = (f'{WIDER}command="/usr/sbin/nologin" ssh-ed25519 %%%', f'{WIDER}command="/usr/sbin/nologin" alone')
    assert keyfiles.lost((*LINES[JUMP], *unprinted), LINES[JUMP]) == frozenset()
    twice = f'{WIDER}command="/usr/sbin/nologin" {EDITOR}'
    assert keyfiles.lost((LINES[JUMP][0], twice, LINES[JUMP][1]), LINES[JUMP]) == frozenset()


ANSWER = {"ok": True, "said": "Key files written.", "written": [JUMP]}
SHA = "SHA256:" + "A" * 43


@pytest.mark.parametrize(
    ("answer", "ended"),
    [
        pytest.param(ANSWER, keyfiles.Ended({}, 0), id="none-lost"),
        pytest.param(
            {
                **ANSWER,
                "ended": {SHA: 2, "SHA256:short": 1, SHA[:-1] + "B": 0, SHA[:-1] + "C": True},
                "unread": 3,
                "missed": 1,
            },
            keyfiles.Ended({SHA: 2}, 3, 1),
            id="ended",
        ),
        pytest.param({**ANSWER, "ended": [SHA], "unread": -1, "missed": "1"}, keyfiles.Ended({}, 0), id="out-of-form"),
        pytest.param(
            {"ok": False, "said": "The updater failed.", "written": [JUMP], "ended": {SHA: 1}, "unread": 2},
            keyfiles.Ended({SHA: 1}, 2),
            id="refused",
        ),
    ],
)
@pytest.mark.anyio
async def test_written_gives_the_sessions_the_updater_ended_by_fingerprint_and_those_unread(
    answer: dict[str, object], ended: keyfiles.Ended
) -> None:
    """The updater's answer to a rewrite names the jump's sessions it ended by each key's fingerprint, how many it could
    not read and how many ends failed, its refusal too; written keeps a count of each fingerprint in its form, and a
    count of none out of form, and raises a refusal with what it ended."""
    import tempfile

    folder = tempfile.mkdtemp(prefix="aw-k-")
    asked: list[bytes] = []

    async def answering(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        asked.append(await reader.readline())
        writer.write(json.dumps(answer).encode() + b"\n")
        await writer.drain()
        writer.close()

    server = await asyncio.start_unix_server(answering, f"{folder}/updater.socket")
    try:
        said = await keyfiles.written(LINES, f"{folder}/updater.socket")
    except keyfiles.Unwritten as unwritten:
        assert (answer["ok"], str(unwritten)) == (False, answer["said"])
        said = unwritten.ended
    finally:
        server.close()
        shutil.rmtree(folder, ignore_errors=True)
    assert (dict(said.sessions), said.unread, said.missed) == (dict(ended.sessions), ended.unread, ended.missed)
    files = {path: list(lines) for path, lines in LINES.items()}
    assert json.loads(asked[0]) == {"request": "keyfiles", "files": files}


@pytest.mark.anyio
async def test_each_device_whose_jump_sessions_the_updater_ended_is_given_by_name_and_never_its_key(
    tmp_path: Path,
) -> None:
    """The writer gives each fingerprint the updater ended sessions of as the device that holds it, a revoked one
    among them, after the parts left out; one no device holds as none, and the sessions unread and the ends failed as
    one more each; where the updater refuses, what it ended all the same before the refusal is raised."""
    told: list[keyfiles.Ending] = []
    said: list[Left] = []
    ended = keyfiles.Ended({"SHA256:editor1": 2, "SHA256:gone1": 1, "SHA256:nobody": 1}, 3, 1)

    async def send(files: keyfiles.Files) -> keyfiles.Ended:
        return ended

    async def left(part: Left) -> None:
        said.append(part)
        assert told == []

    async def tell(part: keyfiles.Ending) -> None:
        told.append(part)

    async def refusing(files: keyfiles.Files) -> keyfiles.Ended:
        raise keyfiles.Unwritten("The updater failed.", keyfiles.Ended({"SHA256:editor1": 1}, 0))

    async with _store(tmp_path, [PASTED]) as opened:
        await keyfiles.Keyfiles(opened, send, OUT_OF_FORM.get, left, ended=tell)()
        assert said == SAID
        assert told == [
            keyfiles.Ending("editor1", keyfiles.ENDED, 2),
            keyfiles.Ending("gone1", keyfiles.ENDED, 1),
            keyfiles.Ending(None, keyfiles.ENDED, 1),
            keyfiles.Ending(None, keyfiles.UNREAD, 3),
            keyfiles.Ending(None, keyfiles.MISSED, 1),
        ]
        told.clear()
        with pytest.raises(keyfiles.Unwritten, match="The updater failed"):
            await keyfiles.Keyfiles(opened, refusing, OUT_OF_FORM.get, left, ended=tell)()
    assert told == [keyfiles.Ending("editor1", keyfiles.ENDED, 1)]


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
    assert checked == [[True] * len(LINES[BRIDGE]), [True] * len(LINES[JUMP]) + [False]]
    assert loaded == ["claude_vm", "claude_vm.control", "claude_vm.control.names"]
