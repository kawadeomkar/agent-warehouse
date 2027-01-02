"""aw settings at a controller's client (docs/architecture/engine/11-control.md §16.11, card L21d, X30): the controller
keeps the fleet-wide settings, control/service/settings.py's settings and settings.set, a change of a listed one waiting
for an approval and run at its asker's repeat, an agent's only where its server lets it, and the agents' cap read from
them; the client, control/client/settings.py, shows them in the base's forms and asks a change of one.
"""

from __future__ import annotations

import contextlib
import dataclasses
import functools
import io
import sqlite3
import types
from collections.abc import AsyncIterator, Mapping
from pathlib import Path
from typing import Any

import pytest
from test_control_approvals import BY_COMPUTER, BY_LAPTOP, WHO

from claude_vm.control.client import control, remote, state, transport
from claude_vm.control.names import Role
from claude_vm.control.service import api, approvals, audit, saves, settings, store
from claude_vm.fleet import paths, settings_verb
from claude_vm.schema.words import EXITS, VERBS

CONTROLLER = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
METHODS = frozenset({settings.SHOWN, settings.SET})
LAPTOP = api.Caller(METHODS, 1000, Role.BRIDGE, "laptop1")
AGENT = api.Caller(METHODS, 1000, Role.BRIDGE, "agent1", agent=True)
RUN = types.SimpleNamespace(detach=False, detached_run=False, set=(), verbosity=0)


def _put(connection: sqlite3.Connection) -> None:
    for name, kind in (("laptop1", "computer"), ("agent1", "agent")):
        connection.execute(
            "INSERT INTO devices (name, kind, public_key, fingerprint, added_at, enrolled_by)"
            f" VALUES (?, ?, ?, ?, 0, {BY_COMPUTER})",
            (name, kind, f"ssh-ed25519 {name}", f"SHA256:{name}"),
        )


async def _machines(verb: str, given: Mapping[str, object]) -> list[approvals.Machine]:
    return []


async def _seven() -> int:
    return 7


@contextlib.asynccontextmanager
async def _served(
    tmp_path: Path, fleet: approvals.Read = approvals.unread, layered: settings.Layered | None = None
) -> AsyncIterator[_Served]:
    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        await opened.write(_put)
        trail = await audit.Trail.open(opened, str(tmp_path / "journal"), lambda: 100, lambda fault: None)
        listing = approvals.Approvals(opened, trail.job, _machines, "https://ctl.example", lambda: 100, fleet=fleet)
        served = api.Api("3.1.0", settings.operations(opened, listing, layered))
        try:
            yield _Served(opened, listing, served)
        finally:
            await trail.aclose()


@dataclasses.dataclass
class _Served:
    opened: store.Store
    listing: approvals.Approvals
    api: api.Api

    async def ask(self, method: str, caller: api.Caller = LAPTOP, **params: object) -> dict[str, object]:
        return await self.api.dispatch(api.Request(method, params), caller)

    async def rows(self, query: str) -> list[tuple[object, ...]]:
        return await self.opened.read(lambda connection: connection.execute(query).fetchall())


def _code(reply: Mapping[str, object]) -> object:
    error = reply.get("error")
    return error["data"]["code"] if isinstance(error, dict) else None


@pytest.mark.anyio
async def test_the_controller_keeps_a_setting_and_a_listed_one_runs_at_its_approved_repeat(tmp_path: Path) -> None:
    async with _served(tmp_path) as served:
        before = await settings.cap(served.opened, _seven)
        cores = await served.ask(settings.SET, request_id="r1", name="vm_cores", value="4")
        waits = await served.ask(settings.SET, request_id="r2", name="agents_vm_cap", value="2")
        unchanged = await settings.cap(served.opened, _seven)
        approval = waits["error"]["data"]["approval"]
        approve = "UPDATE approvals SET state = 'approved' WHERE id = ?"
        await served.opened.write(lambda c: c.execute(approve, (approval,)))
        ran = await served.ask(settings.SET, request_id="r2", name="agents_vm_cap", value="2")
        after = await settings.cap(served.opened, _seven)
        reset = await served.ask(settings.SET, request_id="r3", name="vm_cores", reset=True)
        await saves.Saves(served.opened, _acted, tmp_path / "jobs").keep(["age1" + "q" * 58, "age1" + "p" * 58])
        shown = await served.ask(settings.SHOWN)
        trail = await served.rows("SELECT subject, approval, outcome FROM audit WHERE operation = 'settings.set'")
        whole = await served.rows("SELECT * FROM audit")
    assert cores["result"] == {"approval": None, "name": "vm_cores", "value": 4, "set": True}
    assert waits["error"]["data"]["code"] == approvals.REQUIRED
    assert (before, unchanged, after) == (7, 7, 2)
    assert ran["result"] == {"approval": approval, "name": "agents_vm_cap", "value": 2, "set": True}
    assert reset["result"]["set"] is False and shown["result"] == {"settings": {"agents_vm_cap": 2}, "stale": {}}
    assert trail == [
        ("vm_cores", None, "set"),
        (None, approval, approvals.REQUIRED),
        (None, approval, "admitted"),
        ("agents_vm_cap", approval, "set"),
        ("vm_cores", None, "reset"),
    ]
    assert not any(isinstance(cell, str) and cell in {"4", "2"} for row in whole for cell in row)


async def _acted(*given: object) -> None:
    return None


AGE_KEY = "AGE-SECRET-KEY-1" + "Q" * 58
REFUSED = (
    (LAPTOP, {"name": "proxmox_node", "value": "pve2"}, settings.UNKNOWN),
    (LAPTOP, {"name": "vm_cores", "value": "many"}, settings.VALUE),
    (AGENT, {"name": "vm_user", "value": "someone"}, settings.AGENT),
    (AGENT, {"name": "vm_cores", "value": "2"}, None),
    (LAPTOP, {"name": "vm_user"}, settings.UNCHANGED),
    (LAPTOP, {"name": "git_user_name", "value": "ghp_" + "a1" * 18}, settings.SECRET),
    (LAPTOP, {"name": "git_user_name", "value": "tskey-auth-" + "k" * 20}, settings.SECRET),
    (LAPTOP, {"name": "git_user_name", "value": "github_pat_" + "A1_" * 10}, settings.SECRET),
    (LAPTOP, {"name": "git_user_name", "value": "gho_" + "b2" * 18}, settings.SECRET),
    (LAPTOP, {"name": "git_user_name", "value": "sk-ant-api03-" + "x" * 30}, settings.SECRET),
    (LAPTOP, {"name": "git_user_name", "value": AGE_KEY}, settings.SECRET),
    (LAPTOP, {"name": "vm_extra_packages", "value": '["\\u0041' + AGE_KEY[1:] + '"]'}, settings.SECRET),
    (LAPTOP, {"name": "ssh_identity_file", "value": "/tmp/k"}, settings.REFUSED),
)


@pytest.mark.anyio
async def test_the_controller_refuses_what_it_does_not_keep_a_secret_s_shape_and_an_agent_past_its_server(
    tmp_path: Path,
) -> None:
    async with _served(tmp_path) as served:
        await served.opened.write(
            lambda c: c.execute("INSERT INTO settings (name, value, changed_at) VALUES ('vm_user', '\"alice\"', 0)")
        )
        replies = [
            await served.ask(settings.SET, caller, request_id=f"r{n}", **given)
            for n, (caller, given, _) in enumerate(REFUSED)
        ]
        await served.opened.write(lambda c: c.execute("UPDATE devices SET revoked_at = 1 WHERE name = 'laptop1'"))
        revoked = await served.ask(settings.SET, request_id="gone", name="vm_cores", value="3")
        kept = await served.rows("SELECT name, value FROM settings")
        asked = await served.rows("SELECT count(*) FROM approvals")
        trail = await served.rows("SELECT subject, outcome FROM audit WHERE operation = 'settings.set'")
        whole = await served.rows("SELECT * FROM audit")
        written = await served.opened.write(
            functools.partial(settings._written, lambda *_: None, {"name": "proxmox_node", "value": "x"}, AGENT)
        )
        spent = served.listing.acts[settings.SET].check({"name": "vm_cores"}, None)  # type: ignore[arg-type]
    assert [_code(reply) for reply in replies] == [code for _, _, code in REFUSED]
    assert sorted(kept) == [("vm_cores", "2"), ("vm_user", '"alice"')] and asked == [(0,)]
    assert ("vm_user", settings.AGENT) in trail and ("vm_user", settings.UNCHANGED) in trail and len(trail) == 14
    assert _code(revoked) == settings.NOT_ADMITTED and trail[-1] == ("vm_cores", settings.NOT_ADMITTED)
    values = [str(given["value"])[-16:] for _, given, code in REFUSED if code == settings.SECRET]
    told = [str(reply) for reply in replies] + [str(cell) for row in whole for cell in row if isinstance(cell, str)]
    assert not any(value in each for value in values for each in told)
    assert (written, spent) == (settings.UNKNOWN, settings.UNCHANGED)


@pytest.mark.anyio
async def test_the_list_names_every_setting_that_gives_a_party_something_and_widening_only_under_the_opt_in(
    tmp_path: Path,
) -> None:
    from claude_vm.control.job import verbs
    from claude_vm.fleet import passthrough

    program = {name for name, why in verbs.DEPLOY_REFUSED.items() if why == verbs.PROGRAM}
    widening = approvals.WIDENS - {"tls_ca_file", "github_app_api_url"}
    assert approvals.LISTED == set(verbs.DEPLOY_REFUSED) - program - widening
    option = next(each.name for each in passthrough.options() if each.refused is None)
    reasons = {
        name: approvals.listed("settings", {approvals.SETTING: name, "value": "x"}, approvals.OFF)
        for name in (*approvals.LISTED, option, "vm_cores")
    }
    assert set(reasons.values()) == {approvals.Reason.SETTING, None} and reasons["vm_cores"] is None
    assert [name for name, reason in reasons.items() if reason is None] == ["vm_cores"]

    async def off() -> approvals.Fleet:
        return approvals.OFF

    async with _served(tmp_path) as served:
        held = await served.ask(settings.SET, request_id="w1", name="github_projects", value="a,b")
    (tmp_path / "off").mkdir()
    async with _served(tmp_path / "off", off) as served:
        unheld = await served.ask(settings.SET, request_id="w1", name="github_projects", value="a,b")
    assert _code(held) == approvals.REQUIRED and unheld["result"]["set"] is True


@pytest.mark.anyio
async def test_approvals_cli_takes_a_passkey_under_both_values_and_typed_runs_the_named_computer_s_listed_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A change to approvals_cli waits for a passkey under page and under typed alike; typed names an enrolled computer
    with a key and not revoked, when asked and again in the write's own transaction, and key is refused as not built
    yet, each before anything is asked; under typed the named computer's change of a listed setting runs at once, its
    approval spent and its audit row naming approvals_cli:typed."""
    approve = "UPDATE approvals SET state = 'approved' WHERE id = ?"
    put = (
        "INSERT INTO devices (name, kind, public_key, fingerprint, node, added_at, revoked_at)"
        " VALUES (?, ?, ?, ?, ?, 0, ?)"
    )
    async with _served(tmp_path) as served:
        for row in (
            ("old1", "computer", "ssh-ed25519 old1", "SHA256:old1", None, 1),
            ("phone2", "computer", None, None, "nPHONE2", None),
            ("desk1", "computer", "ssh-ed25519 desk1", "SHA256:desk1", None, None),
        ):
            await served.opened.write(lambda c, row=row: c.execute(put, row))
        refused = [
            await served.ask(settings.SET, request_id=f"n{n}", name=approvals.CLI, value=value)
            for n, value in enumerate(
                ("key", "typed:agent1", "typed:nobody", "typed:old1", "typed:phone2", "typed:Laptop1")
            )
        ]
        desk = await served.ask(settings.SET, request_id="k1", name=approvals.CLI, value="typed:desk1")
        await served.opened.write(lambda c: c.execute(approve, (desk["error"]["data"]["approval"],)))
        written = settings._written

        def revoked(*given: Any) -> object:
            given[-1].execute("UPDATE devices SET revoked_at = 2 WHERE name = 'desk1'")
            return written(*given)

        monkeypatch.setattr(settings, "_written", revoked)
        unwritten = await served.ask(settings.SET, request_id="k1", name=approvals.CLI, value="typed:desk1")
        monkeypatch.setattr(settings, "_written", written)
        kept = await served.rows("SELECT count(*) FROM settings")
        first = await served.ask(settings.SET, request_id="c1", name=approvals.CLI, value="typed:laptop1")
        approval = first["error"]["data"]["approval"]
        await served.opened.write(lambda c: c.execute(approve, (approval,)))
        typed = await served.ask(settings.SET, request_id="c1", name=approvals.CLI, value="typed:laptop1")
        listed = await served.ask(settings.SET, request_id="l1", name="vm_user", value="dev2")
        back = await served.ask(settings.SET, request_id="c2", name=approvals.CLI, value="page")
        trail = await served.rows("SELECT outcome, subject FROM audit WHERE approval IS NOT NULL ORDER BY seq")
        who = f"SELECT outcome, {WHO} FROM audit WHERE approval = ? ORDER BY seq"
        by = await served.opened.read(lambda c: c.execute(who, (listed["result"]["approval"],)).fetchall())
    assert by == [(outcome, *BY_LAPTOP) for outcome in ("admitted", approvals.APPROVED, "set")]
    assert [_code(reply) for reply in refused] == [settings.NOT_BUILT, *[settings.NO_DEVICE] * 4, settings.VALUE]
    assert (_code(desk), _code(unwritten), kept) == (approvals.REQUIRED, settings.NO_DEVICE, [(0,)])
    assert _code(first) == approvals.REQUIRED and typed["result"]["value"] == "typed:laptop1"
    spent = listed["result"]["approval"]
    assert listed["result"]["set"] is True and isinstance(spent, str)
    assert _code(back) == approvals.REQUIRED
    assert ("admitted", None) in trail and (approvals.APPROVED, approvals.BY_TYPED) in trail
    assert trail.count((approvals.APPROVED, approvals.BY_TYPED)) == 1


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
    session = _Session(settings=[{"settings": {"vm_cores": 6}}] * 3)
    got, out, _ = _asked(tmp_path, {"name": "vm_cores"}, session)
    assert got == EXITS["done"] and "6" in out and f"the controller {CONTROLLER}" in out
    got, out, _ = _asked(tmp_path, {"all": True}, session)
    assert got == EXITS["done"] and "key holder" in " ".join(out.split())
    got, out, _ = _asked(tmp_path, {"name": "proxmox_node"}, session)
    assert got == EXITS["done"] and "each host's own" in " ".join(out.split()) and "--value" not in out
    assert [method for method, _ in session.calls] == ["settings"] * 3
    stale = _Session(settings=[{"settings": {"vm_cores": 6}, "stale": {"vm_cores": ["deploy"]}}] * 2)
    got, out, _ = _asked(tmp_path, {"name": "vm_cores"}, stale)
    assert got == EXITS["done"] and "the last job of deploy ran with another value" in " ".join(out.split())
    got, out, _ = _asked(tmp_path, {"name": "vm_cores", "json": True}, stale)
    assert got == EXITS["done"] and '"stale": [' in out and '"deploy"' in out
    raw = _Session(settings=[{"settings": {"vm_cores": 6}, "stale": {"vm_cores": ["de\x1b[2Jploy\n" + "x" * 99]}}])
    got, out, _ = _asked(tmp_path, {"name": "vm_cores", "json": True}, raw)
    assert got == EXITS["done"] and "\\u001b" not in out and "x" * 63 not in out and "x" * 50 in out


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
        ({"name": "git_user_name", "value": "x ghp_" + "c3" * 18}, "the shape of a secret the vault holds"),
        ({"name": "approvals_cli", "value": "key"}, "key is not built yet"),
    ):
        got, _, err = _asked(tmp_path, values, session)
        assert got == EXITS["refused"] and said in " ".join(err.split()) and "c3c3" not in err and err.count("\n") == 1
    written: list[dict[str, object]] = []
    monkeypatch.setattr(settings_verb, "settings", lambda run, **given: written.append(given) or EXITS["done"])
    assert _asked(tmp_path, {"name": "editor", "value": "cursor"}, session)[0] == EXITS["done"]
    assert written == [{"name": "editor", "value": "cursor"}] and session.calls == []


REPAIRED = (
    "proxmox_template_rebuild",
    "proxmox_template_cores",
    "proxmox_template_memory_mb",
    "proxmox_template_vmid",
    "proxmox_template_route",
)


def _homed(folder: Path, fleet: str, host: str) -> paths.Home:
    """A fleet's home at folder: its settings.yml fleet, host pve's settings.yml host."""
    (folder / "fleet" / "hosts" / "pve").mkdir(parents=True)
    (folder / "fleet" / "settings.yml").write_text(fleet)
    (folder / "fleet" / "hosts" / "pve" / "settings.yml").write_text(host)
    return paths.Home(folder, folder / "state", folder / "key", "variable")


async def _answered(
    folder: Path, home: paths.Home, kept: Mapping[str, object], caller: api.Caller, params: Mapping[str, object]
) -> dict[str, object]:
    """The service's reply to settings asked with params by caller, its table holding kept, its fleet's layer home's
    (layer.of, as opened.py's layer reads it), the reply as JSON carries it."""
    import json

    from claude_vm.control import layer

    async def layered(held: Mapping[str, object]) -> Mapping[str, object]:
        return layer.of(home, held, {})

    def put(connection: sqlite3.Connection) -> None:
        for name, value in kept.items():
            connection.execute(
                "INSERT INTO settings (name, value, changed_at) VALUES (?, ?, 0)", (name, json.dumps(value))
            )

    folder.mkdir()
    async with _served(folder, layered=layered) as served:
        await served.opened.write(put)
        return json.loads(json.dumps(await served.ask(settings.SHOWN, caller, **params)))


def test_a_computer_s_repair_reads_the_layer_the_controller_s_jobs_read_from_the_service_s_own_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Review 719's H1 and M1: over a settings.yml imported at the hand-over, no row changed, the repair at a computer
    (client/repair.py's _layers) reads the service's real answer to its settings ask naming the host: each fleet row and
    the host's own as the controller's jobs read them (layer.resolved), this computer's copy never; a row changed since
    over it. An agent, or an ask naming no host, gets no layer. An earlier release's service, or its unread layer, says
    why; a Ctrl-C there ends the run cancelled (review 719's L1)."""
    import asyncio

    from claude_vm.control import layer
    from claude_vm.control.client import repair
    from claude_vm.fleet import overrides

    kept: dict[str, object] = {}
    there = _homed(
        tmp_path / "controller",
        "proxmox_template_rebuild: false\nproxmox_template_cores: 4\nproxmox_template_memory_mb: 4096\n",
        "proxmox_template_vmid: 9001\nproxmox_template_route: ssh\n",
    )
    here = _homed(tmp_path / "computer", "proxmox_template_cores: 3\n", "proxmox_template_vmid: 9000\n")
    asked: list[tuple[str, dict[str, object]]] = []
    replies: list[object] = []

    class Session:
        def call(self, method: str, params: dict[str, object]) -> object:
            asked.append((method, params))
            given = replies.pop(0) if replies else None
            if isinstance(given, BaseException):
                raise given
            folder = tmp_path / f"store{len(asked)}"
            reply = asyncio.run(_answered(folder, there, kept, LAPTOP, params)) if given is None else given
            if "error" in reply:
                data = reply["error"]["data"]
                raise transport.Answered(data["code"], reply["error"]["message"], {})
            return reply["result"]

        def close(self) -> None: ...

        def end(self) -> None: ...

    monkeypatch.setattr(transport, "connect", lambda *given: Session())
    controller: Any = types.SimpleNamespace(controller="lab")

    def repaired() -> object:
        found = repair._layers(here, controller, tmp_path / "control", "pve", {})
        if not isinstance(found, tuple):
            return found
        values = overrides.resolve(here, "pve", {}, environ={}, layers=found[0])
        assert found[1] == values["proxmox_template_route"].value
        return {name: values[name].value for name in REPAIRED}

    def jobs() -> dict[str, object]:
        values = layer.resolved(layer.of(there, kept, {}), "pve", environ={})
        return {name: values[name].value for name in REPAIRED}

    imported = {
        "proxmox_template_rebuild": False,
        "proxmox_template_cores": 4,
        "proxmox_template_memory_mb": 4096,
        "proxmox_template_vmid": 9001,
        "proxmox_template_route": "ssh",
    }
    assert repaired() == jobs() == imported
    kept["proxmox_template_cores"] = 6
    assert repaired() == jobs() == {**imported, "proxmox_template_cores": 6}
    assert asked == [(settings.SHOWN, {"layer": "pve"})] * 2
    for caller, params in ((AGENT, {"layer": "pve"}), (LAPTOP, {})):
        reply = asyncio.run(_answered(tmp_path / f"{caller.device}{len(params)}", there, kept, caller, params))
        assert sorted(reply["result"]) == ["settings", "stale"], reply
    unknown = {"error": {"message": "an argument the method does not take", "data": {"code": "settings:unknown"}}}
    replies.extend([{"result": {"settings": {}, "stale": {}}}, unknown, {"result": {"settings": {}, "layer": "why"}}])
    earlier = "the controller lab answers no layer of its jobs' settings: its release is an earlier one"
    assert [repaired(), repaired(), repaired()] == [earlier, earlier, "why"]
    replies.append(KeyboardInterrupt())
    assert repaired() == EXITS["cancelled"]
    assert "Stopped before aw deploy was asked of the controller" in capsys.readouterr().err


def test_a_client_s_login_asks_the_sign_ins_the_fleet_uses_from_the_service_s_own_answer(tmp_path: Path) -> None:
    """Card L92 (X5's 4): the service answers its settings asked with fleet by a person's computer with the fleet's
    layer as its jobs read it (layer.of's FLEET: settings.yml, the rows kept over it), an agent's with none; a client's
    login (client/login.py's _used) asks Claude's sign-in alone over vpn none and github_auth false, Tailscale's too
    once a row kept turns vpn to tailscale, and all three where it is given no fleet. Review 736's L3: and all three
    where the fleet's settings.yml cannot be read, the service saying why."""
    import asyncio

    from claude_vm.control.client import login

    there = _homed(tmp_path / "controller", "vpn: none\ngithub_auth: false\n", "")
    kept: dict[str, object] = {}

    class Session:
        def __init__(self, caller: api.Caller) -> None:
            self.caller = caller

        def call(self, method: str, params: dict[str, object]) -> object:
            assert (method, params) == (settings.SHOWN, {login.FLEET: True})
            folder = tmp_path / f"store{len(list(tmp_path.glob('store*')))}"
            return asyncio.run(_answered(folder, there, kept, self.caller, params))["result"]

        def close(self) -> None: ...

    def used(caller: api.Caller) -> tuple[str, ...]:
        where = state.Controller(CONTROLLER, "ctl.example", "laptop1", tmp_path)
        queue = login._Queue(where, tmp_path, lambda *_: Session(caller), io.StringIO(), io.StringIO(), lambda _: None)
        return queue._used()

    assert used(LAPTOP) == ("claude",)
    kept["vpn"] = "tailscale"
    assert used(LAPTOP) == ("claude", "tailscale")
    assert used(AGENT) == ("claude", "tailscale", "github")
    kept.clear()
    there = _homed(tmp_path / "unread", "vpn: none\ngithub_auth: [false\n", "")
    assert used(LAPTOP) == ("claude", "tailscale", "github")
