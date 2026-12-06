#!/usr/bin/env python3
"""Tiny stand-in for the two Tailscale API calls the tailscale role makes, for the unit tests.

  POST   /api/v2/oauth/token     an OAuth client exchanged for an access token:
                                 client_secret tskey-client-good-0000 gets
                                 tskey-api-oauth-0000; any other, 401
  GET    /api/v2/device/<id>     the device: its nodeId and its MagicDNS name,
  DELETE /api/v2/device/<id>     and the device deleted. 200 with a token this
                                 knows for a device it has, 404 for one it has
                                 not (never given, or deleted already), 403 for
                                 tskey-api-denied-0000, 401 for any other;
                                 given --delete, a DELETE answered so: 503
                                 (deleted, then 503), 503-kept (503 alone),
                                 lost (deleted, then the connection closed
                                 with no answer) or lost-kept (closed alone)
  GET    /fake/deleted           what was deleted, for the tests
  GET    /fake/exchanged         the client ID of every exchange asked for
  GET    /fake/asked             the path of every request made of the API

It never reaches Tailscale: there is no network code but the listener. Plain HTTP, as today's tailscale role's
tests reach it; given --tls with a certificate's file and its key's, it serves HTTPS with that certificate alone, as
the new engine's one transport, which takes an https:// address only, reaches it
(tests/unit/test_aw_tailscale_api.py).

Usage: fake_tailscale_api.py <port> [--tls <certfile> <keyfile>] [--delete <answer>] [<node id>=<machine name>]...
"""

import json
import ssl
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, unquote, urlparse

PORT = int(sys.argv[1])
ARGS = sys.argv[2:]
TLS = ARGS[1:3] if ARGS[:1] == ["--tls"] else None
if TLS is not None:
    ARGS = ARGS[3:]
DELETE_ANSWER = ARGS[1] if ARGS[:1] == ["--delete"] else ""
if DELETE_ANSWER:
    ARGS = ARGS[2:]
TOKENS = {"tskey-api-good-0000", "tskey-api-oauth-0000"}
FORBIDDEN = "tskey-api-denied-0000"
DEVICES = dict(arg.split("=", 1) for arg in ARGS)
DELETED: list = []
EXCHANGED: list = []
ASKED: list = []


class Handler(BaseHTTPRequestHandler):
    def _send(self, status, body):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def _body(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length) if length else b""

    def parse_request(self):
        # Every request of the API's, as sent - the path unnormalised - before anything answers it.
        parsed = super().parse_request()
        if parsed and not self.path.startswith("/fake/"):
            ASKED.append(self.path)
        return parsed

    def do_POST(self):  # http.server API name
        if urlparse(self.path).path != "/api/v2/oauth/token":
            self._send(404, {"message": "not found"})
            return
        form = parse_qs(self._body().decode())
        EXCHANGED.append(form.get("client_id", [""])[0])
        if form.get("client_secret") == ["tskey-client-good-0000"] and form.get("client_id"):
            self._send(200, {"access_token": "tskey-api-oauth-0000", "token_type": "Bearer", "expires_in": 3600})
        else:
            self._send(401, {"message": "invalid client"})

    def _device(self):
        """The device a /api/v2/device/<id> call names, answering for it when it cannot be had; None then."""
        path = urlparse(self.path).path
        device = unquote(path[len("/api/v2/device/") :])
        token = self.headers.get("Authorization", "").removeprefix("Bearer ")
        if token == FORBIDDEN:
            self._send(403, {"message": "access denied"})
        elif token not in TOKENS:
            self._send(401, {"message": "API token invalid"})
        elif device not in DEVICES or device in DELETED:
            self._send(404, {"message": "not found"})
        else:
            return device
        return None

    def do_DELETE(self):  # http.server API name
        if not urlparse(self.path).path.startswith("/api/v2/device/"):
            self._send(404, {"message": "not found"})
            return
        device = self._device()
        if not device:
            return
        if not DELETE_ANSWER.endswith("-kept"):
            DELETED.append(device)
        if DELETE_ANSWER.startswith("503"):
            self._send(503, {"message": "service unavailable"})
        elif DELETE_ANSWER.startswith("lost"):
            self.close_connection = True
        else:
            self._send(200, {})

    def do_GET(self):  # http.server API name
        path = urlparse(self.path).path
        if path == "/fake/deleted":
            self._send(200, DELETED)
        elif path == "/fake/exchanged":
            self._send(200, EXCHANGED)
        elif path == "/fake/asked":
            self._send(200, ASKED)
        elif path.startswith("/api/v2/device/"):
            device = self._device()
            if device:
                self._send(200, {"nodeId": device, "name": f"{DEVICES[device]}.tail1234.ts.net", "hostname": "ubuntu"})
        else:
            self._send(404, {"message": "not found"})

    def log_message(self, *args):
        pass


server = HTTPServer(("127.0.0.1", PORT), Handler)
if TLS is not None:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(TLS[0], TLS[1])
    server.socket = context.wrap_socket(server.socket, server_side=True)
# Given port 0 the system picks a free one, said on stdout: tests/unit/harness.py starts fakes so,
# never on a port it probed and freed, which another xdist worker's fake could take first.
if PORT == 0:
    print(server.server_address[1], flush=True)
server.serve_forever()
