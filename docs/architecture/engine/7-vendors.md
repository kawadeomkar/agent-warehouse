# 16.7 `vendors/` — one HTTPS transport, Tailscale's calls, verified downloads

`lib/claude_vm/vendors/` is where the vendors' side goes: one HTTPS transport, which the Proxmox client uses too,
the computer's certificates, which it uses too where a host keeps no anchor, Tailscale's and GitHub's calls, and
downloads held to their vendor's signature or digest. It imports `schema/`, `secret.py` and, of `lib/claude_vm/`'s own modules, what `REUSED` names
(`text`, to make what a peer said one line, and `openpgp`, to check a vendor's signature, in `downloads.py` alone); of
other packages, `certifi`, in `trust.py` alone. It imports nothing of `engine/`, `cli/` or `control/`, and no
pydantic.

**One transport: `transport.py`.** Every HTTPS request the engine sends goes through
`Transport(base_url, context, user_agent, connect=5, read=30, most=16 MiB, proxy=None, peer_check=None)`, and its
`request(method, path, headers, query, form, json, stream, deadline)` returns an `Answer(status, headers, body,
reason)`, the reason being the status line's words as the server sent them, which its caller makes plain before it says
any of them (the Proxmox client's refusals quote Proxmox's, which is where Proxmox puts them). It
is written over `http.client` and `ssl` alone, so three things hold by construction. It follows no redirect: a 3xx is
an answer. It reads no certificate variable, no netrc and no proxy variable, because the caller builds the
`ssl.SSLContext` its connections verify with and gives it the proxy too. And it takes an `https://` address only. It
builds no context and reads no setting.

- **The peer's certificate.** `peer_check`, a function of the peer's certificate as DER, is called after each new
  connection's handshake and before anything is written on it. Its raising ends the call as `PeerRefused`, with
  nothing sent. This is the one way into the connection that the Proxmox client's pin uses.
- **A certificate that does not verify** against the caller's context is `Untrusted`, an `Unreachable` of its own, so
  that a caller can tell it from a connection refused, and one that catches `Unreachable` still catches it. It is not
  tried again, and nothing was sent. Its `reason` is what OpenSSL said of the certificate and its `code` OpenSSL's
  verify code. Where the code says OpenSSL knows no issuer it trusts (`UNKNOWN_ISSUER`: no issuer found, a
  self-signed certificate or one in the chain, the first certificate unverifiable), the sentence says what to do where
  a root of the person's own signed it, such as a company's: add that root to the file of PEM certificates the setting
  `tls_ca_file` names, which is added to `certifi`'s list. For any other failure, a wrong name or an expired
  certificate among them, where a root is no remedy, it gives the reason alone. A copy or a pickle of it is made again
  from the two, and says its sentence once.
- **A proxy** is an `http://host:port` URL or none, with a user and password where the URL holds them, held as a
  `Secret` from the moment the URL is read and sent as the CONNECT's Basic credentials to the proxy alone, revealed in
  the one call that writes the CONNECT's head. The connection is a CONNECT tunnel, asked for and read by the
  transport itself, so TLS and the peer's check are end to end with the server, and the proxy sees the server's name
  and port and nothing else. Of the proxy's answer only its status is ever said, never its words. Another scheme,
  `socks5://` or `https://`, is refused by name, as `requests` refuses SOCKS without its extra package. No
  message quotes the URL, which may hold a password.
- **Bounded.** An answer's body is held to `most` bytes and read no further (`TooLarge`). Every wait is held to
  `connect` or `read` seconds. A whole call, its tries and their pauses included, is held to `deadline` (120 s where
  none is given). Every step of making a connection obeys it: each of the name's addresses in turn, each for at most
  `connect` (where `socket.create_connection` would give every address the whole limit), an address whose family the
  system cannot open passed over as `socket.create_connection` passes it, a proxy's CONNECT and the head of its
  answer, read a byte at a time and held to 64 KiB, and the TLS handshake. So does every read and every send of the
  connection, so a server or a proxy that drips its answer is cut off too. `http.client` is handed the connection
  made, and never makes one itself. Only the name's lookup is not held to the deadline: the system's resolver alone
  bounds it. A socket made for a connection that is not kept is closed however the making ends, a Ctrl-C included.
- **Sent once.** A GET or HEAD is tried again, at most three times in all, after 0.5 s and then 1 s, when its
  connection could not be made or was dropped, when its answer was cut short, or when the answer is 502, 503 or 504.
  Any other method is sent once. A failure once its request has left is `Unknown`, never a second send, and its
  caller reads the state to know. Before a request is written on a kept connection, one whose far end has closed it is
  put aside, which costs no try.
- **A body cut short is no answer.** A body that ends before its `Content-Length` is "the answer was cut short", as
  one that ends part way through a chunk is: `http.client`'s read takes the early end for the body's end and says
  nothing (its own comment says it ideally would), so the transport compares what is left of the length once the read
  has ended. A GET is then tried again, and a write is `Unknown`. So a JSON read meets a GET tried again, and after
  three short answers `Unreachable`, never `Malformed`; and a download's document, the transport's `Unreachable` in
  the same way, never a signature or a digest that does not verify for part of a body.
- **Closed, it sends nothing more.** `close()` marks the transport closed, never to open again: a request started
  after it is `Closed`, nothing sent, and one still under way on another thread - a call its caller let go, as a
  stopping run leaves a poll's thread - ends at its first error, never tried again and never given a new connection.
  Without the mark, the closed connection's error read as a dropped one, and a `GET` that carries a token went out
  again after its caller had stopped. `close()` closes only a connection no request is under way on. One that a
  request is being written on, or its answer read from, it **shuts down** (the system's shutdown of both ways under the
  TLS socket, never `SSLSocket.shutdown`, which takes the TLS state from under the read using it), which wakes that
  thread's read or send at once, and leaves the socket to be closed once its request has ended. A socket closed
  under a wait frees its number while the wait goes on: on Linux, nothing wakes a read blocked on a socket another
  thread closes, and at its limit the read takes the bytes of whatever socket or pipe took the number next and writes
  a TLS alert onto its connection. The decision is made under the lock a request takes its connection under, so
  a connection is either found in use and shut down, or found idle and closed before any request can take it; a kept
  connection is taken before its far end is looked at, so that the look, a poll of its socket's number, is never made
  on a socket `close()` closed; before the take nothing reads its socket, and the take reads it under that lock, so
  that a `close()` that found it idle and let it go just before is that request's `Closed`, and once taken it is busy,
  so that `close()` only shuts it down and every later read of it meets the socket the take found; and a connection
  still being made is refused as `Closed` once made.
- **One place closes a socket.** A connection's socket is closed by `_forget` alone, once no request is under way on
  it, and only after it is taken out of what the transport holds, under the same lock: `close()` shuts down only a
  connection it finds there, so its shutdown never meets a close. The socket `http.client` is handed (`_Wire`) closes
  nothing of itself: `http.client`'s close of it, as it lets it go for an answer's `Connection: close` or after a
  connection error, and an answer's close of what it read, are marks that leave it open for `_forget`.
- **A cut is said as one.** A request whose send or read `close()` shut down is cut, whatever the shutdown made the
  send or the read raise - on Linux almost never a clean end: a TLS read meets the end of the stream, tries to send
  its alert on a socket shut for writing and fails, "Broken pipe", or meets "Connection reset by peer" - and an answer
  read so is never handed back, since one that ends with its connection would seem to end there. A `GET`'s is
  `Unreachable`, "the transport was closed while the request was under way" (`CUT`), words true of every road a cut
  takes - its request still being written, its answer awaited or being read - and any other method's `Unknown`, in
  the same words first. **The mark is an attribute**, `TransportError.closed`: true for `Closed` and for a cut, false
  for every other failure, the peer's or the network's, a try's own failure with the close after that try has ended
  among them (a close that comes before it has ended, while its connection is still taken, cuts it, as any other), so
  a caller tells the run's own close by it and never by words; a copy or a pickle keeps it. A `GET` whose next try
  a close forestalls - its connection dropped or its answer 502, 503 or 504, the transport closed before the pause or
  during it - is `Closed`: the close is what ended the call.
- **A secret is never said.** A header's value may be a `Secret`, or a tuple or list of `str` and `Secret` parts, as
  the Proxmox client's `PVEAPIToken=<id>=<secret>` is; and a form's value may be a `Secret`, or a list or tuple of
  values that may be, as Tailscale's `client_secret` is. A `Secret` is revealed in `_plain` and nowhere else, for the
  header it is put in, the form it is encoded in or the CONNECT a proxy's credentials are written into, and no frame an
  error is raised through holds the plain text in a name. A `Secret` anywhere else is refused, never sent as its mark:
  deeper in a form (in a list of a list, a mapping, a name), anywhere in a query, at any depth, since it would be sent
  in the request's line, and in JSON, which refuses it.
  Every header is held to what `http.client` sends as it is (a name that is an HTTP token, a value of visible ASCII)
  before a byte of the request is made, and anything else is `NotMade`, "the request could not be made", because
  `http.client`'s own words quote the header. What `http.client` raised of an answer is said by what it means ("it
  answered something that is no HTTP", "the answer was cut short"), never in its words, which quote the answer's
  status line, and so a header a server or a proxy that inspects TLS echoed there. Each error (`Unreachable`,
  `Untrusted`, `TimedOut`, `TooLarge`, `Unknown`, `PeerRefused`, `NotMade`) is raised after the handler that caught
  its cause has ended, so it carries no cause that could quote one.
- **Threads.** The class is blocking and safe to call from several threads, with one connection kept for each thread.
  A caller on an `asyncio` loop uses `asyncio.to_thread`.

**The proxy: `proxy.py`.** `choose(setting, environ, url)` gives the proxy for one URL, reading only the `environ` it is
given. With the setting `network_proxy` at `environment`, its default, it is the one the environment names by
`requests`' rule, the one a person behind a proxy expects of a Python program.

- It takes the `https` entry of the environment's proxies, else the `all` entry: `HTTPS_PROXY`, `ALL_PROXY` and their
  lower-case forms, the lower-case one first. A value with no scheme is an `http://` proxy.
- It takes none where `no_proxy` or `NO_PROXY` names the host: by its name, by a suffix at a dot, by `*`, or, for an
  IPv4 address, by the address or a CIDR range that holds it.
- Where the environment names no proxy at all, it reads macOS's network settings as the standard library reads them,
  with their exceptions. Linux has no such settings.

With `none` there is no proxy, whatever the environment says: the stricter form, and an opt-in. With an `http://` URL,
it is that proxy. A URL the setting names has a host and no user or password, which a file of settings, a run's record
and what `settings` prints would hold in the clear: `setting_refusal`, the one check of the setting, which `choose`
makes and `fleet/overrides.py`'s `typed` makes of every value a file or `--set` gives it, refuses one by the setting's
name and never says it. A proxy that needs them is given as `HTTPS_PROXY` in the environment, read at `environment`,
whose user and password the transport holds as a `Secret`. Of `urllib.request` it calls only the readers that take what
they read as an argument (`proxy_bypass_environment`) or read the system's settings (macOS's `getproxies_macosx_sysconf`
and `proxy_bypass_macosx_sysconf`), which typeshed does not declare, so each call's line silences Pyrefly's
`missing-attribute` alone. It never calls `getproxies` or `proxy_bypass` themselves, which read the process's own
environment, and it never uses an opener.

`tests/unit/test_aw_transport.py` runs the transport against TLS servers it starts on loopback, with the certificates
`tests/unit/pki.py` makes, and against a stand-in CONNECT proxy, which also refuses a tunnel, or drips its answer to the
CONNECT a byte at a time. A server that echoes the token in a status line `http.client` cannot read shows no error
saying it. A read another thread left on a server that holds what it would send next - its answer, a body sent with its
length, a body that ends with its connection - ends at once when the transport is closed, well inside its limit, and
the socket pairs the process opens meanwhile, the first of which takes the number of a socket closed under the read,
keep every byte sent to them and are sent none; so does a send waiting on full buffers; each is said in `CUT`'s words
with the mark, and an answer that seemed to end whole on a socket shut down is handed back for neither a `GET` nor a
`POST`. A body of 10 bytes under a `Content-Length` of 100, with and with no TLS `close_notify`, is no answer: a `GET`
is asked three times, or answered whole on its second try, and a `POST` is `Unknown`. A kept connection is taken before
its far end is looked at, and a `close()` just before the take, stood in for at its entry, makes the request `Closed`.
A `GET`'s last try dropped and a `POST` dropped, each with the close once that try has ended, are unmarked, in their
own words; a `GET` whose pause before its next try is held until the transport is closed is `Closed`. A `_Wire`
closes nothing,
and on every road a connection's socket is let go by - kept, an answer's `Connection: close`, a connection dropped, a
kept one the server closed - it is closed only once the transport holds it no more. It holds four rules over the new
engine's modules.
Only `transport.py` imports `http.client` or wraps a socket. Only `proxy.py` imports `urllib.request`, and only for
those readers. No module names a certificate variable. And `reveal(` appears once in the transport. It also holds the
modules that hand the transport a `peer_check` to a list, `PEER_CHECKS`, each with why, found by the calls of
`Transport` that pass one: by keyword, through `*` or `**`, or as the eighth argument.

**The computer's certificates: `trust.py`.** GitHub, Tailscale and the download servers are verified against `certifi`'s
list, named by its path, the same on every system, with the file of PEM certificates the computer's setting
`tls_ca_file` names added to it, never put in its place; and so is the Proxmox API wherever its host keeps no anchor
(16.5). `files(setting)` gives the files in the order they are loaded, `certifi`'s and then the setting's where it is
set and not empty, and `context(setting)` makes the context the transport is given. Neither the system's store nor
`SSL_CERT_FILE`, `SSL_CERT_DIR` or `REQUESTS_CA_BUNDLE` is read: `tls_ca_file` is the one way to add a root, such as a
company's, and the refusal of a certificate whose issuer is unknown (`Untrusted`) says to add it there. It adds, so a
person behind a proxy that inspects TLS keeps every vendor the proxy does not inspect; what it gives up is narrowing the
vendors' trust to roots of one's own.

- **Those files, and nothing else.** The context is made by hand, a client context with each file loaded by
  `load_verify_locations`, and never the standard library's ready-made one, which loads the interpreter's own store
  where it is given no file (a store the environment's variables change) and reads the environment for a file to log
  the session's keys to. Nothing of the environment is read, macOS's keychain is never asked, and there is no table of
  each system's paths.
- **Checked as Python's own context checks.** The server's name is checked and a certificate required. The flags
  that the standard library's ready-made context, and `requests` on it, set are set by hand, since a context
  made by hand has neither: strict checking, and a chain that may end at an intermediate a file holds. So a CA with no
  keyUsage, as Proxmox VE 8 makes one, does not verify.
- **A file that cannot be used** (not there, not readable, or holding no certificate, such as a revocation list alone,
  each file told by a context of its own, so that one holding only certificates `certifi`'s list already has is no
  fault) is `Unusable`: the setting's file with a sentence that names `tls_ca_file`, and `certifi`'s, or `certifi`
  missing, with the remedy the command line gives for any package its environment lacks, `aw install`.
- **The proxy is not this module's.** `proxy.choose` gives it to the transport beside this context.
- **The one context.** Of the new engine, only `trust.py` makes a TLS context, gives one roots or sets its checks:
  the transport takes any `ssl.SSLContext`, so a module that made its own could hand it one that checks nothing. The
  Proxmox client's pin (16.5) is the other, with its reason: the host's anchor alone, made by
  `lib/claude_vm/trust.py`'s `anchored_context`, which `pin.py` binds alone, never the module, so that nothing reaches
  the rest of `trust` through its names. The reused modules that make a context are a door the names cannot see,
  so the rule holds imports too: of the new engine, only the modules `CONTEXTS` names import `trust`,
  which makes contexts, or any module the new engine may reuse that makes one or imports one that does; no module takes
  `trust` from a module `CONTEXTS` names; and those take names of the reused modules, never a module whole. And no module of the new engine, those two included, names the interpreter's own store.
- **What the rules cannot see.** They hold what a module writes, by any written spelling, and what it imports. A name
  built at run time (`getattr` of a string made there, `sys.modules`, `import_module` of a relative name or a
  variable), a keyword `check_hostname=False` handed to a function, and the standard library's own TLS clients
  (`urllib.request.urlopen`, `xmlrpc.client`, `ftplib`, `smtplib`, `imaplib`, `poplib`), which make the interpreter's
  ready-made context where they are called, are past them: a reviewer looks for those.

`tests/unit/test_aw_vendor_trust.py` reaches TLS servers on loopback through the transport with such a context. A
server signed by a root in the setting's file alone verifies, and so does one signed by a root of `certifi`'s, stood in
for, with the setting set to another root. It puts a server's root in either half of the interpreter's own store, the
file `SSL_CERT_FILE` names or the folder `SSL_CERT_DIR` names, there under its subject's hash as OpenSSL reads a folder
(`openssl x509 -subject_hash`, the case skipped where there is no `openssl`), with `REQUESTS_CA_BUNDLE` and
`CURL_CA_BUNDLE` naming it too. It shows that the context, of `certifi`'s file alone or with a root of another subject,
which OpenSSL would look past to any other source, still refuses that server, and that the refusal names
`tls_ca_file`; and that a certificate of another name, or one that has expired, is refused with OpenSSL's reason alone.
It sets every certificate variable to a trap to show that neither the files chosen nor what they load changes. It
holds three rules: no module of the new engine names the standard library's ways to the interpreter's store or its
paths (`DEFAULT_STORE`: `create_default_context`, `load_default_certs`, `set_default_verify_paths`,
`get_default_verify_paths`); of the new engine only `trust.py` imports `certifi`; and of the new engine only the
modules `CONTEXTS` names, each with why, name what makes a TLS context or gives one roots (`MAKERS`: `SSLContext`, the
ready-made and unverified ones, `get_server_certificate`, `load_verify_locations`, `load_default_certs`,
`set_default_verify_paths`, by any written spelling but as a type; and a call's `ssl=True`, asyncio's way to a ready-made
one), set one of its checks (`CHECKS`: `check_hostname`, `verify_mode`, `verify_flags`, `hostname_checks_common_name`),
or import the reused modules that do (`REUSED_CONTEXTS`, `trust` alone, which a test holds to every reused module that
makes a context or imports one that does).

**Tailscale's calls: `tailscale.py`.** `Tailscale(base_url, tls_ca_file=None, proxy=None)` is the client of Tailscale's
API at the address its caller gives (the setting `tailscale_api_url`, `https://api.tailscale.com`), on the one transport,
with the context `trust.context(tls_ca_file)` makes and the proxy `proxy.choose` gave. It makes the three calls 2.x's
release made (the role's `api_delete.yml`, which K28 deleted), and no other:

- `access_token(client_id, client_secret)`: `POST /api/v2/oauth/token`, the OAuth client's ID and secret as form
  fields with `grant_type=client_credentials`, OAuth's grant for a client's own credentials, which Tailscale's own Go
  client sends too. The access token it answers, which lasts an hour, is a `Secret` from the moment it is read, in a
  frame of its own that has ended before any error is raised, so that no frame a `Malformed` goes through holds it
  plain. The client secret is a `Secret`, and so may the ID be, as the vault holds it: each is a form's value the
  transport reveals, so this module adds no entry to `REVEALS`.
- `device(token, node_id)`: `GET /api/v2/device/<node ID>`, the device as a `Device(node_id, name, hostname)`, its
  MagicDNS name and its host name each made one line of plain text; `None` for a 404, a device that is not there.
- `delete_device(token, node_id)`: `DELETE /api/v2/device/<node ID>`, sent once: `True` where it deleted the device
  (200, 204), `False` for a 404, a device deleted already or in a tailnet the token does not reach.

The token of the last two is the one an OAuth client was exchanged for, or an API access token held as it is, a
`Secret` either way, sent as a Bearer token. A base address written with the API's own path,
`https://api.tailscale.com/api/v2`, as Tailscale's documentation writes it, has that path taken off, where the path put
on twice would read every device as gone already.

- **The node's ID** is what a machine reported, and an access token may delete any device of the tailnet: it goes
  into a path only once it is held whole, with `fullmatch`, to `NODE_ID`, letters and digits, the pattern of
  `tailscale_node_id_pattern`, so that no `/` or `..` takes the token to another endpoint. One that is not is
  `NotANodeId`, with nothing sent, whose sentence shows what was given as JSON, cut, so that a newline is seen. The
  machine chose its length: every error says an ID cut at 200 characters (`SHOWN`), and the
  path holds it whole.
- **Refusals.** A 401 or a 403 is `Denied`, by its status alone; why a 403 refused a device is the release workflow's
  to say, which knows which credential the token is. Any other answer but the call's own is `Refused`, with
  Tailscale's words - its JSON's `message`, an OAuth error's `error_description` or
  `error`, else its status line's - the secrets the call sent struck from them as they came and again once made plain,
  before they are cut (`Secret.struck`), so that a peer that echoes one has none of it said. A 3xx is one, never
  followed. A 200 that is not the answer asked for is `Malformed`, and never quoted: an exchange's body holds a token.
  The transport's own errors pass as they are: a deletion that left with no answer is its `Unknown`, never sent again,
  which the workflow settles by reading the device. Each error survives a copy and a pickle (`__reduce__`), made again
  from what it was made of and saying its sentence once, as the transport's `Untrusted` and the Proxmox client's
  `Denied` and `Refused` do.
- **Not here.** Which device a release may delete (destroy's rules of its name), which credential is used where none is
  held (open, in the standalone resolutions' section 7), and what is said to a person are the release workflow's. No
  key is minted for a join: a join takes the vault's `tailscale_auth_key`.

`tests/unit/test_aw_tailscale_api.py` runs each call against `tests/molecule/fake_tailscale_api.py`, which serves
HTTPS when given a certificate and its key (`--tls`) and plain HTTP to the other tests, its certificate's CA
standing in for one of `certifi`'s roots: the exchange, the read, the deletion and its 404, and each refusal. It holds
that an ID with a slash, a newline or a dot never reaches the fake (its `/fake/asked` lists every request made of the
API), that `NODE_ID` is the role's pattern by its text and by its answer for every ID tried, that a base address with
`/api/v2` reads devices, and that a certificate that does not verify sends nothing; and, through a stand-in transport,
a redirect, a body that is no answer with no frame holding the token, a long ID cut where it is said and sent whole,
each error through a copy and a pickle, and Tailscale's words echoing the client secret or a token, which no error
says.

**GitHub's calls: `github.py`.** `GitHub(base_url="https://api.github.com", tls_ca_file=None, proxy=None)` is the
client of GitHub's REST API at the address its caller gives, GitHub's or an Enterprise server's with its path
(`https://ghe.example/api/v3`), on the one transport, with the context `trust.context(tls_ca_file)` makes. Every
request carries `Accept: application/vnd.github+json`, `X-GitHub-Api-Version: 2026-03-10` (`VERSION`, pinned: a
request with none gets `2022-11-28`; the version's list of breaking changes was not read, so the fake is written from
its reference and a live check belongs on a release's hand list), the transport's `User-Agent`, and, where a token is
given, `Authorization: Bearer` with the token, a `Secret` the transport alone reveals, so this module adds no entry to
`REVEALS`. Four calls, each a `GET`:

- `account(token)`: `/user`, the account the token belongs to, an `Account(login, name, id, type)`.
- `user(name)`: `/users/<name>`, with no token, the account's public profile; the name is escaped whole into the path.
- `repositories(name, token=None, include_forks=False, include_archived=False)`: the account's repositories as the
  machine's listing (`lib/claude_vm/guest/layer2/clones.py`'s `LISTING`, made of 2.x's `github_repos.py` at K28) lists
  them, a `Listing(repositories, total, account)`. With a token, its account is read first (and handed back, the account
  a git identity is derived from), and where it is `name`, in ASCII's case as GitHub compares logins (a name outside
  ASCII is never the token's own), `/user/repos?affiliation=owner` lists every repository, private included; otherwise
  `/users/<name>/repos?type=owner`, the public ones, and with no token the profile is never asked, which costs one more
  of an unauthenticated address's sixty requests an hour. Each page asks for a hundred, GitHub's most, and the `Link`
  header's next page is followed only to the API's own scheme, host, port and path, held by its segments, none of them
  `.` or `..`, raw or escaped, or an escaped slash: anywhere else is `Unfollowed`, never asked, since the token goes
  with every page; a thousand pages at most (`PAGES`). A repository whose name, or full name's owner and name either
  side of a `/`, is not of GitHub's characters (`[A-Za-z0-9._-]+`), or is `.` or `..`, or whose text holds a lone
  surrogate, is no repository (`Malformed`), so its branches are never asked outside the API's path; so is an account
  whose login is not, but for a bot's `[bot]` suffix. A caller's name with a `.` or `..` part, or a lone surrogate, is a
  `ValueError`; any other is escaped whole, as the machine's listing escapes it. Every error of a listing names its own
  first request, never a path or host a `Link` header gave, which is GitHub's words and may echo the token: a link not
  in printable ASCII, or that the standard library cannot split, is `Unfollowed` too. `select` is the module's
  `filter_repos`: forks and archived ones out unless asked for, each kept with the module's fields and whether it is
  empty (never pushed to, or, asked only of one GitHub sizes at 0, with no branch: `/repos/<owner>/<name>/branches`),
  sorted by name in any case. An answer of the branches that is not a list of them leaves the repository to clone.
- `rate_limit(token=None)`: `/rate_limit`, the core budget of the token, or of the address with none, a
  `RateLimit(limit, remaining, used, reset)`; the call costs none of it.
- `installation(owner, jwt)` and `minted(jwt, installation, repositories, push)`: a GitHub App's two calls, for the
  add-on's App opt-in alone ([§16.11](11-control.md)), each with the App's JWT as the token. The first is
  `/users/<owner>/installation`, the installation's ID; the second `POST /app/installations/<id>/access_tokens` with
  the repositories by name and the permissions, `READ` (`contents` and `metadata` read) or, given `push`, `PUSH`
  (`contents` write), a 201 that is a `Minted(token, expires, repositories, push)` only where `narrowed` finds its
  selection the repositories asked, exactly, in any case, and its permissions exactly those asked: a token wider,
  narrower or whole, or of other permissions, is `Malformed`, never kept.
- `converted(code, deadline)`: `POST /app-manifests/<code>/conversions` within deadline seconds (60 where none is
  given), with no credential but the manifest's one-time code, which GitHub's API takes in the path alone; a 201 that
  holds an App's ID, its slug and an RSA key in PEM (the key holder's own rule for `github_app_key`) is a
  `Made(id, slug, key, owner)` (`made`), the owner the login GitHub names where it is one, any other `Malformed`, and
  the client and webhook secrets beside them are never kept. Its errors name the call as `POST /app-manifests/<code>/conversions`, never the code, which is struck from
  GitHub's words as a token is.

A 401 to a token is `Denied`, by its status alone: `bad-token` in the fake. Any other answer but a 200 is `Refused`,
with GitHub's words (its JSON's `message`, else its status line's), the token struck from them as they came and once
made plain, before they are cut; a 3xx is one, never followed. A 200 that is not the answer asked for, a page with an
item that is not a repository among them, is `Malformed`, and never quoted. The transport's own errors pass as they are,
a token with a newline its `NotMade`, nothing sent: the token is never read here to strip it, as the module strips it.
Each public call is one boundary: GitHub's and the transport's errors, and an interrupt (a `KeyboardInterrupt`,
`SystemExit` or `GeneratorExit`, whose frames below would hold a `Link`), leave it as fresh copies, their words alone,
with no frame, cause, context or note below the call's; any other failure, a standard-library error on a value of
GitHub's that would carry the value, is `Malformed`, naming the call's first request and the error's kind alone, raised
outside the handler with no cause or context. Each error survives a copy and a pickle. The decisions are written twice -
the machine's listing (`guest/layer2/clones.py`'s `filter_repos`) and `select` - and `tests/unit/test_aw_github.py`
holds the two equal, and the machine's listing and the client equal on one fake.

- **Not here.** The device flow and `gh` on a machine are the sign-ins'; the clones and the listing on a machine
  (`guest/layer2/clones.py`, which runs where the token is) are layer 2's; where the listing runs from this computer,
  with which token, is the add-on's brokered GitHub (card L28).

`tests/unit/test_aw_github.py` runs the calls against `tests/molecule/fake_github_api.py` over TLS (`--tls`), its
certificate's CA given as `tls_ca_file`; the fake keeps every request with its version header and the login its token
belongs to (`/fake/asked`), and answers `/rate_limit`. It carries 2.x's cases of the listing by name, and holds
that every request carried the version header, that no exception, log line or `repr` says the token (written to a
file `aw_kit.searched_for` reads, GitHub's words echoing it included), and that a page linking its next page to
another host, scheme, port, user or path is not followed.

**Verified downloads: `keys.py` and `downloads.py`.** What a machine installs that its vendor signs is held to the
signature here, on the computer, before a digest from it goes anywhere, as 2.x's roles held it
([§7.15](../custom-code.md#715-libclaude_vmopenpgppy--a-vendors-signature-checked-here)). Their two task files were the
specification, `claude_code`'s `install_native.yml` (gone with K28) and the template role's `image_signature.yml` (gone with
K25): their URLs, caps, first signed release and order of checks are kept, and `lib/claude_vm/openpgp.py` is called
directly, where they called it as a filter. Nothing is downloaded on a machine here, installed or imported: the steps
that do call these two functions, and never `openpgp` themselves.

- **The keys.** `keys.py` is a table of each vendored key file and the fingerprint its key is found by: Anthropic's
  Claude Code release key and Ubuntu's cloud image key, read when a key is asked for, each beside the module:
  `lib/claude_vm/vendors/claude-code.asc`, which K28 moved there from the role, and `ubuntu-cloudimage.asc`, which
  K25 moved; `tests/unit/test_pins.py` holds the table to the files and fingerprints it holds the vendors' to.
- **Claude Code.** `claude_release(base, wanted, *, key, tls_ca_file, proxy)` takes a channel, `stable` or `latest`,
  or a version, and returns a `Release(version, checksums)`: the SHA-256 of each platform's binary, by the manifest's
  name for the platform, read-only. A version asked for is held to the release's pattern and to 2.1.89, the first
  release whose manifest Anthropic signed, before anything is fetched. A channel's pointer, at most 255 bytes, names a
  version held the same way: it is signed by nobody and needs no signature, since whatever it names must still verify.
  Then the release's `manifest.json` and, once it is in hand, `manifest.json.sig`, each under 1 MiB; `openpgp.verify`
  with the vendored key; and only then is the manifest read, which must name the version it was fetched as.
- **An image.** `signed_digest(list_url, signature_url, file_name, *, key, fingerprint, tls_ca_file, list_proxy,
  signature_proxy)` fetches the checksum list and then its detached signature, each from a URL of its own (the settings
  image checksum and signature settings give the two), so a person's own signed image may name its list and its
  signature as it likes, on two hosts, a pre-signed URL's query kept; each over https only, on a transport of its own
  URL's host, through the proxy its caller chose for that URL (`proxy.choose`, which decides by the URL's host, so a
  list on a host `no_proxy` names and its signature elsewhere are each reached as they should be), each under 1 MiB.
  A URL is held to one `https://` address with no user, password or fragment, and a path that does not begin with
  `//` (which the transport would send as another), before anything is fetched, and said without its query, which may
  carry a signature. The key is Ubuntu's cloud image key by default, a `keys.Key`, or the armored text of a person's
  own with the `fingerprint` of a primary key in it, as the image key and fingerprint settings give one: a
  fingerprint that names none of its primary keys (a subkey's) is refused before anything is fetched, never said to be
  missing from the vendored keys. It returns the digest of the one line that names the image, read as 2.x's role
  reads it, or `NotListed` where no line or more than one does. `listed_digest(list_url, file_name, *, tls_ca_file,
  proxy)` reads an unsigned list, an image held to its checksum alone (`sha256:<the list's URL>`), with the same line
  reader, through the proxy chosen for its URL.
- **Bounded, and nothing unverified.** Every document is read on a transport whose `most` is 1 MiB, so none is read
  past it, and an answer's status is read before the document's own cap, so that an error page, longer than a
  channel's pointer, is said as the status it came with. A document one byte past its cap is `Oversized`, and nothing
  after it is fetched. A 3xx is an answer, never followed (`NotServed`, as is any answer but 200), and a document the
  transport could not fetch is `NotFetched`, which names the document and its URL before the transport's own words and
  keeps the transport's error (`Untrusted`, `Unreachable`, `TimedOut`) as its `error`, so that with two hosts a person
  can tell which one failed. Nothing is returned from a document whose signature has not verified (`Unverified`, with
  `openpgp`'s reason), decided by whether `openpgp.verify` returned, never by what a refusal says, so that a refusal
  with no words is one; and of a document only its version and digests are. What a server named is said through
  `plain_text`, cut, as JSON.

`tests/unit/test_aw_downloads.py` serves every document from `tests/molecule/fake_downloads.py` over TLS, its root
standing in for one of `certifi`'s, signed by keys `tests/unit/signing.py` makes or as the vendors published them
(`tests/unit/openpgp/`). It holds each refusal, with the fake's log of requests showing nothing fetched after it: a
document changed by one byte, a signature by another key or dated more than a day ahead, a refusal of `openpgp`'s with
no words, a version below the first signed release, a document one byte past its cap, a list with no line or two for
the image, a redirect, a certificate that does not verify, a URL that is not one `https://` address, a key that is not
one, a fingerprint that names no primary key of a key given as text, a path that begins with `//`. A list and its
signature on two servers, with names of their own and a query, verify, each through the proxy chosen for it, and so
does a key given as its text; a document that could not be fetched is said by its name and URL. It holds the
release's pattern, the first signed release, the caps, the files' names and the line of a list equal to 2.x's roles',
and one rule: of the new engine, only `downloads.py` reaches `openpgp` - by an import, by its
`openpgp` or `verify` taken from `downloads.py`, or read off a name - and only `keys.py` names a vendored key file.
