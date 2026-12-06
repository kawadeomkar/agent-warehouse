"""The one way a unit test makes an HTTP server: http.server's, bound with no lookup of its address's name, which
http.server's own bind asks socket.getfqdn for and macOS's runner waits seconds on (docs/architecture/testing.md
§11.1; test_aw_guards.py refuses http.server's bind elsewhere in tests/unit/). The standard library alone: the
stand-in claude imports it on a stand-in machine (tests/unit/aw_signins.py).
"""

from __future__ import annotations

import http.server
import socketserver


class Server(http.server.HTTPServer):
    """http.server.HTTPServer, its server_name the address it bound."""

    def server_bind(self) -> None:
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = str(self.server_address[0]), int(self.server_address[1])


class ThreadingServer(socketserver.ThreadingMixIn, Server):
    """http.server.ThreadingHTTPServer, a thread a request, bound as Server is."""

    daemon_threads = True
