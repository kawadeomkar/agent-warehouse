#!/usr/bin/env python3
"""Tiny stand-in for the GitHub REST API used by Molecule scenarios and unit tests.

Serves the requests the github_projects role makes, with a Link header for
pagination exactly like GitHub's, and points clone URLs at local bare
repositories so the role can be tested without network access:

  /users/<name>          the account (login, id, name, type)
  /users/<name>/repos    the public repositories, with or without a token
  /user                  the account the token belongs to, 401 without one
  /user/repos            every repository of that account, private included
  /repos/<name>/<repo>/branches
                         a repository's branches: main, or none for an empty or fresh one
  /meta                  GitHub's published SSH host keys (a placeholder key)
  /rate_limit            the caller's core budget, GitHub's shape: 5000 with a token, 60 without,
                         each request but this one counted as used; 401 for a token refused
  /users/acme-org        an organisation, which owns no repositories here
  POST /credentials/revoke
                         GitHub's credential revocation: 202 for a body of
                         {"credentials": [...]}, 403 for any authenticated call,
                         as GitHub answers; what it was handed is kept
  /fake/revoked          what /credentials/revoke was handed, for the tests
  /fake/asked            every request made of the API, in order: its method, its path as sent,
                         its X-GitHub-Api-Version header (null without one) and the login its
                         token belongs to (null without one it takes)

A token is a stand-in too: "bad-token" is refused, and anything else is
<name>'s own.

Plain HTTP, as today's role and its tests reach it; given --tls with a certificate's file and
its key's, HTTPS with that certificate alone, its next links https:// too, as the new engine's
one transport, which takes an https:// address only, reaches it (tests/unit/test_aw_github.py).

Usage: fake_github_api.py <port> [--tls <certfile> <keyfile>] <username> <git_root> <repo-spec>...
  repo-spec: name[:fork][:archived][:empty][:fresh][:private]
    empty = never pushed (no pushed_at, as GitHub listed new repositories once); fresh = created and given no
    commit, as GitHub lists one now: its creation's push time, size 0, no branch; private = listed only to its owner
"""

import json
import ssl
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

PORT = int(sys.argv[1])
ARGS = sys.argv[2:]
TLS = ARGS[1:3] if ARGS[:1] == ["--tls"] else None
if TLS is not None:
    ARGS = ARGS[3:]
SCHEME = "http" if TLS is None else "https"
USERNAME = ARGS[0]
GIT_ROOT = ARGS[1]
SPECS = ARGS[2:]
PAGE_SIZE = 2
ACCOUNT = {"login": USERNAME, "id": 4242, "name": "Molecule Tester", "email": None, "type": "User"}
ORG = {"login": "acme-org", "id": 99, "name": "Acme", "email": None, "type": "Organization"}
# The shape of GitHub's /meta, with a key that parses but is nobody's.
META = {"ssh_keys": ["ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMoleculeTestKeyDoNotUse0000000000000000000"]}
# GitHub's core budgets, with a token and without, and a reset time in the future of every test run.
LIMITS = {True: 5000, False: 60}
RESET = 4102444800


def repos(private_too):
    out = []
    for spec in SPECS:
        name, *flags = spec.split(":")
        if "private" in flags and not private_too:
            continue
        out.append(
            {
                "name": name,
                "full_name": f"{USERNAME}/{name}",
                "clone_url": f"file://{GIT_ROOT}/{name}.git",
                "ssh_url": f"file://{GIT_ROOT}/{name}.git",
                "default_branch": "main",
                "fork": "fork" in flags,
                "archived": "archived" in flags,
                "private": "private" in flags,
                "pushed_at": None if "empty" in flags else "2026-01-01T00:00:00Z",
                "size": 0 if "empty" in flags or "fresh" in flags else 12,
            }
        )
    return out


def branches(name, private_too):
    """A listed repository's branches, or None for one this caller is not shown."""
    for repo in repos(private_too):
        if repo["name"] == name:
            return [] if repo["size"] == 0 else [{"name": "main", "protected": False}]
    return None


class Handler(BaseHTTPRequestHandler):
    def _send(self, status, body, headers=()):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def _account(self):
        """Who the Authorization header belongs to, or None without a valid token."""
        auth = self.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            return None
        token = auth[len("Bearer ") :]
        if token == "bad-token":
            return None
        return ACCOUNT

    def _page(self, items, url):
        page = int(parse_qs(url.query).get("page", ["1"])[0])
        chunk = items[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]
        headers = []
        if page * PAGE_SIZE < len(items):
            nxt = f"{SCHEME}://{self.headers['Host']}{url.path}?per_page={PAGE_SIZE}&page={page + 1}"
            headers.append(("Link", f'<{nxt}>; rel="next"'))
        self._send(200, chunk, headers)

    def _asked(self, method, url):
        """Keep the request in ASKED, but one of the fake's own."""
        if not url.path.startswith("/fake/"):
            login = (self._account() or {}).get("login")
            version = self.headers.get("X-GitHub-Api-Version")
            ASKED.append({"method": method, "path": self.path, "version": version, "account": login})

    def _rate_limit(self):
        account = self._account()
        if account is None and self.headers.get("Authorization"):
            self._send(401, {"message": "Bad credentials"})
            return
        login = account and account["login"]
        used = sum(1 for one in ASKED if one["account"] == login and urlparse(one["path"]).path != "/rate_limit")
        core = {"limit": LIMITS[login is not None], "used": used, "reset": RESET, "resource": "core"}
        core["remaining"] = max(core["limit"] - used, 0)
        self._send(200, {"resources": {"core": core}, "rate": core})

    def do_GET(self):  # http.server API name
        url = urlparse(self.path)
        self._asked("GET", url)
        if url.path == f"/users/{USERNAME}":
            self._send(200, ACCOUNT)
        elif url.path == f"/users/{USERNAME}/repos":
            self._page(repos(private_too=False), url)
        elif url.path == f"/users/{ORG['login']}":
            self._send(200, ORG)
        elif url.path == f"/users/{ORG['login']}/repos":
            self._page([], url)
        elif url.path == "/meta":
            self._send(200, META)
        elif url.path == "/rate_limit":
            self._rate_limit()
        elif url.path == "/fake/asked":
            self._send(200, ASKED)
        elif url.path == "/user":
            account = self._account()
            self._send(200, account) if account else self._send(401, {"message": "Bad credentials"})
        elif url.path == "/fake/revoked":
            self._send(200, REVOKED)
        elif url.path == "/user/repos":
            account = self._account()
            if account is None:
                self._send(401, {"message": "Requires authentication"})
            else:
                self._page(repos(private_too=True), url)
        elif url.path.startswith(f"/repos/{USERNAME}/") and url.path.endswith("/branches"):
            name = url.path[len(f"/repos/{USERNAME}/") : -len("/branches")]
            found = branches(name, private_too=self._account() is ACCOUNT)
            self._send(200, found) if found is not None else self._send(404, {"message": "Not Found"})
        else:
            self._send(404, {"message": "Not Found"})

    def do_POST(self):  # http.server API name
        url = urlparse(self.path)
        self._asked("POST", url)
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        if url.path != "/credentials/revoke":
            self._send(404, {"message": "Not Found"})
        elif self.headers.get("Authorization"):
            # GitHub's own rule for this endpoint: it is for anyone, so an
            # authenticated call is refused.
            self._send(403, {"message": "Authenticated requests are not allowed"})
        else:
            try:
                credentials = json.loads(body or b"{}").get("credentials")
            except ValueError:
                credentials = None
            if not isinstance(credentials, list) or not credentials:
                self._send(422, {"message": "Validation failed"})
            else:
                REVOKED.extend(credentials)
                self._send(202, {})

    def log_message(self, *args):
        pass


REVOKED: list = []
ASKED: list = []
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
