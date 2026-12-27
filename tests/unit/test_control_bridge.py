"""The bridge's forced command, lib/claude_vm/control/bridge/forced.py (docs/architecture/engine/11-control.md §16.11).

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
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from harness import REPO
from hypothesis import given
from hypothesis import strategies as st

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
    answers REPLY, or, echoing, sends back each chunk as it reads it; answering, it reads the first line alone, answers
    REPLY, or flood where given, counting in flooded what it has sent, and closes; held, it reads nothing until released
    is set."""

    def __init__(
        self, path: Path, echo: bool = False, answering: bool = False, held: bool = False, flood: bytes = b""
    ) -> None:
        self.received: list[bytes] = []
        self.echo = echo
        self.answering = answering or bool(flood)
        self.flood = flood or REPLY
        self.flooded = 0
        self.released = threading.Event()
        if not held:
            self.released.set()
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
                self.released.wait(WAIT)
                if self.answering:
                    self._answer(connection)
                    continue
                read = bytearray()
                while chunk := connection.recv(65536):
                    read += chunk
                    if self.echo:
                        connection.sendall(chunk)
                self.received.append(bytes(read))
                if not self.echo:
                    connection.sendall(REPLY)

    def _answer(self, connection: socket.socket) -> None:
        read = bytearray()
        while b"\n" not in read and (chunk := connection.recv(65536)):
            read += chunk
        self.received.append(bytes(read).partition(b"\n")[0] + b"\n")
        for start in range(0, len(self.flood), 1 << 16):
            connection.sendall(self.flood[start : start + (1 << 16)])
            self.flooded = min(start + (1 << 16), len(self.flood))

    def close(self) -> None:
        self.stopped.set()
        self.thread.join(WAIT)
        self.sock.close()


@contextlib.contextmanager
def _sockets(flood: bytes = b"", **mode: bool) -> Iterator[tuple[dict[str, str], dict[str, Standin]]]:
    with tempfile.TemporaryDirectory(prefix="brg-", dir="/tmp") as folder:
        paths = {forced.API: f"{folder}/api.sock", forced.INPUT: f"{folder}/keys.sock"}
        standins = {name: Standin(Path(path), flood=flood, **mode) for name, path in paths.items()}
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


Client = Callable[[int, threading.Event], None]


def _run(
    sockets: dict[str, str],
    environ: dict[str, str],
    sent: bytes,
    argv: list[str] | None = None,
    client: Client | None = None,
    reading: threading.Event | None = None,
) -> tuple[int, bytes]:
    """forced.main in this process with pipes for its standard input and output: sent written to the first by a thread
    and then closed, or client given its end and an event set once the bridge has ended; the second read to its end by
    another, once reading is set where given; the exit and what was read."""
    inbound, feed = os.pipe()
    drain, outbound = os.pipe()
    read = bytearray()
    ended = threading.Event()

    def write() -> None:
        if client is not None:
            client(feed, ended)
            return
        with os.fdopen(feed, "wb") as fed:
            fed.write(sent)

    def take() -> None:
        if reading is not None:
            reading.wait(WAIT)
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
    alive = running.is_alive()
    ended.set()
    assert not alive, "the bridge did not end"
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
        "bulk a b",
        "bulk ../a",
        "bulk A",
        "bulk " + "a" * 65,
        "sh -c id",
        "status",
    ],
)
def test_a_channel_outside_the_set_is_refused(command: str) -> None:
    assert forced.channel(command) is None
    assert forced.channel("bulk " + "a" * 64) == ("bulk", "a" * 64)


CHANNELS = (
    st.none()
    | st.sampled_from(["api", "input", "API", "Input", "INPUT", "bulk", "Bulk"])
    | st.text(max_size=70)
    | st.builds(
        lambda before, word, gap, save: f"{before}{word}{gap}{save}",
        st.sampled_from(["", " "]),
        st.sampled_from(["api", "input", "bulk", "API", "Bulk", "sh"]),
        st.sampled_from(["", " ", "  ", "\n", ";", "\t"]),
        st.text(alphabet=sorted(forced.SAVE_CHARACTERS) + list("A./ \n;"), max_size=70),
    )
)


@given(command=CHANNELS)
def test_a_channel_is_taken_exactly_when_it_is_api_input_or_a_bulk_save_of_its_form(command: str | None) -> None:
    """forced.channel(c) is not None exactly when c is None, api, input, or bulk, a space and 1 to SAVE_MOST characters
    of SAVE_CHARACTERS (lower-case letters, digits, _ and -, written out here), and then it is that channel and save:
    compared, never evaluated."""
    save = (command or "").removeprefix("bulk ")
    if command is None or command in ("api", "input"):
        wanted = (command or "api", None)
    elif command.startswith("bulk ") and re.fullmatch(r"[a-z0-9_-]{1,64}", save, re.ASCII):
        wanted = ("bulk", save)
    else:
        wanted = None
    assert forced.channel(command) == wanted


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


def _idle(feed: int, ended: threading.Event) -> None:
    ended.wait(2 * WAIT)
    os.close(feed)


def _streaming(feed: int, ended: threading.Event) -> None:
    with contextlib.suppress(BrokenPipeError), os.fdopen(feed, "wb", buffering=0) as fed:
        while not ended.is_set():
            fed.write(b"x" * 65536)


@pytest.mark.parametrize(
    ("client", "rounds"), [pytest.param(_idle, 1, id="idle"), pytest.param(_streaming, 10, id="streaming")]
)
def test_the_service_s_answer_and_close_end_the_bridge_with_its_answer_delivered(
    tmp_path: Path, client: Client, rounds: int
) -> None:
    """The stand-in answers on the attach alone and closes, the client's input still open. Idle, the client sends no
    byte, so the bridge attaches before it reads one, and ends at the service's close without the client's end, as a
    revoke's close ends a session. Streaming, the answer still arrives whole though the service never read what the
    client sent, as request.too_long's does: ten rounds, since a bridge that ends at the socket's first error still
    delivers the answer in about one round of five, where it read the answer first."""
    for _ in range(rounds):
        with _sockets(answering=True) as (sockets, standins):
            assert _run(sockets, _environ(tmp_path), b"", client=client) == (0, REPLY)
        assert standins[forced.API].received == [_attach("api") + b"\n"]


def test_the_bridge_holds_at_most_its_bound_while_the_service_reads_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The stand-in reads nothing until released: the client's writer is held once the pipe, the bridge's 64 KiB and
    the socket's buffer are full, far short of the 8 MiB it sends; released, all of it arrives."""
    monkeypatch.setattr(forced, "HELD_MOST", 1 << 16)
    sent = secrets.token_bytes(8 << 20)
    written: list[int] = [0]
    held: list[int] = []

    def client(feed: int, _: threading.Event) -> None:
        with os.fdopen(feed, "wb") as fed:
            for start in range(0, len(sent), 1 << 16):
                fed.write(sent[start : start + (1 << 16)])
                written[0] = start + (1 << 16)

    def release(standin: Standin) -> None:
        last, still = -1, 0
        while still < 10 and written[0] < len(sent):
            still, last = (still + 1 if written[0] == last else 0), written[0]
            time.sleep(0.02)
        held.append(written[0])
        standin.released.set()

    with _sockets(held=True) as (sockets, standins):
        releasing = threading.Thread(target=release, args=(standins[forced.API],), daemon=True)
        releasing.start()
        assert _run(sockets, _environ(tmp_path), b"", client=client) == (0, REPLY)
        releasing.join(WAIT)
    assert held[0] < 2 << 20
    assert standins[forced.API].received == [_attach("api") + b"\n" + sent]


def test_the_bridge_holds_at_most_its_bound_while_the_client_reads_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review 365's L2, the bound on the service's side: the stand-in sends 8 MiB on the attach and closes, and the
    client reads nothing until released. The stand-in is held once the socket's buffer, the bridge's 64 KiB and the
    pipe are full, far short of 8 MiB, as a save sent to a slow client would be; released, all of it arrives."""
    monkeypatch.setattr(forced, "HELD_MOST", 1 << 16)
    flood = secrets.token_bytes(8 << 20)
    reading = threading.Event()
    held: list[int] = []

    def release(standin: Standin) -> None:
        last, still = -1, 0
        for _ in range(50 * WAIT):
            if standin.flooded == len(flood) or (still >= 10 and standin.flooded):
                break
            still, last = (still + 1 if standin.flooded == last else 0), standin.flooded
            time.sleep(0.02)
        held.append(standin.flooded)
        reading.set()

    with _sockets(flood=flood) as (sockets, standins):
        releasing = threading.Thread(target=release, args=(standins[forced.API],), daemon=True)
        releasing.start()
        assert _run(sockets, _environ(tmp_path), b"", client=_idle, reading=reading) == (0, flood)
        releasing.join(WAIT)
    assert 0 < held[0] < 2 << 20
    assert standins[forced.API].received == [_attach("api") + b"\n"]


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
