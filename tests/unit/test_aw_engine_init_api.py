"""init --api-login (card E9: lib/claude_vm/engine/init_api.py; docs/architecture/engine/4-engine.md §16.4), in this
process, at a terminal of _Person's, against the fake Proxmox with none of the engine's objects and an administrator
with a password, and a one-time code where one is given: E1's objects made through the API after a y alone, the
token's secret sealed at once, made recorded, nothing sent again by the same run; a refused login one sentence with
nothing made; a token an ended run left unheld deleted by the next, and one not shown to be this fleet's, or an unmarked
pool, left alone; the client closed, a cancelled login's too; no file, question or line holding a secret."""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import gc
import os
import re
import threading
from pathlib import Path
from urllib.parse import unquote

import pytest
from aw_kit import searched_for
from fleet_fixture import HOST, refusing_ssh, with_port
from harness import ENGINE_POOL, ENGINE_TOKEN, ENGINE_USER, _pve, _pve_requests, fake_fleet
from test_aw_engine_init import (  # noqa: F401
    _files,
    _home,
    _only_the_engine_s_names,
    _opened,
    _Person,
    _reached,
    _reader,
    _revealed,
    _vault_refuses,
    pki,
    short_home,
)

from claude_vm import trust
from claude_vm.engine import init as engine_init
from claude_vm.engine import init_api
from claude_vm.fleet import hosts, mark, overrides, record, sealed, vaultkey
from claude_vm.pve import access as pve_access
from claude_vm.pve import pin
from claude_vm.pve.client import Refused as ProxmoxRefused
from claude_vm.pve.client import Session
from claude_vm.secret import Secret

ADMIN = "admin@pve"
PASSWORD = "unit-test-e9-administrator-password"
CODE = "480913"
FULL_ID = f"{ENGINE_USER}!{ENGINE_TOKEN}"
TICKETS = ("PVE:admin@pve:", "PVE:!tfa!admin@pve:")
NODE_SETTINGS = {"storage": "local-lvm", "bridge": "vmbr0"}


@dataclasses.dataclass(frozen=True)
class Bare:
    base: str
    directory: Path
    port: int
    pki: dict

    def writes(self, since: int = 0) -> list[tuple[str, str]]:
        return [
            (call["method"], unquote(call["path"]).removeprefix("/api2/json"))
            for call in _pve_requests(self.directory)[since:]
            if call["method"] not in ("GET", "HEAD")
        ]

    def count(self) -> int:
        return len(_pve_requests(self.directory))


class _Killed(BaseException):
    pass


@pytest.fixture
def bare(short_home, tmp_path, pki):  # noqa: F811
    directory = tmp_path / "fake"
    directory.mkdir()
    refusing_ssh(short_home)
    for base in fake_fleet(directory, certificate=(pki["cert"], pki["key"]), enforce=True):
        yield Bare(base, directory, int(base.rsplit(":", 1)[1]), pki)


def _administrator(bare: Bare, code: str = "") -> None:
    _pve(bare.base, "PUT", "fake/administrator", userid=ADMIN, password=PASSWORD, **({"code": code} if code else {}))
    with_port(bare.port)


def _api(bare: Bare, person: _Person) -> list[str]:
    typed = engine_init.Given(certificate=trust.pem_fingerprint(bare.pki["node"]), api_login=True, **NODE_SETTINGS)
    try:
        return asyncio.run(
            engine_init._run(_home(), typed, environ=dict(os.environ), job=None, root_ssh=_reader(), asking=person)
        )
    finally:
        _only_the_engine_s_names()


def _named_pool() -> None:
    overrides.set(_home(), "proxmox_pool", "dev-vms", HOST, overrides.read(_home(), HOST).host.digest)


def _answers(login: dict, at_the_question=None) -> dict:
    return {**login, engine_init.SET_UP: at_the_question or (lambda _text: engine_init.YES)}


def _shown(question: str) -> list[tuple[str, str]]:
    words = [line.split() for line in question.splitlines() if line.startswith(("  POST /", "  PUT /", "  DELETE /"))]
    return [(each[0], each[1]) for each in words]


def _made() -> set[tuple[str, str, str]]:
    return {(each.what, each.id, each.by) for each in _reached().fields.made}


def _session_login(code: str) -> dict:
    return {
        "Administrator:": ADMIN,
        "Password:": Secret(PASSWORD),
        **({"One-time code:": Secret(code)} if code else {}),
    }


def _token_login(bare: Bare) -> dict:
    with pve_access.login(bare.base, pin.kept(bare.pki["ca"]), ADMIN, Secret(PASSWORD)) as admin:
        own = admin.token_make(ADMIN, "init", "", privsep=False)
    return {"Administrator:": own.id, "Administrator's token secret:": own.secret}


@pytest.mark.parametrize("login", ["password-and-code", "token", "a-named-pool"])
def test_an_administrator_s_login_makes_e1_s_objects_after_a_y_alone_and_the_same_again_sends_nothing(
    bare, capfd, monkeypatch, login
) -> None:
    _administrator(bare, CODE if login == "password-and-code" else "")
    answers = _token_login(bare) if login == "token" else _session_login(CODE if login == "password-and-code" else "")
    named = login == "a-named-pool"
    if named:
        _named_pool()
    start = bare.count()
    before_the_y: list[list[tuple[str, str]]] = []

    def answered(_text: str) -> str:
        before_the_y.append(bare.writes(start))
        return engine_init.YES

    granted = pve_access.Administrator.acl_set
    sealed_first: list[bool] = []

    def acl_set(admin, path: str, role: str, subject: str) -> None:
        if subject == FULL_ID:
            sealed_first.append("token@pve" in _opened())
        granted(admin, path, role, subject)

    monkeypatch.setattr(pve_access.Administrator, "acl_set", acl_set)
    person = _Person(_answers(answers, answered))
    _api(bare, person)
    assert sealed_first and all(sealed_first)
    tickets = [("POST", "/access/ticket")] * {"password-and-code": 3, "token": 0}.get(login, 1)
    assert before_the_y == [tickets]
    [question] = person.question(engine_init.SET_UP)
    writes = bare.writes(start)[len(tickets) :]
    assert writes and writes == _shown(question)
    assert ("POST", f"/access/users/{ENGINE_USER}/token/{ENGINE_TOKEN}") in writes
    made = _made()
    assert {("user", ENGINE_USER, "engine"), ("token", FULL_ID, "engine")} <= made
    assert (("pool", ENGINE_POOL, "engine") in made) == (not named)
    assert {what for what, _, _ in made} == {"pool", "role", "user", "token", "grant"} - ({"pool"} if named else set())
    assert len(made) == len(writes) - named
    assert "token@pve" in _opened()
    again = bare.count()
    person = _Person(_answers(answers))
    _api(bare, person)
    assert person.question(engine_init.SET_UP) == []
    assert bare.writes(again) == tickets
    assert _made() == made
    out, err = capfd.readouterr()
    shown = "\n".join([*person.asked, person.said(), repr(person.running.events), out, err])
    held = [_opened()["token@pve"], *([answers["Administrator's token secret:"]] if login == "token" else [])]
    secrets = [PASSWORD, CODE, *TICKETS, *(_revealed(each) for each in held)]
    assert all(secret not in shown for secret in secrets)
    assert searched_for(secrets, _home().root, bare.directory / "pve" / "calls.log") == []
    gc.collect()
    assert [held for held in gc.get_objects() if isinstance(held, Session)] == []


def test_a_refused_login_is_one_sentence_and_nothing_is_made_and_every_client_given_is_closed(
    bare, monkeypatch
) -> None:
    _administrator(bare, CODE)
    given, closed = [], []
    logged_in, close = pve_access.login, pve_access.Administrator.close

    def login(*args):
        client = logged_in(*args)
        given.append(client)
        return client

    def closing(client) -> None:
        closed.append(client)
        close(client)

    monkeypatch.setattr(pve_access, "login", login)
    monkeypatch.setattr(pve_access.Administrator, "close", closing)
    files = _files()
    cases = {
        "password": {"Administrator:": ADMIN, "Password:": Secret("not-the-password")},
        "code": _session_login("111111"),
    }
    for case, login in cases.items():
        start = bare.count()
        with pytest.raises(engine_init.Refused) as refused:
            _api(bare, _Person(_answers(login)))
        sentence = refused.value.sentence
        assert "\n" not in sentence and "nothing was made" in sentence and "refused the administrator" in sentence, case
        assert set(bare.writes(start)) == {("POST", "/access/ticket")}, case
        assert _files() == files, case
    start = bare.count()
    person = _Person(_answers(_session_login(CODE), lambda _text: engine_init.NO))
    _api(bare, person)
    assert set(bare.writes(start)) == {("POST", "/access/ticket")}
    assert "Nothing was made on" in person.said()
    monkeypatch.setattr(init_api, "NEEDED", (*init_api.NEEDED, "Sys.Unheld"))
    start = bare.count()
    person = _Person(_answers(_session_login(CODE)))
    _api(bare, person)
    assert set(bare.writes(start)) == {("POST", "/access/ticket")}
    assert f"{ADMIN} lacks Sys.Unheld on /" in person.said() and not person.question(engine_init.SET_UP)
    assert len(given) == 2 and all(any(each is client for each in closed) for client in given)


def _left_alone(bare: Bare, *sentences: str) -> None:
    start = bare.count()
    person = _Person(_answers(_session_login("")))
    _api(bare, person)
    assert bare.writes(start) == [("POST", "/access/ticket")]
    assert all(sentence in person.said() for sentence in sentences), person.said()


def _token_again(bare: Bare, comment: str, privsep: bool = True) -> None:
    with pve_access.login(bare.base, pin.kept(bare.pki["ca"]), ADMIN, Secret(PASSWORD)) as admin:
        if f"{ENGINE_USER}!{ENGINE_TOKEN}" in {each.id for user in admin.users() for each in user.tokens}:
            admin.token_delete(ENGINE_USER, ENGINE_TOKEN)
        else:
            admin.user_make(ENGINE_USER, "")
        admin.token_make(ENGINE_USER, ENGINE_TOKEN, comment, privsep)


def test_a_token_or_a_pool_not_shown_to_be_this_fleet_s_is_left_alone(bare) -> None:
    _administrator(bare)
    fleet = record.new_id()
    record.write(_home(), record.first(fleet))
    ours, theirs = (mark.render(mark.Mark(each, mark.NONE), "") for each in (fleet, record.new_id()))
    already = f"The token {FULL_ID} is on 127.0.0.1 already"
    _token_again(bare, ours)
    _left_alone(
        bare,
        f"{already}, and its secret is held nowhere here: init makes nothing there while it is, since"
        " made records no such token.",
    )
    layout = hosts.Layout(_home())
    made = [{"what": "token", "id": FULL_ID, "by": "engine"}]
    hosts.write(layout, HOST, layout.state(HOST).digest, change=lambda raw: raw.update(made=made))
    lacking = "since it lacks privilege separation or this fleet's mark."
    for comment, privsep in ((theirs, True), (ours, False)):
        _token_again(bare, comment, privsep)
        _left_alone(bare, lacking)
    with pve_access.login(bare.base, pin.kept(bare.pki["ca"]), ADMIN, Secret(PASSWORD)) as admin:
        admin.pool_make(ENGINE_POOL, "")
        admin.pool_make("dev-vms", "")
    unmarked = "carries no fleet's mark, and init takes no such pool through the API: "
    asks = "over root SSH, shows it and asks whether to take it"
    _left_alone(bare, f"The pool {ENGINE_POOL} on 127.0.0.1 {unmarked}", f"init --pool {ENGINE_POOL}, {asks}")
    _named_pool()
    _left_alone(bare, f"The pool dev-vms on 127.0.0.1 {unmarked}", f"init --pool dev-vms, {asks}")


@pytest.mark.parametrize("cancelled", ["before-give", "after-give"])
def test_a_cancel_while_the_login_waits_closes_the_client_the_login_gives(monkeypatch, cancelled) -> None:
    started, release, given, closed = (threading.Event() for _ in range(4))

    class Client:
        def close(self) -> None:
            closed.set()

    def login(*_args: object) -> Client:
        started.set()
        release.wait(5)
        return Client()

    give = init_api._Handed.give

    def gave(handed, client):
        kept = give(handed, client)
        given.set()
        return kept

    monkeypatch.setattr(pve_access, "login", login)
    monkeypatch.setattr(init_api._Handed, "give", gave)

    async def cancel() -> None:
        asking = _Person(_session_login(""))
        task = asyncio.ensure_future(init_api.signed_in(asking, "https://127.0.0.1:9", pin.kept(None), None, "pve"))
        while not (started.is_set() or task.done()):
            await asyncio.sleep(0.01)
        assert started.is_set() and not task.done()
        if cancelled == "after-give":
            release.set()
            assert given.wait(5)
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        release.set()

    asyncio.run(cancel())
    assert closed.wait(5)


def test_a_token_not_kept_is_deleted_and_one_an_ended_run_left_is_deleted_by_the_next(bare, monkeypatch) -> None:
    _administrator(bare)
    login = _session_login("")
    token = ("POST", f"/access/users/{ENGINE_USER}/token/{ENGINE_TOKEN}")
    deleted = ("DELETE", f"/access/users/{ENGINE_USER}/token/{ENGINE_TOKEN}")
    with monkeypatch.context() as patched:
        patched.setattr(sealed, "put", _vault_refuses)
        start = bare.count()
        with pytest.raises(engine_init.Refused, match="was deleted on .* again"):
            _api(bare, _Person(_answers(login)))
        assert bare.writes(start)[-2:] == [token, deleted]
        assert ("token", FULL_ID, "engine") not in _made()

    def killed(*_args: object, **_kwargs: object) -> list[str]:
        raise _Killed

    with monkeypatch.context() as patched:
        patched.setattr(engine_init, "_keep", killed)
        start = bare.count()
        with pytest.raises(_Killed):
            _api(bare, _Person(_answers(login)))
        assert bare.writes(start)[-1] == token
        assert ("token", FULL_ID, "engine") in _made()
    start = bare.count()
    person = _Person(_answers(login))
    _api(bare, person)
    assert bare.writes(start)[1:3] == [deleted, token]
    [question] = person.question(engine_init.SET_UP)
    assert "deleted and made again" in question
    assert "token@pve" in _opened()
    # Its secret held nowhere again: the next run deletes it, each grant first, since Proxmox's token delete leaves them
    # in user.cfg (card L43's finding 34). A refused removal is the call named; a refused delete leaves no grant stored,
    # and the lines sent name each removal taken, as the question showed them.
    sealed.remove(_home(), vaultkey.open(_home(), key_file="", key_command=()), "token", host=HOST)
    refusals = (
        ({"suffix": "access/acl", "methods": "PUT", "param": "delete"}, "PUT /access/acl /"),
        ({"suffix": f"/token/{ENGINE_TOKEN}", "methods": "DELETE"}, "DELETE /access/users/"),
    )
    for refused, call in refusals:
        _pve(bare.base, "PUT", "fake/refuse", **refused)
        person = _Person(_answers(login))
        with pytest.raises(engine_init.Refused, match=f"did not take {call}"):
            _api(bare, person)
    [question] = person.question(engine_init.SET_UP)
    removals = [line.strip() for line in question.splitlines() if line.endswith(" delete")]
    sent = [line.removeprefix("+ ") for line in person.said().splitlines() if line.startswith("+ ")]
    assert removals and sorted(sent) == sorted(removals), (removals, sent)
    assert [entry for entry in _pve(bare.base, "GET", "fake/stored-acl")["data"] if entry["ugid"] == FULL_ID] == []


def test_a_ticket_older_than_renew_after_is_renewed_and_one_that_ended_makes_nothing(bare, monkeypatch) -> None:
    _administrator(bare)
    monkeypatch.setattr(init_api, "RENEW_AFTER", 0.0)

    def ended(_text: str) -> str:
        _pve(bare.base, "PUT", "fake/ticket-lifetime", seconds="0")
        return engine_init.YES

    start = bare.count()
    with pytest.raises(engine_init.Refused, match="could not be renewed"):
        _api(bare, _Person(_answers(_session_login(""), ended)))
    assert bare.writes(start) == [
        ("POST", "/access/ticket"),
        ("PUT", "/fake/ticket-lifetime"),
        ("POST", "/access/ticket"),
    ]
    _pve(bare.base, "PUT", "fake/ticket-lifetime", seconds="7200")
    start = bare.count()
    _api(bare, _Person(_answers(_session_login(""))))
    assert bare.writes(start)[:2] == [("POST", "/access/ticket")] * 2
    assert ("token", FULL_ID, "engine") in _made()


def test_with_nobody_there_api_login_is_refused_and_a_pool_is_absent_only_where_proxmox_says_so(
    short_home,  # noqa: F811
) -> None:
    with_port(1)
    typed = engine_init.Given(api_login=True)
    with pytest.raises(engine_init.Refused, match="asks the administrator's login at a terminal"):
        asyncio.run(engine_init._run(_home(), typed, environ={}, job=None, root_ssh=None, asking=None))

    class Admin:
        def __init__(self, reason: str) -> None:
            self.reason = reason

        def pool(self, poolid: str):
            raise ProxmoxRefused(500, self.reason, f"GET /pools?poolid={poolid}")

        def users(self):
            return ()

        def roles(self):
            return ()

        def acl(self):
            return ()

    assert init_api._found(Admin(f"pool '{ENGINE_POOL}' does not exist"), ENGINE_POOL).pools == {}
    assert re.fullmatch(r"the next \S*aw init --api-login deletes it", init_api._left(ENGINE_USER, ENGINE_TOKEN, ""))
    further = init_api._left(ENGINE_USER, ENGINE_TOKEN, "lab2")
    assert re.fullmatch(r"the next \S*aw init .*deletes it", further) and "--host lab2" in further, further
    assert init_api._left("ci@pve", "aw", "") == "as root there, pveum user token delete ci@pve aw deletes it"
    for reason in ("pool 'other' does not exist", "Permission check failed", ""):
        with pytest.raises(ProxmoxRefused):
            init_api._found(Admin(reason), ENGINE_POOL)
