"""The controller's fleet opened (docs/architecture/engine/11-control.md §16.11, card L46a): the service's Fleet reads
its hosts and settings from the fleet's home on the controller and its machines, each by its identity in the engine's
form, with their addresses, from the newest status read that landed each host, an address None only where its machine
is gone, from the service's start; a status read is refused until a vault is on the service's side; the fleet opens
when its record appears; a change of the home or a new read is seen, and the key files are sent again at each change
of the fleet."""

from __future__ import annotations

import asyncio
import base64
import dataclasses
import functools
import hashlib
import json
import tempfile
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from claude_vm import proxmox
from claude_vm.cli import status_given, status_inputs
from claude_vm.control import names
from claude_vm.control.job import github, status_read
from claude_vm.control.service import admission, api, approvals, audit, jobs, keyfiles, main, opened, starter, store
from claude_vm.engine import fleet
from claude_vm.fleet import hopkeys, hosts, paths, record, sealed, vaultkey
from claude_vm.ssh import hostkeys

ALPHA, BETA, GAMMA, DELTA = (
    "3f2a1b4c-5d6e-4f70-8a9b-0c1d2e3f4a5b",
    "9b8a7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d",
    "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d",
    "5c4b3a29-1807-4f6e-9d5c-4b3a29180706",
)
NEWEST, OLDER = "000000000000000c", "000000000000000b"
STEP = 0.01


def _vm(name: str, uuid: str, vmid: int, address: str = "", **more: object) -> dict[str, object]:
    config = {"smbios1": f"uuid={uuid.upper()}", "name": name}
    return {"name": name, "vmid": vmid, "status": "running", "address": address, "config": config, **more}


def _report(*vms: dict[str, object]) -> dict[str, object]:
    return {"exit": 0, "proxmox": {}, "vms": list(vms), "attention": []}


def test_a_host_s_machines_are_its_landed_report_s_each_by_the_engine_s_identity_and_an_unread_one_lists_none() -> None:
    """Each VM the report lists with a name, a VMID and an SMBIOS UUID is a machine of its host, its identity the
    engine's (fleet.Target.identity, agent-warehouse-<UUID>, the name its host key is filed under), never a bare UUID;
    a nameless VM, one with no UUID or a VMID that is no number, and a listed machine are none; a report whose Proxmox
    was unread lists none at all. Each carries its record's own repositories (own_repos), push and what it keeps
    switched off, the switch-off list's names alone, as its row says them, none where it says none."""
    alpha = _vm("alpha", ALPHA, 101, "10.0.0.5")
    report = _report(
        alpha,
        _vm("", BETA, 102),
        {**_vm("beta", BETA, 103), "config": {}},
        _vm("gamma", GAMMA, True),
        {**_vm("delta", GAMMA, 104), "kind": "machine"},
        {
            **_vm("epsilon", GAMMA, 105),
            "state": "stopped",
            "own_repos": ["alpha", "Zeta"],
            "push": True,
            "switched_off": ["deploy_code", "vm_cores", ["repo_sync"], "repo_sync"],
        },
    )
    made = opened.found("lab", report)
    unread = opened.found("lab", status_read.unread("not read: it hung"))
    config = alpha["config"]
    assert made == (
        opened.Found("lab", "alpha", f"agent-warehouse-{ALPHA}", 101, "running", "10.0.0.5"),
        opened.Found(
            "lab",
            "epsilon",
            f"agent-warehouse-{GAMMA}",
            105,
            "stopped",
            "",
            "",
            ("alpha", "Zeta"),
            True,
            ("deploy_code", "repo_sync"),
        ),
    )
    assert (made[0].repositories, made[0].push) == (None, False)
    assert made[0].identity == f"{fleet.IDENTITY}{proxmox.smbios_uuid(config)}" == proxmox.ssh_host_key_alias(config)
    assert made[0].identity != ALPHA
    assert unread is None and opened.found("lab", {"proxmox": {}}) is None


def _down(vm: str) -> dict[str, object]:
    text = "it is a member of pool p on a node that is down (pve2): not read, so not known to be this fleet's"
    return {"level": "unread", "vm": vm, "source": "status", "subject": vm, "text": text, "command": ""}


def test_a_machine_is_gone_only_where_a_read_that_landed_its_host_lists_it_no_more_or_its_host_is_gone() -> None:
    """A host a read landed takes that read's machines, one that came with no address keeping the one it had under its
    identity, and one that read says unread (its node down, its configuration unread), by its VMID or its name, kept
    with no state, never an older read's running (review 632's M3); a host no read landed this time keeps its machines;
    a host gone from the fleet takes its machines with it; a host's reads folded from the oldest give the newest's
    machines, each with the last address any gave, one only an older read listed gone, and one the newest says unread
    kept."""
    alpha = opened.Found("lab", "alpha", "agent-warehouse-a", 101, "running", "10.0.0.5")
    beta = opened.Found("lab", "beta", "agent-warehouse-b", 102, "running", "10.0.0.6")
    delta = opened.Found("lab", "delta", "agent-warehouse-d", 104, "running", "10.0.0.8")
    eps = opened.Found("lab", "eps", "agent-warehouse-e", 106, "running", "10.0.0.7")
    gamma = opened.Found("far", "gamma", "agent-warehouse-c", 201, "running", "10.0.1.5")
    old = opened.Found("old", "omega", "agent-warehouse-o", 301, "running", "10.0.2.5")
    before = {"lab": (alpha, beta, delta, eps), "far": (gamma,), "old": (old,)}
    stopped = opened.Found("lab", "alpha", "agent-warehouse-a", 101, "stopped", "")
    again = opened.Found("lab", "beta", "agent-warehouse-z", 105, "running", "")
    landed = {"lab": (stopped, again), "far": None}
    said = opened.unread({"attention": [_down("VMID 104"), _down("eps"), {**_down("beta"), "level": "warn"}]})
    held = opened.kept(before, landed, ("far", "lab", "new"), {"lab": said})
    kept_alpha = opened.Found("lab", "alpha", "agent-warehouse-a", 101, "stopped", "10.0.0.5")
    assert said == {"VMID 104", "eps"}
    unknown = [dataclasses.replace(one, state="") for one in (delta, eps)]
    assert held == {"lab": (kept_alpha, again, *unknown), "far": (gamma,)}
    newest = _report(_vm("alpha", ALPHA, 101, "10.0.0.9"), _vm("eps", GAMMA, 106))
    newest["attention"] = [_down("VMID 104")]
    older = _report(
        _vm("alpha", ALPHA, 101, "10.0.0.5"),
        _vm("beta", BETA, 102, "10.0.0.6"),
        _vm("delta", DELTA, 104, "10.0.0.8"),
        _vm("eps", GAMMA, 106, "10.0.0.7"),
    )
    folded = opened.folded({}, {"lab": [newest, older], "far": [older]}, ("lab",))
    addresses = [(one.name, one.address) for one in folded["lab"]]
    assert addresses == [("alpha", "10.0.0.9"), ("eps", "10.0.0.7"), ("delta", "10.0.0.8")] and list(folded) == ["lab"]


def _ed25519(fill: int) -> str:
    blob = b"".join(len(part).to_bytes(4) + part for part in (b"ssh-ed25519", bytes([fill]) * 32))
    return "ssh-ed25519 " + base64.b64encode(blob).decode()


HOP_KEY, OTHER_HOP_KEY = (_ed25519(fill) for fill in (1, 2))
LAB = "address: 192.0.2.10\ntoken_user: aw@pve\ntoken_id: aw\njump: aw-hop\nssh_port: 2222\n"
CLIENT = "network_proxy: none\nhosts:\n  lab:\n    vm_ssh_route: host\nvm_ssh_options:\n  ServerAliveInterval: '15'\n"


def _home(root: Path, **settings: object) -> paths.Home:
    where = opened.home(root)
    (paths.fleet_dir(where) / paths.HOSTS / "lab").mkdir(parents=True)
    (paths.fleet_dir(where) / paths.HOSTS / "far").mkdir()
    (paths.fleet_dir(where) / paths.HOSTS / "Upper").mkdir()
    (paths.fleet_dir(where) / paths.HOSTS / "bad").mkdir()
    record.write(where, record.first(record.new_id()))
    (paths.fleet_dir(where) / "settings.yml").write_text("".join(f"{k}: {v}\n" for k, v in settings.items()))
    (paths.fleet_dir(where) / paths.HOSTS / "lab" / "settings.yml").write_text("proxmox_template_route: api\n")
    (paths.fleet_dir(where) / paths.HOSTS / "lab" / hosts.HOST_FILE).write_text(LAB)
    paths.client_file(where).parent.mkdir(parents=True, exist_ok=True)
    paths.client_file(where).write_text(CLIENT)
    (paths.fleet_dir(where) / paths.HOSTS / "bad" / "settings.yml").write_text("proxmox_template_route: [\n")
    return where


def _never(*args: object, **kwargs: object) -> None:
    raise AssertionError("the service read the vault")


def _body(host: str, report: dict[str, Any], landed: bool = True) -> str:
    return json.dumps({"format": status_read.FORMAT, "host": host, "read_at": {} if landed else None, "report": report})


async def _read(kept: store.Store, folder: Path, job: str, ended: int, **bodies: str) -> None:
    given = json.dumps(status_read.arguments(dict.fromkeys(bodies, {})))
    await kept.write(
        lambda connection: connection.execute(
            "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at, ended_at)"
            " VALUES (?, ?, 'succeeded', ?, ?, 0, ?)",
            (job, names.READ_STATUS, job, given, ended),
        )
    )
    (folder / job).mkdir(parents=True)
    for host, body in bodies.items():
        (folder / job / status_read.document(host)).write_text(body)


@pytest.mark.anyio
async def test_the_fleet_at_the_controller_s_home_is_its_hosts_settings_and_the_machines_its_reads_landed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A home with a fleet's record gives its hosts (a folder no host's name dropped), the fleet's settings and each
    host's route, one unread seeded, each host's settings for a status read with no vault opened (L46j: fresh, an
    unworked host its refusal), the approvals list the opt-in with the machines unread and each one's state, mints for
    each machine found under the opt-in and none without, names a request's machines whole, and gives a machine's
    address by its name and its place by its identity with its host's hop and the controller's own rows for it (L46c;
    none without an address or a host.yml) and its road by its name (L21g) from the newest read that landed its host,
    else an older one. Review 646: a machine's place carries its record's automation account (H1) and its hop's key
    lines from the fleet's folder (fleet/hopkeys.py), never a path nor a home's file, under the service's real
    environment too (H2, P2), and its record's own repositories and push, which its GitHub App token is minted by."""
    folder, root = tmp_path / "jobs", tmp_path / "fleet"
    where = _home(root, github_app="true", agents_vm_cap=3)
    recorded = {"automation": "aw-auto", "own_repos": ["alpha", "Zeta"], "push": True, "switched_off": ["deploy_code"]}
    lab = _report(_vm("alpha", ALPHA, 101, "10.0.0.5", **recorded), _vm("delta", DELTA, 104))
    far = _report(_vm("gamma", GAMMA, 201, "10.0.1.5"))
    hopkeys.keep(where, "lab", [hostkeys.parse(HOP_KEY)])
    hopkeys.keep(where, "far", [hostkeys.parse(OTHER_HOP_KEY)])
    (tmp_path / ".ssh").mkdir()
    (tmp_path / ".ssh" / "known_hosts").write_text(f"[192.0.2.10]:2222 {OTHER_HOP_KEY}\n")
    async with await store.Store.open(tmp_path / "s.sqlite") as kept:
        documents = status_read.Documents(folder)
        made = await opened.at(kept, documents, root, environ={"HOME": str(tmp_path)})
        await _read(kept, folder, OLDER, 900, lab=_body("lab", lab), far=_body("far", far))
        unread = status_read.unread("not read: it hung")
        await _read(kept, folder, NEWEST, 1000, lab=_body("lab", lab), far=_body("far", unread, False))
        hosts, cap, seconds = await made.hosts(), await made.agents_cap(), await made.code_seconds()
        minted, approving = await made.minted(), await made.approving()
        named = await made.machines("login", {"names": ["alpha", "ghost", "gamma"]})
        nameless = await made.machines("login", {})
        addresses = [made.address(name) for name in ("alpha", "gamma", "ghost")]
        places = [made.place(f"agent-warehouse-{each}") for each in (ALPHA, GAMMA, DELTA, "ghost")]
        roads = [made.road(name) for name in ("alpha", "delta", "ghost")]
        homes = []
        for environ in ({"HOME": "/"}, {}):
            made.environ = environ
            homes.append(made.place(f"agent-warehouse-{ALPHA}"))
        made.environ = {"HOME": str(tmp_path)}
        # lab whole: the three settings each host sets for itself (hosts/kinds.py's always), as aw init writes them.
        with (paths.fleet_dir(where) / paths.HOSTS / "lab" / "settings.yml").open("a") as whole:
            whole.write("proxmox_node: pve\nproxmox_storage: local-lvm\nproxmox_bridge: vmbr0\nproxmox_pool: aw\n")
        with monkeypatch.context() as unvaulted:
            unvaulted.setattr(vaultkey, "open", _never)
            unvaulted.setattr(sealed, "read", _never)
            fresh = await made.fresh()
            # test: S1-1's P3, a name another host holds too read at lab with no GitHub or Tailscale line, saying why
            far_held = made.held["far"]
            made.held["far"] = (*far_held, opened.Found("far", "alpha", "f" * 40, 202, "running", ""))
            twinned = await made.fresh()
            made.held["far"] = far_held
        signing = await made.github_auth()
        (paths.fleet_dir(where) / "settings.yml").write_text("github_app: false\ngithub_auth: false\n")
        off, approving_off = await made.minted(), await made.approving()
        # test: card L13, a setting that can't be read is no App switched off, whose mints and sign-ins would go
        (paths.fleet_dir(where) / "settings.yml").write_text("github_app: [\n")
        unsaid = await made.minted()
        (paths.fleet_dir(where) / "settings.yml").write_text("github_app: false\ngithub_auth: false\n")
        # test: X5's item 8, no renewal of a GitHub login the fleet signs no VM in with
        assert signing and not await made.github_auth()
    assert hosts == ("bad", "far", "lab") and (cap, seconds) == (3, 120) and made.seeded("bad")
    assert minted == [f"agent-warehouse-{each}" for each in (GAMMA, ALPHA, DELTA)] and off == () and unsaid is None
    states = {"alpha": "running", "delta": "running", "gamma": "running"}
    assert approving == approvals.Fleet(True, None, states) and approving_off == approvals.Fleet(False, None, states)
    assert named == [
        approvals.Machine("alpha", f"agent-warehouse-{ALPHA}", 101),
        approvals.Machine("gamma", f"agent-warehouse-{GAMMA}", 201),
    ]
    assert nameless == () and addresses == ["10.0.0.5", "10.0.1.5", None]
    alpha = {"name": "alpha", "identity": f"agent-warehouse-{ALPHA}", "address": "10.0.0.5", "state": "running"}
    # test: review L6-1's H3, the road says what the machine keeps switched off, which code at a client applies
    assert roads[0] == {**alpha, "user": "dev", "switched_off": ["deploy_code"]} and roads[2] is None
    # test: review 650's L3, a machine read with no address is answered with its state, for the road's own refusal
    assert roads[1] is not None and not roads[1]["address"] and roads[1]["state"] == "running"
    assert places == [
        {
            **{opened.HOST: "lab", opened.NAME: "alpha", opened.ADDRESS: "10.0.0.5", opened.VMID_KEY: 101},
            **{opened.HOP_ADDRESS: "192.0.2.10", opened.HOP_ACCOUNT: "aw-hop", opened.HOP_PORT: 2222},
            **{"vm_ssh_route": "host", "vm_ssh_options": {"ServerAliveInterval": "15"}},
            **{"network_proxy": "none", "tls_ca_file": ""},
            opened.HOP_KEYS: [HOP_KEY],
            opened.AUTOMATION: "aw-auto",
            **{opened.REPOSITORIES: ["alpha", "Zeta"], opened.PUSH: True},
        },
        None,
        None,
        None,
    ]
    assert homes == [places[0], places[0]]
    assert sorted(fresh) == ["bad", "far", "lab"] and made.seeded("lab") and not made.seeded("far")
    assert all(status_given.UNWORKED in fresh[host] for host in ("bad", "far")), fresh
    lab_read = fresh["lab"]
    assert status_given.UNWORKED not in lab_read and lab_read[status_read.OPTS] == status_given.opts("")
    assert lab_read["hop"][status_given.HOST_KEYS] == [HOP_KEY] and status_inputs.UNFILLED in lab_read["vm"]
    assert "known_hosts" not in lab_read["hop"] and lab_read["pool"]["desired"] is None
    twin = twinned["lab"]["per_vm"]["alpha"]["vm"]
    assert "alpha" not in lab_read["per_vm"] and twin["github"]["unhosted"] == status_inputs.TWIN
    assert (twin["github"]["login_command"], twin["tailscale"]["login_command"]) == ("", ""), twin
    assert opened.home().root == Path(names.SERVICE_STATE)
    assert (where.state, where.key_file) == (root / paths.STATE, root / paths.KEY)


CASES = {
    "fleet": {"only": "configure"},
    "stopped": {"names": ["eps"], "start": True},
    "running": {"names": ["alpha"], "start": True},
    "named": {"names": ["gamma"], "only": "configure"},
}


@pytest.mark.anyio
async def test_x29_s_cases_against_the_list_over_the_opened_fleet_every_machine_with_its_state(tmp_path: Path) -> None:
    """X29 against the list over the opened fleet, from the page, a terminal and an agent's device alike: a nameless
    configure waits for an approval that lists every machine the reads landed, and a start of a machine found stopped
    waits as a start; a named configure and a start of a machine found running wait for none (admitted, then held by
    the lock the first took). A machine named twice across hosts, in two states, is no running one."""
    import test_control_approvals as listing

    folder, root = tmp_path / "jobs", tmp_path / "fleet"
    _home(root, github_app="false")
    lab = _report(_vm("alpha", ALPHA, 101), {**_vm("eps", BETA, 102), "status": "stopped"}, _vm("twice", DELTA, 103))
    far = _report(_vm("gamma", GAMMA, 201), {**_vm("twice", DELTA.replace("5", "6"), 202), "status": "stopped"})
    async with await store.Store.open(tmp_path / "s.sqlite") as kept:
        await _read(kept, folder, NEWEST, 1000, lab=_body("lab", lab), far=_body("far", far))
        fleet = await opened.at(kept, status_read.Documents(folder), root, {"HOME": str(tmp_path)})
        said: dict[tuple[int, str], object] = {}
        async with listing._service(tmp_path / "service", fleet.approving, machines=fleet.machines) as made:
            for n, caller in enumerate((listing.PAGE, listing.LAPTOP, listing.AGENT)):
                for case, asked in CASES.items():
                    said[n, case] = listing._code(await made.ask("deploy", caller, request_id=f"{case}-{n}", **asked))
            listed = await made.rows("SELECT request_id, operation FROM approvals ORDER BY request_id")
            why = await made.rows("SELECT detail FROM audit WHERE outcome = ? ORDER BY seq", approvals.REQUIRED)
        twice = (await fleet.approving()).stopped(["twice"])
    waits = {(n, case): case in ("fleet", "stopped") for n in range(3) for case in CASES}
    assert {key: code == approvals.REQUIRED for key, code in said.items()} == waits
    assert said[0, "running"] is None and said[0, "named"] is None
    machines = {request: [one["name"] for one in json.loads(operation)["machines"]] for request, operation in listed}
    every = ["gamma", "twice", "alpha", "eps", "twice"]
    assert machines == {**{f"fleet-{n}": every for n in range(3)}, **{f"stopped-{n}": ["eps"] for n in range(3)}}
    assert [detail for (detail,) in why] == ["fleet", "start"] * 3 and twice


@pytest.mark.anyio
async def test_a_machine_its_host_s_newest_read_says_unread_is_started_only_approved_and_a_run_lists_its_host_s(
    tmp_path: Path,
) -> None:
    """Review 632's M3: a machine an older read found running and its host's newest read says unread has no state, so a
    start of it waits as a start and a renewal hands it as no running one. L1: a request's machines are those of the
    host the service named for its run, a whole one's every machine there, and a nameless deploy's the default VM
    (vm_default_name, its run's --set over the host's: review 683's M3), which it acts on, where that host holds it; a
    request with no host named, every host's."""
    folder, root = tmp_path / "jobs", tmp_path / "fleet"
    _home(root, github_app="false", vm_default_name="eps")
    older = _report(_vm("alpha", ALPHA, 101, "10.0.0.5"), _vm("eps", BETA, 102, "10.0.0.6"))
    newest = {**_report(_vm("alpha", ALPHA, 101, "10.0.0.5")), "attention": [_down("eps")]}
    far = _report(_vm("gamma", GAMMA, 201, "10.0.1.5"))
    async with await store.Store.open(tmp_path / "s.sqlite") as kept:
        await _read(kept, folder, OLDER, 900, lab=_body("lab", older))
        await _read(kept, folder, NEWEST, 1000, lab=_body("lab", newest), far=_body("far", far))
        fleet = await opened.at(kept, status_read.Documents(folder), root, {"HOME": str(tmp_path)})
        approving, renewing = await fleet.approving(), await fleet.renewing()
        asked = (
            ("deploy", {"only": "configure", "hosted": "lab"}),
            ("deploy", {"only": "configure"}),
            ("deploy", {"start": True, "hosted": "lab"}),
            ("deploy", {"start": True, "hosted": "far"}),
            ("deploy", {"names": ["gamma", "alpha"], "hosted": "far"}),
            ("destroy", {"hosted": "lab"}),
            ("deploy", {"start": True, "hosted": "lab", "set": ["vm_default_name=alpha"]}),
            ("deploy", {"start": True, "hosted": "lab", "set": ["no_such_setting=alpha"]}),
        )
        listed = [[one.name for one in await fleet.machines(verb, given)] for verb, given in asked]
    assert approving.states == {"alpha": "running", "eps": "", "gamma": "running"}
    start = approvals.listed("deploy", {"names": ["eps"], "start": True}, approving)
    assert start is approvals.Reason.START and approving.stopped(["eps"]) and not approving.stopped(["alpha"])
    assert [name for name, *_ in renewing.running] == ["gamma", "alpha"]
    assert listed == [["alpha", "eps"], ["gamma", "alpha", "eps"], ["eps"], [], ["gamma"], [], ["alpha"], ["eps"]]


@pytest.mark.anyio
async def test_a_destroy_s_names_its_host_lacks_are_placed_on_another_host_or_in_machines_yml(tmp_path: Path) -> None:
    """Review 728's M1 (card L88): where a destroy's names its machines lack may be (Opened.whereabouts): the host the
    service named for its run, each other host's VMs its newest reads found, and the machines machines.yml lists;
    every host read, and no other host, where it named none; none listed where machines.yml is not there."""
    folder, root = tmp_path / "jobs", tmp_path / "fleet"
    where = _home(root, github_app="false")
    async with await store.Store.open(tmp_path / "s.sqlite") as kept:
        lab, far = _report(_vm("alpha", ALPHA, 101, "10.0.0.5")), _report(_vm("gamma", GAMMA, 201, "10.0.1.5"))
        await _read(kept, folder, NEWEST, 1000, lab=_body("lab", lab), far=_body("far", far))
        fleet = await opened.at(kept, status_read.Documents(folder), root, {"HOME": str(tmp_path)})
        given = {"names": ["gamma", "pi", "ghost"], "hosted": "lab"}
        assert await fleet.machines("destroy", given) == []
        unlisted = await fleet.whereabouts(given)
        (paths.fleet_dir(where) / "machines.yml").write_text("pi:\n  address: pi.example.net\n  user: pi\n")
        placed, nameless = await fleet.whereabouts(given), await fleet.whereabouts({"names": ["ghost"]})
    assert unlisted == approvals.Placed("lab", frozenset({"gamma"}), frozenset())
    assert placed == approvals.Placed("lab", frozenset({"gamma"}), frozenset({"pi"}))
    assert nameless == approvals.Placed("far, lab", frozenset(), frozenset({"pi"}))
    missing = approvals.unfound(given["names"], [])
    assert approvals.placing(missing, placed) == (approvals.LISTED_NAMED, {"names": "pi"})
    assert approvals.placing(["gamma", "ghost"], placed) == (approvals.ELSEWHERE, {"host": "lab", "names": "gamma"})
    assert approvals.placing(["ghost"], placed) == (approvals.NOT_READ, {"host": "lab", "names": "ghost"})


@pytest.mark.anyio
async def test_a_renewal_reads_the_fleet_s_running_machines(tmp_path: Path) -> None:
    """What a renewal reads of the opened fleet beyond its layer: each machine the reads found running, by name and
    identity (a stopped one none), whatever the settings say, with its place, None for one with no address (review
    632's M1), and each an agent made by its record, stopped or not (card L13); no machine while no fleet is opened."""
    folder, root = tmp_path / "jobs", tmp_path / "fleet"
    where = _home(root, github_app="true", github_login_scopes="[workflow]")
    eps = {**_vm("eps", BETA, 102, made_by_agent=True), "status": "stopped"}
    lab = _report(_vm("alpha", ALPHA, 101, "10.0.0.5", made_by_agent=False), eps)
    async with await store.Store.open(tmp_path / "s.sqlite") as kept:
        await _read(
            kept, folder, NEWEST, 1000, lab=_body("lab", lab), far=_body("far", _report(_vm("gamma", GAMMA, 201)))
        )
        fleet = await opened.at(kept, status_read.Documents(folder), root, {"HOME": str(tmp_path)})
        given, placed = await fleet.renewing(), fleet.place(f"agent-warehouse-{ALPHA}")
        # test: card L13, a VM is gone, its sign-in to GitHub with it, only by a read of every host that missed none
        gone = [fleet.holds("agent-warehouse-gone")]
        fleet.held["bad"] = ()
        gone.append(fleet.holds("agent-warehouse-gone"))
        fleet.missed["lab"] = True
        gone.append(fleet.holds("agent-warehouse-gone"))
        (paths.fleet_dir(where) / "settings.yml").write_text("github_app: 3\ngithub_login_scopes: 3\n")
        unread = await fleet.renewing()
        record.path(where).unlink()
        unopened, stood_in = await fleet.renewing(), await main.Unopened().renewing()
    running = (("gamma", f"agent-warehouse-{GAMMA}", None), ("alpha", f"agent-warehouse-{ALPHA}", placed))
    assert given == github.Facts(running, (f"agent-warehouse-{BETA}",))
    assert isinstance(placed, dict) and placed[opened.ADDRESS] == "10.0.0.5"
    assert [each[:2] for each in unread.running] == [each[:2] for each in running]
    assert unopened == stood_in == github.UNREAD == github.Facts(())
    assert gone == [None, False, None]


@pytest.mark.anyio
async def test_a_change_is_a_new_read_that_succeeded_or_a_file_of_the_home_and_counts_from_the_fleet_s_making(
    tmp_path: Path,
) -> None:
    """changed suspends until the home's files or the newest read that succeeded differ from what it last saw, counted
    from the fleet's making, and holds the machines again before it returns, a change whose holding raised seen again;
    a home whose hosts cannot be read keeps the machines it held."""
    folder, root = tmp_path / "jobs", tmp_path / "fleet"
    where = _home(root)
    async with await store.Store.open(tmp_path / "s.sqlite") as kept:
        lab = _report(_vm("alpha", ALPHA, 101, "10.0.0.5"))
        await _read(kept, folder, OLDER, 900, lab=_body("lab", lab))
        made = await opened.at(kept, status_read.Documents(folder), root, {"HOME": str(tmp_path)}, STEP)
        first = made.address("alpha")
        waiting = asyncio.create_task(made.changed())
        await asyncio.sleep(5 * STEP)
        quiet = waiting.done()
        await _read(kept, folder, NEWEST, 1000, lab=_body("lab", _report(_vm("alpha", ALPHA, 101, "10.0.0.9"))))
        await asyncio.wait_for(waiting, 1)
        second = made.address("alpha")
        (paths.fleet_dir(where) / "settings.yml").write_text("vm_cores: 4\n")

        async def broken() -> dict[str, tuple[opened.Found, ...]]:
            raise OSError("the store")

        made.refresh = broken  # type: ignore[method-assign]
        with pytest.raises(OSError):
            await asyncio.wait_for(made.changed(), 1)
        del made.refresh
        await asyncio.wait_for(made.changed(), 1)
        made._hosts = lambda: None  # type: ignore[method-assign]
        unreadable = await made.hosts(), await made.refresh()
    assert first == "10.0.0.5" and not quiet and second == "10.0.0.9"
    assert unreadable[0] is None and unreadable[1]["lab"][0].address == "10.0.0.9"


@pytest.mark.anyio
async def test_the_files_a_job_is_handed_name_each_host_s_vms_its_newest_landed_read_found_and_no_host_unread(
    tmp_path: Path,
) -> None:
    """Card L46r (review 707's H1): the fleet's files the service hands a job name the VMs of each host its newest read
    that landed found (layer.VMS), a host no read landed left out, so a destroy keeps the Tailscale device it may share;
    a host whose newest read said a VM unread that none it holds is left out too (review 713's M-a, probe P1), one it
    holds named; every host left out where the store cannot be read."""
    from claude_vm.control import layer

    folder, root = tmp_path / "jobs", tmp_path / "fleet"
    _home(root)
    lines = {host: [{"level": opened.UNREAD, "vm": vm}] for vm, host in (("beta", "lab"), ("zulu", "far"))}
    async with await store.Store.open(tmp_path / "s.sqlite") as kept:
        lab = _body("lab", {**_report(_vm("beta", BETA, 102), _vm("alpha", ALPHA, 101)), "attention": lines["lab"]})
        far = _body("far", {**_report(_vm("gamma", GAMMA, 103)), "attention": lines["far"]})
        await _read(kept, folder, NEWEST, 1000, lab=lab, far=far)
        made = await opened.at(kept, status_read.Documents(folder), root, {"HOME": str(tmp_path)}, STEP)
        files = await made.files()

        async def broken() -> dict[str, tuple[opened.Found, ...]]:
            raise OSError("the store")

        made.refresh = broken  # type: ignore[method-assign]
        unread = await made.files()
    assert files[layer.VMS] == {"lab": ["alpha", "beta"]} and unread[layer.VMS] == {}, files[layer.VMS]


@pytest.mark.anyio
async def test_each_change_of_the_fleet_sends_the_key_files_again_where_they_differ(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """After each change the fleet says, the rows are put and the key files' writer sends both files where either
    differs from what the store makes, so an editor's jump line follows a machine's new address; a send that fails is
    said as the start says it, and the watch goes on."""
    said: list[str] = []
    gate = asyncio.Event()

    class Once:
        async def changed(self) -> None:
            if len(said) > 2:
                await gate.wait()

    async def put(made: object) -> list[str]:
        said.append("rows")
        return []

    async def start() -> tuple[str, ...]:
        said.append("keyfiles")
        if len(said) == 2:
            raise OSError("the updater")
        return ()

    monkeypatch.setattr(main, "rows", put)
    monkeypatch.setattr(main, "PAUSE", 0.0)
    watch = asyncio.create_task(main._rowed(SimpleNamespace(fleet=Once(), keyfiles=SimpleNamespace(start=start))))
    for _ in range(100):
        if len(said) >= 4:
            break
        await asyncio.sleep(STEP)
    watch.cancel()
    await asyncio.gather(watch, return_exceptions=True)
    assert said == ["rows", "keyfiles", "rows", "keyfiles"]
    assert f"{names.SERVICE}: {keyfiles.REQUEST}: OSError" in capsys.readouterr().err


@pytest.mark.anyio
async def test_the_fleet_opens_when_its_record_appears_and_a_record_of_a_newer_format_is_said_and_never_opened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The service's parts over the fleet at a home with no record answer as Unopened (a status read refused
    UNOPENED); one of a newer format is refused by name on the service's log, once; the fleet opens at the change
    its record makes, with no restart; a status read's settings (fresh) are refused UNOPENED while it is not, and
    are its hosts' once it is (card L46j). Its attention list asks systemd whether the key holder is past its start
    limit (card L46p)."""
    monkeypatch.setattr(admission, "accounts", lambda: {})
    folder, root = tmp_path / "jobs", tmp_path / "fleet"
    where = opened.home(root)
    reading = api.Caller(frozenset({names.READ_STATUS}), role=names.Role.SERVICE)
    asked = api.Request(names.READ_STATUS, {jobs.REQUEST_ID: "r1"})
    async with await store.Store.open(tmp_path / "s.sqlite") as kept:
        trail = await audit.Trail.open(kept, path=str(tmp_path / "no-journal"))
        made = await opened.at(kept, status_read.Documents(folder), root, {"HOME": str(tmp_path)}, STEP)
        parts = main.parts(kept, trail, "control.stand-in.ts.net", "3.1.0", made)
        limited = parts.attention.limited
        unopened = await parts.api.dispatch(asked, reading)
        alone = await made.hosts(), await made.approving(), await made.minted(), made.seeded("lab")
        _home(root)
        newer = json.loads(record.path(where).read_text()) | {"format": record.FORMAT + 1}
        record.path(where).write_text(json.dumps(newer))
        await asyncio.wait_for(made.changed(), 1)
        refused = await made.hosts(), await made.hosts()
        with pytest.raises(api.Refused) as unfresh:
            await made.fresh()
        record.path(where).unlink()
        record.write(where, record.first(record.new_id()))
        await asyncio.wait_for(made.changed(), 1)
        hosts, fresh = await made.hosts(), await made.fresh()
        await trail.aclose()
    said = capsys.readouterr().err
    assert unopened["error"]["data"] == {"code": main.UNOPENED}, unopened
    assert alone == (None, approvals.UNREAD, None, False) and refused == (None, None)
    assert said.count(f"{names.SERVICE}: fleet: ") == 1 and f"format {record.FORMAT + 1}" in said, said
    assert hosts == ("bad", "far", "lab")
    assert unfresh.value.code == main.UNOPENED and sorted(fresh) == list(hosts)
    assert isinstance(limited, functools.partial) and limited.func is starter.limited
    assert limited.args == (names.KEYS_SOCKET_UNIT,)


@pytest.mark.anyio
async def test_the_service_s_start_sends_the_key_files_with_each_machine_s_last_address(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The service's start, over the fleet opened where the newest read found alpha stopped and an older one gave
    its address, and an older read landed far, which the newest did not ask, sends no key file: alpha and gamma keep
    their forwards, so no editor's jump session is ended (review 622, H1; review 626, M1)."""
    import test_control_keyfiles as held
    import test_control_wiring as wiring

    from claude_vm.control.job import main as job

    folder = tmp_path / "jobs"
    where = _home(tmp_path / "fleet")
    editor = held.Key("ed1", "editor", held.EDITOR, ("alpha", "gamma"))
    before = dict(keyfiles.files([editor], {"alpha": "10.0.0.5", "gamma": "10.0.1.5"}.get).files)
    sent: list[Any] = [before]
    with tempfile.TemporaryDirectory(prefix="l46a-", dir="/tmp") as short:
        async with await store.Store.open(tmp_path / "f.sqlite") as kept:
            lab, far = _report(_vm("alpha", ALPHA, 101, "10.0.0.5")), _report(_vm("gamma", GAMMA, 201, "10.0.1.5"))
            await _read(kept, folder, OLDER, 900, lab=_body("lab", lab), far=_body("far", far))
            await _read(kept, folder, NEWEST, 1000, lab=_body("lab", _report(_vm("alpha", ALPHA, 101))))
            fleet = await opened.at(kept, status_read.Documents(folder), where.root, {"HOME": str(tmp_path)}, STEP)
            units = wiring.Units(Path(short), wiring.Keyholder(), job.WORK)
            async with wiring._service(tmp_path, Path(short), units, fleet, monkeypatch, sent) as made:
                rows = [("phone1", "computer", None, None), ("ed1", "editor", held.EDITOR, None)]
                await made.store.write(lambda c: held._put(rows, c, held=[editor]))
                await main.started(made)
                await asyncio.sleep(20 * STEP)
                left = await made.store.read(
                    lambda c: c.execute("SELECT subject FROM audit WHERE operation = ?", (keyfiles.REQUEST,)).fetchall()
                )
    assert (fleet.address("alpha"), fleet.address("gamma")) == ("10.0.0.5", "10.0.1.5")
    assert sent == [before] and left == []


def test_the_hops_keys_are_kept_by_host_in_the_fleet_s_folder_and_read_back_for_one_host_alone(tmp_path: Path) -> None:
    """Review 646's H2 (fleet/hopkeys.py): a host's keys kept replace its own and keep every other host's, in one file
    of the fleet's folder at 0600; each host reads its own back alone, and none where none is kept or there is no file;
    a name that is no host's, or a key that is not a parsed one, is refused and nothing is written."""
    where = opened.home(tmp_path)
    assert hopkeys.read(where, "lab") == ()
    hopkeys.keep(where, "lab", [hostkeys.parse(OTHER_HOP_KEY)])
    hopkeys.keep(where, "far", [hostkeys.parse(OTHER_HOP_KEY)])
    hopkeys.keep(where, "lab", [hostkeys.parse(HOP_KEY)])
    assert (hopkeys.read(where, "lab"), hopkeys.read(where, "far"), hopkeys.read(where, "ghost")) == (
        (HOP_KEY,),
        (OTHER_HOP_KEY,),
        (),
    )
    assert hopkeys.path(where).parent == paths.fleet_dir(where) and hopkeys.path(where).stat().st_mode & 0o777 == 0o600
    before = hopkeys.path(where).read_bytes()
    for host, keys in (("192.0.2.10", [hostkeys.parse(HOP_KEY)]), ("lab", [HOP_KEY])):
        with pytest.raises(ValueError):
            hopkeys.keep(where, host, keys)  # type: ignore[list-item, arg-type]
    assert hopkeys.path(where).read_bytes() == before
    # Review 647's L2: a line whose first field is not the host, exactly (a pattern, a list, a marker, as ssh would
    # match it), is never read as the host's, and a host's keys kept drop every line that is not one host's.
    with hopkeys.path(where).open("a") as file:
        file.write(
            f"* {OTHER_HOP_KEY}\nlab,far {OTHER_HOP_KEY}\n@cert-authority lab {OTHER_HOP_KEY}\nla? {OTHER_HOP_KEY}\n"
        )
    assert (hopkeys.read(where, "lab"), hopkeys.read(where, "far")) == ((HOP_KEY,), (OTHER_HOP_KEY,))
    hopkeys.keep(where, "far", [hostkeys.parse(HOP_KEY)])
    assert hopkeys.path(where).read_text() == f"lab {HOP_KEY}\nfar {HOP_KEY}\n"


class Passing:
    """approvals.Approvals' act as an act its list names no reason for runs: at once, the text alone given it."""

    def act(self, method: str, kept: approvals.Act, own: Any, refusals: Any) -> api.Operation:
        async def run(given: Mapping[str, object], caller: api.Caller) -> object:
            return await kept.run({"text": given["text"]}, caller)

        return api.Operation(method, None, run, dict(refusals), dict(own))


async def unwidened(text: str) -> tuple[str, ...]:
    return ()


@pytest.mark.anyio
async def test_a_computer_s_machines_yml_is_the_controller_s_copy_once_its_reader_takes_it_and_each_call_recorded(
    tmp_path: Path,
) -> None:
    """Card L69: machines.listed, a computer's alone (never an agent's, an editor's, a job's, root's or the page's),
    makes the text the fleet's machines.yml where the reader takes it against the controller's fleet, its digest
    answered, and records each call; a text naming one of its hosts or a VM its reads hold, or past what a job is
    handed, is refused with the reader's reason, as is a copy that is a link, a write that fails, or a controller that
    holds no fleet, its copy left as it was (review 693's M4, L2-L5)."""
    from claude_vm.control import layer
    from claude_vm.control.service import controls
    from claude_vm.control.service.admission import Kind
    from claude_vm.fleet import machines

    where = opened.home(tmp_path / "fleet")
    (paths.fleet_dir(where) / paths.HOSTS / "lab").mkdir(parents=True)
    (paths.fleet_dir(where) / paths.HOSTS / "lab" / hosts.HOST_FILE).write_text(LAB)
    record.write(where, record.first(record.new_id()))
    copy = paths.fleet_dir(where) / machines.FILE
    old = "pi:\n  address: 192.0.2.40\n  user: me\n"
    new = "pi:\n  address: 192.0.2.41\n  user: me\n  automation: true\n"
    copy.write_text(old)
    acts: list[tuple[str, str, str | None]] = []

    async def act(caller: api.Caller, method: str, outcome: str, subject: str | None) -> None:
        acts.append((method, outcome, subject))

    async def ask(fleet: main.Fleet, seat: tuple[names.Role, Kind | None], text: str) -> dict[str, object]:
        served = api.Api("3.1.0", (controls.listed(act, fleet.relist, Passing(), unwidened),))  # type: ignore[arg-type]
        role, kind = seat
        caller = api.Caller(admission.table(served.operations)[seat], 0, role, "laptop1", agent=kind is Kind.AGENT)
        return await served.dispatch(api.Request(controls.LISTED, {"text": text}), caller)

    async with await store.Store.open(tmp_path / "s.sqlite") as kept:
        fleet = opened.Opened(where, kept, status_read.Documents(tmp_path / "jobs"))
        seats = [(names.Role.BRIDGE, kind) for kind in (Kind.AGENT, Kind.EDITOR)]
        for seat in [*seats, (names.Role.SERVICE, None), (names.Role.ROOT, None), (names.Role.JOB, None)]:
            said = await ask(fleet, seat, new)
            assert said["error"]["data"]["code"] == api.NOT_ADMITTED, seat  # type: ignore[index]
        assert copy.read_text() == old and acts == []
        computer = (names.Role.BRIDGE, Kind.COMPUTER)
        digest = hashlib.sha256(new.encode()).hexdigest()
        assert await ask(fleet, computer, new) == {"result": {"digest": digest, "listed": True}}
        assert copy.read_text() == new
        fleet.held = {"lab": (opened.Found("lab", "box", "agent-warehouse-b", 102, "running", "10.0.0.6"),)}
        large = new + "#" * layer.EACH_MOST + "\n"
        for text, why in (("lab:\n  address: 192.0.2.50\n", "lab"), (f"box:\n{new[4:]}", "box"), (large, "handed")):
            refused = (await ask(fleet, computer, text))["error"]["data"]  # type: ignore[index]
            assert refused["code"] == controls.UNLISTED and why in refused["said"], refused  # type: ignore[index]
            assert str(tmp_path) not in refused["said"] and copy.read_text() == new  # type: ignore[index]
        fleet.held = {}
        aside = tmp_path / "aside.yml"
        aside.write_text(new)
        copy.unlink()
        copy.symlink_to(aside)
        linked = await ask(fleet, computer, old)
        assert linked["error"]["data"]["code"] == controls.LINKED and copy.is_symlink()  # type: ignore[index]
        assert aside.read_text() == new
        copy.unlink()
        copy.write_text(new)

        class Unwritable:
            async def relist(self, text: str) -> str:
                raise OSError(28, "No space left on device")

        unwritten = await ask(Unwritable(), computer, old)  # type: ignore[arg-type]
        assert unwritten["error"]["data"]["code"] == controls.UNCOPIED  # type: ignore[index]
        unopened = await ask(main.Unopened(), computer, old)
        assert unopened["error"]["data"]["code"] == controls.UNOPENED and copy.read_text() == new  # type: ignore[index]
    assert acts == [
        (controls.LISTED, audit.ADMITTED, f"machines:{digest}"),
        *[(controls.LISTED, controls.UNLISTED, None)] * 3,
        (controls.LISTED, controls.LINKED, None),
        (controls.LISTED, controls.UNCOPIED, None),
        (controls.LISTED, controls.UNOPENED, None),
    ]


def test_a_relist_widens_a_machine_by_one_added_or_a_user_automation_or_repos_it_did_not_have_and_no_other() -> None:
    """Card L44c (review 693's M2): controls.widened, the rule a relist waits for an approval by, row by row in this
    process: a machine added, another user, automation turned on, repos past the old (or to or from the fleet's own,
    None); never one taken out, narrowed, readdressed or spelt in another case."""
    from claude_vm.control.service import controls
    from claude_vm.fleet.machines import Machine

    pi = Machine("pi", "192.0.2.40", "me", repos=("a", "b"))
    rows = [
        ((pi,), (pi, Machine("nas", "192.0.2.41", "me")), ("nas",)),
        ((pi,), (dataclasses.replace(pi, user="root"),), ("pi",)),
        ((pi,), (dataclasses.replace(pi, automation=True),), ("pi",)),
        ((dataclasses.replace(pi, automation=True),), (pi,), ()),
        ((pi,), (dataclasses.replace(pi, repos=("a", "c")),), ("pi",)),
        ((pi,), (dataclasses.replace(pi, repos=("a",)),), ()),
        ((pi,), (dataclasses.replace(pi, repos=None),), ("pi",)),
        ((dataclasses.replace(pi, repos=None),), (pi,), ("pi",)),
        ((pi, Machine("nas", "192.0.2.41", "me")), (pi,), ()),
        ((pi,), (dataclasses.replace(pi, name="PI", address="192.0.2.42", port=2222),), ()),
        ((), (), ()),
    ]
    for old, new, wanted in rows:
        assert controls.widened(old, new) == wanted, (old, new)


@pytest.mark.anyio
async def test_the_fleet_s_machines_yml_digest_is_what_the_retire_s_hold_answers(tmp_path: Path) -> None:
    """Review 746's L5: Opened.listed_digest, which the retire's hold answers (main.py's wiring), is the SHA-256 of the
    fleet's machines.yml as an export carries it, "" where there is none."""
    from claude_vm.fleet import machines

    where = opened.home(tmp_path / "fleet")
    (paths.fleet_dir(where) / paths.HOSTS / "lab").mkdir(parents=True)
    (paths.fleet_dir(where) / paths.HOSTS / "lab" / hosts.HOST_FILE).write_text(LAB)
    record.write(where, record.first(record.new_id()))
    text = "pi:\n  address: 192.0.2.40\n  user: me\n"
    async with await store.Store.open(tmp_path / "s.sqlite") as kept:
        fleet = opened.Opened(where, kept, status_read.Documents(tmp_path / "jobs"))
        none = await fleet.listed_digest()
        (paths.fleet_dir(where) / machines.FILE).write_text(text)
        found = await fleet.listed_digest()
    assert (none, found) == ("", hashlib.sha256(text.encode()).hexdigest())


@pytest.mark.anyio
async def test_a_relist_that_widens_waits_for_a_person_s_approval_by_its_request_and_one_that_narrows_goes_through(
    tmp_path: Path,
) -> None:
    """Card L44c (review 693's M2): machines.listed as the service serves it with its approvals (main.py's wiring):
    a text that only narrows the copy (Opened.widens, the fleet's reader against its copy) is the copy at once, its
    approvals' act never asked; one that widens is asked of the list as settings.set's vm_user is (Reason.SETTING,
    approval.required where it waits), its copy unchanged, and made the copy once its asker's repeat finds it approved;
    a widening ask with no request_id is refused before the list."""
    from claude_vm.control.service import controls
    from claude_vm.control.service.admission import Kind
    from claude_vm.fleet import machines

    where = opened.home(tmp_path / "fleet")
    (paths.fleet_dir(where) / paths.HOSTS / "lab").mkdir(parents=True)
    (paths.fleet_dir(where) / paths.HOSTS / "lab" / hosts.HOST_FILE).write_text(LAB)
    record.write(where, record.first(record.new_id()))
    copy = paths.fleet_dir(where) / machines.FILE
    both = "pi:\n  address: 192.0.2.40\n  user: me\nnas:\n  address: 192.0.2.41\n  user: me\n"
    narrower, wider = "pi:\n  address: 192.0.2.40\n  user: me\n", "pi:\n  address: 192.0.2.40\n  user: root\n"
    copy.write_text(both)
    acts: list[tuple[str, str, str | None]] = []
    held: list[tuple[str, approvals.Reason]] = []

    async def act(caller: api.Caller, method: str, outcome: str, subject: str | None) -> None:
        acts.append((method, outcome, subject))

    class Approving:
        """The list's act as Runs.ASKER runs it: the first ask of a request waits, its repeat runs the act."""

        def act(self, method: str, kept: approvals.Act, own: Any, refusals: Any) -> api.Operation:
            async def asked(given: dict[str, object], caller: api.Caller) -> object:
                held.append((method, kept.reason))
                if len(held) == 1:
                    facts = {"link": "", "operation": method, "digest": ""}
                    raise api.Audited(approvals.REQUIRED, approval="a" * 32, **facts)
                return {approvals.APPROVAL: "a" * 32, **await kept.run({"text": given["text"]}, caller)}

            return api.Operation(method, None, asked, dict(refusals), dict(own))

    async with await store.Store.open(tmp_path / "s.sqlite") as kept:
        fleet = opened.Opened(where, kept, status_read.Documents(tmp_path / "jobs"))
        listing = controls.listed(act, fleet.relist, Approving(), fleet.widens)  # type: ignore[arg-type]
        served = api.Api("3.1.0", (listing,))
        seat = (names.Role.BRIDGE, Kind.COMPUTER)
        caller = api.Caller(admission.table(served.operations)[seat], 0, names.Role.BRIDGE, "laptop1")

        async def ask(text: str, **more: object) -> dict[str, object]:
            return await served.dispatch(api.Request(controls.LISTED, {"text": text, **more}), caller)

        assert await fleet.widens(narrower) == () and await fleet.widens(wider) == ("pi",)
        digest = hashlib.sha256(narrower.encode()).hexdigest()
        assert await ask(narrower, request_id="b" * 32) == {"result": {"digest": digest, "listed": True}}
        assert copy.read_text() == narrower and held == []
        assert await fleet.widens(wider) == ("pi",) and await fleet.widens(both) == ("nas",)
        unasked = (await ask(wider))["error"]["data"]  # type: ignore[index]
        assert unasked["code"] == f"{controls.LISTED}.request_id:type" and held == [], unasked
        waits = (await ask(wider, request_id="c" * 32))["error"]["data"]  # type: ignore[index]
        assert waits["code"] == approvals.REQUIRED and copy.read_text() == narrower, waits
        digest = hashlib.sha256(wider.encode()).hexdigest()
        assert await ask(wider, request_id="c" * 32) == {"result": {"digest": digest, "listed": True}}
        assert copy.read_text() == wider and held == [(controls.LISTED, approvals.Reason.SETTING)] * 2
    assert [outcome for _, outcome, _ in acts] == [audit.ADMITTED] * 2
