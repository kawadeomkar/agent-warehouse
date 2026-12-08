"""A stand-in agent between ssh and a real ssh-agent (X41's agent_tap.py): it answers as the agent behind it does, and
writes one line to its log for each request it is sent. Each signature request (message 13) is one touch of a key that
needs a touch. The file <log>.mode says what one gets: pass (the default), never (no answer at all, as a key nobody
touches), wait N (N seconds, then the agent's answer), after N never (N answered, then none), or refuse N (the first N
refused, as an agent that does not sign, then the agent's answer). Standard library only; run as a program, never
imported:

python3 -I aw_agent_tap.py <listen socket> <real agent's socket> <log>
"""

from __future__ import annotations

import os
import socket
import struct
import sys
import threading
import time

NAMES = {11: "list", 13: "sign", 27: "extension"}


def main(listen: str, real: str, log: str) -> None:
    lock = threading.Lock()

    def mode() -> list[str]:
        try:
            with open(log + ".mode") as given:
                return given.read().split() or ["pass"]
        except OSError:
            return ["pass"]

    def signed() -> int:
        try:
            with open(log) as written:
                return sum(" sign " in line for line in written)
        except OSError:
            return 0

    def note(*words: object) -> None:
        with lock, open(log, "a") as out:
            out.write(f"{time.time():.3f} " + " ".join(map(str, words)) + "\n")

    def exactly(sock: socket.socket, count: int) -> bytes:
        data = b""
        while len(data) < count:
            more = sock.recv(count - len(data))
            if not more:
                raise EOFError
            data += more
        return data

    def message(sock: socket.socket) -> bytes:
        return exactly(sock, struct.unpack(">I", exactly(sock, 4))[0])

    def serve(client: socket.socket) -> None:
        upstream = socket.socket(socket.AF_UNIX)
        try:
            upstream.connect(real)
            while True:
                asked = message(client)
                kind = NAMES.get(asked[0], asked[0])
                if kind == "sign":
                    how = mode()
                    if how[0] == "after":
                        how = ["pass"] if signed() < int(how[1]) else how[2:]
                    note("sign", *how)
                    if how[0] == "never":
                        while client.recv(4096):
                            pass
                        note("sign-abandoned")
                        return
                    if how[0] == "refuse" and signed() <= int(how[1]):
                        client.sendall(b"\0\0\0\1\5")
                        continue
                    if how[0] == "wait":
                        time.sleep(float(how[1]))
                else:
                    note(kind)
                upstream.sendall(struct.pack(">I", len(asked)) + asked)
                answer = message(upstream)
                client.sendall(struct.pack(">I", len(answer)) + answer)
        except (EOFError, OSError):
            pass
        finally:
            client.close()
            upstream.close()

    if os.path.exists(listen):
        os.unlink(listen)
    server = socket.socket(socket.AF_UNIX)
    old = os.umask(0o177)
    server.bind(listen)
    os.umask(old)
    server.listen(64)
    while True:
        threading.Thread(target=serve, args=(server.accept()[0],), daemon=True).start()


if __name__ == "__main__":
    main(*sys.argv[1:4])
