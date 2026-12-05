"""X25's macOS half: the vendors' sink, run as root: sink25.py <log> <pid file>. Every vendor's name leads to loopback
(/etc/hosts, root.sh), and this listens there on ports 80 and 443, on 127.0.0.1 and ::1; each connection is logged as
"<time> <port> <the name it asked for>" (a TLS ClientHello's server name, or an HTTP request's Host) and closed, with
nothing answered. Its log empty is the case "no verb reached a vendor from the person's computer"."""

import os
import socket
import sys
import threading
import time

LOG, PIDFILE = sys.argv[1], sys.argv[2]
lock = threading.Lock()


def server_name(data: bytes) -> str:
    """The server name of a TLS ClientHello, or the Host of an HTTP request; '?' where neither is read."""
    try:
        if data[:1] == b"\x16":
            i = 5 + 4 + 2 + 32
            i += 1 + data[i]
            i += 2 + int.from_bytes(data[i : i + 2], "big")
            i += 1 + data[i]
            end = i + 2 + int.from_bytes(data[i : i + 2], "big")
            i += 2
            while i + 4 <= end:
                kind, size = int.from_bytes(data[i : i + 2], "big"), int.from_bytes(data[i + 2 : i + 4], "big")
                if kind == 0:
                    n = int.from_bytes(data[i + 7 : i + 9], "big")
                    return data[i + 9 : i + 9 + n].decode("ascii", "replace")
                i += 4 + size
            return "tls-no-name"
        for line in data.split(b"\r\n")[1:]:
            if line.lower().startswith(b"host:"):
                return line[5:].strip().decode("ascii", "replace")
    except (IndexError, ValueError):
        pass
    return "?"


def serve(listener: socket.socket, port: int) -> None:
    while True:
        conn, _ = listener.accept()
        conn.settimeout(3)
        try:
            data = conn.recv(4096)
        except OSError:
            data = b""
        conn.close()
        with lock, open(LOG, "a") as log:
            log.write(f"{int(time.time())} {port} {server_name(data)}\n")


threads = []
for family, address in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
    for port in (80, 443):
        s = socket.socket(family, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((address, port))
        except OSError as e:
            print(f"sink: {address} port {port}: {e}", flush=True)
            continue
        s.listen(16)
        t = threading.Thread(target=serve, args=(s, port), daemon=True)
        t.start()
        threads.append(t)
open(LOG, "a").close()
os.chmod(LOG, 0o644)
with open(PIDFILE, "w") as f:
    f.write(str(os.getpid()))
print(f"sink listening on {len(threads)} sockets", flush=True)
while True:
    time.sleep(3600)
