"""aw settings at a controller's client (docs/architecture/engine/11-control.md §16.11, card L21d, X30): the controller
keeps the fleet-wide settings, control/service/settings.py's settings and settings.set, a change of a listed one waiting
for an approval and run at its asker's repeat, an agent's only where its server lets it, and the agents' cap read from
them; the client, control/client/settings.py, shows them in the base's forms and asks a change of one.
"""

from __future__ import annotations

import io
import sqlite3
import types
from collections.abc import Mapping
from pathlib import Path

import pytest

from claude_vm.control.client import control, remote, state, transport
from claude_vm.control.names import Role
from claude_vm.control.service import api, approvals, audit, settings, store
from claude_vm.fleet import settings_verb
from claude_vm.schema.words import EXITS, VERBS

CONTROLLER = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
METHODS = frozenset({settings.SHOWN, settings.SET})
LAPTOP = api.Caller(METHODS, 1000, Role.BRIDGE, "laptop1")
AGENT = api.Caller(METHODS, 1000, Role.BRIDGE, "agent1")
RUN = types.SimpleNamespace(detach=False, detached_run=False, set=(), verbosity=0)


def _put(connection: sqlite3.Connection) -> None:
    for name, kind in (("laptop1", "computer"), ("agent1", "agent")):
        connection.execute(
            "INSERT INTO devices (name, kind, public_key, fingerprint, added_at) VALUES (?, ?, ?, ?, 0)",
            (name, kind, f"ssh-ed25519 {name}", f"SHA256:{name}"),
        )


async def _machines(verb: str, given: Mapping[str, object]) -> list[approvals.Machine]:
    return []


async def _seven() -> int:
    return 7


@pytest.mark.anyio
async def test_the_controller_keeps_a_setting_and_a_listed_one_runs_at_its_approved_repeat(tmp_path: Path) -> None:
    faults: list[BaseException] = []
    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        await opened.write(_put)
        trail = await audit.Trail.open(opened, str(tmp_path / "journal"), lambda: 100, faults.append)
        listing = approvals.Approvals(opened, trail.job, _machines, "https://ctl.example", lambda: 100)
        served = api.Api("3.1.0", settings.operations(opened, listing))

        async def ask(method: str, caller: api.Caller = LAPTOP, **params: object) -> dict[str, object]:
            return await served.dispatch(api.Request(method, params), caller)

        before = await settings.cap(opened, _seven)
        cores = await ask(settings.SET, request_id="r1", name="vm_cores", value="4")
        waits = await ask(settings.SET, request_id="r2", name="agents_vm_cap", value="2")
        unchanged = await settings.cap(opened, _seven)
        approval = waits["error"]["data"]["approval"]
        await opened.write(lambda c: c.execute("UPDATE approvals SET state = 'approved' WHERE id = ?", (approval,)))
        ran = await ask(settings.SET, request_id="r2", name="agents_vm_cap", value="2")
        after = await settings.cap(opened, _seven)
        reset = await ask(settings.SET, request_id="r3", name="vm_cores", reset=True)
        shown = await ask(settings.SHOWN)
        await trail.aclose()
    assert cores["result"] == {"approval": None, "name": "vm_cores", "value": 4, "set": True}
    assert waits["error"]["data"]["code"] == approvals.REQUIRED
    assert (before, unchanged, after) == (7, 7, 2)
    assert ran["result"] == {"approval": approval, "name": "agents_vm_cap", "value": 2, "set": True}
    assert reset["result"]["set"] is False and shown["result"] == {"settings": {"agents_vm_cap": 2}}


@pytest.mark.anyio
async def test_the_controller_refuses_a_change_it_does_not_keep_and_an_agent_s_past_its_server(tmp_path: Path) -> None:
    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        await opened.write(_put)
        listing = approvals.Approvals(opened, lambda *_: None, _machines, "https://ctl.example", lambda: 100)
        served = api.Api("3.1.0", settings.operations(opened, listing))
        replies = [
            await served.dispatch(api.Request(settings.SET, {"request_id": f"r{n}", **given}), caller)
            for n, (caller, given) in enumerate(
                (
                    (LAPTOP, {"name": "proxmox_node", "value": "pve2"}),
                    (LAPTOP, {"name": "vm_cores", "value": "many"}),
                    (AGENT, {"name": "vm_user", "value": "someone"}),
                    (AGENT, {"name": "vm_cores", "value": "2"}),
                )
            )
        ]
        asked = await opened.read(lambda c: c.execute("SELECT count(*) FROM approvals").fetchone()[0])
    codes = [reply.get("error", {}).get("data", {}).get("code") for reply in replies]
    assert codes == [settings.UNKNOWN, settings.VALUE, settings.AGENT, None] and asked == 0


class _Session:
    """A session stood in: each call answered by the next answer its method has, recorded."""

    def __init__(self, **answers: list[object]) -> None:
        self.hello = transport.Hello("3.1.0", 1, frozenset())
        self.answers = {method.replace("_", "."): list(each) for method, each in answers.items()}
        self.calls: list[tuple[str, dict[str, object]]] = []

    def call(self, method: str, params: Mapping[str, object]) -> object:
        self.calls.append((method, dict(params)))
        answer = self.answers[method].pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    def close(self) -> None:
        pass

    def end(self) -> None:
        pass


def _asked(tmp_path: Path, values: dict[str, object], session: _Session) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    controller = state.Controller(CONTROLLER, "ctl.example", "laptop1", tmp_path)
    verb = VERBS["settings"]
    got = remote.asked(controller, tmp_path, verb, RUN, values, connect=lambda *_: session, out=out, err=err)
    return got, out.getvalue(), err.getvalue()


def test_a_client_shows_the_controller_s_settings_in_the_base_s_forms(tmp_path: Path) -> None:
    session = _Session(settings=[{"settings": {"vm_cores": 6}}, {"settings": {"vm_cores": 6}}])
    got, out, _ = _asked(tmp_path, {"name": "vm_cores"}, session)
    assert got == EXITS["done"] and "6" in out and f"the controller {CONTROLLER}" in out
    got, out, _ = _asked(tmp_path, {"all": True}, session)
    assert got == EXITS["done"] and "key holder" in " ".join(out.split())
    assert [method for method, _ in session.calls] == ["settings", "settings"]


def test_a_client_asks_a_listed_change_through_its_approval(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(control, "POLL", 0.0)
    required = transport.Answered(approvals.REQUIRED, "waits", {"approval": "a" * 32})
    done = {"approval": "a" * 32, "name": "vm_user", "value": "dev2", "set": True}
    session = _Session(settings_set=[required, done], approval_read=[{"state": "approved"}])
    got, out, err = _asked(tmp_path, {"name": "vm_user", "value": "dev2"}, session)
    assert got == EXITS["done"]
    assert out == f'vm_user is now "dev2", on the controller {CONTROLLER}. (approval {"a" * 32})\n'
    assert "waits for a person" in err
    sets = [params for method, params in session.calls if method == settings.SET]
    assert len(sets) == 2 and sets[0] == sets[1] and sets[0]["value"] == "dev2"


def test_a_client_refuses_what_the_controller_does_not_keep_and_writes_its_own_row_here(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = _Session()
    for values, said in (
        ({"name": "vm_cores", "host": "lab"}, "--host is not taken here"),
        ({"name": "edit"}, "opens this computer's files in an editor"),
        ({"name": "proxmox_node", "value": "pve2"}, "proxmox_node is each host's own"),
        ({"name": "vm_cores", "value": "many"}, "nothing was asked of the controller"),
    ):
        got, _, err = _asked(tmp_path, values, session)
        assert got == EXITS["refused"] and said in err and err.count("\n") == 1
    written: list[dict[str, object]] = []
    monkeypatch.setattr(settings_verb, "settings", lambda run, **given: written.append(given) or EXITS["done"])
    assert _asked(tmp_path, {"name": "editor", "value": "cursor"}, session)[0] == EXITS["done"]
    assert written == [{"name": "editor", "value": "cursor"}] and session.calls == []
