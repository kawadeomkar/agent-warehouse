"""The bridge's forced command, lib/claude_vm/control/bridge/forced.py (docs/architecture/engine.md §16.11).

sshd runs it for a device's key as `bridge <device>`. The channel is what the client asked for, compared with a fixed
set (api, which no command means too; input; bulk <save>) and never evaluated: anything else exits before connecting
anywhere. The key is the one sshd's exposed file says authenticated, sent as its fingerprint for the service to compare
with the device's; the address is the client's. Its first line, before a byte of the client's is read, states all of
them, to the API's socket or, for input, the key holder's; then it only copies bytes, both ways at once, so a service
that answers while it is still being sent to never waits on the bridge. It runs as python3 -I -S with no package of
the release installed, finding names.py from its own path.
"""

from __future__ import annotations

import contextlib
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from harness import REPO

from claude_vm.control import names
from claude_vm.control.bridge import forced
from claude_vm.control.service import admission, api

BLOB = b"AAAAC3NzaC1lZDI1NTE5AAAAIAABAgMEBQYHCAkKCwwNDg8QERITFBUWFxgZGhscHR4f"
FINGERPRINT = "SHA256:ZkAslGjFiUHdGf/WUL8rQvkib4PTvQatUV0OUQSncCA"
ADDRESS = "100.64.0.7"
REPLY = b'{"jsonrpc":"2.0","id":1,"result":{}}\n'
WAIT = 30


class Standin:
    """A stand-in for a service's socket at path: it takes each connection, records what it reads to the end and then
    answers REPLY, or, echoing, sends back each chunk as it reads it."""

    def __init__(self, path: Path, echo: bool = False) -> None:
        self.received: list[bytes] = []
        self.echo = echo
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.bind(str(path))
        self.sock.listen()
        self.sock.settimeout(0.01)
        self.stopped = threading.Event()
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self) -> None:
        while not self.stopped.is_set():
            try:
                connection, _ = self.sock.accept()
            except TimeoutError:
                continue
            with connection:
                connection.settimeout(WAIT)
                read = bytearray()
                while chunk := connection.recv(65536):
                    read += chunk
                    if self.echo:
                        connection.sendall(chunk)
                self.received.append(bytes(read))
                if not self.echo:
                    connection.sendall(REPLY)

    def close(self) -> None:
        self.stopped.set()
        self.thread.join(WAIT)
        self.sock.close()


@contextlib.contextmanager
def _sockets(echo: bool = False) -> Iterator[tuple[dict[str, str], dict[str, Standin]]]:
    with tempfile.TemporaryDirectory(prefix="brg-", dir="/tmp") as folder:
        paths = {forced.API: f"{folder}/api.sock", forced.INPUT: f"{folder}/keys.sock"}
        standins = {name: Standin(Path(path), echo) for name, path in paths.items()}
        try:
            yield {**paths, forced.BULK: paths[forced.API]}, standins
        finally:
            for standin in standins.values():
                standin.close()


def _environ(tmp_path: Path, command: str | None = "api", auth: bytes = b"publickey ssh-ed25519 " + BLOB + b"\n"):
    exposed = tmp_path / "auth"
    exposed.write_bytes(auth)
    environ = {"SSH_USER_AUTH": str(exposed), "SSH_CONNECTION": f"{ADDRESS} 50022 100.64.0.1 22"}
    return environ if command is None else {**environ, "SSH_ORIGINAL_COMMAND": command}


def _run(
    sockets: dict[str, str], environ: dict[str, str], sent: bytes, argv: list[str] | None = None
) -> tuple[int, bytes]:
    """forced.main in this process with pipes for its standard input and output: sent written to the first by a thread
    and then closed, the second read to its end by another; the exit and what was read."""
    inbound, feed = os.pipe()
    drain, outbound = os.pipe()
    read = bytearray()

    def write() -> None:
        with os.fdopen(feed, "wb") as fed:
            fed.write(sent)

    def take() -> None:
        with os.fdopen(drain, "rb") as drained:
            while chunk := drained.read(65536):
                read.extend(chunk)

    threads = [threading.Thread(target=write, daemon=True), threading.Thread(target=take, daemon=True)]
    for thread in threads:
        thread.start()
    exits: list[int] = []
    running = threading.Thread(
        target=lambda: exits.append(forced.main(argv or ["bridge", "laptop1"], environ, sockets, inbound, outbound)),
        daemon=True,
    )
    running.start()
    running.join(WAIT)
    assert not running.is_alive(), "the bridge did not end"
    os.close(inbound)
    os.close(outbound)
    for thread in threads:
        thread.join(WAIT)
    return exits[0], bytes(read)


def _attach(channel: str, **more: str) -> bytes:
    params = {"device": "laptop1", "key": FINGERPRINT, "from": ADDRESS, "channel": channel, **more}
    return json.dumps({"jsonrpc": "2.0", "method": "bridge.attach", "params": params}, separators=(",", ":")).encode()


@pytest.mark.parametrize(
    ("command", "standin", "line"),
    [
        pytest.param(None, forced.API, _attach("api"), id="no-command-is-api"),
        pytest.param("api", forced.API, _attach("api"), id="api"),
        pytest.param("input", forced.INPUT, _attach("input"), id="input-to-the-key-holder"),
        pytest.param("bulk s_1-a", forced.API, _attach("bulk", save="s_1-a"), id="bulk"),
    ],
)
def test_the_first_line_the_service_receives_is_the_bridge_s_for_every_channel(
    tmp_path: Path, command: str | None, standin: str, line: bytes
) -> None:
    with _sockets() as (sockets, standins):
        assert _run(sockets, _environ(tmp_path, command), b'{"jsonrpc":"2.0","id":1,"method":"hello"}\n') == (0, REPLY)
    assert [standin.received for standin in standins.values()].count([]) == 1
    first, _, rest = standins[standin].received[0].partition(b"\n")
    assert (first, rest) == (line, b'{"jsonrpc":"2.0","id":1,"method":"hello"}\n')
    if command in (None, "api"):
        assert admission.attachment(first + b"\n") == admission.Attach("laptop1", FINGERPRINT, ADDRESS, "api")


@pytest.mark.parametrize(
    "command",
    [
        "",
        "API",
        "api ",
        " api",
        "api\n",
        "api;id",
        "input x",
        "bulk",
        "bulk ",
        "bulk a b",
        "bulk ../a",
        "bulk A",
        "bulk " + "a" * 65,
        "sh -c id",
        "status",
        "hello",
    ],
)
def test_a_channel_outside_the_set_is_refused(command: str) -> None:
    assert forced.channel(command) is None
    assert forced.channel("bulk " + "a" * 64) == ("bulk", "a" * 64)


@pytest.mark.parametrize(
    ("change", "argv"),
    [
        pytest.param(lambda environ: {**environ, "SSH_ORIGINAL_COMMAND": "sh"}, None, id="channel"),
        pytest.param(lambda environ: {k: v for k, v in environ.items() if k != "SSH_USER_AUTH"}, None, id="no-key"),
        pytest.param(lambda environ: {**environ, "SSH_USER_AUTH": "/nonexistent"}, None, id="no-key-file"),
        pytest.param(lambda environ: {**environ, "SSH_CONNECTION": ""}, None, id="no-address"),
        pytest.param(lambda environ: environ, ["bridge"], id="no-device"),
        pytest.param(lambda environ: environ, ["bridge", "laptop1", "more"], id="two-devices"),
    ],
)
def test_the_bridge_refused_exits_without_connecting(
    tmp_path: Path, change: Callable[[dict[str, str]], dict[str, str]], argv: list[str] | None
) -> None:
    with _sockets() as (sockets, standins):
        assert _run(sockets, change(_environ(tmp_path, "api")), b"x\n", argv) == (forced.REFUSED, b"")
    assert [standin.received for standin in standins.values()] == [[], []]


@pytest.mark.parametrize(
    ("auth", "found"),
    [
        pytest.param(b"publickey ssh-ed25519 " + BLOB + b"\n", FINGERPRINT, id="the-key"),
        pytest.param(b"publickey ssh-ed25519 " + BLOB, FINGERPRINT, id="no-newline"),
        pytest.param(b"password\n", None, id="no-key"),
        pytest.param(b"publickey ssh-ed25519 " + BLOB + b"\npublickey ssh-ed25519 " + BLOB + b"\n", None, id="two"),
        pytest.param(b"publickey ssh-ed25519 " + BLOB + b" me\n", None, id="a-word-more"),
        pytest.param(b"publickey ssh-ed25519 " + BLOB[:-1] + b"!\n", None, id="not-base64"),
        pytest.param(b"", None, id="empty"),
    ],
)
def test_the_key_is_the_fingerprint_ssh_keygen_prints_of_the_one_key_sshd_exposed(
    tmp_path: Path, auth: bytes, found: str | None
) -> None:
    assert forced.fingerprint(_environ(tmp_path, auth=auth)["SSH_USER_AUTH"]) == found


def test_a_megabyte_copied_each_way_arrives_whole(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The stand-in sends back each chunk as it reads it, so a bridge holding at most 64 KiB each way that read its
    socket only once the client's input had ended would wait on the stand-in as the stand-in waits on it."""
    monkeypatch.setattr(forced, "HELD_MOST", 1 << 16)
    sent = secrets.token_bytes(1 << 20)
    with _sockets(echo=True) as (sockets, standins):
        assert _run(sockets, _environ(tmp_path), sent) == (0, _attach("api") + b"\n" + sent)
    assert standins[forced.API].received == [_attach("api") + b"\n" + sent]


def test_the_attach_is_the_method_admission_takes_on_the_socket_of_its_channel() -> None:
    assert forced.ATTACH == api.ATTACH
    assert forced.SOCKETS == {"api": names.API_SOCKET, "input": names.KEYS_SOCKET, "bulk": names.API_SOCKET}
    assert set(json.loads(_attach("api"))["params"]) == set(admission.ATTACH_PARAMS)


def test_python_runs_the_bridge_isolated_with_no_package_installed(tmp_path: Path) -> None:
    """The forced command as sshd runs it, python3 -I -S, from a tree holding only it and names.py, names.py's run
    directory moved to a stand-in's."""
    with tempfile.TemporaryDirectory(prefix="brg-", dir="/tmp") as folder:
        tree = Path(folder) / "lib" / "claude_vm"
        for part in ("__init__.py", "control/__init__.py", "control/bridge/__init__.py", "control/bridge/forced.py"):
            (tree / part).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(REPO / "lib" / "claude_vm" / part, tree / part)
        text = (REPO / "lib/claude_vm/control/names.py").read_text()
        moved = text.replace('RUN: Final = f"/run/{DIRECTORY}"', f"RUN: Final = {folder!r}")
        assert moved != text
        (tree / "control" / "names.py").write_text(moved)
        standin = Standin(Path(folder) / "api.sock")
        try:
            ran = subprocess.run(
                [sys.executable, "-I", "-S", str(tree / "control" / "bridge" / "forced.py"), "laptop1"],
                input=b"hello\n",
                capture_output=True,
                env=_environ(tmp_path),
                timeout=WAIT,
                check=False,
            )
        finally:
            standin.close()
    assert (ran.returncode, ran.stdout, ran.stderr) == (0, REPLY, b"")
    assert standin.received == [_attach("api") + b"\nhello\n"]
