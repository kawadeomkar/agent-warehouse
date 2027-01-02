"""control --retire's last acts (card L63; docs/architecture/engine/12-handover.md §16.12): retire_hosts.Admin, each
host's administrator signed in once for the run, renewed or asked again, its privileges read first; the tokens made
again and the status reads' deleted, the control VM removed at its host and its tailnet device by the node's ID kept at
the join (bootstrap's TAILNET); the import of the hand-back (control/client/handback.py), its host keys filed where
none is and one that differs refused before a byte is written; standalone; a retire end to end at the fake Proxmox."""

from __future__ import annotations

import asyncio
import base64
import json
import os
import ssl
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyrage
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from harness import _pve, _pve_requests
from pyrage import x25519
from test_control_bootstrap import ADMIN, FIELDS, NODE, POOL, SETTINGS, WAITS, _admin, _filed, _guests, _made, _plan
from test_control_bootstrap import host as host
from test_control_bootstrap import pki as pki
from test_control_retire import CONTROLLER, FLEET, Ctl, World, _client, _controlled, _home
from test_control_retire import Over as Stood

from claude_vm.control import bootstrap, retire, retire_hosts
from claude_vm.control.client import handback, saves, state
from claude_vm.control.job import backup as exporting
from claude_vm.control.keys import store
from claude_vm.engine import init as engine_init
from claude_vm.engine import init_api, release
from claude_vm.fleet import export, mark, paths, sealed, vaultkey
from claude_vm.fleet import record as records
from claude_vm.pve import outside, privileges
from claude_vm.pve.answers import ProxmoxError
from claude_vm.secret import Secret
from claude_vm.ssh import hostkeys, runner
from claude_vm.vendors.transport import TransportError

TOKEN, AUDIT = "11111111-2222-4333-8444-555555555555", "66666666-7777-4888-9999-aaaaaaaaaaaa"
ALPHA = "agent-warehouse-0a0a0a0a-1b1b-4c2c-8d3d-4e4e4e4e4e4e"
FIRST = "agent-warehouse-00000000-1111-4222-8333-444444444444"


def _host_key(seed: int) -> str:
    blob = b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" + bytes([seed]) * 32
    return f"ssh-ed25519 {base64.b64encode(blob).decode()}"


ALPHA_KEY, OTHER_KEY = _host_key(1), _host_key(2)
NODE_ID = "nRetireNode1CNTRL"


def _saves_key(home: paths.Home) -> x25519.Identity:
    """This computer's key to the controller's saves, in the client's folder as the hand-over leaves it."""
    folder = state.folder(home)
    if not folder.exists():
        _client(home)
    key = x25519.Identity.generate()
    (folder / saves.KEY).write_text(f"# saves\n{key}\n")
    (folder / saves.KEY).chmod(0o600)
    return key


HANDED: dict[Path, str] = {}


def handed_back(
    target: Path, to: x25519.Identity, hosts: dict[str, str], wrapped: bool = True, token: str = TOKEN
) -> Path:
    """A hand-back at target as the retire's export job writes it (job/backup.py's archive and sealed, L68's): its
    store holding the fleet's token (token's secret) and the store's own audit token, the store's identity wrapped for
    to (Store.wrapped, armored), each VM's host key, sealed to to."""
    folder = target.parent / f"{target.name}.store"
    folder.mkdir()
    kept = store.Store.create(folder, {})
    kept.put("token@pve", Secret(token))
    kept.put(f"{store.AUDIT_TOKEN}@pve", Secret(AUDIT))
    assert kept.identity is not None
    wrap = kept.wrapped(str(to.to_public())) if wrapped else None
    document = kept.exported()
    HANDED[target] = store.handed(document, hosts)
    plain = exporting.archive(export.packed(b"s"), document, {}, 0.0, hosts, wrap)
    target.write_bytes(exporting.sealed(plain, (str(to.to_public()),)))
    return target


def _answered(base: str, token: str, secret: str) -> int:
    """The fake Proxmox's status for a read signed with token and secret."""
    signed = {"Authorization": f"PVEAPIToken={token}={secret}"}
    request = urllib.request.Request(f"{base}/api2/json/version", headers=signed)
    unverified = ssl.create_default_context()
    unverified.check_hostname, unverified.verify_mode = False, ssl.CERT_NONE
    try:
        with urllib.request.urlopen(request, timeout=10, context=unverified) as answer:
            return answer.status
    except urllib.error.HTTPError as error:
        return error.code


def _vault(home: paths.Home) -> tuple[dict[str, str], dict[str, tuple[str, ...]]]:
    key = Secret(paths.key_file(home).read_text().strip())
    found = {name: value.reveal() for name, value in (sealed.read(home, key) or {}).items()}
    return found, dict(sealed.host_keys(home, key))


def test_the_hand_back_is_imported_its_host_keys_filed_and_one_that_differs_refused_before_any_write(
    tmp_path: Path, aw_home: Path, engine_guard
) -> None:
    """The hand-back's fleet token goes into a vault made here with its key, the store's own audit token left out, and
    ALPHA's host key filed and kept, the digest it gives the hand-back's (keys/store.py's handed over what it opened,
    ruling 694); run again, nothing changes. Refused, nothing written: a fleet's export, one with
    no wrap, one sealed to another key, and one whose host key for ALPHA differs from the one filed here, FIRST's,
    new and first in order, not filed either."""
    aw_home.mkdir()
    home = _home(tmp_path, _controlled())
    key = _saves_key(home)
    handed = handed_back(tmp_path / "handed.age", key, {ALPHA: ALPHA_KEY})
    imported = handback.imported(home, CONTROLLER, handed, os.environ)
    said = imported.said
    assert imported.digest == HANDED[handed]
    assert said.startswith(f"Imported the hand-back {handed}: 1 of the fleet's secrets") and "made at" in said, said
    assert _vault(home) == ({"token@pve": TOKEN}, {ALPHA: (ALPHA_KEY,)})
    assert hostkeys.kept(runner.KNOWN_HOSTS, ALPHA) == (hostkeys.parse(ALPHA_KEY),)
    assert "1 VM(s)' host keys filed" in said, said
    again = handback.imported(home, CONTROLLER, handed, os.environ).said
    assert "0 VM(s)' host keys filed" in again and "1 filed there already" in again, again
    before = (_vault(home), Path(runner.KNOWN_HOSTS).expanduser().read_bytes())
    pinned = hostkeys.parse(ALPHA_KEY).fingerprint
    refused = {
        "a fleet's export, which init --import reads": _fleet_export(tmp_path / "fleet.age", key),
        "carries no keys_identity": handed_back(tmp_path / "unwrapped.age", key, {}, wrapped=False),
        "no hand-back this computer opens": handed_back(tmp_path / "another.age", x25519.Identity.generate(), {}),
        f"{ALPHA}, the hand-back's ssh-ed25519 {hostkeys.parse(OTHER_KEY).fingerprint} where the file": handed_back(
            tmp_path / "differs.age", key, {FIRST: ALPHA_KEY, ALPHA: OTHER_KEY}
        ),
        f"where the file {runner.KNOWN_HOSTS} pins ssh-ed25519 {pinned}: nothing": handed_back(
            tmp_path / "typed.age", key, {ALPHA: _ecdsa()}
        ),
    }
    for words, path in refused.items():
        with pytest.raises(retire.Refused) as stopped:
            handback.imported(home, CONTROLLER, path, os.environ)
        sentence = stopped.value.sentence
        assert words in sentence and "nothing was imported" in sentence, (words, sentence)
    assert (_vault(home), Path(runner.KNOWN_HOSTS).expanduser().read_bytes()) == before
    assert hostkeys.kept(runner.KNOWN_HOSTS, FIRST) == ()


def _fleet_export(target: Path, to: x25519.Identity) -> Path:
    """A fleet's export, as init --import reads it, sealed to to: no hand-back."""
    members = {
        export.MANIFEST: export.manifest(FLEET, 0.0),
        export.KEY: b"k\n",
        records.FILE: b"{}",
        sealed.FILE: b"v",
    }
    target.write_bytes(pyrage.encrypt(export.archive(members, 0.0), [to.to_public()]))
    return target


def _ecdsa() -> str:
    """An ECDSA host key, another type than ALPHA_KEY's."""
    public = ec.generate_private_key(ec.SECP256R1()).public_key()
    return public.public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH).decode()


def test_changed_keys_refused_at_once_go_on_left_aside_and_a_key_the_vault_alone_pins_is_compared(
    tmp_path: Path, aw_home: Path, engine_guard
) -> None:
    """Review 689's M3 and 694's L4 and L5: a hand-back whose key for ALPHA differs from the pin is refused; run again,
    that key is left aside, this computer's pin kept and said, where another key for it is refused again. Two that
    differ, one FIRST's that the vault alone pins, are named in one refusal; one run again ends, neither filed."""
    aw_home.mkdir()
    home = _home(tmp_path, _controlled())
    key = _saves_key(home)
    handback.imported(home, CONTROLLER, handed_back(tmp_path / "first.age", key, {ALPHA: ALPHA_KEY}), os.environ)
    changed = handed_back(tmp_path / "changed.age", key, {ALPHA: OTHER_KEY})
    with pytest.raises(retire.Refused) as stopped:
        handback.imported(home, CONTROLLER, changed, os.environ)
    assert f"where the file {runner.KNOWN_HOSTS} pins" in stopped.value.sentence, stopped.value.sentence
    said = handback.imported(home, CONTROLLER, changed, os.environ).said
    assert said.endswith(handback.LEFT_ASIDE.format(identities=ALPHA)), said
    assert _vault(home)[1] == {ALPHA: (ALPHA_KEY,)}
    assert hostkeys.kept(runner.KNOWN_HOSTS, ALPHA) == (hostkeys.parse(ALPHA_KEY),)
    with pytest.raises(retire.Refused):
        handback.imported(home, CONTROLLER, handed_back(tmp_path / "third.age", key, {ALPHA: _host_key(3)}), os.environ)
    vault_key = Secret(paths.key_file(home).read_text().strip())
    sealed.keep_host_keys(home, vault_key, FIRST, [ALPHA_KEY])
    both = handed_back(tmp_path / "both.age", key, {FIRST: OTHER_KEY, ALPHA: _host_key(4)})
    with pytest.raises(retire.Refused) as stopped:
        handback.imported(home, CONTROLLER, both, os.environ)
    sentence = stopped.value.sentence
    vaulted = f"{FIRST}, the hand-back's ssh-ed25519 {hostkeys.parse(OTHER_KEY).fingerprint} where the vault pins"
    assert "for 2 VM(s)" in sentence and vaulted in sentence and f"; {ALPHA}, the hand-back's" in sentence, sentence
    said = handback.imported(home, CONTROLLER, both, os.environ).said
    assert said.endswith(handback.LEFT_ASIDE.format(identities=f"{FIRST}, {ALPHA}")), said
    assert hostkeys.kept(runner.KNOWN_HOSTS, FIRST) == ()
    assert _vault(home)[1] == {ALPHA: (ALPHA_KEY,), FIRST: (ALPHA_KEY,)}


def test_the_vault_becomes_the_hand_back_s_its_key_made_only_where_no_vault_is_and_a_late_changed_key_said(
    tmp_path: Path, aw_home: Path, engine_guard, monkeypatch
) -> None:
    """Review 689's M2: an entry the vault holds and the hand-back lacks is taken out and named, by the run again
    after a stop past the write too (694's L3). 689's L4: a vault whose key is not found refuses, no key made. 694's
    L1: a key filed between the compare and the filing is said with the secrets written, the vault keeping none. L2:
    a known-hosts file that cannot be read is said as the import's read."""
    aw_home.mkdir()
    home = _home(tmp_path, _controlled())
    key = _saves_key(home)
    vault_key = vaultkey.make_key(paths.key_file(home))
    sealed.create(home, vault_key)
    stale = {"anthropic_api_key": Secret("unit-test-api-key"), "token@pve": Secret(AUDIT)}
    sealed.write(home, vault_key, stale, expect={})
    handed = handed_back(tmp_path / "handed.age", key, {})

    def stopped_there(*_: object) -> int:
        raise RuntimeError("stopped")

    monkeypatch.setattr(handback, "_filed", stopped_there)
    with pytest.raises(RuntimeError):
        handback.imported(home, CONTROLLER, handed, os.environ)
    assert _vault(home)[0] == {"token@pve": TOKEN}
    monkeypatch.undo()
    said = handback.imported(home, CONTROLLER, handed, os.environ).said
    assert said.endswith(handback.TAKEN_OUT.format(names="anthropic_api_key")) and "its key " in said, said
    assert _vault(home)[0] == {"token@pve": TOKEN}
    paths.key_file(home).unlink()
    with pytest.raises(retire.Refused) as stopped:
        handback.imported(home, CONTROLLER, handed_back(tmp_path / "keyless.age", key, {}), os.environ)
    assert "no key to it is found" in stopped.value.sentence and not paths.key_file(home).exists()
    paths.key_file(home).write_text(f"{vault_key.reveal()}\n")
    paths.key_file(home).chmod(0o600)

    def changed(path: object, identity: str, offered: hostkeys.Key, state_: object) -> bool:
        raise hostkeys.Changed(path, identity, (hostkeys.parse(OTHER_KEY),), offered)

    monkeypatch.setattr(hostkeys, "file", changed)
    with pytest.raises(retire.Refused) as stopped:
        handback.imported(home, CONTROLLER, handed_back(tmp_path / "late.age", key, {ALPHA: ALPHA_KEY}), os.environ)
    assert stopped.value.sentence.startswith("error: the hand-back's secrets were written to"), stopped.value.sentence
    assert ALPHA not in _vault(home)[1]
    monkeypatch.undo()
    compared = handback._pinned

    def raced(*given: Any) -> Any:
        found = compared(*given)
        hostkeys.file(runner.KNOWN_HOSTS, ALPHA, hostkeys.parse(OTHER_KEY), paths.state(home))
        return found

    monkeypatch.setattr(handback, "_pinned", raced)
    with pytest.raises(retire.Refused) as stopped:
        handback.imported(home, CONTROLLER, handed_back(tmp_path / "raced.age", key, {ALPHA: ALPHA_KEY}), os.environ)
    assert f"host key of {ALPHA} was neither filed nor kept" in stopped.value.sentence, stopped.value.sentence
    assert ALPHA not in _vault(home)[1]
    monkeypatch.undo()
    known = Path(runner.KNOWN_HOSTS).expanduser()
    known.unlink()
    known.mkdir()
    with pytest.raises(retire.Refused) as stopped:
        handback.imported(home, CONTROLLER, handed_back(tmp_path / "unread.age", key, {ALPHA: ALPHA_KEY}), os.environ)
    assert "known_hosts" in stopped.value.sentence and "nothing was imported" in stopped.value.sentence


def test_standalone_takes_the_client_folder_and_names_the_agent_devices_left(tmp_path: Path) -> None:
    """The client folder goes whole; an agent device kept there is named, with the line that registers the server
    again; run again, nothing is there and nothing is named."""
    home = _home(tmp_path)
    folder = _client(home)
    (folder / state.AGENTS / "laptop").mkdir(parents=True)
    said = handback.standalone(home)
    assert not folder.exists() and said.startswith(handback.STANDALONE.format(folder=folder))
    assert "opens only with the recovery key now" in said, said
    assert "agent device laptop" in said and "aw mcp" in said, said
    assert handback.standalone(home) == handback.STANDALONE.format(folder=folder)


def test_the_tailnet_node_the_join_answers_is_kept_in_the_record_and_one_of_no_form_is_not(tmp_path: Path) -> None:
    """The tailnet step's node ID and name are kept beside the record's own fields, read back by recorded; an answer
    with no node ID of a stable ID's form keeps nothing; a record whose TAILNET is of no form is no record."""
    folder = tmp_path / "controller"
    folder.mkdir()
    plain = bootstrap._record(folder, _plan("aw-control"), 9001)
    before = bootstrap.recorded(folder)
    bootstrap._tailnet_kept(folder, {"node": "not a node!", "name": "aw-control.example.ts.net"})
    assert bootstrap.recorded(folder) == before
    bootstrap._tailnet_kept(folder, {"node": NODE_ID, "name": "aw-control.example.ts.net"})
    kept = bootstrap.recorded(folder)
    assert kept is not None and kept[bootstrap.TAILNET] == {"node": NODE_ID, "name": "aw-control.example.ts.net"}
    (folder / bootstrap.RECORD).write_text(json.dumps({**plain, bootstrap.TAILNET: {"node": 1}}))
    with pytest.raises(bootstrap.Refused):
        bootstrap.recorded(folder)


def test_each_host_s_administrator_signs_in_once_again_where_its_login_ran_out_and_is_refused_said(
    monkeypatch,
) -> None:
    """Two hosts signed in once each for the mark, run again on their logins; one whose login ran out closed and
    signed in again, said; a sign-in left, one refused, and an administrator lacking Pool.Allocate each refused naming
    the host and the step, with what to do."""
    comments = {name: mark.Mark(FLEET, CONTROLLER).line for name in ("pve", "two")}
    held = {"Pool.Audit", "Pool.Allocate"}
    asked: list[str] = []
    answers: dict[str, object] = {}

    def administrator(name: str) -> SimpleNamespace:
        return SimpleNamespace(
            pool=lambda _pool: SimpleNamespace(comment=comments[name]),
            pool_comment=lambda _pool, comment: comments.__setitem__(name, comment),
            permissions=lambda _path: SimpleNamespace(privileges=dict.fromkeys(held, 1)),
            close=lambda: asked.append(f"closed {name}"),
        )

    async def sign_in(place: SimpleNamespace) -> object:
        asked.append(place.host)
        answer = answers.get(place.host, "signed")
        if isinstance(answer, Exception):
            raise answer
        return init_api.Login(administrator(place.host), ADMIN, 1.0) if answer == "signed" else None

    monkeypatch.setattr(bootstrap, "renewed", lambda login: bootstrap.RUN_OUT if login.who == "ran out" else "")
    places = [SimpleNamespace(host=name, settings=SETTINGS, fields=FIELDS) for name in ("pve", "two")]
    said: list[str] = []
    home = paths.Home(Path("/nonexistent"), Path("/nonexistent"), Path("/nonexistent"), "variable")
    admin = retire_hosts.Admin(home, places, sign_in, lambda: Secret("x"), lambda: None, say=said.append)
    _, written = asyncio.run(admin.unnamed(mark.Mark(FLEET, CONTROLLER)))
    assert written == mark.Mark(FLEET, mark.NONE) and asked == ["pve", "two"], asked
    assert said == [
        retire_hosts.SIGNING_IN.format(host=name, run=retire_hosts.RETIRE_RUN, step=retire_hosts.MARK_STEP)
        for name in asked
    ]
    admin.logins["two"] = init_api.Login(administrator("two"), "ran out", 1.0)
    asyncio.run(admin.unnamed(mark.Mark(FLEET, CONTROLLER)))
    assert asked == ["pve", "two", "closed two", "two"] and "has run out" in said[-2], said
    refusal = engine_init.Refused("error: the host refused the password: nothing was made on two")
    for answer, words in ((None, "login of the host two's administrator was left"), (refusal, "could not sign in")):
        admin.close()
        answers["two"] = answer if answer is not None else "left"
        with pytest.raises(retire.Refused) as refused:
            asyncio.run(admin.unnamed(mark.Mark(FLEET, CONTROLLER)))
        assert words in refused.value.sentence and "control --retire" in refused.value.sentence, refused.value
    answers.clear()
    held.discard("Pool.Allocate")
    with pytest.raises(retire.Refused) as refused:
        asyncio.run(admin.unnamed(mark.Mark(FLEET, CONTROLLER)))
    assert "lacks Pool.Allocate on the host pve's /" in refused.value.sentence, refused.value
    admin.close()


class Handing(Ctl):
    def __init__(self, world: World, handed: Path) -> None:
        super().__init__(world)
        self.handed = handed

    async def handed_back(self) -> Path:
        self.world.step("export")
        return self.handed


class Here(Stood):
    async def imported(self, export: Path) -> retire.Imported:
        self.world.step("import")
        return handback.imported(self.world.home, CONTROLLER, export, os.environ)

    async def standalone(self) -> str:
        self.world.step("standalone")
        return handback.standalone(self.world.home)


def test_a_retire_runs_end_to_end_at_the_fake_proxmox_and_its_last_acts_again_say_what_is_done(
    host, pki, tmp_path: Path, aw_home: Path, engine_guard, monkeypatch
) -> None:
    """The hand-back imported, the stand-in controller's VMs keyed back, the pool's mark rewritten to none at the fake,
    the fleet's token made again and sealed, the status reads' token deleted, the control VM deleted with its tailnet
    device by the node kept at the join, the client folder gone: exit 0. Run again: the tokens made anew, the audit
    token gone already, the control VM gone already; a vault its key does not open refuses before a token is made."""
    base, directory = host
    aw_home.mkdir()
    home = _home(tmp_path, _controlled())
    handed = handed_back(tmp_path / "handed.age", _saves_key(home), {ALPHA: ALPHA_KEY})
    folder = state.folder(home)
    _pve(base, "POST", "pools", poolid=POOL, comment=f"kept {mark.Mark(FLEET, CONTROLLER).line}")
    for name in (FIELDS.token_id, outside.AUDIT):
        _pve(base, "POST", f"access/users/{FIELDS.token_user}/token/{name}")
    plan = _plan("control-retired", address="192.0.2.97/24")
    with _admin(host, pki) as maker:
        vmid = _filed(folder, plan, maker)
        _made(maker, plan, folder, vmid, fresh=True)
    bootstrap._tailnet_kept(folder, {"node": NODE_ID, "name": "control-retired.example.ts.net"})
    kept = bootstrap.recorded(folder)
    deleted: list[tuple[object, ...]] = []

    def device(api: object, node: object, hostname: str, siblings: object, kind: str) -> tuple[str, bool]:
        deleted.append((node, hostname, kind))
        return "removed from your tailnet", False

    monkeypatch.setattr(release, "device", device)

    async def sign_in(_place: object) -> init_api.Login:
        return init_api.Login(_admin(host, pki), ADMIN, None)

    def admin(key: object = None) -> retire_hosts.Admin:
        places = [SimpleNamespace(host="pve", settings=SETTINGS, fields=FIELDS)]
        found = key or (lambda: Secret(paths.key_file(home).read_text().strip()))
        return retire_hosts.Admin(home, places, sign_in, found, release.Api, waits=WAITS)

    world = World(home=home, digest=HANDED[handed])
    plan_ = retire.planned(home, lambda: tuple(world.vms))
    with admin() as acting:
        run = retire.retired(home, plan_, Handing(world, handed), acting, Here(world), say=lambda _: None)
        ended = asyncio.run(run)
    said = "\n".join(ended.said)
    assert ended.status == 0, said
    assert world.calls[0] == "export" and world.calls[-1] == "standalone", world.calls
    assert retire_hosts.VM_REMOVED.format(name="control-retired", vmid=vmid, host="pve") in said
    assert f"{FIELDS.token_user}!{outside.AUDIT} deleted" in said, said
    assert deleted == [(NODE_ID, "control-retired", "control VM")]
    with _admin(host, pki) as reading:
        assert reading.pool(POOL).comment == f"kept {mark.Mark(FLEET, mark.NONE).line}"
        tokens = {token.id for each in reading.users() if each.userid == FIELDS.token_user for token in each.tokens}
    assert tokens == {f"{FIELDS.token_user}!{FIELDS.token_id}"} and vmid not in _guests(base)
    vault, filed = _vault(home)
    assert vault.keys() == {"token@pve"} and filed == {ALPHA: (ALPHA_KEY,)}
    fleet_token = f"{FIELDS.token_user}!{FIELDS.token_id}"
    assert (_answered(base, fleet_token, vault["token@pve"]), _answered(base, fleet_token, TOKEN)) == (200, 401)
    assert not folder.exists() and hostkeys.kept(runner.KNOWN_HOSTS, ALPHA) == (hostkeys.parse(ALPHA_KEY),)
    folder.mkdir(parents=True, mode=0o700)
    (folder / bootstrap.RECORD).write_text(json.dumps(kept))
    with admin() as again:
        assert f"{FIELDS.token_user}!{outside.AUDIT} gone already" in asyncio.run(again.tokens())
        gone = asyncio.run(again.removed())
    why = "it was deleted already"
    assert gone.startswith(retire_hosts.VM_GONE.format(name="control-retired", vmid=vmid, host="pve", why=why)), gone
    assert _vault(home)[0]["token@pve"] != vault["token@pve"] and len(deleted) == 2
    sent = len(_pve_requests(directory))
    with admin(lambda: Secret(str(x25519.Identity.generate()))) as unopened:
        with pytest.raises(retire.Refused) as refused:
            asyncio.run(unopened.tokens())
    assert "this computer's vault does not open" in refused.value.sentence and len(_pve_requests(directory)) == sent


def test_the_tokens_and_the_removal_each_read_their_own_privileges_and_say_each_failure_as_one_sentence(
    tmp_path: Path, aw_home: Path, engine_guard
) -> None:
    """Review 689's L6 and M1 against a stand-in administrator: the tokens refused for want of User.Modify, the removal
    for want of VM.Allocate; a deletion of the audit token that fails said as such (L1); a host that stops answering at
    the privileges' read, or at the login's renewal, one sentence each; a control VM on a host no longer the fleet's
    left to the person, its device not (L2); a guest at the VMID that carries none of its mark said as gone."""
    aw_home.mkdir()
    home = _home(tmp_path, _controlled())
    folder = _client(home)
    bootstrap._record(folder, _plan("aw-control"), 9001)
    vault_key = vaultkey.make_key(paths.key_file(home))
    sealed.create(home, vault_key)
    every = {privilege for call in privileges.CONTROL_CALLS for privilege in call.privileges}
    held, answers = set(every), {"permissions": None, "delete": None}

    def permissions(_path: str) -> SimpleNamespace:
        if answers["permissions"] is not None:
            raise answers["permissions"]
        return SimpleNamespace(privileges=dict.fromkeys(held, 1))

    def delete(_user: str, _name: str) -> None:
        if answers["delete"] is not None:
            raise answers["delete"]

    administrator = SimpleNamespace(
        permissions=permissions,
        token_regenerate=lambda _user, _name: SimpleNamespace(secret=Secret(AUDIT)),
        users=lambda: [SimpleNamespace(userid=FIELDS.token_user, tokens=[SimpleNamespace(id="aw@pve!audit")])],
        acl=lambda: (),
        token_delete=delete,
        renew=lambda: None,
        close=lambda: None,
    )

    async def sign_in(_place: object) -> init_api.Login:
        return init_api.Login(administrator, ADMIN, 1.0)

    def admin(*hosts: str) -> retire_hosts.Admin:
        places = [SimpleNamespace(host=name, settings=SETTINGS, fields=FIELDS) for name in hosts]
        return retire_hosts.Admin(home, places, sign_in, lambda: vault_key, release.Api, waits=WAITS)

    def refused(step: object) -> str:
        with pytest.raises(retire.Refused) as stopped:
            asyncio.run(step)  # type: ignore[arg-type]
        return stopped.value.sentence

    held.discard("User.Modify")
    assert "lacks User.Modify on the host pve's /" in refused(admin("pve").tokens())
    held.add("User.Modify")
    held.discard("VM.Allocate")
    assert "lacks VM.Allocate on the host pve's /" in refused(admin("pve").removed())
    held.add("VM.Allocate")
    answers["delete"] = ProxmoxError("the call was cut")
    said = refused(admin("pve").tokens())
    assert "token aw@pve!audit was not deleted (the call was cut)" in said and "run again deletes it" in said, said
    answers["permissions"] = TransportError("the host did not answer")
    assert refused(admin("pve").unnamed(mark.Mark(FLEET, CONTROLLER))).startswith("error: the host did not answer:")
    answers["permissions"] = None
    renewing = admin("pve")
    renewing.logins["pve"] = init_api.Login(administrator, ADMIN, 1.0)
    administrator.renew = lambda: (_ for _ in ()).throw(TransportError("the host did not answer"))
    assert "could not sign in (the host did not answer)" in refused(renewing.unnamed(mark.Mark(FLEET, CONTROLLER)))
    hostless = asyncio.run(admin("two").removed())
    assert "delete it yourself there. The control VM's tailnet device" in hostless, hostless
    kept = bootstrap.recorded(folder)
    assert kept is not None
    other = SimpleNamespace(
        resources=lambda _kind: [SimpleNamespace(vmid=9001, type="qemu", node=NODE)],
        config=lambda _node, _vmid: SimpleNamespace(lock=None, description="another's VM"),
    )
    gone = retire_hosts._vm_removed(other, folder, kept, WAITS)  # type: ignore[arg-type]
    assert gone.endswith("the guest at its VMID carries none of its mark, so it was deleted already."), gone
