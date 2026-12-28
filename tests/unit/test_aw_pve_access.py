"""The Proxmox client's access calls (lib/claude_vm/pve/access.py, card B14; §16.5), against the fake Proxmox
(tests/molecule/fake_pve_api.py) through harness.fake_fleet with enforcement on, serving a node's certificate that
tests/unit/pki.py made, as experiment X6a found them on Proxmox VE 9.2.27: an administrator's login, a realm's one-time
code as its second step, a session's CSRF value on every write and none on a read; the objects init makes, each
grant given the token's user too, since a token with privilege separation holds only what its user holds; a second run
that reads them all and writes nothing; the reads that tell the fleet's objects from another tool's; every write refused
to the engine's own tokens; a regenerated token's old secret refused, its grants kept; an administrator's token without
privilege separation making another user's tokens; and no secret in any message."""

from __future__ import annotations

import json
import ssl
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest
from harness import _pve, _pve_requests, fake_fleet
from pki import proxmox_pki
from test_aw_transport import _new_engine, _rel

from claude_vm.pve import access, pin, privileges
from claude_vm.pve.access import Administrator, CodeNeeded, LoginRefused
from claude_vm.pve.answers import Malformed
from claude_vm.pve.client import Denied, Proxmox, Refused, Session, Token
from claude_vm.secret import Secret
from claude_vm.vendors.transport import Answer

EACH_WORKER = {"pki"}
CLIENT = "lib/claude_vm/pve/client.py"
ADMIN = "admin@pve"
# Low in entropy, so that gitleaks takes neither for a key.
PASSWORD = "unit-test-administrator-password"
CODE = "123456"
POOL, STORAGE, BRIDGE, NODE = "aw-fleet", "local-lvm", "vmbr0", "pve"
MARK = "aw-fleet fleet=unit controller=none"
USER, CHANGE, READ = "agent-warehouse@pve", "aw", "aw-read"
ROLE, ROLE_VMS, ROLE_READ = "AgentWarehouse", "AgentWarehouseAudit", "AgentWarehouseRead"
# X6a: the read-only token's six, each needed by some read.
READ_ONLY = frozenset({"VM.Audit", "Pool.Audit", "Datastore.Audit", "SDN.Audit", "Sys.Audit", "VM.GuestAgent.Audit"})
ROLES = {
    ROLE: frozenset().union(*(privileges.needed(kind) for kind in privileges.KINDS)),
    ROLE_VMS: frozenset({"VM.Audit"}),
    ROLE_READ: READ_ONLY,
}
PATHS = (f"/pool/{POOL}", f"/storage/{STORAGE}", f"/sdn/zones/localnetwork/{BRIDGE}", f"/nodes/{NODE}")
GRANTS = (
    *((path, role, whom) for path in PATHS for role, whom in ((ROLE, USER), (ROLE, f"{USER}!{CHANGE}"))),
    *((path, ROLE_READ, whom) for path in PATHS for whom in (USER, f"{USER}!{READ}")),
    *(("/vms", ROLE_VMS, whom) for whom in (USER, f"{USER}!{CHANGE}", f"{USER}!{READ}")),
)
# Another tool's objects on the same host (O19's trial host had such): its role, its user, its token without privilege
# separation, its pool, each with the comment the engine's 2.x gave its own.
OTHER_ROLE, OTHER_USER, OTHER_TOKEN, OTHER_POOL = "AnsibleVM", "ansible@pve", "tool", "tool-pool"
OTHERS = "agent-warehouse"
# The administrator's calls the engine's tokens send in the refusal test, each one no row of their table names (A6).
UNMATCHED = {
    ("POST", "/pools"),
    ("PUT", "/pools"),
    ("POST", "/access/roles"),
    ("PUT", f"/access/roles/{ROLE}"),
    ("POST", "/access/users"),
    ("PUT", "/access/acl"),
    ("POST", f"/access/users/{USER}/token/another"),
    ("PUT", f"/access/users/{USER}/token/{CHANGE}"),
    ("DELETE", f"/access/users/{USER}/token/{READ}"),
    ("GET", "/access/roles"),
    ("GET", "/access/users"),
    ("GET", "/access/acl"),
}


# What an echoing host's answers hold (finding 2 and 3 of review 463): a session's ticket and CSRF value, a login's
# half ticket, and a token's secret, each of the form Proxmox gives one.
TICKET_SENT, CSRF_SENT = "PVE:admin@pve:6767A0B0::unit-ticket", "6767A0B0:unit-csrf"
HALF_SENT, SECRET_SENT = "PVE:!tfa!admin@pve:6767A0B0::unit-half", "unit-test-token-secret"


@pytest.fixture(scope="module")
def pki(tmp_path_factory):
    return proxmox_pki(tmp_path_factory.mktemp("pki"), key_usage=True)


def _host(directory: Path, pki: dict, code: str = ""):
    """The fake with no object of the fleet's, held to the table, and an administrator whose realm asks code where
    given."""
    for base in fake_fleet(directory, certificate=(pki["cert"], pki["key"]), enforce=True):
        _pve(base, "PUT", "fake/administrator", userid=ADMIN, password=PASSWORD, **({"code": code} if code else {}))
        yield base


def _login(base: str, pki: dict, code: str | None = None) -> Administrator:
    return access.login(base, pin.kept(pki["ca"]), ADMIN, Secret(PASSWORD), Secret(code) if code else None)


def _ensure(admin: Administrator) -> dict[str, Token]:
    """What a run makes of the objects, as init decides from the reads (E1, E9): each missing one made, a role given
    what it lacks; the tokens it made, by name."""
    held = {role.roleid: role.privileges for role in admin.roles()}
    for roleid, wanted in ROLES.items():
        if roleid not in held:
            admin.role_make(roleid, wanted)
        elif wanted - held[roleid]:
            admin.role_append(roleid, wanted - held[roleid])
    try:
        admin.pool(POOL)
    except Refused:
        admin.pool_make(POOL, MARK)
    users = {user.userid: user for user in admin.users()}
    if USER not in users:
        admin.user_make(USER, MARK)
    tokens = {token.id for user in users.values() for token in user.tokens}
    made = {name: admin.token_make(USER, name, MARK) for name in (CHANGE, READ) if f"{USER}!{name}" not in tokens}
    entries = {(entry.path, entry.role, entry.subject) for entry in admin.acl()}
    for grant in GRANTS:
        if grant not in entries:
            admin.acl_set(*grant)
    return made


def _raw(base: str, method: str, endpoint: str, headers: dict, **params) -> tuple[int, dict]:
    """One request sent as it is, past the client: its status and its data."""
    body = urllib.parse.urlencode(params).encode() if params else None
    request = urllib.request.Request(f"{base}/api2/json/{endpoint}", data=body, method=method, headers=headers)
    unverified = ssl.create_default_context()
    unverified.check_hostname = False
    unverified.verify_mode = ssl.CERT_NONE
    try:
        with urllib.request.urlopen(request, timeout=10, context=unverified) as answer:
            return answer.status, json.loads(answer.read() or b"{}").get("data")
    except urllib.error.HTTPError as refused:
        with refused:
            return refused.code, {}


def _permissions(base: str, pinned: pin.Pin, token: Token) -> dict:
    """What token holds on each path the fleet's grants name, as it reads them itself."""
    with Proxmox(base, pinned, token) as client:
        return {path: dict(client.permissions(path).privileges) for path in PATHS}


class _Echo:
    """A transport that answers each request with the next of answers, in order, and sends nothing."""

    def __init__(self, answers: list[Answer]) -> None:
        self.answers = answers

    def request(self, method: str, path: str, **_: object) -> Answer:
        return self.answers.pop(0)

    def close(self) -> None:
        return None


def _echoing(*sent: Answer, session: bool = False) -> Administrator:
    admin = Administrator("https://127.0.0.1:9", pin.kept(None))
    admin._transport = _Echo(list(sent))
    if session:
        admin.hold(Session(ADMIN, Secret(TICKET_SENT), Secret(CSRF_SENT)))
    return admin


def _json(data: object) -> Answer:
    return Answer(200, (), json.dumps({"data": data}).encode(), "OK")


def _in_frames(error: BaseException) -> str:
    """Every local of each frame of access.py's that error was raised through, as text."""
    held, frame = [], error.__traceback__
    while frame is not None:
        if frame.tb_frame.f_code.co_filename == access.__file__:
            held += [value if isinstance(value, str) else repr(value) for value in frame.tb_frame.f_locals.values()]
        frame = frame.tb_next
    return " ".join(held)


def _writes(admin: Administrator) -> list:
    """Each write of the module's, once, on objects the fleet has."""
    return [
        lambda: admin.pool_make("another", MARK),
        lambda: admin.pool_comment(POOL, "changed"),
        lambda: admin.role_make("Another", {"VM.Audit"}),
        lambda: admin.role_append(ROLE, {"Sys.Modify"}),
        lambda: admin.user_make("another@pve", ""),
        lambda: admin.acl_set("/", ROLE, USER),
        lambda: admin.acl_delete("/", ROLE, USER),
        lambda: admin.token_make(USER, "another", ""),
        lambda: admin.token_regenerate(USER, CHANGE),
        lambda: admin.token_delete(USER, READ),
    ]


def test_the_login_makes_every_object_a_second_run_writes_nothing_and_the_reads_tell_another_tool_s_apart(
    tmp_path: Path, pki: dict
) -> None:
    """A host that holds another tool's role, user, token and pool, each marked with the comment 2.x gave its own: the
    fleet's objects are made beside them, each told apart by what the reads return - a role's privileges and whether it
    is Proxmox's own, a user's and a token's comment, a token's privilege separation, a pool's comment and members, an
    entry's path, role, kind and subject - and a second login's run reads them all and sends no write. The read-only
    token reads the bridge by its SDN.Audit, which its user holds too (X6a). No secret is in any message."""
    pinned = pin.kept(pki["ca"])
    for base in _host(tmp_path, pki):
        with _login(base, pki) as admin:
            admin.role_make(OTHER_ROLE, {"VM.Audit", "VM.PowerMgmt"})
            admin.pool_make(OTHER_POOL, OTHERS)
            admin.user_make(OTHER_USER, "")
            other = admin.token_make(OTHER_USER, OTHER_TOKEN, OTHERS, privsep=False)
            admin.acl_set(f"/pool/{OTHER_POOL}", OTHER_ROLE, other.id)
            made = _ensure(admin)
            shown = repr(admin) + repr(made) + repr(other)
        assert set(made) == {CHANGE, READ} and all(token.id == f"{USER}!{name}" for name, token in made.items())
        with Proxmox(base, pinned, made[READ]) as reader:
            assert [bridge.iface for bridge in reader.bridges(NODE)] == [BRIDGE]
        with _login(base, pki) as again:
            before = len(_pve_requests(tmp_path))
            assert _ensure(again) == {}
            roles = {role.roleid: role for role in again.roles()}
            users = {user.userid: user for user in again.users()}
            entries = {(entry.path, entry.role, entry.kind, entry.subject) for entry in again.acl()}
            pools = {name: again.pool(name) for name in (POOL, OTHER_POOL)}
        assert {entry["method"] for entry in _pve_requests(tmp_path)[before:]} == {"GET"}
        assert {name: roles[name].privileges for name in ROLES} == ROLES
        assert roles[OTHER_ROLE].privileges == {"VM.Audit", "VM.PowerMgmt"} and not roles[OTHER_ROLE].special
        assert roles["Administrator"].special
        tokens = {token.id: token for user in users.values() for token in user.tokens}
        assert (users[USER].comment, users[OTHER_USER].comment) == (MARK, "")
        fleet_tokens = {(tokens[token.id].comment, tokens[token.id].privsep) for token in made.values()}
        assert fleet_tokens == {(MARK, True)}
        assert (tokens[other.id].comment, tokens[other.id].privsep) == (OTHERS, False)
        assert (pools[POOL].comment, pools[OTHER_POOL].comment) == (MARK, OTHERS)
        assert (f"/pool/{OTHER_POOL}", OTHER_ROLE, "token", other.id) in entries
        assert {(path, role, subject) for path, role, _, subject in entries} >= set(GRANTS)
        secrets = [PASSWORD, *(token.secret.reveal() for token in (*made.values(), other))]
        assert not any(secret in shown for secret in secrets), shown


def _stored(base: str, subject: str) -> list[dict]:
    """The fake's ACL entries for subject as user.cfg stores them, those Proxmox's reads leave out among them."""
    return [entry for entry in _pve(base, "GET", "fake/stored-acl")["data"] if entry["ugid"] == subject]


def test_every_write_is_refused_to_the_engine_s_tokens_and_a_regenerated_secret_ends_the_old_one(
    tmp_path: Path, pki: dict
) -> None:
    """Each write and each read of the access lists, sent by either of the engine's two tokens, is refused (403) and
    changes nothing, a token regenerating itself among them; each is a call no row of the engine's table names,
    recorded as unmatched; regenerated through the login, the change token's old secret is refused (401), the
    new one reads, and its permissions on every path it is granted are kept; a token deleted leaves its grants stored
    in user.cfg, as Proxmox does (card L43's finding 34), which the access list's read leaves out and the token's
    making again drops; acl_delete takes one away."""
    pinned = pin.kept(pki["ca"])
    for base in _host(tmp_path, pki):
        with _login(base, pki) as admin:
            made = _ensure(admin)
            before = (admin.roles(), admin.users(), admin.acl())
        for name in (CHANGE, READ):
            with Administrator(base, pinned, made[name]) as engine:
                for call in (*_writes(engine), engine.roles, engine.users, engine.acl):
                    with pytest.raises(Denied) as refused:
                        call()
                    assert refused.value.status == 403, (name, refused.value)
        unmatched = tmp_path / "pve" / "unmatched.log"
        sent = {(entry["method"], entry["path"]) for entry in map(json.loads, unmatched.read_text().splitlines())}
        assert sent == UNMATCHED
        # Read here: the fixture's end holds it empty.
        unmatched.unlink()
        held = _permissions(base, pinned, made[CHANGE])
        with _login(base, pki) as admin:
            assert (admin.roles(), admin.users(), admin.acl()) == before
            renewed = admin.token_regenerate(USER, CHANGE)
            granted = [(entry.path, entry.role) for entry in admin.acl() if entry.subject == f"{USER}!{READ}"]
            admin.token_delete(USER, READ)
            stored = [(entry["path"], entry["roleid"]) for entry in _stored(base, f"{USER}!{READ}")]
            assert granted and stored == granted, (granted, stored)
            assert f"{USER}!{READ}" not in {entry.subject for entry in admin.acl()}
            admin.token_make(USER, READ, "")
            assert f"{USER}!{READ}" not in {entry.subject for entry in admin.acl()}
            assert _stored(base, f"{USER}!{READ}") == []
            path, role = granted[0]
            admin.acl_set(path, role, f"{USER}!{READ}")
            admin.acl_delete(path, role, f"{USER}!{READ}")
            admin.token_delete(USER, READ)
            assert _stored(base, f"{USER}!{READ}") == []
            assert [token.id for token in {u.userid: u for u in admin.users()}[USER].tokens] == [made[CHANGE].id]
        assert renewed.id == made[CHANGE].id and renewed.secret.reveal() != made[CHANGE].secret.reveal()
        with pytest.raises(Denied) as old, Proxmox(base, pinned, made[CHANGE]) as stale:
            stale.version()
        assert old.value.status == 401
        assert _permissions(base, pinned, renewed) == held


def test_a_realm_s_one_time_code_is_the_second_step_and_a_session_writes_with_its_csrf_value_alone(
    tmp_path: Path, pki: dict
) -> None:
    """A realm that asks a one-time code: the password alone is CodeNeeded, its half ticket refused every call; a wrong
    code or a wrong password is LoginRefused; the right code's session writes. A write that carries another CSRF value
    is refused (401), a read needs none; a renewed session writes, and the ticket before it is still taken."""
    for base in _host(tmp_path, pki, CODE):
        with pytest.raises(CodeNeeded):
            _login(base, pki)
        for password, code in ((PASSWORD, "654321"), ("not-the-password", CODE)):
            with pytest.raises(LoginRefused):
                access.login(base, pin.kept(pki["ca"]), ADMIN, Secret(password), Secret(code))
        status, half = _raw(base, "POST", "access/ticket", {}, username=ADMIN, password=PASSWORD)
        assert status == 200 and half["NeedTFA"] == 1
        cookie = {"Cookie": f"PVEAuthCookie={urllib.parse.quote(half['ticket'], safe='')}"}
        assert _raw(base, "GET", "version", cookie)[0] == 401
        with _login(base, pki, CODE) as admin:
            admin.role_make("Coded", {"VM.Audit"})
            first = admin._token
            admin.renew()
            assert admin._token.ticket.reveal() != first.ticket.reveal()
            admin.role_append("Coded", {"Sys.Audit"})
            with Proxmox(base, pin.kept(pki["ca"]), first) as before:
                assert before.version().major == 9
            admin.hold(Session(ADMIN, first.ticket, Secret("not-its-csrf-value")))
            assert {role.roleid: role.privileges for role in admin.roles()}["Coded"] == {"VM.Audit", "Sys.Audit"}
            with pytest.raises(Denied) as refused:
                admin.role_append("Coded", {"Pool.Audit"})
        assert refused.value.status == 401
        logged = (tmp_path / "pve" / "calls.log").read_text()
        assert not [one for one in (PASSWORD, CODE, first.ticket.reveal()) if one in logged]


def test_an_administrator_s_token_without_privilege_separation_makes_every_object_another_user_s_tokens_among_them(
    tmp_path: Path, pki: dict
) -> None:
    """X6a: an administrator's own token, made through the login without privilege separation, holds its user's
    Administrator on /, and so makes the fleet's objects, the tokens of the fleet's user among them."""
    pinned = pin.kept(pki["ca"])
    for base in _host(tmp_path, pki):
        with _login(base, pki) as admin:
            own = admin.token_make(ADMIN, "init", "", privsep=False)
        with Administrator(base, pinned, own) as by_token:
            made = _ensure(by_token)
            assert _ensure(by_token) == {}
        assert set(made) == {CHANGE, READ}
        with Proxmox(base, pinned, made[CHANGE]) as engine:
            assert [bridge.iface for bridge in engine.bridges(NODE)] == [BRIDGE]


def test_a_user_s_tokens_null_or_left_out_are_none_and_any_other_form_is_malformed() -> None:
    """PVE 9.2.27 lists a user with no tokens as "tokens": null (X19): read, as a key left out is, as no tokens; a
    list is read token by token, and tokens of any other form, falsy ones among them, stay Malformed (A70)."""
    token = {"tokenid": "fleet", "comment": "c", "privsep": 1, "expire": 0}
    assert access._user({"userid": USER, "tokens": None}) == access.FoundUser(USER, "", ())
    assert access._user({"userid": USER}) == access.FoundUser(USER, "", ())
    found = access._user({"userid": USER, "tokens": [token]})
    assert found.tokens == (access.FoundToken(f"{USER}!fleet", "c", True, 0),)
    for other in ("", 0, False, {}, "fleet", [None]):
        with pytest.raises(Malformed):
            access._user({"userid": USER, "tokens": other})


@pytest.mark.parametrize(
    ("call", "error"),
    [
        (lambda admin: admin.pool_make("a b", MARK), ValueError),
        (lambda admin: admin.pool_comment(POOL, "two\nlines"), ValueError),
        (lambda admin: admin.role_make("a role", {"VM.Audit"}), ValueError),
        (lambda admin: admin.role_make(ROLE, {"VM.Audit,Sys.Modify"}), ValueError),
        (lambda admin: admin.role_append(ROLE, set()), ValueError),
        (lambda admin: admin.user_make("nobody", ""), ValueError),
        (lambda admin: admin.acl_set("/pool/a b", ROLE, USER), ValueError),
        (lambda admin: admin.acl_set("/", ROLE, f"{USER}!a"), ValueError),
        (lambda admin: admin.token_make(USER, "9aw", ""), ValueError),
        (lambda admin: admin.token_regenerate("x@pve/../y", CHANGE), ValueError),
        (lambda admin: admin.ticket(ADMIN, PASSWORD), TypeError),
        (lambda admin: admin.ticket(ADMIN, Secret(PASSWORD), Secret("12a456")), ValueError),
        (lambda admin: admin.hold(Token(f"{USER}!{CHANGE}", Secret(PASSWORD))), TypeError),
    ],
)
def test_each_value_is_held_to_its_form_before_anything_is_sent(call, error) -> None:
    admin = Administrator("https://127.0.0.1:9", pin.kept(None))
    admin._transport = None
    with pytest.raises(error):
        call(admin)


def test_proxmox_s_words_are_said_with_the_login_s_and_the_session_s_secrets_struck_and_no_frame_holds_one() -> None:
    """A host that echoes in its reason what it was sent: the login's second step says none of the password, the half
    ticket or totp:<code>, which the client holds then; a session's write says neither its ticket nor its CSRF value.
    A 200 with no CSRF value or no object, or a token's for another ID, is Malformed, and no frame of access.py's it
    was raised through holds the ticket or the secret plain (review 463, findings 2 and 3)."""
    echo = f"bad {PASSWORD} totp:{CODE} {HALF_SENT} {TICKET_SENT} {CSRF_SENT}"
    login = _echoing(_json({"NeedTFA": 1, "ticket": HALF_SENT}), Answer(500, (), b"", echo))
    with pytest.raises(Refused) as refused:
        login.ticket(ADMIN, Secret(PASSWORD), Secret(CODE))
    said = str(refused.value)
    assert not [one for one in (PASSWORD, f"totp:{CODE}", HALF_SENT) if one in said], said
    version = _json({"version": "9.2.27", "release": "9.2"})
    write = _echoing(version, Answer(500, (), b"", echo), session=True)
    with pytest.raises(Refused) as refused:
        write.role_make("Coded", {"VM.Audit"})
    said = str(refused.value)
    assert not [one for one in (TICKET_SENT, CSRF_SENT) if one in said], said
    with pytest.raises(Malformed) as no_csrf:
        _echoing(_json({"ticket": TICKET_SENT, "username": ADMIN})).ticket(ADMIN, Secret(PASSWORD))
    with pytest.raises(Malformed) as no_object:
        _echoing(_json(TICKET_SENT)).ticket(ADMIN, Secret(PASSWORD))
    another = _json({"full-tokenid": f"{USER}!another", "value": SECRET_SENT})
    with pytest.raises(Malformed) as other:
        _echoing(version, another, session=True).token_make(USER, CHANGE, "")
    for raised, plain in ((no_csrf, TICKET_SENT), (no_object, TICKET_SENT), (other, SECRET_SENT)):
        held = _in_frames(raised.value)
        assert held and plain not in held and plain not in str(raised.value), held


def test_a_session_is_never_held_in_place_of_a_token_and_the_cookie_is_written_in_the_client_alone() -> None:
    """The administrator's token stays the client's authority; and, as PVEAPIToken, the session's cookie and its CSRF
    header are written in one module of the new engine."""
    token = Token(f"{ADMIN}!init", Secret(PASSWORD))
    with pytest.raises(TypeError):
        Administrator("https://127.0.0.1:9", pin.kept(None), token).hold(Session(ADMIN, Secret("t"), Secret("c")))
    for name in ("PVEAuthCookie", "CSRFPreventionToken"):
        assert [_rel(path) for path in _new_engine() if name in path.read_text()] == [CLIENT], name


def test_the_administrator_s_rows_are_its_calls_and_none_is_granted_to_the_engine() -> None:
    """Both ways: each method of Administrator's own that sends a request is a row of ACCESS_CALLS, by its name, and
    each row is one of them; every row's kind is one ACCESS_KINDS places; and no privilege an administrator's call
    needs is one init grants the engine on any kind of path (needed reads CALLS alone)."""
    public = {name for name, member in vars(Administrator).items() if callable(member) and not name.startswith("_")}
    assert {call.name for call in privileges.ACCESS_CALLS} == public - {"hold", "renew"}
    assert all(set(call.kinds) <= set(privileges.ACCESS_KINDS) for call in privileges.ACCESS_CALLS)
    asked = {privilege for call in privileges.ACCESS_CALLS for privilege in call.privileges}
    granted = frozenset().union(*(privileges.needed(kind) for kind in privileges.KINDS))
    assert asked and asked.isdisjoint(granted), asked & granted
    assert privileges.ROWS == (*privileges.CALLS, *privileges.ACCESS_CALLS, *privileges.STORAGE_CALLS)
    rows = privileges.ROWS
    placed = privileges.for_request("PUT", f"/access/users/{USER}/token/{CHANGE}", rows)
    assert [(call.name, at) for call, at in placed] == [("token_regenerate", (f"/access/users/{USER}",))]
    assert [at for _, at in privileges.for_request("POST", "/access/roles", rows)] == [("/access",)]
    assert [at for _, at in privileges.for_request("PUT", "/access/acl", rows)] == [(None,), (None,)]
    assert privileges.for_request("PUT", "/pools") == () != privileges.for_request("PUT", "/pools", rows)
