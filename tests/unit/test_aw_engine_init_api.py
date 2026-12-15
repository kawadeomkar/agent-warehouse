"""init --api-login (card E9: lib/claude_vm/engine/init_api.py; docs/architecture/engine/4-engine.md §16.4), in this
process, at a terminal of _Person's, against the fake Proxmox with none of the engine's objects and an administrator
with a password, and a one-time code where one is given: E1's objects made through the API after a y alone, the
token's secret sealed at once, made recorded, nothing sent again by the same run; a refused login one sentence with
nothing made; a token an ended run left unheld deleted by the next; no file, question or line holding a secret."""

from __future__ import annotations

import asyncio
import dataclasses
import gc
import os
from pathlib import Path
from urllib.parse import unquote

import pytest
from aw_kit import searched_for
from fleet_fixture import refusing_ssh, with_port
from harness import ENGINE_POOL, ENGINE_TOKEN, ENGINE_USER, _pve, _pve_requests, fake_fleet
from test_aw_engine_init import (  # noqa: F401
    _files,
    _home,
    _only_the_engine_s_names,
    _opened,
    _Person,
    _reached,
    _reader,
    _vault_refuses,
    pki,
    short_home,
)

from claude_vm import trust
from claude_vm.engine import init as engine_init
from claude_vm.engine import init_api
from claude_vm.fleet import sealed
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


@pytest.mark.parametrize("login", ["password-and-code", "token"])
def test_an_administrator_s_login_makes_e1_s_objects_after_a_y_alone_and_the_same_again_sends_nothing(
    bare, capfd, monkeypatch, login
) -> None:
    _administrator(bare, CODE if login == "password-and-code" else "")
    answers = _session_login(CODE) if login == "password-and-code" else _token_login(bare)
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
    tickets = [("POST", "/access/ticket")] * (3 if login == "password-and-code" else 0)
    assert before_the_y == [tickets]
    [question] = person.question(engine_init.SET_UP)
    writes = bare.writes(start)[len(tickets) :]
    assert writes and writes == _shown(question)
    assert ("POST", f"/access/users/{ENGINE_USER}/token/{ENGINE_TOKEN}") in writes
    made = _made()
    assert {("pool", ENGINE_POOL, "engine"), ("user", ENGINE_USER, "engine"), ("token", FULL_ID, "engine")} <= made
    assert len(made) == len(writes)
    assert "token@pve" in _opened()
    again = bare.count()
    person = _Person(_answers(answers))
    _api(bare, person)
    assert person.question(engine_init.SET_UP) == []
    assert bare.writes(again) == tickets
    assert _made() == made
    out, err = capfd.readouterr()
    shown = "\n".join([*person.asked, person.said(), repr(person.running.events), out, err])
    assert all(secret not in shown for secret in (PASSWORD, CODE, *TICKETS))
    assert searched_for([PASSWORD, CODE, *TICKETS], _home().root, bare.directory / "pve" / "calls.log") == []
    gc.collect()
    assert [held for held in gc.get_objects() if isinstance(held, Session)] == []


def test_a_refused_login_is_one_sentence_and_nothing_is_made(bare) -> None:
    _administrator(bare, CODE)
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
    for reason in ("pool 'other' does not exist", "Permission check failed", ""):
        with pytest.raises(ProxmoxRefused):
            init_api._found(Admin(reason), ENGINE_POOL)
