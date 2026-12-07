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
    """Copies inbound to sock and sock to outbound, holding at most HELD_MOST bytes each way, until sock has closed and
    all it sent is written; at inbound's end, once all of it is sent, sock is shut for writing."""
    sock.setblocking(False)
    os.set_blocking(inbound, False)
    os.set_blocking(outbound, False)
    with selectors.DefaultSelector() as selector:
        _relay(selector, sock, inbound, outbound)


def _relay(selector: selectors.BaseSelector, sock: socket.socket, inbound: int, outbound: int) -> None:
    up, down = bytearray(), bytearray()
    reading = receiving = writing = True
    while receiving or down:
        _want(selector, inbound, READ if reading and len(up) < HELD_MOST else 0)
        _want(selector, sock, (READ if receiving and len(down) < HELD_MOST else 0) | (WRITE if up else 0))
        _want(selector, outbound, WRITE if down else 0)
        for key, events in selector.select():
            if key.fileobj is sock:
                if events & READ:
                    chunk = sock.recv(STEP)
                    down += chunk
                    receiving = bool(chunk)
                if events & WRITE:
                    del up[: sock.send(up)]
            elif key.fileobj == inbound:
                chunk = os.read(inbound, STEP)
                up += chunk
                reading = bool(chunk)
            else:
                del down[: os.write(outbound, down)]
        if writing and not reading and not up:
            writing = False
            sock.shutdown(socket.SHUT_WR)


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
