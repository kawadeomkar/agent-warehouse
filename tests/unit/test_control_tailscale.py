"""Tailscale's web login at a client, the controller's side: the kinds tailscale.start and tailscale.check
(lib/claude_vm/control/job/tailscale.py; card L21m, docs/architecture/engine/11-control.md §16.11), run on stand-in
machines whose tailscale is tests/molecule/fake_tailscale.sh, through the real wanted, possible, decide and reported.

Review 680's round: the job reads the VM by a changing read of its host for what Tailscale's join reads of its record
(configure.tailscale_of), so a start on the settings reach.layered gives signs the VM in, and a client's login writes
the record's joined as a computer's run does (H1, M2: against the fake Proxmox); a node key is marked only on a sign-in
of the role's signed in, any other login reported and left (H2); and no start runs a keyless up on a node the web
login may not sign in - a login made by hand, a Tailscale not the role's, an expired login made elsewhere, the method
key (H3), each with the line a computer's run leaves for NEXT STEPS (L5). A page of another's, Tailscale off and a
machine reached that is not the one named end as before.
"""

from __future__ import annotations

import asyncio
import dataclasses
import os
import threading
from types import SimpleNamespace

import pytest
import test_aw_login_tailscale
import test_aw_signin_tailscale
from aw_machine import SSH_FOLDER, Machine, filed, target
from test_aw_configure import _provisioned
from test_aw_signin_tailscale import LATE, _joined, _settings, _ups
from test_aw_tailscale import NODE
from test_control_opening import Keys, _ctx, _handed, _host, _vault, handed_over_at

from claude_vm.control import names
from claude_vm.control.job import main, opening
from claude_vm.control.job import reach as reaching
from claude_vm.control.job import tailscale as joining
from claude_vm.control.service.opened import AUTOMATION, HOP_KEYS
from claude_vm.control.service.signins import PLACE
from claude_vm.engine import configure, fleet, record
from claude_vm.guest.layer2 import step, tailscale
from claude_vm.runs import job as jobs

GIVEN = ("vm_name", "tailscale_joined_before", "tailscale_key_allowed")
made, job, reach = test_aw_login_tailscale.made, test_aw_signin_tailscale.job, test_aw_signin_tailscale.reach
SIGNED = {"nodekey": NODE, "state": "Running", "prefs-hostname": "alpha"}
RECORD = record.Record(kind="vm", uuid="0b0e8a54-3c1a-4f0e-9d2b-6a7c1e2f3a4b", stage="finished", name="alpha")


def _place(name: str, host: str = "pve", vmid: int = 101) -> dict[str, object]:
    """A machine's place as the service gives a job it (opened.place), on host."""
    hop = {"hop_address": "192.0.2.1", "hop_account": "root", "hop_port": 22, HOP_KEYS: []}
    own = {"vm_ssh_route": "direct", "network_proxy": "", "tls_ca_file": "", "vm_ssh_options": {}}
    return {"host": host, "name": name, "address": "192.0.2.10", "vmid": vmid, AUTOMATION: "", **hop, **own}


@pytest.fixture
def proxmox(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """The host's changing read stood in, its VM the one each run sets (vm), and each write of its join kept
    (written); the host it opens (opened) closed after (closed)."""
    kept = SimpleNamespace(vm=None, written=[], closed=[])
    monkeypatch.setattr(fleet, "requested", lambda host, asked, **how: SimpleNamespace(targets=[kept.vm]))
    monkeypatch.setattr(configure, "record_joined", lambda client, owned, vpns: kept.written.append(tuple(vpns)))

    async def opened(ctx: object, host: str, words: object) -> object:
        return SimpleNamespace(host=SimpleNamespace(client="client", close=lambda: kept.closed.append(host)))

    kept.opened = opened
    return kept


def _web(
    job: jobs.Job,
    made: Machine,
    proxmox: SimpleNamespace,
    starts: bool,
    asked: str = "",
    read: str = "",
    off: tuple[str, ...] = (),
    **over: object,
) -> tuple[str, list[tuple[str, str, dict[str, object]]]]:
    """A start's job (a check's where not starts) for made, asked by its identity (asked's where given), its step under
    the fleet's settings and over, none of GIVEN among them; the VM its host's read finds asked's (read's where given),
    its record naming no Tailscale and keeping off switched off: how it ended and each event, its kind, words and
    data."""
    identity = asked or made.identity
    vm = {"name": made.name, "vmid": 101, "identity": read or identity, "kind": "vm"}
    vm["record"] = dataclasses.replace(RECORD, switched_off=off)
    proxmox.vm = SimpleNamespace(**vm, owned="owned")
    settings = {name: value for name, value in _settings(made, **over).items() if name not in GIVEN}

    async def machine(ctx: object, name: str) -> step.Context:
        cancelled = threading.Event()
        return step.Context(job, target(made), made.identity, settings, dict(os.environ), cancelled, become_exe="sudo")

    said: list[tuple[str, str, dict[str, object]]] = []
    ctx = SimpleNamespace(arguments={"machine": identity, PLACE: _place(made.name)}, register=lambda one: None)
    ctx.emit = lambda kind, machine, text, **data: said.append((kind, text, data))
    work = joining.Web(machine=machine, opened=proxmox.opened, starts=starts)
    return asyncio.run(work(ctx)), said  # type: ignore[arg-type]


@pytest.mark.parametrize("case", ["made by hand", "not the role's"])
def test_a_login_the_markers_do_not_name_is_reported_and_left_by_a_start_and_a_check(
    job: jobs.Job, reach, proxmox: SimpleNamespace, case: str
) -> None:
    """Review 680's H2: a node signed in by a login the person made by hand on the role's Tailscale, or on a Tailscale
    the role did not install, is reported and left by both kinds: no up, no mark (so aw destroy never takes it for the
    product's), state none; the record's joined written where the role's Tailscale had a login, as a computer's run
    writes it."""
    made = reach(ts=SIGNED, ours=case == "made by hand")
    for starts in (True, False):
        ended, said = _web(job, made, proxmox, starts)
        [(kind, text, data)] = said
        assert (ended, kind, data["state"]) == ("succeeded", joining.EVENT, joining.NONE), text
        assert text.startswith("alpha: ") and "page" not in data
    assert _ups(made) == [] and _joined(made) is None
    assert proxmox.written == ([("tailscale",)] * 2 if case == "made by hand" else [])
    assert proxmox.closed == ["pve", "pve"]


def test_a_start_that_finds_the_role_s_own_sign_in_signed_in_adopts_it(
    job: jobs.Job, reach, proxmox: SimpleNamespace
) -> None:
    """Review 680's H2: a start on a node whose sign-in of the role's (marked pending) is signed in runs no up and
    adopts it, as decide's adopt does: its node key marked, state signed_in, the record's joined written."""
    made = reach(ts=SIGNED, marker=tailscale.PENDING)
    ended, [(_, text, data)] = _web(job, made, proxmox, True)
    assert (ended, data["state"], _ups(made)) == ("succeeded", joining.SIGNED, []), text
    assert _joined(made) == f"nodekey:{NODE}\n" and proxmox.written == [("tailscale",)]


@pytest.mark.parametrize("case", ["an expired login made elsewhere", "the method key"])
def test_a_node_the_web_login_may_not_sign_in_starts_no_up_and_leaves_its_line_for_next_steps(
    job: jobs.Job, reach, proxmox: SimpleNamespace, case: str
) -> None:
    """Review 680's H3 and L5: an expired login made elsewhere, and the method key, are reported by the start with no
    keyless up and no mark, its line for NEXT STEPS in its event's left; a check finds it not signed in yet and marks
    nothing."""
    expired = case == "an expired login made elsewhere"
    made = reach(ts={"expired": "f" * 64, "approve-after": "1"}, marker=NODE) if expired else reach()
    over = {} if expired else {"tailscale_auth_method": "key"}
    before = _joined(made)
    ended, said = _web(job, made, proxmox, True, **over)
    [(_, text, data)] = said
    assert (ended, data["state"]) == ("succeeded", joining.NONE) and "page" not in data
    assert data.get("left") == text, data
    ended, said = _web(job, made, proxmox, False, **over)
    [(_, text, data)] = said
    not_yet = joining.NOT_YET.format(machine="alpha", state="NeedsLogin")
    assert (ended, data["state"], text) == ("succeeded", joining.WAITING, not_yet)
    assert _ups(made) == [] and _joined(made) == before
    assert proxmox.written == ([("tailscale",)] * 2 if expired else [])


@pytest.mark.parametrize("case", ["off", "kept off by its record", "a page not tailscale's", "elsewhere"])
def test_tailscale_off_a_page_of_another_s_and_a_machine_not_the_one_named_end_the_start(
    job: jobs.Job, reach, proxmox: SimpleNamespace, case: str
) -> None:
    """Card L21m: Tailscale off, by the settings or for a VM whose record keeps vpn=none (card L13), is said, its state
    none; a page held to neither Tailscale's nor the control server's is
    shown to nobody, marks nothing and fails the job; a machine reached, or a VM its host's read finds, that is not the
    one named is refused."""
    made = reach(ts={**LATE, "authurl-base": "https://evil.example"} if case == "a page not tailscale's" else LATE)
    if case == "elsewhere":
        with pytest.raises(main.Refused, match="not the one the job names"):
            _web(job, made, proxmox, True, asked=f"agent-warehouse-{'f' * 8}-ffff-4fff-8fff-{'f' * 12}")
        with pytest.raises(main.Refused, match="not the one the job names"):
            _web(job, made, proxmox, True, read=f"agent-warehouse-{'e' * 8}-eeee-4eee-8eee-{'e' * 12}")
        assert _ups(made) == [] and proxmox.closed == ["pve", "pve"]
        return
    kept = {"off": {"vpn": "none"}, "kept off by its record": {"off": ("vpn",)}}.get(case, {})
    ended, said = _web(job, made, proxmox, True, **kept)
    [(_, text, data)] = said
    assert "page" not in data and "evil.example" not in text and _joined(made) is None
    if kept:
        assert (ended, data["state"], _ups(made)) == ("succeeded", joining.NONE, [])
    else:
        assert (ended, data["state"], len(_ups(made))) == ("failed", joining.NONE, 1)


def test_a_client_s_login_signs_the_vm_in_on_the_layer_s_settings_and_records_its_join_as_a_computer_s_run_does(
    made, job: jobs.Job, engine_guard, monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    """Review 680's H1 and M2, against the fake Proxmox: on the settings reach.layered gives, which hold nothing of
    GIVEN, a start reads the VM by a changing read of the host the job opens with its grant's token, runs one keyless
    up, marks the sign-in pending and writes the record's joined; once the person approves it a check marks its node
    key, the record already saying so."""
    monkeypatch.setattr(tailscale, "PAUSE", 0.0)
    monkeypatch.setattr(tailscale, "FOREIGN", (str(tmp_path / "foreign" / "tailscaled"),))
    [(vmid, each)] = _provisioned(made, "delta").values()
    for name, content in LATE.items():
        (each.home / ".tailscale-fake" / name).write_text(content)
    (each.root_home / ".tailscale-fake").symlink_to(each.home / ".tailscale-fake")
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    filed(each)
    host, handed, vault = _host(), _handed(), _vault()
    handed_over_at(made.base)
    place = _place("delta", host, vmid)
    given = {"vpn": "tailscale", "tailscale_marker_dir": str(each.home / "markers"), "login_desktop": False}
    layered: list[set[str]] = []

    async def machine(ctx: object, identity: str) -> step.Context:
        hosted = await reaching.layered(ctx, reaching.placed(place))  # type: ignore[arg-type]
        layered.append(set(GIVEN) & set(hosted.settings))
        settings = {**hosted.settings, "network_proxy": "", "tls_ca_file": "", **given}
        cancelled = threading.Event()
        return step.Context(job, target(each), each.identity, settings, dict(os.environ), cancelled, become_exe="sudo")

    def run(kind: str) -> tuple[str, list[dict[str, object]]]:
        keys = Keys(kind, host, vault)
        ctx, stood = _ctx(tmp_path, kind, {"machine": each.identity, PLACE: place}, keys, handed)
        work = joining.Web(machine=machine, opened=opening.Fleet().opened, starts=kind == names.START_TAILSCALE)
        return asyncio.run(work(ctx)), [event["data"] for event in stood.events.said if event["kind"] == "tailscale"]

    ended, [data] = run(names.START_TAILSCALE)
    assert (ended, data["state"], len(_ups(each)), _joined(each)) == ("succeeded", "waiting", 1, "pending\n")
    assert made.record(vmid).joined == ("tailscale",) and layered == [set()]
    states = [run(names.CHECK_TAILSCALE)[1][0]["state"] for _ in range(3)]
    assert joining.SIGNED in states and str(_joined(each)).startswith("nodekey:"), states
    assert made.record(vmid).joined == ("tailscale",) and len(_ups(each)) == 1
