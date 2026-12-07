"""The bridge's forced command, run by sshd as `bridge <device>` for each device's key (§16.11): it reads the channel
the client asked for, the key that authenticated and the client's address, connects to the API's socket (the key
holder's for input), writes bridge.attach before it reads a byte of the client's, then copies bytes both ways until a
side has closed. The standard library and names.py alone, run as python3 -I -S."""

from __future__ import annotations

import binascii
import hashlib
import json
import os
import selectors
import socket
import sys
from collections.abc import Mapping

if not __package__:
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))))

from claude_vm.control import names

ATTACH = "bridge.attach"
API = "api"
INPUT = "input"
BULK = "bulk"
SOCKETS = {API: names.API_SOCKET, INPUT: names.KEYS_SOCKET, BULK: names.API_SOCKET}
SAVE_CHARACTERS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789_-")
SAVE_MOST = 64
AUTH_MOST = 65536
STEP = 65536
HELD_MOST = 1 << 20
REFUSED = 2
UNREACHABLE = 3
READ = selectors.EVENT_READ
WRITE = selectors.EVENT_WRITE


def channel(command: str | None) -> tuple[str, str | None] | None:
    """The channel and save the client's command names, compared with the fixed set (api, which no command means too;
    input; bulk <save>) and never evaluated; None for any other command."""
    if command is None or command in (API, INPUT):
        return (command or API, None)
    word, _, save = command.partition(" ")
    if word == BULK and 0 < len(save) <= SAVE_MOST and SAVE_CHARACTERS.issuperset(save):
        return (BULK, save)
    return None


def fingerprint(path: str | None) -> str | None:
    """The SHA256 fingerprint, as ssh-keygen -l prints it, of the one public key the file sshd exposes at path says
    authenticated; None where there is no such file or it holds no key, or more than one."""
    try:
        with open(path or "", "rb") as exposed:
            text = exposed.read(AUTH_MOST)
    except OSError:
        return None
    keys = [line.split(b" ") for line in text.splitlines() if line.startswith(b"publickey ")]
    if len(keys) != 1 or len(keys[0]) != 3:
        return None
    try:
        blob = binascii.a2b_base64(keys[0][2], strict_mode=True)
    except binascii.Error:
        return None
    return "SHA256:" + binascii.b2a_base64(hashlib.sha256(blob).digest(), newline=False).decode().rstrip("=")


def attach(device: str, key: str, address: str, name: str, save: str | None) -> bytes:
    """The bridge's first line: a JSON-RPC message of no ID stating the device, its key's fingerprint, the client's
    address and the channel, with the save a bulk channel collects."""
    params = {"device": device, "key": key, "from": address, "channel": name}
    if save is not None:
        params["save"] = save
    return json.dumps({"jsonrpc": "2.0", "method": ATTACH, "params": params}, separators=(",", ":")).encode() + b"\n"


def _want(selector: selectors.BaseSelector, held: socket.socket | int, events: int) -> None:
    key = selector.get_map().get(held)
    if key is None and events:
        selector.register(held, events)
    elif key is not None and not events:
        selector.unregister(held)
    elif key is not None and key.events != events:
        selector.modify(held, events)


def copy(sock: socket.socket, inbound: int, outbound: int) -> None:
    """Copies inbound to sock and sock to outbound, holding at most HELD_MOST bytes each way, until sock has ended and
    all it sent is written to outbound; at inbound's end, once all of it is sent, sock is shut for writing, and where
    sock refuses what is sent, the rest of inbound is dropped and what sock still sends is copied."""
    sock.setblocking(False)
    os.set_blocking(inbound, False)
    os.set_blocking(outbound, False)
    with selectors.DefaultSelector() as selector:
        _relay(selector, sock, inbound, outbound)


def _relay(selector: selectors.BaseSelector, sock: socket.socket, inbound: int, outbound: int) -> None:
    up, down = bytearray(), bytearray()
    reading = receiving = sending = True
    while receiving or down:
        _want(selector, inbound, READ if reading and sending and len(up) < HELD_MOST else 0)
        _want(selector, sock, (READ if receiving and len(down) < HELD_MOST else 0) | (WRITE if sending and up else 0))
        _want(selector, outbound, WRITE if down else 0)
        for key, events in selector.select():
            if key.fileobj is sock:
                receiving = receiving and _receive(sock, events, down)
                sending = sending and _send(sock, events, up)
            elif key.fileobj == inbound:
                chunk = os.read(inbound, STEP)
                up += chunk
                reading = bool(chunk)
            else:
                del down[: os.write(outbound, down)]
        if sending and not reading and not up:
            sending = False
            _shut(sock)


def _receive(sock: socket.socket, events: int, down: bytearray) -> bool:
    if not events & READ:
        return True
    try:
        chunk = sock.recv(STEP)
    except BlockingIOError:
        return True
    except OSError:
        return False
    down += chunk
    return bool(chunk)


def _send(sock: socket.socket, events: int, up: bytearray) -> bool:
    if not events & WRITE:
        return True
    try:
        del up[: sock.send(up)]
    except BlockingIOError:
        return True
    except OSError:
        up.clear()
        return False
    return True


def _shut(sock: socket.socket) -> None:
    try:
        sock.shutdown(socket.SHUT_WR)
    except OSError:
        return


def main(
    argv: list[str],
    environ: Mapping[str, str],
    sockets: Mapping[str, str] = SOCKETS,
    inbound: int = 0,
    outbound: int = 1,
) -> int:
    """Runs the bridge for argv's device: REFUSED, connecting nowhere, where the channel, the key or the address is not
    there in its form; UNREACHABLE where the channel's socket refuses; 0 once the copy has ended."""
    asked = channel(environ.get("SSH_ORIGINAL_COMMAND"))
    key = fingerprint(environ.get("SSH_USER_AUTH"))
    address = environ.get("SSH_CONNECTION", "").partition(" ")[0]
    if len(argv) != 2 or asked is None or key is None or not address:
        sys.stderr.write("bridge: refused\n")
        return REFUSED
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        try:
            sock.connect(sockets[asked[0]])
            sock.sendall(attach(argv[1], key, address, *asked))
        except OSError:
            sys.stderr.write("bridge: the service cannot be reached\n")
            return UNREACHABLE
        try:
            copy(sock, inbound, outbound)
        except OSError:
            return 0
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv, os.environ))
