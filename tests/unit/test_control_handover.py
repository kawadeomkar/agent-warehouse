"""The hand-over's steps as root on the control VM (lib/claude_vm/control/handover.py, card L18c; §16.11), in this
process against the key holder served as root's peer: the store made or opened by its passphrase, its two keys made
once, its tokens put, the machine slot made only where asked and none is; the tailnet joined with the key on
tailscale's standard input alone, as a tagged node or logged out again, Serve set once; the computer's step (card L18f),
its node by whois of the connection's address and its row by root's device.first; the program's one line."""

from __future__ import annotations

import asyncio
import functools
import hashlib
import io
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import types
from collections.abc import Mapping
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from claude_vm.control import handover, names
from claude_vm.control.job.verbs import RECIPIENT as RECIPIENT_FORM
from claude_vm.control.keys import service, slots, store
from claude_vm.control.keys.service import Holder, Peer
from claude_vm.control.names import Role
from claude_vm.control.service.api import Refused
from claude_vm.control.service.keyfiles import DEVICE
from claude_vm.control.service.page.guard import STABLE_ID
from claude_vm.fleet import sealed
from claude_vm.secret import Secret

ROOT = Peer(0, Role.ROOT)
PASSPHRASE = "made up passphrase l18c"
OTHER = "another made up passphrase"
HOST_UUID = "01234567-89ab-cdef-0123-456789abcdef"
AUDIT = "fedcba98-7654-3210-fedc-ba9876543210"
SECRETS = {"token@lab": HOST_UUID, "audit_token@lab": AUDIT}
KEY = "tskey-auth-unitTestsOnlyNotAKey-000000000000"
NAME = "aw-control.tailnet-unit.ts.net"
JOINED = {
    "BackendState": "Running",
    "Self": {"DNSName": f"{NAME}.", "ID": "nUnitTestNode1CNTRL", "TailscaleIPs": ["100.64.0.9"], "Tags": ["tag:aw"]},
}


@pytest.fixture(autouse=True)
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each slot wrapped by a stand-in for age's passphrase, whose scrypt takes seconds, as test_control_keys.py's."""

    def wrapped(identity: object, secret: Secret) -> str:
        return json.dumps([str(identity), hashlib.sha256(secret.reveal().encode()).hexdigest()])

    def unwrapped(wrapped: str, secret: Secret) -> object:
        identity, digest = json.loads(wrapped)
        if digest != hashlib.sha256(secret.reveal().encode()).hexdigest():
            return None
        return sealed.age().x25519.Identity.from_str(identity)

    monkeypatch.setattr(store, "_wrapped", wrapped)
    monkeypatch.setattr(store, "_unwrapped", unwrapped)


def _asking(holder: Holder, loop: asyncio.AbstractEventLoop):
    """slots.asked's stand-in: one request to holder as root's peer, answered on loop, a refusal raised as asked
    raises it."""
    calls: list[str] = []

    def ask(method: str, params: Mapping[str, str]) -> object:
        calls.append(method)
        line = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": dict(params)}).encode()
        reply = json.loads(asyncio.run_coroutine_threadsafe(holder.answer(line, ROOT), loop).result(10))
        if "error" in reply:
            data = reply["error"]["data"]
            raise Refused(str(data["code"]), **{key: value for key, value in data.items() if key != "code"})
        return reply["result"]

    return ask, calls


async def _stored(holder: Holder, request: dict, tmp_path: Path, made: list[str] | None = None):
    ask, calls = _asking(holder, asyncio.get_running_loop())

    def make() -> str:
        assert made is not None, "the machine slot was made where it was not asked"
        made.append("machine")
        ask("slot.add", {"slot": "machine", "secret": "a made up machine secret"})
        (tmp_path / "slot-key").write_text("tpm2\n")
        return "tpm2"

    answer = await asyncio.to_thread(handover.stored, request, ask, make, str(tmp_path / "slot-key"))
    return answer, calls


def _request(passphrase: str = PASSPHRASE, machine: bool = False, secrets: Mapping[str, str] = SECRETS) -> dict:
    return {"passphrase": passphrase, "machine": machine, "secrets": dict(secrets)}


@pytest.mark.anyio
async def test_the_store_is_made_its_keys_made_there_its_tokens_put_and_a_run_again_changes_only_their_versions(
    tmp_path: Path,
) -> None:
    holder = Holder({}, tmp_path / "keys")
    answer, calls = await _stored(holder, _request(), tmp_path)
    assert answer["ok"] is True and answer["made"] is True and answer["slot"] is None
    assert calls == ["status", "slot.add", "keys.make", "secret.put", "secret.put"]
    held = holder.store
    assert held is not None and set(held.kept) == {*service.MADE_KEYS, *SECRETS}
    public = answer["public"]
    assert set(public) == set(service.MADE_KEYS) and all(line.startswith("ssh-ed25519 ") for line in public.values())
    assert held.get("token@lab")[0].reveal() == HOST_UUID
    again, calls = await _stored(holder, _request(), tmp_path)
    assert calls == ["status", "unlock", "keys.make", "secret.put", "secret.put"]
    assert (again["made"], again["public"]) == (False, public)
    assert held.names() == {**dict.fromkeys(service.MADE_KEYS, 1), "audit_token@lab": 2, "token@lab": 2}
    # The key holder restarted: its store sealed, opened again by the passphrase, its keys never made again.
    restarted = Holder({}, tmp_path / "keys")
    assert restarted.store is not None and restarted.store.sealed
    opened, calls = await _stored(restarted, _request(secrets={}), tmp_path)
    assert calls == ["status", "unlock", "keys.make"] and opened["public"] == public


@pytest.mark.anyio
async def test_a_passphrase_that_does_not_open_the_store_is_refused_and_nothing_is_put(tmp_path: Path) -> None:
    holder = Holder({}, tmp_path / "keys")
    await _stored(holder, _request(), tmp_path)
    with pytest.raises(handover.Unhanded) as refused:
        await _stored(holder, _request(OTHER), tmp_path)
    assert str(refused.value) == handover.UNOPENED
    assert holder.store is not None and holder.store.names()["token@lab"] == 1


def test_an_unlock_the_key_holder_was_too_busy_to_try_is_said_so() -> None:
    def ask(method: str, params: Mapping[str, str]) -> object:
        raise Refused("unlock.busy")

    with pytest.raises(handover.Unhanded) as refused:
        handover._opened(ask, PASSPHRASE)
    assert str(refused.value) == handover.BUSY


@pytest.mark.anyio
async def test_the_machine_slot_is_made_only_where_it_is_asked_and_none_is(tmp_path: Path) -> None:
    holder, made = Holder({}, tmp_path / "keys"), []
    answer, _ = await _stored(holder, _request(machine=True), tmp_path, made)
    assert made == ["machine"] and answer["slot"] == "tpm2"
    assert holder.store is not None and set(holder.store.slots) == {"passphrase", "machine"}
    again, _ = await _stored(holder, _request(machine=True), tmp_path, made)
    assert made == ["machine"] and again["slot"] == "tpm2"
    unasked = Holder({}, tmp_path / "unasked")
    answer, _ = await _stored(unasked, _request(), tmp_path / "none")
    assert answer["slot"] is None


@pytest.mark.parametrize(
    "request_",
    [
        {**_request(), "more": 1},
        {**_request(), "passphrase": ""},
        {**_request(), "passphrase": "two\nlines"},
        {**_request(), "machine": "yes"},
        {**_request(), "secrets": {"token@lab": 1}},
    ],
)
def test_a_store_request_out_of_its_form_is_refused_before_anything_is_asked(request_: dict) -> None:
    def ask(method: str, params: Mapping[str, str]) -> object:
        raise AssertionError(f"{method} was asked")

    with pytest.raises(handover.Unhanded, match="not of its form"):
        handover.stored(request_, ask)


class Tailscale:
    """tailscale's stand-in: each call's words and input kept, its status (each of coming in turn first, one a read),
    Serve's, and what up (after_up, else joined) and logout change."""

    def __init__(
        self,
        status: dict | None = None,
        served: bool = False,
        tags: bool = True,
        coming: tuple[dict, ...] = (),
        after_up: tuple[dict, ...] = (),
    ) -> None:
        self.status = status or {"BackendState": "NeedsLogin"}
        self.served, self.tags, self.coming, self.after_up = served, tags, list(coming), after_up
        self.calls: list[tuple[list[str], bytes]] = []

    def __call__(self, words: list[str], **given: object) -> subprocess.CompletedProcess[bytes]:
        self.calls.append((words, given["input"]))
        out, verb = b"", words[1:3]
        if verb == ["status", "--json"]:
            self.status = self.coming.pop(0) if self.coming else self.status
            out = json.dumps(self.status).encode()
        elif verb[0] == "up" and self.after_up:
            self.coming = json.loads(json.dumps(list(self.after_up)))
        elif verb[0] == "up":
            joined = json.loads(json.dumps(JOINED))
            if not self.tags:
                joined["Self"]["Tags"] = None
            self.status = joined
        elif verb[0] == "logout":
            self.status = {"BackendState": "NeedsLogin"}
        elif verb == ["serve", "status"]:
            out = json.dumps({"Web": {f"{NAME}:443": {}}} if self.served else {}).encode()
        elif verb == ["serve", "--bg"]:
            self.served = True
        return subprocess.CompletedProcess(words, 0, out, b"")


def _tailnet(key: str | None = None, https: bool = True) -> dict:
    return {"key": key, "hostname": "aw-control", "https": https}


def test_the_tailnet_is_joined_with_the_key_on_standard_input_alone_and_serve_is_set_once() -> None:
    tailscale = Tailscale()
    asked = handover.joined(_tailnet(), run=tailscale)
    assert asked["joined"] is False and [words[1] for words, _ in tailscale.calls] == ["status"]
    answer = handover.joined(_tailnet(KEY), run=tailscale)
    ups = [(words, given) for words, given in tailscale.calls if words[1] == "up"]
    assert ups == [(["tailscale", "up", "--auth-key=file:/dev/stdin", "--hostname=aw-control"], KEY.encode())]
    assert all(KEY not in " ".join(words) for words, _ in tailscale.calls)
    serves = [words for words, _ in tailscale.calls if words[1:3] == ["serve", "--bg"]]
    assert serves == [["tailscale", "serve", "--bg", "--https=443", f"unix:{names.PAGE_SOCKET}"]]
    assert {key: answer[key] for key in ("joined", "served", "name", "node", "addresses")} == {
        "joined": True,
        "served": True,
        "name": NAME,
        "node": "nUnitTestNode1CNTRL",
        "addresses": ["100.64.0.9"],
    }
    tailscale.calls.clear()
    again = handover.joined(_tailnet(KEY), run=tailscale)
    assert again["served"] is True and [words[1:3] for words, _ in tailscale.calls] == [
        ["status", "--json"],
        ["serve", "status"],
    ]


def test_an_untagged_join_is_logged_out_again_and_refused() -> None:
    tailscale = Tailscale(tags=False)
    with pytest.raises(handover.Unhanded) as refused:
        handover.joined(_tailnet(KEY), run=tailscale)
    assert str(refused.value) == handover.UNTAGGED
    assert [words[1] for words, _ in tailscale.calls][-1] == "logout" and tailscale.status["BackendState"] != "Running"


@pytest.mark.parametrize(("tags", "freed", "how"), [(None, None, "no tagged node"), (["tag:aw"], "old", "not old")])
def test_a_node_on_the_tailnet_before_the_run_is_refused_and_never_logged_out(tags, freed, how) -> None:
    """Review 692's H1: a node Running when the step starts, untagged or not the name the hand-over frees, is the
    machine's own or an earlier run's, so it is refused as it is, with no logout of it."""
    running = json.loads(json.dumps(JOINED))
    running["Self"]["Tags"] = tags
    tailscale = Tailscale(status=running)
    request = _tailnet(KEY) | ({} if freed is None else {handover.FREED: freed})
    with pytest.raises(handover.Unhanded) as refused:
        handover.joined(request, run=tailscale)
    assert str(refused.value) == handover.UNJOINED.format(joined=NAME, how=how)
    assert {words[1] for words, _ in tailscale.calls} == {"status"} and tailscale.status["BackendState"] == "Running"


def test_a_serve_that_does_not_take_and_a_key_out_of_its_form_are_refused() -> None:
    tailscale = Tailscale(status=JOINED)

    def unserved(words: list[str], **given: object) -> subprocess.CompletedProcess[bytes]:
        done = tailscale(words, **given)
        tailscale.served = False
        return done

    with pytest.raises(handover.Unhanded, match="Serve did not take"):
        handover.joined(_tailnet(), run=unserved)
    with pytest.raises(handover.Unhanded, match="no Tailscale auth key"):
        handover.joined(_tailnet("tskey-api-notAKeyOfAnyKindAtAll0000"), run=Tailscale())
    no_https = handover.joined(_tailnet(https=False), run=Tailscale(status=JOINED))
    assert no_https["served"] is False


FAKE_TAILSCALE = Path(__file__).resolve().parents[1] / "molecule" / "fake_tailscale.sh"


def test_the_tailnet_step_against_the_scenario_s_fake_tailscale_says_its_refusals_and_serves_the_page_once(
    tmp_path: Path,
) -> None:
    """The controller scenario's tailnet step runs against tests/molecule/fake_tailscale.sh (card L18l): with no key it
    asks for one; a key Tailscale refuses is said, nothing joined; a tagged key joins and Serve refused stops the step
    there, said; run again, the page served on the full name serve status names; and again, neither up nor serve. The
    page served stays the name's it was served under: once the node's name is another, served again; and logged out,
    no page is served, so the join again serves it."""
    run = functools.partial(subprocess.run, env={**os.environ, "TS_FAKE_DIR": str(tmp_path)})
    tailscale = ("sh", str(FAKE_TAILSCALE))
    asked = handover.joined(_tailnet(), tailscale, run)
    with pytest.raises(handover.Unhanded, match="tailscale up ended with exit 1: backend error: invalid key"):
        handover.joined(_tailnet("tskey-auth-kExpiredUnitTestsOnly-0000000000"), tailscale, run)
    (tmp_path / "serve-refused").write_text("")
    with pytest.raises(handover.Unhanded, match="tailscale serve ended with exit 1: error: Serve is not enabled"):
        handover.joined(_tailnet("tskey-auth-kTaggedUnitTestsOnly-00000000000"), tailscale, run)
    (tmp_path / "serve-refused").unlink()
    answer = handover.joined(_tailnet(), tailscale, run)
    again = handover.joined(_tailnet(), tailscale, run)
    calls = (tmp_path / "calls.log").read_text().splitlines()
    assert asked == {"ok": True, "joined": False, "said": "The control VM is not on the tailnet yet."}
    assert {key: answer[key] for key in ("joined", "served", "name", "node")} == {
        "joined": True,
        "served": True,
        "name": "aw-control.tail1234.ts.net",
        "node": "nFAKE",
    }
    counted = [sum(each.startswith(verb) for each in calls) for verb in ("up ", "serve --bg ")]
    assert again == answer and counted == [2, 2]
    assert f"serve --bg --https=443 unix:{names.PAGE_SOCKET}" in calls
    (tmp_path / "suffix").write_text("tail5678.ts.net")
    renamed = handover.joined(_tailnet(), tailscale, run)
    run(["sh", str(FAKE_TAILSCALE), "logout"], check=True)
    joined_again = handover.joined(_tailnet("tskey-auth-kTaggedUnitTestsOnly-00000000000"), tailscale, run)
    calls = (tmp_path / "calls.log").read_text().splitlines()
    assert (renamed["name"], renamed["served"], joined_again["served"]) == ("aw-control.tail5678.ts.net", True, True)
    assert sum(each.startswith("serve --bg ") for each in calls) == 4


def test_the_program_answers_one_line_and_refuses_another_step(monkeypatch, capsys) -> None:
    monkeypatch.setattr(handover, "joined", lambda request: {"ok": True, "said": "joined"})
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(_tailnet()).encode())))
    assert handover.main(["tailnet"]) == 0
    assert json.loads(capsys.readouterr().out) == {"ok": True, "said": "joined"}
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b"{}")))
    assert handover.main(["first"]) == 1
    assert json.loads(capsys.readouterr().out)["ok"] is False
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b"not json")))
    assert handover.main(["store"]) == 1
    assert json.loads(capsys.readouterr().out)["said"] == "The request is no JSON: nothing was done."


@pytest.fixture
def settles(monkeypatch: pytest.MonkeyPatch) -> None:
    """A clock of the test's own that each pause moves on: the settle counted in reads, never in wall-clock time."""
    clock = [0.0]

    def sleep(seconds: float) -> None:
        clock[0] += seconds

    monkeypatch.setattr(handover, "time", types.SimpleNamespace(monotonic=lambda: clock[0], sleep=sleep))


def _state(state: str, node_key: bool = True) -> dict:
    return {"BackendState": state, "HaveNodeKey": node_key}


def _held(state: str, way: str) -> str:
    return handover.HELD.format(state=state, way=way)


@pytest.mark.parametrize(
    ("coming", "said"),
    [
        ((_state("Stopped"),), _held("Stopped", handover.HELD_WAYS["Stopped"])),
        ((_state("NeedsMachineAuth"),), _held("NeedsMachineAuth", handover.HELD_WAYS["NeedsMachineAuth"])),
        ((_state("Starting"), _state("NeedsLogin")), _held("NeedsLogin", handover.HELD_WAYS["NeedsLogin"])),
        ((_state("Starting", False),), _held("Starting", handover.UNHELD_WAY)),
        ((_state("NoState", False),), _held("NoState", handover.HELD_WAYS["NoState"])),
        (({"HaveNodeKey": False},), handover.STATELESS),
    ],
    ids=["stopped", "awaiting-approval", "login-expired", "never-settled", "settled-nostate", "no-state"],
)
def test_a_node_with_a_login_or_unsettled_is_refused_by_its_state_and_given_no_key(settles, coming, said) -> None:
    """tailscale#19501: a key is given only from a settled NeedsLogin with no node key (reviews 574's H1, 580's L2)."""
    tailscale = Tailscale(coming=coming)
    with pytest.raises(handover.Unhanded) as refused:
        handover.joined(_tailnet(KEY), run=tailscale)
    assert str(refused.value) == said
    assert [words[1] for words, _ in tailscale.calls] == ["status"] * len(tailscale.calls)
    assert all(not given for _, given in tailscale.calls)


def test_a_state_that_settles_is_read_until_it_does_and_a_node_running_or_with_no_login_is_taken(settles) -> None:
    """NoState or Starting read again until Running takes no key (review 580's P2); until NeedsLogin with no node key,
    asks for one; never past SETTLE_MOST / PAUSE + 1 reads."""
    for coming in ((_state("Starting"), _state("Starting")), (_state("NoState", False),)):
        running = Tailscale(coming=(*coming, {**JOINED, "HaveNodeKey": True}))
        assert handover.joined(_tailnet(KEY), run=running)["joined"] is True
        verbs = [words[1] for words, _ in running.calls]
        assert verbs.count("status") == len(coming) + 1 and "up" not in verbs
    asked = Tailscale(coming=(_state("NoState", False), _state("NeedsLogin", False)))
    assert handover.joined(_tailnet(), run=asked)["joined"] is False
    assert [words[1] for words, _ in asked.calls] == ["status", "status"]
    unsettled = Tailscale(coming=(_state("Starting", False),))
    with pytest.raises(handover.Unhanded):
        handover.joined(_tailnet(), run=unsettled)
    assert len(unsettled.calls) == handover.SETTLE_MOST / handover.PAUSE + 1


@pytest.mark.parametrize(
    ("after", "said"),
    [
        ((_state("Starting", False), _state("Starting", False), JOINED), None),
        (
            (_state("NeedsMachineAuth"),),
            handover.GIVEN.format(state="NeedsMachineAuth", way=handover.HELD_WAYS["NeedsMachineAuth"]),
        ),
        ((_state("NeedsLogin", False),), handover.GIVEN.format(state="NeedsLogin", way=handover.UNTAKEN_WAY)),
    ],
    ids=["settles-to-running", "awaiting-approval", "key-not-taken"],
)
def test_after_up_the_state_is_settled_again_and_one_not_running_is_said_with_the_key_given(settles, after, said):
    """Review 580's P3c and its L1: the key given once, its state settled after up, and what is not running said."""
    tailscale = Tailscale(after_up=after)
    if said is None:
        assert handover.joined(_tailnet(KEY), run=tailscale)["joined"] is True
    else:
        with pytest.raises(handover.Unhanded) as refused:
            handover.joined(_tailnet(KEY), run=tailscale)
        assert str(refused.value) == said
    verbs = [words[1] for words, _ in tailscale.calls]
    assert verbs.count("up") == 1 and verbs[verbs.index("up") + 1 :].count("status") >= len(after)


def _found(**self_: object) -> dict:
    return {**JOINED, "Self": {**JOINED["Self"], **self_}}


@pytest.mark.parametrize(
    ("tailscale", "request_", "said"),
    [
        (Tailscale(status=_found(ID="n/1")), _tailnet(), "names no node"),
        (Tailscale(status=_found(TailscaleIPs="100.64.0.9")), _tailnet(), "names no address"),
        (Tailscale(), {**_tailnet(KEY), "hostname": "aw control"}, "not of its form"),
    ],
    ids=["node-id", "addresses", "hostname"],
)
def test_an_answer_or_a_request_out_of_its_form_is_refused(tailscale, request_, said) -> None:
    with pytest.raises(handover.Unhanded, match=said):
        handover.joined(request_, run=tailscale)
    assert "up" not in [words[1] for words, _ in tailscale.calls]


def test_serve_is_set_where_only_another_name_s_page_is_served() -> None:
    tailscale = Tailscale(status=JOINED)

    def another(words: list[str], **given: object) -> subprocess.CompletedProcess[bytes]:
        done = tailscale(words, **given)
        if words[1:3] == ["serve", "status"] and not tailscale.served:
            return subprocess.CompletedProcess(words, 0, json.dumps({"Web": {"another.ts.net:443": {}}}).encode(), b"")
        return done

    assert handover.joined(_tailnet(), run=another)["served"] is True
    assert ["serve", "--bg"] in [words[1:3] for words, _ in tailscale.calls]


def test_a_request_past_its_bound_is_refused_unread(monkeypatch, capsys) -> None:
    monkeypatch.setattr(handover, "joined", lambda request: {"ok": True, "said": "joined"})
    padded = json.dumps(_tailnet()).encode().ljust(handover.REQUEST_MOST + 1)
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(padded)))
    assert handover.main(["tailnet"]) == 1
    assert json.loads(capsys.readouterr().out)["ok"] is False


class Agent:
    """The key holder's ssh-agent's stand-in: each key it is given."""

    def __init__(self) -> None:
        self.given: list[str | None] = []

    def load(self, key: Secret | None) -> None:
        self.given.append(None if key is None else key.reveal())


@pytest.mark.anyio
async def test_the_fleet_key_made_is_loaded_into_the_agent(tmp_path: Path) -> None:
    agent = Agent()
    holder = Holder({}, tmp_path / "keys", agent=agent)
    await _stored(holder, _request(), tmp_path)
    assert holder.store is not None and agent.given[-1] == holder.store.get(store.FLEET_KEY)[0].reveal()


@pytest.mark.anyio
async def test_a_wrong_passphrase_s_backoff_is_said_with_its_seconds_through_the_key_holder_s_socket(
    tmp_path: Path,
) -> None:
    """slots.asked keeps the facts of the error the key holder answers (review 574's L1)."""
    await _stored(Holder({}, tmp_path / "keys"), _request(), tmp_path)
    holder = Holder({}, tmp_path / "keys", clock=lambda: 1000.0)

    async def served(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        writer.write((await holder.answer(await reader.readline(), ROOT)).rstrip(b"\n") + b"\n")
        await writer.drain()
        writer.close()

    with tempfile.TemporaryDirectory(prefix="l18c-", dir="/tmp") as folder:
        path = f"{folder}/keys.sock"
        server = await asyncio.start_unix_server(served, path)
        try:

            def ask(method: str, params: Mapping[str, str]) -> object:
                return slots.asked(method, params, path)

            said = []
            for _ in range(2):
                try:
                    await asyncio.to_thread(handover.stored, _request(OTHER), ask, lambda: "", str(tmp_path / "slot"))
                except handover.Unhanded as refused:
                    said.append(str(refused))
        finally:
            server.close()
            await server.wait_closed()
    assert said == [handover.UNOPENED, handover.WAITS.format(seconds="1")]


LAPTOP = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAILaptopKeyOfTheUnitTestsOnly00000000000000"
PEER = "100.64.0.7"
PERSON = {"Node": {"StableID": "nLAPTOP", "Tags": None}, "UserProfile": {"LoginName": "person@example.invalid"}}
TAGGED = {"Node": {"StableID": "nTAGGED", "Tags": ["tag:ci"]}, "UserProfile": {"LoginName": "tagged-devices"}}


def _whois(code: int = 0, said: object = PERSON, err: bytes = b""):
    calls: list[list[str]] = []

    def run(words: list[str], **given: object) -> subprocess.CompletedProcess[bytes]:
        calls.append(words)
        return subprocess.CompletedProcess(words, code, json.dumps(said).encode(), err)

    return run, calls


def test_the_computer_s_node_is_its_connection_s_by_whois_and_root_s_device_first_writes_its_row() -> None:
    """Step 7 (card L18f; review 553's M1): the node the bootstrap's SSH came from, read by whois, and the row root's
    device.first writes with the computer's device name and key."""
    run, calls = _whois()
    asked: list[tuple[str, Mapping[str, str]]] = []

    def ask(method: str, params: Mapping[str, str]) -> object:
        asked.append((method, params))
        return {"device": "laptop", "node": "nLAPTOP", "fingerprint": "SHA256:unit", "pushed": True}

    answer = handover.enrolled({"device": "laptop", "key": LAPTOP}, PEER, run=run, ask=ask)
    assert calls == [["tailscale", "whois", "--json", PEER]]
    assert asked == [(handover.FIRST, {"name": "laptop", "node": "nLAPTOP", "key": LAPTOP})]
    assert answer == {
        "ok": True,
        "said": "This computer is the controller's device laptop, from its tailnet node nLAPTOP.",
        "device": "laptop",
        "node": "nLAPTOP",
        "fingerprint": "SHA256:unit",
    }


def _refused_api(method: str, params: Mapping[str, str]) -> object:
    raise handover.Said("first.unwritten", "the computer is written, but the key file was not", device="laptop")


@pytest.mark.parametrize(
    ("request_", "peer", "whois", "ask", "said"),
    [
        ({"device": "laptop", "key": LAPTOP}, PEER, (0, TAGGED, b""), None, handover.UNNODED.format(peer=PEER)),
        (
            {"device": "laptop", "key": LAPTOP},
            PEER,
            (1, {}, b"peer not found\n"),
            None,
            handover.UNNODED.format(peer=PEER),
        ),
        ({"device": "laptop", "key": LAPTOP}, PEER, (2, {}, b"no daemon"), None, handover.UNWHOIS.format(peer=PEER)),
        ({"device": "laptop", "key": LAPTOP}, "not-an-address", (0, PERSON, b""), None, "is no IP address"),
        ({"device": "Laptop!", "key": LAPTOP}, PEER, (0, PERSON, b""), None, "not of its form"),
        ({"device": "laptop", "key": LAPTOP, "more": "x"}, PEER, (0, PERSON, b""), None, "not of its form"),
        ({"device": "laptop", "key": ""}, PEER, (0, PERSON, b""), None, "not of its form"),
        (
            {"device": "laptop", "key": LAPTOP},
            PEER,
            (0, PERSON, b""),
            _refused_api,
            "The controller's service refused device.first: the computer is written, but the key file was not"
            " (first.unwritten; device: laptop).",
        ),
        (
            {"device": "laptop", "key": LAPTOP},
            PEER,
            (0, PERSON, b""),
            lambda method, params: {"device": "laptop"},
            "out of its form",
        ),
    ],
    ids=["tagged", "no-node", "whois-fails", "peer", "device", "field", "key", "refused", "unshaped"],
)
def test_a_computer_from_no_person_s_node_or_a_request_or_answer_out_of_form_is_refused(
    request_, peer, whois, ask, said
) -> None:
    run, _ = _whois(*whois)
    asked: list[str] = []

    def unasked(method: str, params: Mapping[str, str]) -> object:
        asked.append(method)
        return {}

    with pytest.raises(handover.Unhanded) as refused:
        handover.enrolled(request_, peer, run=run, ask=ask or unasked)
    assert said in str(refused.value) and asked == []


def test_root_asks_the_api_s_socket_one_line_and_reads_its_result_or_its_refusal() -> None:
    """api_asked against a stand-in service on a unix socket: the request's one line, a result, and an error's code
    and string facts as a Refused."""
    import socket
    import threading

    folder = Path(tempfile.mkdtemp(prefix="api", dir="/tmp"))
    path = str(folder / "api.sock")
    answers = [
        {"jsonrpc": "2.0", "id": 1, "result": {"device": "laptop"}},
        {
            "jsonrpc": "2.0",
            "id": 1,
            "error": {"code": -32001, "message": "a sentence", "data": {"code": "first.taken", "a": "b"}},
        },
    ]
    heard: list[dict] = []
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(path)
    server.listen(2)

    def serve() -> None:
        for answer in answers:
            connection, _ = server.accept()
            with connection, connection.makefile("rb") as lines:
                heard.append(json.loads(lines.readline()))
                connection.sendall(json.dumps(answer).encode() + b"\n")

    serving = threading.Thread(target=serve)
    serving.start()
    try:
        assert handover.api_asked("device.first", {"name": "laptop"}, path, 5.0) == {"device": "laptop"}
        with pytest.raises(Refused) as refused:
            handover.api_asked("device.first", {"name": "laptop"}, path, 5.0)
    finally:
        serving.join(5.0)
        server.close()
        shutil.rmtree(folder)
    assert (refused.value.code, refused.value.sentence, refused.value.facts) == (
        "first.taken",
        "a sentence",
        {"a": "b"},
    )
    assert heard == [{"jsonrpc": "2.0", "id": 1, "method": "device.first", "params": {"name": "laptop"}}] * 2


def test_the_remote_shell_gives_the_step_the_connection_s_first_address_alone_and_none_where_unset() -> None:
    # Review 588's M2: PEER as the bootstrap's remote line puts it, expanded by the account's shell.
    connections = ("100.64.0.7 51234 100.64.0.9 22", "fd7a:115c:a1e0::7 51234 fd7a:115c:a1e0::9 22")
    line = shlex.join(["printf", "[%s]"]) + f" {handover.PEER}; echo"
    script = "".join(f"SSH_CONNECTION={shlex.quote(each)}; {line}; " for each in connections)
    done = subprocess.run(["/bin/sh", "-c", f"{script}unset SSH_CONNECTION; {line}"], capture_output=True, check=True)
    assert done.stdout.decode().splitlines() == ["[100.64.0.7]", "[fd7a:115c:a1e0::7]", "[]"]


def test_the_program_gives_the_computer_s_step_the_connection_s_address_and_refuses_it_without(
    monkeypatch, capsys
) -> None:
    given: list[tuple[dict, str]] = []
    monkeypatch.setattr(
        handover, "enrolled", lambda request, peer: given.append((request, peer)) or {"ok": True, "said": "in"}
    )
    for words, status in ((["computer", PEER], 0), (["computer"], 1), (["store", PEER], 1)):
        monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b'{"device": "laptop", "key": "k"}')))
        assert handover.main(words) == status
        assert json.loads(capsys.readouterr().out)["ok"] is (status == 0)
    assert given == [({"device": "laptop", "key": "k"}, PEER)]


RECIPIENT = "age1" + "q" * 58
RECOVERY = "age1" + "p" * 58


def _service(*signers: list[str], kept: str | None = None):
    """A stand-in for root's calls to the service: enrol.signers answering each of signers in turn, the last kept;
    enrol.link a link; saves.keep refusing a recipient other than kept that comes with no recovery key."""
    asked: list[tuple[str, Mapping[str, object]]] = []
    left = list(signers)

    def ask(method: str, params: Mapping[str, object]) -> object:
        asked.append((method, params))
        if method == handover.SIGNERS:
            return {"signers": left.pop(0) if len(left) > 1 else left[0]}
        if method == handover.LINK:
            return {"device": "laptop", "link": "https://ctl.invalid/enrol#T", "code": "ACD EFG", "expires_at": 600}
        if params["computer"] != kept and "recovery" not in params:
            raise handover.Said(handover.UNRECOVERED, "this computer's key is not kept yet")
        changed = params["computer"] != kept
        return {"recipients": [params["computer"], params.get("recovery")], "changed": changed, "recoveries": 1}

    return ask, asked


def test_the_passkey_step_makes_a_link_from_the_computer_s_node_only_while_its_passkey_does_not_sign() -> None:
    """Step 8 (card L18h): root's enrol.signers read first; enrol.link for the device and node where it is not one."""
    ask, asked = _service(["phone"])
    request = {"device": "laptop", "node": "nLAPTOP"}
    made = handover.linked(request, ask=ask)
    signed, again = _service(["laptop"])
    assert asked == [(handover.SIGNERS, {}), (handover.LINK, {"name": "laptop", "node": "nLAPTOP"})]
    assert made == {
        "ok": True,
        "signed": False,
        "said": "A one-time link for the first passkey of laptop is made.",
        "link": "https://ctl.invalid/enrol#T",
        "code": "ACD EFG",
        "expires_at": 600,
    }
    assert handover.linked(request, ask=signed)["signed"] is True and again == [(handover.SIGNERS, {})]


def test_the_wait_reads_the_signers_a_pause_apart_until_the_device_and_enough_sign_or_its_seconds_are_up() -> None:
    """Steps 8 and 9's wait (card L18h), its sleep and clock stood in: done once the device signs among approvers."""
    now, slept = [0.0], []

    def sleep(seconds: float) -> None:
        slept.append(seconds)
        now[0] += seconds

    ask, asked = _service([], ["phone"], ["phone", "phone2"], ["laptop", "phone"])
    waited = {"device": "laptop", "approvers": 2, "seconds": 10}
    done = handover.waited(waited, ask=ask, sleep=sleep, clock=lambda: now[0])
    short = handover.waited({**waited, "seconds": 2}, ask=_service(["laptop"])[0], sleep=sleep, clock=lambda: now[0])
    assert done == {"ok": True, "done": True, "signers": 2, "said": "2 devices approve, laptop among them."}
    assert len(asked) == 4 and short["said"] == "1 device approves, laptop among them."
    assert (short["done"], short["signers"]) == (False, 1)
    assert slept == [handover.PAUSE] * 5


def _kept_before(method: str, params: Mapping[str, object]) -> object:
    earlier = ["age1" + "z" * 58, "age1" + "y" * 58]
    if "recovery" not in params:
        return {"recipients": [params["computer"], *earlier], "changed": False, "recoveries": 2}
    return {"recipients": [params["computer"], params["recovery"], earlier[0]], "changed": True, "recoveries": 2}


def test_the_saves_step_keeps_a_recovery_key_only_beside_this_computer_s_and_answers_where_none_is_kept() -> None:
    """Step 10 (card L18h): root's saves.keep; its refusal for want of a recovery key answered as not kept. Once kept,
    the key holder keeps the computer's recipient with its device (computer.keep), the one the hand-back's wrap is
    sealed to (card L68); where the service keeps none, nor does the key holder."""
    ask, asked = _service([], kept=RECIPIENT)
    holder: list[tuple[str, Mapping[str, object]]] = []

    def keys(method: str, params: Mapping[str, object]) -> object:
        holder.append((method, params))
        return {"kept": True}

    unkept = handover.kept({"computer": RECOVERY, "recovery": None, "device": "laptop"}, ask=ask, keys=keys)
    made = handover.kept({"computer": RECOVERY, "recovery": RECIPIENT, "device": "laptop"}, ask=ask, keys=keys)
    held = handover.kept({"computer": RECIPIENT, "recovery": None, "device": "laptop"}, ask=ask, keys=keys)
    assert holder == [
        ("computer.keep", {"device": "laptop", "recipient": RECOVERY}),
        ("computer.keep", {"device": "laptop", "recipient": RECIPIENT}),
    ]
    assert unkept == {"ok": True, "kept": False, "said": "This computer's key to the saves is not kept yet."}
    assert (made["kept"], made["changed"], held["kept"], held["changed"]) == (True, True, True, False)
    assert [params for _, params in asked] == [
        {"computer": RECOVERY},
        {"computer": RECOVERY, "recovery": RECIPIENT},
        {"computer": RECIPIENT},
    ]
    before = handover.kept({"computer": RECIPIENT, "recovery": RECOVERY, "device": "laptop"}, _kept_before, keys)
    unchanged = handover.kept({"computer": RECIPIENT, "recovery": None, "device": "laptop"}, _kept_before, keys)
    assert before["said"] == (
        "The saves are sealed to this computer's key and the new recovery key, and still to the 1 recovery key written"
        " down before, which still open them."
    )
    assert unchanged["said"] == "The saves are sealed to this computer's key and the 2 recovery keys written down."


def _refusing(method: str, params: Mapping[str, object]) -> object:
    raise handover.Said("saves.recipients", "the recipients are out of their form")


def _unrecovered(method: str, params: Mapping[str, object]) -> object:
    raise handover.Said(handover.UNRECOVERED, "this computer's key is not kept yet")


def _full(method: str, params: Mapping[str, object]) -> object:
    raise handover.Said("saves.keep.full", "the keys kept before leave no room")


@pytest.mark.parametrize(
    ("step", "request_", "ask", "said"),
    [
        (handover.linked, {"device": "Laptop!", "node": "nLAPTOP"}, None, "not of its form"),
        (handover.linked, {"device": "laptop", "node": "n LAPTOP"}, None, "not of its form"),
        (handover.waited, {"device": "laptop", "approvers": 3, "seconds": 0}, None, "not of its form"),
        (handover.waited, {"device": "laptop", "approvers": 1, "seconds": 241}, None, "not of its form"),
        (handover.waited, {"device": "laptop", "approvers": True, "seconds": 0}, None, "not of its form"),
        (handover.kept, {"computer": "age1short", "recovery": None, "device": "laptop"}, None, "not of its form"),
        (handover.kept, {"computer": RECIPIENT, "device": "laptop"}, None, "not of its form"),
        (handover.kept, {"computer": RECIPIENT, "recovery": None, "device": "Laptop!"}, None, "not of its form"),
        (handover.kept, {"computer": RECIPIENT, "recovery": None}, None, "not of its form"),
        (
            handover.kept,
            {"computer": RECIPIENT, "recovery": RECOVERY, "device": "laptop"},
            _refusing,
            "The controller's service refused saves.keep: the recipients are out of their form (saves.recipients).",
        ),
        (handover.linked, {"device": "laptop", "node": "nLAPTOP"}, lambda method, params: {}, "out of its form"),
        (
            handover.kept,
            {"computer": RECIPIENT, "recovery": RECOVERY, "device": "laptop"},
            _unrecovered,
            "The controller's service refused saves.keep: this computer's key is not kept yet (saves.keep.recovery).",
        ),
        (
            handover.kept,
            {"computer": RECIPIENT, "recovery": None, "device": "laptop"},
            _full,
            "The controller's service refused saves.keep: the keys kept before leave no room (saves.keep.full).",
        ),
    ],
    ids=[
        *("device", "node", "approvers", "seconds", "flag", "recipient", "field", "saves-device", "no-device"),
        *("refused", "unshaped"),
        *("unrecovered", "full"),
    ],
)
def test_a_hand_over_step_s_request_or_answer_out_of_form_or_refused_is_said(step, request_, ask, said) -> None:
    asked: list[str] = []

    def unasked(method: str, params: Mapping[str, object]) -> object:
        asked.append(method)
        return {}

    with pytest.raises(handover.Unhanded) as refused:
        step(request_, ask=ask or unasked)
    assert said in str(refused.value) and asked == []


# Values of another type than any field of a step's takes.
ANOTHER_TYPE = (
    st.none()
    | st.booleans()
    | st.floats()
    | st.lists(st.text(max_size=3), max_size=2)
    | st.dictionaries(st.text(max_size=3), st.text(max_size=3), max_size=1)
)
OFF_DEVICE = ANOTHER_TYPE | st.integers() | st.text(max_size=45).filter(lambda text: not DEVICE.fullmatch(text))
OFF_RECIPIENT = (
    ANOTHER_TYPE.filter(lambda value: value is not None)
    | st.integers()
    | st.text(max_size=70).filter(lambda text: not RECIPIENT_FORM.fullmatch(text))
)
# A step, a request of its form, and what each field takes out of its form.
STEPS = {
    "enrolled": (
        {"device": "laptop", "key": LAPTOP},
        {
            "device": OFF_DEVICE,
            "key": ANOTHER_TYPE | st.integers() | st.sampled_from(["", "k" * (handover.KEY_MOST + 1)]),
        },
    ),
    "linked": (
        {"device": "laptop", "node": "nLAPTOP"},
        {
            "device": OFF_DEVICE,
            "node": ANOTHER_TYPE
            | st.integers()
            | st.text(max_size=70).filter(lambda text: not STABLE_ID.fullmatch(text)),
        },
    ),
    "waited": (
        {"device": "laptop", "approvers": 1, "seconds": 0},
        {
            "device": OFF_DEVICE,
            "approvers": ANOTHER_TYPE
            | st.text(max_size=3)
            | st.integers().filter(lambda n: not 1 <= n <= handover.APPROVERS_MOST),
            "seconds": ANOTHER_TYPE
            | st.text(max_size=3)
            | st.integers().filter(lambda n: not 0 <= n <= handover.WAIT_MOST),
        },
    ),
    "kept": (
        {"computer": RECIPIENT, "recovery": RECOVERY, "device": "laptop"},
        {"computer": OFF_RECIPIENT, "recovery": OFF_RECIPIENT, "device": OFF_DEVICE},
    ),
}


@st.composite
def _out_of_form(draw: st.DrawFn, step: str, change: str) -> dict[str, object]:
    """A request of step's form changed once: a field more, a field fewer, or the field change names given a value of
    another type or off its pattern."""
    good, off = STEPS[step]
    request: dict[str, object] = dict(good)
    if change == "more":
        request[draw(st.text(max_size=8).filter(lambda name: name not in good))] = draw(st.text(max_size=8))
    elif change == "fewer":
        del request[draw(st.sampled_from(sorted(good)))]
    else:
        request[change] = draw(off[change])
    return request


@pytest.mark.parametrize(
    ("step", "change"), [(step, change) for step, (good, _) in STEPS.items() for change in ("more", "fewer", *good)]
)
@given(data=st.data())
def test_a_hand_over_step_s_request_out_of_its_form_is_refused_and_asks_nothing(
    step: str, change: str, data: st.DataObject
) -> None:
    """A request of enrolled, linked, waited or kept drawn outside its form (a field more or fewer, a value of another
    type or off its pattern) raises Unhanded and asks neither tailscale nor any service."""
    request = data.draw(_out_of_form(step, change))
    run, ran = _whois()
    asked: list[str] = []

    def unasked(method: str, params: Mapping[str, object]) -> object:
        asked.append(method)
        return {}

    with pytest.raises(handover.Unhanded) as refused:
        if step == "enrolled":
            handover.enrolled(request, PEER, run=run, ask=unasked)
        elif step == "kept":
            handover.kept(request, ask=unasked, keys=unasked)
        else:
            getattr(handover, step)(request, ask=unasked)
    assert "not of its form" in str(refused.value)
    assert (asked, ran) == ([], [])


def test_the_program_gives_each_new_step_its_request(monkeypatch, capsys) -> None:
    given: list[tuple[str, dict]] = []
    news = ((handover.NAME, "named"), (handover.PASSKEY, "linked"), (handover.APPROVERS, "waited"))
    for step, name in (*news, (handover.SAVES, "kept"), (handover.HAND, "hand")):
        monkeypatch.setattr(handover, name, lambda request, step=step: given.append((step, request)) or {"ok": True})
        monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b'{"device": "laptop"}')))
        assert handover.main([step]) == 0 and json.loads(capsys.readouterr().out) == {"ok": True}
    framed = (handover.RESTORE, handover.IMPORT)
    assert given == [(step, {"device": "laptop"}) for step in handover.STEPS[3:] if step not in framed]


NAMED = {"name": "control.tail0123.ts.net", "agents": "agents0", "address": "192.0.2.30"}


def test_the_name_step_installs_the_release_again_under_the_tailnet_s_name_and_says_a_refusal() -> None:
    """Step 7's name (card L18i): the updater's renamed given the name, the bridge and the address, its answer said;
    its refusal said as the hand-over's; a request out of form refused before the updater is asked."""
    asked: list[tuple[object, ...]] = []

    def rename(place: object, *given: str) -> dict[str, object]:
        asked.append((type(place).__name__, *given))
        return {"ok": True, "said": "v1.0.0 is installed: 2 of its role's tasks changed something.", "changed": 2}

    def refusing(place: object, *given: str) -> dict[str, object]:
        return {"ok": False, "said": "No release of control's is installed here: control installs one first."}

    made = handover.named(NAMED, rename=rename)
    with pytest.raises(handover.Unhanded) as refused:
        handover.named(NAMED, rename=refusing)
    unformed = []
    for changed in ({"name": "control"}, {"name": "Control.ts.net"}, {"agents": "agents 0"}, {"address": "::1"}):
        with pytest.raises(handover.Unhanded) as out_of_form:
            handover.named({**NAMED, **changed}, rename=rename)
        unformed.append(str(out_of_form.value))
    with pytest.raises(handover.Unhanded):
        handover.named({**NAMED, "listen": []}, rename=rename)
    said = "The controller answers as control.tail0123.ts.net: v1.0.0 is installed: 2 of its role's tasks changed"
    assert made == {"ok": True, "said": f"{said} something."}
    assert asked == [("Place", "control.tail0123.ts.net", "agents0", "192.0.2.30")]
    assert str(refused.value) == (
        "The updater did not install the release under the name control.tail0123.ts.net: No release of control's is"
        " installed here: control installs one first."
    )
    assert unformed == ["The name's request is not of its form: nothing was done."] * 4


def _unasked(where: object, *given: str) -> dict[str, object]:
    raise AssertionError(f"the updater was asked once the controller was marked: {given}")


def test_the_last_step_hands_over_once_removes_the_bootstrap_key_and_keeps_it_where_the_updater_refuses(
    tmp_path: Path,
) -> None:
    """The last step (cards L18i, L18j): unmarked, the updater's bridged given the name and the address, then the
    bootstrap account's key file removed and the account expired; marked, the updater not asked and the key file's
    absence no refusal; the updater's refusal said, the key kept and the account not expired; an expiry that fails
    said, the key already removed (review 605's M1); marked with the key file there again, the key removed and the
    account expired, the updater not asked; a request out of form refused before anything. The account closed whole:
    its second key file and its sudo rule removed too (review 687's L4), and the file sshd names in its home, never
    one outside it (review 692's L7)."""
    place = types.SimpleNamespace(handed=tmp_path / "handed.json")
    keys = tmp_path / "home" / ".ssh" / "authorized_keys"
    keys.parent.mkdir(parents=True)
    keys.write_text("ssh-ed25519 AAAA aw-bootstrap\n")
    second, rule = keys.with_name("authorized_keys2"), tmp_path / "sudoers.d" / "90-aw-bootstrap"
    written, outside = keys.with_name("keys-aw-bootstrap"), tmp_path / "outside" / "aw-bootstrap"
    outside.parent.mkdir()
    rule.parent.mkdir()
    for each in (second, written, outside):
        each.write_text("kept\n")
    rule.write_text(f"{names.BOOTSTRAP} ALL=(ALL) NOPASSWD:ALL\n")
    sshd_said = f"authorizedkeysfile %h/.ssh/keys-%u {outside.parent}/%u .ssh/%U\nport 22\n"
    asked: list[tuple[str, ...]] = []
    expired: list[tuple[list[str], bool]] = []

    def bridge(where: object, *given: str) -> dict[str, object]:
        asked.append(given)
        return {"ok": False, "said": "A job runs (x): nothing is installed."} if len(asked) == 1 else {"ok": True}

    def run(words: list[str], **_kwargs: object) -> subprocess.CompletedProcess[bytes]:
        expired.append((words, keys.exists()))
        failed = len(expired) == 1
        return subprocess.CompletedProcess(words, 1 if failed else 0, b"", b"usermod: cannot lock /etc/passwd" * failed)

    request = {"name": "control.tail0123.ts.net", "address": "192.0.2.30"}
    hands = {"place": place, "home": tmp_path / "home", "run": run, "rules": [rule], "sshd": lambda: sshd_said}
    with pytest.raises(handover.Unhanded) as refused:
        handover.hand(request, bridge=bridge, **hands)
    kept = keys.exists()
    with pytest.raises(handover.Unhanded) as unexpired:
        handover.hand(request, bridge=bridge, **hands)
    removed = not keys.exists()
    made = handover.hand(request, bridge=bridge, **hands)
    place.handed.write_text("{}\n")
    keys.write_text("ssh-ed25519 AAAA aw-bootstrap\n")
    dropped = handover.hand(request, bridge=_unasked, **hands)
    again = handover.hand(request, bridge=_unasked, **hands)
    with pytest.raises(handover.Unhanded) as out_of_form:
        handover.hand({**request, "agents": "eth0"}, bridge=bridge, **hands)
    said = "The controller control.tail0123.ts.net is handed over: the agents' bridge named, the bootstrap account's"
    said += " keys removed, no sudo rule of its left and the account expired."
    assert made == dropped == again == {"ok": True, "said": said, "handed": True}
    assert str(refused.value) == "The updater did not hand the controller over: A job runs (x): nothing is installed."
    assert str(unexpired.value) == "usermod ended with exit 1: usermod: cannot lock /etc/passwd."
    assert kept and removed and not keys.exists() and asked == [tuple(request.values())] * 3
    assert not second.exists() and not rule.exists() and not written.exists() and outside.exists()
    words = ["usermod", "--expiredate", "1", names.BOOTSTRAP]
    assert expired == [(words, False)] * 4
    assert str(out_of_form.value) == "The hand-over's request is not of its form: nothing was done."


def test_the_last_step_says_first_the_wait_the_updater_made_for_the_service_s_status_read(tmp_path: Path) -> None:
    """Card L88a: where bridged waited for the service's own status read before it installed, the step's words say that
    first, then the hand-over as ever."""
    place = types.SimpleNamespace(handed=tmp_path / "handed.json")
    home = tmp_path / "home"
    (home / ".ssh").mkdir(parents=True)
    waited = "Waited 12 s for the controller's status read to end."

    def bridge(where: object, *given: str) -> dict[str, object]:
        return {"ok": True, "said": f"{waited} v1.0.0 is installed.", "waited": waited}

    def run(words: list[str], **_kwargs: object) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess(words, 0, b"", b"")

    request = {"name": "control.tail0123.ts.net", "address": "192.0.2.30"}
    made = handover.hand(request, bridge=bridge, place=place, home=home, run=run, rules=[], sshd=lambda: "port 22\n")
    said = f"{waited} The controller control.tail0123.ts.net is handed over: the agents' bridge named, the bootstrap"
    said += " account's keys removed, no sudo rule of its left and the account expired."
    assert made == {"ok": True, "said": said, "handed": True}


CLOUD_INIT_HEADER = "# Created by cloud-init v. 25.1 on Mon, 21 Dec 2026 09:00:00 +0000\n"
BOOTSTRAP_RULES = f"\n# User rules for {names.BOOTSTRAP}\n{names.BOOTSTRAP} ALL=(ALL) NOPASSWD:ALL\n"
OTHER_RULES = "\n# User rules for dev\ndev ALL=(ALL) NOPASSWD:ALL\n"
LEFT = f"{CLOUD_INIT_HEADER}\n{OTHER_RULES}"


def test_the_last_step_takes_the_bootstrap_account_s_rule_out_of_cloud_init_s_file_and_no_other_account_s(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Card L83 (review 701's M2): a control VM Proxmox made has the bootstrap account's rule in cloud-init's
    90-cloud-init-users, beside any other account's. The hand-over takes out that account's lines alone, through a copy
    visudo -cf passed, the file's mode and owner kept (fchown given them: review 721's L4), and says where it removed
    the rule from (control --on's file too); where visudo refuses the copy, the file stays as it was, nothing of the
    account is closed and that is said; a file left with no rule is removed whole."""
    place = types.SimpleNamespace(handed=tmp_path / "handed.json")
    place.handed.write_text("{}\n")
    keys = tmp_path / "home" / ".ssh" / "authorized_keys"
    keys.parent.mkdir(parents=True)
    keys.write_text("ssh-ed25519 AAAA aw-bootstrap\n")
    sudoers = tmp_path / "sudoers.d"
    sudoers.mkdir()
    cloud, own = sudoers / "90-cloud-init-users", sudoers / "90-aw-bootstrap"
    before = CLOUD_INIT_HEADER + BOOTSTRAP_RULES + OTHER_RULES
    cloud.write_text(before)
    cloud.chmod(0o440)
    owner_was = (cloud.stat().st_uid, cloud.stat().st_gid)
    asked: list[tuple[list[str], str]] = []
    refusing = [True]

    def run(words: list[str], **_kwargs: object) -> subprocess.CompletedProcess[bytes]:
        asked.append((words, Path(words[-1]).read_text() if words[0] == "visudo" else ""))
        failed = words[0] == "visudo" and refusing[0]
        return subprocess.CompletedProcess(words, int(failed), b"", b"parse error in line 4" * failed)

    owned: list[tuple[int, int]] = []
    fchown = os.fchown

    def owner(handle: int, uid: int, gid: int) -> None:
        owned.append((uid, gid))
        fchown(handle, uid, gid)

    monkeypatch.setattr(os, "fchown", owner)
    request = {"name": "control.tail0123.ts.net", "address": "192.0.2.30"}
    hands = {"place": place, "home": tmp_path / "home", "run": run, "rules": (own, cloud), "sshd": lambda: ""}
    with pytest.raises(handover.Unhanded) as refused:
        handover.hand(request, bridge=_unasked, **hands)
    left, tried = (cloud.read_text(), keys.exists(), [each.name for each in sudoers.iterdir()]), asked[:]
    refusing[0] = False
    own.write_text(f"{names.BOOTSTRAP} ALL=(ALL) NOPASSWD:ALL\n")
    asked.clear()
    made = handover.hand(request, bridge=_unasked, **hands)
    checked, after, kept_as = asked[:], cloud.read_text(), (cloud.stat().st_mode & 0o777, cloud.stat().st_uid)
    cloud.chmod(0o640)
    cloud.write_text(CLOUD_INIT_HEADER + BOOTSTRAP_RULES)
    asked.clear()
    emptied = handover.hand(request, bridge=_unasked, **hands)
    said = "The controller control.tail0123.ts.net is handed over: the agents' bridge named, the bootstrap account's"
    said += f" keys removed, its sudo rule removed from {own} and {cloud} and the account expired."
    usermod = (["usermod", "--expiredate", "1", names.BOOTSTRAP], "")
    assert str(refused.value) == (
        f"The bootstrap account's sudo rule was left in {cloud}: visudo ended with exit 1: parse error in line 4."
    )
    assert left == (before, True, [cloud.name]) and [kept for _, kept in tried] == [LEFT]
    assert made == {"ok": True, "said": said, "handed": True} and not keys.exists()
    assert after == LEFT and checked[1:] == [usermod]
    copy, kept = checked[0]
    assert copy[:2] == list(handover.VISUDO) and Path(copy[2]).parent == sudoers and Path(copy[2]).name[0] == "."
    assert kept == after and kept_as == (0o440, os.getuid()) and owned == [owner_was] * 2
    assert emptied["said"] == said.replace(f"{own} and ", "") and asked == [usermod]
    assert list(sudoers.iterdir()) == []
    assert handover.RULES == (Path(names.BOOTSTRAP_RULE), Path("/etc/sudoers.d/90-cloud-init-users"))


UNRULED = [
    pytest.param(
        f"{names.BOOTSTRAP} ALL=(ALL) NOPASSWD:ALL\n#1000 ALL=(ALL) NOPASSWD:ALL\n",
        (True, "#1000 ALL=(ALL) NOPASSWD:ALL\n", 1),
        id="a uid's rule",
    ),
    pytest.param(
        f"{names.BOOTSTRAP} ALL=(ALL) NOPASSWD:ALL\n#include /etc/sudoers.d/kept\n#includedir /etc/sudoers.d/more\n",
        (True, "#include /etc/sudoers.d/kept\n#includedir /etc/sudoers.d/more\n", 1),
        id="includes",
    ),
    pytest.param(
        f"# User rules for {names.BOOTSTRAP}\n# a comment\n\n", (False, None, 0), id="the heading alone, no rule"
    ),
    pytest.param(
        f"{names.BOOTSTRAP} ALL=(ALL) NOPASSWD:ALL\n{names.BOOTSTRAP}2 ALL=(ALL) NOPASSWD:ALL\n",
        (True, f"{names.BOOTSTRAP}2 ALL=(ALL) NOPASSWD:ALL\n", 1),
        id="another account of a longer name",
    ),
    pytest.param(
        f"dev,{names.BOOTSTRAP} ALL=(ALL) NOPASSWD:ALL\n",
        "dev,aw-bootstrap ALL=(ALL) NOPASSWD:ALL",
        id="a user list",
    ),
    pytest.param(
        f"User_Alias BOOT = {names.BOOTSTRAP}\nBOOT ALL=(ALL) NOPASSWD:ALL\n",
        "User_Alias BOOT = aw-bootstrap",
        id="an alias",
    ),
    pytest.param(
        f"{names.BOOTSTRAP} ALL=(ALL) NOPASSWD:ALL\nDefaults:{names.BOOTSTRAP} !requiretty\n",
        "Defaults:aw-bootstrap !requiretty",
        id="defaults",
    ),
]


@pytest.mark.parametrize(("text", "expected"), UNRULED)
def test_a_sudoers_line_is_a_rule_by_sudoers_reading_and_one_still_naming_the_account_is_refused(
    tmp_path: Path, text: str, expected: tuple[bool, str | None, int] | str
) -> None:
    """Review 721's L2 and L3 (card L83), in process: a # line is a rule where sudoers reads one, a uid's (#1000) or an
    include's, kept and put through visudo; a file of cloud-init's heading alone is removed and no rule said removed; a
    rule kept that still names the account (a user list, an alias, Defaults) is refused, the file as it was, the line
    said; another account whose name begins with the bootstrap's is not it."""
    path = tmp_path / "90-cloud-init-users"
    path.write_text(text)
    asked: list[list[str]] = []

    def run(words: list[str], **_kwargs: object) -> subprocess.CompletedProcess[bytes]:
        asked.append(words)
        return subprocess.CompletedProcess(words, 0, b"", b"")

    if isinstance(expected, str):
        with pytest.raises(handover.Unhanded) as refused:
            handover.unruled(path, run)
        said = handover.NAMED_LEFT.format(path=path, line=expected)
        assert (str(refused.value), path.read_text(), asked) == (said, text, [])
        return
    ruled = handover.unruled(path, run)
    left = path.read_text() if path.exists() else None
    assert (ruled, left, len(asked)) == expected
