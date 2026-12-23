#!/usr/bin/env python3
"""Tiny stand-in for the GitHub REST API used by the unit tests.

Serves the requests layer 2's clones makes, with a Link header for
pagination exactly like GitHub's, and points clone URLs at local bare
repositories so the step can be tested without network access:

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
  /repos/<name>/<repo>   a repository, 404 for one the caller is not shown

Given --app with an App's ID and the file of its public key, a GitHub App installed on every
repository here, answering as GitHub did in experiment X15:

  /users/<name>/installation
                         the App's installation, to the App's JWT alone (RS256, iss the App's ID,
                         issued by now, its end at most ten minutes ahead): 401 for any other
  POST /app/installations/<id>/access_tokens
                         a token of the installation (ghs_), for an hour, narrowed to the
                         repositories named and to the permissions asked (the App's own,
                         contents: write and metadata: read, where none is asked); 422 for a
                         name the installation does not hold, or a permission beyond the App's.
                         The token has GitHub's shape (experiment X78): ghs_, the App's ID, _,
                         then a JWT's three parts, 390 characters with _, . and - in them
  /installation/repositories
                         the repositories a minted token reaches
  /<name>/<repo>.git/info/refs?service=git-<upload|receive>-pack, POST /<name>/<repo>.git/git-<...>-pack
                         git's fetch and push over smart HTTP, the token as Basic's password: 401
                         asking for one without, but for a fetch of a repository not private under
                         --public-read; git upload-pack or receive-pack on the bare
                         repository in <git_root>

A minted token reaches only its repositories: any other is 404, as GitHub answers, on the API and on
git's fetch and push alike, and /user is 403, an installation's token being no account's. It fetches
and clones with contents: read, as X15's read token cloned; its push is 403 "Write access to
repository not granted." unless it was minted with contents: write.

Given --manifest after --app, with a code and the file of the App's private key, the manifest
flow that made that App, as X15 met it:

  POST /settings/apps/new?state=<state>
                         GitHub's page the owner's browser posts a manifest to, and the App made
                         at once: 302 to the manifest's redirect_url with the code and that state;
                         422 for a form with no manifest GitHub would take
  POST /app-manifests/<code>/conversions
                         the App, with no credential: 201 with its ID, slug, client_id,
                         client_secret, webhook_secret, pem (the key file's) and owner, once; 404
                         for any other code, or the code a second time

A token is a stand-in too: "bad-token" is refused, and anything else is
<name>'s own.

Plain HTTP, as today's role and its tests reach it; given --tls with a certificate's file and
its key's, HTTPS with that certificate alone, its next links https:// too, as the new engine's
one transport, which takes an https:// address only, reaches it (tests/unit/test_aw_github.py).

Usage: fake_github_api.py <port> [--tls <certfile> <keyfile>] [--public-read] [--app <id> <public-key-file>
         [--manifest <code> <private-key-file>]] <username> <git_root> <repo-spec>...
  --public-read: a fetch of a repository not private is served with no token, as GitHub serves a public one's (the
    on scenario's release, card L20i); without it, every fetch asks for one
  repo-spec: name[:fork][:archived][:empty][:fresh][:private]
    empty = never pushed (no pushed_at, as GitHub listed new repositories once); fresh = created and given no
    commit, as GitHub lists one now: its creation's push time, size 0, no branch; private = listed only to its owner
"""

import base64
import json
import secrets
import ssl
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlparse

PORT = int(sys.argv[1])
ARGS = sys.argv[2:]
TLS = ARGS[1:3] if ARGS[:1] == ["--tls"] else None
if TLS is not None:
    ARGS = ARGS[3:]
PUBLIC_READ = ARGS[:1] == ["--public-read"]
if PUBLIC_READ:
    ARGS = ARGS[1:]
APP = ARGS[1:3] if ARGS[:1] == ["--app"] else None
if APP is not None:
    ARGS = ARGS[3:]
MANIFEST = ARGS[1:3] if APP is not None and ARGS[:1] == ["--manifest"] else None
if MANIFEST is not None:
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
INSTALLATION = 7
TOKEN_LIFE = 3600
TOKEN_LENGTH = 390
JWT_LIFE = 600
NOT_HELD = "There is at least one repository that does not exist or is not accessible to the parent installation."
SLUG = "agent-warehouse-fake"
MANIFEST_NEEDS = {"name": str, "url": str, "redirect_url": str, "public": bool, "default_permissions": dict}
# The permissions of the App X15 made, which a token minted with none asked has.
GRANTED = {"contents": "write", "metadata": "read"}
LEVELS = {"read": 1, "write": 2}
NOT_GRANTED = "The permissions requested are not granted to this installation."
RECEIVE = "git-receive-pack"
SERVICES = (RECEIVE, "git-upload-pack")


def jwt_taken(token):
    """Whether token is the App's JWT as GitHub takes one: RS256 by the App's key, iss its ID, issued by now, and
    live, its end at most ten minutes ahead."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding

    if APP is None or token.count(".") != 2:
        return False
    try:
        head, claims, signature = (base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)) for part in token.split("."))
        head, claims = json.loads(head), json.loads(claims)
        if not isinstance(claims, dict):
            return False
        key = serialization.load_pem_public_key(open(APP[1], "rb").read())
        key.verify(signature, token.rpartition(".")[0].encode(), padding.PKCS1v15(), hashes.SHA256())
    except (InvalidSignature, ValueError):
        return False
    now, iat, exp = time.time(), claims.get("iat"), claims.get("exp")
    if head != {"alg": "RS256", "typ": "JWT"} or str(claims.get("iss")) != APP[0]:
        return False
    if not isinstance(iat, int) or not isinstance(exp, int):
        return False
    return iat <= now < exp <= now + JWT_LIFE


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


def minted_token():
    """A token of an installation as GitHub now mints one: ghs_<App ID>_<header>.<claims>.<signature>, 390 long."""

    def part(value):
        return base64.urlsafe_b64encode(json.dumps(value).encode()).rstrip(b"=").decode()

    now = int(time.time())
    claims = {"aud": "ghs", "exp": now + TOKEN_LIFE, "iat": now, "iss": APP[0], "jti": secrets.token_hex(8)}
    made = f"ghs_{APP[0]}_{part({'alg': 'RS256', 'typ': 'JWT'})}.{part(claims)}."
    return made + ("_-" + secrets.token_urlsafe(TOKEN_LENGTH))[: TOKEN_LENGTH - len(made)]


class Handler(BaseHTTPRequestHandler):
    def _send(self, status, body, headers=()):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def _bytes(self, status, body, kind="text/plain", headers=()):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _pushed_with(self):
        """The token a git client sends as Basic's password, or None without one."""
        auth = self.headers.get("Authorization", "")
        if not auth.startswith("Basic "):
            return None
        try:
            return base64.b64decode(auth[len("Basic ") :]).decode().partition(":")[2] or None
        except ValueError:
            return None

    def _git(self, url, body):
        """git's fetch or push of /<owner>/<repo>.git as GitHub answers it (X15): under --public-read, a fetch of a
        repository not private with no token, as a public one is cloned; else 401 asking for a token without one; 404
        for a repository the token does not reach; 403 for a push by a minted token without contents: write; else git
        upload-pack's or receive-pack's own answer from the bare repository."""
        owner, _, rest = url.path[1:].partition("/")
        name, _, tail = rest.partition(".git/")
        service = parse_qs(url.query).get("service", [""])[0] if tail == "info/refs" else tail
        if service not in SERVICES:
            self._bytes(404, b"Not Found\n")
            return
        token = self._pushed_with()
        listed = {repo["name"] for repo in repos(private_too=False)}
        public = PUBLIC_READ and token is None and service != RECEIVE and name in listed
        if not public and (token is None or token == "bad-token"):
            self._bytes(401, b"Authentication failed\n", headers=[("WWW-Authenticate", 'Basic realm="GitHub"')])
            return
        held = MINTED.get(token)
        names = {repo["name"] for repo in repos(private_too=True)}
        live = held is not None and held["expires"] > time.time()
        if owner != USERNAME or name not in names or (held is not None and (not live or name not in held["names"])):
            self._bytes(404, b"Repository not found.\n")
            return
        if service == RECEIVE and held is not None and held["permissions"].get("contents") != "write":
            self._bytes(403, b"Write access to repository not granted.\n")
            return
        argv = ["git", service[len("git-") :], "--stateless-rpc"]
        bare = f"{GIT_ROOT}/{name}.git"
        if tail == "info/refs" and body is None:
            said = subprocess.run([*argv, "--advertise-refs", bare], capture_output=True, check=False)
            line = f"# service={service}\n".encode()
            advertised = f"{len(line) + 4:04x}".encode() + line + b"0000" + said.stdout
            self._bytes(200, advertised, f"application/x-{service}-advertisement", [("Cache-Control", "no-cache")])
        elif tail == service and body is not None:
            said = subprocess.run([*argv, bare], input=body, capture_output=True, check=False)
            self._bytes(200, said.stdout, f"application/x-{service}-result", [("Cache-Control", "no-cache")])
        else:
            self._bytes(404, b"Not Found\n")

    def _token(self):
        auth = self.headers.get("Authorization", "")
        return auth[len("Bearer ") :] if auth.startswith("Bearer ") else None

    def _account(self):
        """Who the Authorization header belongs to, or None without a valid token: never an App's JWT or token."""
        token = self._token()
        if token is None or token == "bad-token" or token.startswith("ghs_") or token.count(".") == 2:
            return None
        return ACCOUNT

    def _reached(self):
        """The repositories a minted token reaches, by name, or None for any other caller."""
        token = self._token() or ""
        held = MINTED.get(token)
        return None if held is None or held["expires"] <= time.time() else held["names"]

    def _shown(self, name):
        """name's repository where the caller is shown it, else None: a minted token's own alone."""
        reached = self._reached()
        found = [repo for repo in repos(private_too=reached is not None or self._account() is ACCOUNT)]
        found = [repo for repo in found if repo["name"] == name]
        if reached is not None and name not in reached:
            return None
        return found[0] if found else None

    def _app(self, url):
        if not jwt_taken(self._token() or ""):
            self._send(401, {"message": "A JSON web token could not be decoded"})
        elif url.path == f"/users/{USERNAME}/installation":
            self._send(200, {"id": INSTALLATION, "account": ACCOUNT, "repository_selection": "all"})
        else:
            self._send(404, {"message": "Not Found"})

    def _mint(self, body):
        if not jwt_taken(self._token() or ""):
            self._send(401, {"message": "A JSON web token could not be decoded"})
            return
        try:
            asked = json.loads(body or b"{}")
        except ValueError:
            asked = None
        if not isinstance(asked, dict):
            self._send(400, {"message": "Problems parsing JSON"})
            return
        named = asked.get("repositories")
        held = {repo["name"]: repo for repo in repos(private_too=True)}
        if named is not None and (not isinstance(named, list) or not all(name in held for name in named)):
            self._send(422, {"message": NOT_HELD})
            return
        permissions = asked.get("permissions") or GRANTED
        if not isinstance(permissions, dict) or not all(
            LEVELS.get(level, 3) <= LEVELS.get(GRANTED.get(kind), 0) for kind, level in permissions.items()
        ):
            self._send(422, {"message": NOT_GRANTED})
            return
        token = minted_token()
        expires = time.time() + TOKEN_LIFE
        names = list(held) if named is None else list(dict.fromkeys(named))
        MINTED[token] = {"names": set(names), "expires": expires, "permissions": dict(permissions)}
        said = {
            "token": token,
            "expires_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(expires)),
            "permissions": dict(permissions),
            "repository_selection": "all" if named is None else "selected",
        }
        if named is not None:
            said["repositories"] = [held[name] for name in names]
        self._send(201, said)

    def _made(self, url, body):
        """GitHub's page the manifest is posted to, the App made at once: back to its redirect_url with the code."""
        form = parse_qs(body.decode("utf-8", "replace"))
        state = parse_qs(url.query).get("state", [""])[0]
        try:
            manifest = json.loads(form.get("manifest", [""])[0])
        except ValueError:
            manifest = None
        taken = isinstance(manifest, dict) and all(isinstance(manifest.get(k), t) for k, t in MANIFEST_NEEDS.items())
        if not taken or not manifest["redirect_url"].startswith(("http://127.0.0.1:", "https://")):
            self._send(422, {"message": "Invalid manifest"})
            return
        back = manifest["redirect_url"] + "?" + urlencode({"code": MANIFEST[0], "state": state})
        self.send_response(302)
        self.send_header("Location", back)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _converted(self, code):
        """The App the code names, once, with no credential; 404 for another code or a code converted already."""
        if code != MANIFEST[0] or code in CONVERTED:
            self._send(404, {"message": "Not Found"})
            return
        CONVERTED.append(code)
        app = {"id": int(APP[0]), "slug": SLUG, "name": SLUG, "owner": ACCOUNT}
        secret = {"client_id": "Iv1." + secrets.token_hex(8), "client_secret": secrets.token_hex(20)}
        secret.update(webhook_secret=secrets.token_hex(20), pem=open(MANIFEST[1]).read())
        self._send(201, {**app, **secret, "permissions": {"contents": "write", "metadata": "read"}, "events": []})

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
        if url.path.endswith(".git/info/refs"):
            self._git(url, None)
        elif url.path == f"/users/{USERNAME}":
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
        elif url.path == "/user" and self._reached() is not None:
            self._send(403, {"message": "Resource not accessible by integration"})
        elif url.path == "/user":
            account = self._account()
            self._send(200, account) if account else self._send(401, {"message": "Bad credentials"})
        elif url.path.endswith("/installation") and url.path.startswith("/users/"):
            self._app(url)
        elif url.path == "/installation/repositories":
            reached = self._reached()
            if reached is None:
                self._send(401, {"message": "Bad credentials"})
            else:
                shown = [repo for repo in repos(private_too=True) if repo["name"] in reached]
                self._send(200, {"total_count": len(shown), "repositories": shown})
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
            reached = self._reached()
            found = branches(name, private_too=reached is not None or self._account() is ACCOUNT)
            found = None if reached is not None and name not in reached else found
            self._send(200, found) if found is not None else self._send(404, {"message": "Not Found"})
        elif url.path.startswith(f"/repos/{USERNAME}/") and url.path.count("/") == 3:
            found = self._shown(url.path[len(f"/repos/{USERNAME}/") :])
            self._send(200, found) if found is not None else self._send(404, {"message": "Not Found"})
        else:
            self._send(404, {"message": "Not Found"})

    def do_POST(self):  # http.server API name
        url = urlparse(self.path)
        self._asked("POST", url)
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        if url.path == f"/app/installations/{INSTALLATION}/access_tokens":
            self._mint(body)
        elif MANIFEST is not None and url.path == "/settings/apps/new":
            self._made(url, body)
        elif MANIFEST is not None and url.path.startswith("/app-manifests/") and url.path.endswith("/conversions"):
            self._converted(url.path[len("/app-manifests/") : -len("/conversions")])
        elif url.path.endswith(tuple(f".git/{service}" for service in SERVICES)):
            self._git(url, body)
        elif url.path != "/credentials/revoke":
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
MINTED: dict = {}
CONVERTED: list = []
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
