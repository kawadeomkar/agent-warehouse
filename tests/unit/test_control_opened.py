"""The controller's fleet opened (docs/architecture/engine/11-control.md §16.11, card L46a): the service's Fleet reads
its hosts and settings from the fleet's home on the controller and its machines, each by its identity in the engine's
form, with their addresses, from the newest status read that landed each host, an address None only where its machine
is gone; a status read is refused until a vault is on the service's side; a change of the home or a new read is seen,
and the key files are sent again at each change of the fleet."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from claude_vm import proxmox
from claude_vm.control import names
from claude_vm.control.job import status_read
from claude_vm.control.service import api, approvals, main, opened, store
from claude_vm.engine import fleet
from claude_vm.fleet import paths, record

ALPHA, BETA, GAMMA = (
    "3f2a1b4c-5d6e-4f70-8a9b-0c1d2e3f4a5b",
    "9b8a7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d",
    "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d",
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
    was unread lists none at all."""
    alpha = _vm("alpha", ALPHA, 101, "10.0.0.5")
    report = _report(
        alpha,
        _vm("", BETA, 102),
        {**_vm("beta", BETA, 103), "config": {}},
        _vm("gamma", GAMMA, True),
        {**_vm("delta", GAMMA, 104), "kind": "machine"},
        {**_vm("epsilon", GAMMA, 105), "state": "stopped"},
    )
    made = opened.found("lab", report)
    unread = opened.found("lab", status_read.unread("not read: it hung"))
    config = alpha["config"]
    assert made == (
        opened.Found("lab", "alpha", f"agent-warehouse-{ALPHA}", 101, "running", "10.0.0.5"),
        opened.Found("lab", "epsilon", f"agent-warehouse-{GAMMA}", 105, "stopped", ""),
    )
    assert made[0].identity == f"{fleet.IDENTITY}{proxmox.smbios_uuid(config)}" == proxmox.ssh_host_key_alias(config)
    assert made[0].identity != ALPHA
    assert unread is None and opened.found("lab", {"proxmox": {}}) is None


def test_a_machine_is_gone_only_where_a_read_that_landed_its_host_lists_it_no_more_or_its_host_is_gone() -> None:
    """A host a read landed takes that read's machines, one that came with no address keeping the one it had under its
    identity; a host no read landed this time keeps its machines; a host gone from the fleet takes its machines with
    it."""
    alpha = opened.Found("lab", "alpha", "agent-warehouse-a", 101, "running", "10.0.0.5")
    beta = opened.Found("lab", "beta", "agent-warehouse-b", 102, "running", "10.0.0.6")
    gamma = opened.Found("far", "gamma", "agent-warehouse-c", 201, "running", "10.0.1.5")
    old = opened.Found("old", "omega", "agent-warehouse-o", 301, "running", "10.0.2.5")
    before = {"lab": (alpha, beta), "far": (gamma,), "old": (old,)}
    stopped = opened.Found("lab", "alpha", "agent-warehouse-a", 101, "stopped", "")
    again = opened.Found("lab", "beta", "agent-warehouse-z", 105, "running", "")
    landed = {"lab": (stopped, again), "far": None}
    held = opened.kept(before, landed, ("far", "lab", "new"))
    kept_alpha = opened.Found("lab", "alpha", "agent-warehouse-a", 101, "stopped", "10.0.0.5")
    assert held == {"lab": (kept_alpha, again), "far": (gamma,)}


def _home(root: Path, **settings: object) -> paths.Home:
    where = opened.home(root)
    (paths.fleet_dir(where) / paths.HOSTS / "lab").mkdir(parents=True)
    (paths.fleet_dir(where) / paths.HOSTS / "far").mkdir()
    (paths.fleet_dir(where) / paths.HOSTS / ".hidden").mkdir()
    record.path(where).write_text("{}")
    (paths.fleet_dir(where) / "settings.yml").write_text("".join(f"{k}: {v}\n" for k, v in settings.items()))
    (paths.fleet_dir(where) / paths.HOSTS / "lab" / "settings.yml").write_text("proxmox_template_route: api\n")
    return where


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
    tmp_path: Path,
) -> None:
    """A home with no fleet's record opens none; one with it gives its hosts, the fleet's settings and each host's
    route, refuses a status read (UNVAULTED), gives the approvals list the opt-in with the machines unread, mints for
    each machine found under the opt-in and none without, names a request's machines whole, and gives a machine's
    address from the newest read that landed its host, an older one where the newest left that host unread."""
    folder, root = tmp_path / "jobs", tmp_path / "fleet"
    where = _home(root, github_app="true", agents_vm_cap=3)
    lab, far = _report(_vm("alpha", ALPHA, 101, "10.0.0.5")), _report(_vm("gamma", GAMMA, 201, "10.0.1.5"))
    async with await store.Store.open(tmp_path / "s.sqlite") as kept:
        documents = status_read.Documents(folder)
        none = opened.at(kept, documents, tmp_path / "empty")
        made = opened.at(kept, documents, root, environ={"HOME": str(tmp_path)})
        assert made is not None
        await _read(kept, folder, OLDER, 900, lab=_body("lab", lab), far=_body("far", far))
        unread = status_read.unread("not read: it hung")
        await _read(kept, folder, NEWEST, 1000, lab=_body("lab", lab), far=_body("far", unread, False))
        hosts, cap, seconds = await made.hosts(), await made.agents_cap(), await made.code_seconds()
        minted, approving = await made.minted(), await made.approving()
        named = await made.machines("login", {"names": ["alpha", "ghost", "gamma"]})
        nameless = await made.machines("login", {})
        addresses = [made.address(name) for name in ("alpha", "gamma", "ghost")]
        with pytest.raises(api.Refused) as refused:
            await made.fresh()
        (paths.fleet_dir(where) / "settings.yml").write_text("github_app: false\n")
        off = await made.minted()
    assert none is None and hosts == ("far", "lab") and (cap, seconds) == (3, 120)
    assert minted == [f"agent-warehouse-{GAMMA}", f"agent-warehouse-{ALPHA}"] and off == ()
    assert approving == approvals.Fleet(True, None)
    assert named == [
        approvals.Machine("alpha", f"agent-warehouse-{ALPHA}", 101),
        approvals.Machine("gamma", f"agent-warehouse-{GAMMA}", 201),
    ]
    assert nameless == () and addresses == ["10.0.0.5", "10.0.1.5", None]
    assert refused.value.code == opened.UNVAULTED and made.seeded("lab") and not made.seeded("far")
    assert opened.home().root == Path(names.SERVICE_STATE)
    assert (where.state, where.key_file) == (root / paths.STATE, root / paths.KEY)


@pytest.mark.anyio
async def test_a_change_is_a_new_read_that_succeeded_or_a_file_of_the_home_and_counts_from_the_fleet_s_making(
    tmp_path: Path,
) -> None:
    """changed suspends until the home's files or the newest read that succeeded differ from what it last saw, counted
    from the fleet's making, and holds the machines again before it returns; a home whose hosts cannot be read keeps
    the machines it held."""
    folder, root = tmp_path / "jobs", tmp_path / "fleet"
    where = _home(root)
    async with await store.Store.open(tmp_path / "s.sqlite") as kept:
        made = opened.Opened(where, kept, status_read.Documents(folder), {"HOME": str(tmp_path)}, poll=STEP)
        lab = _report(_vm("alpha", ALPHA, 101, "10.0.0.5"))
        await _read(kept, folder, OLDER, 900, lab=_body("lab", lab))
        await asyncio.wait_for(made.changed(), 1)
        first = made.address("alpha")
        waiting = asyncio.create_task(made.changed())
        await asyncio.sleep(5 * STEP)
        quiet = waiting.done()
        await _read(kept, folder, NEWEST, 1000, lab=_body("lab", _report(_vm("alpha", ALPHA, 101, "10.0.0.9"))))
        await asyncio.wait_for(waiting, 1)
        second = made.address("alpha")
        (paths.fleet_dir(where) / "settings.yml").write_text("vm_cores: 4\n")
        await asyncio.wait_for(made.changed(), 1)
        made._hosts = lambda: None  # type: ignore[method-assign]
        unreadable = await made.hosts(), await made.refresh()
    assert first == "10.0.0.5" and not quiet and second == "10.0.0.9"
    assert unreadable[0] is None and unreadable[1]["lab"][0].address == "10.0.0.9"


@pytest.mark.anyio
async def test_each_change_of_the_fleet_sends_the_key_files_again_where_they_differ(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """After each change the fleet says, the rows are put and the key files' writer sends both files where either
    differs from what the store makes, so an editor's jump line follows a machine's new address."""
    said: list[str] = []
    gate = asyncio.Event()

    class Once:
        async def changed(self) -> None:
            if said:
                await gate.wait()

    async def put(made: object) -> list[str]:
        said.append("rows")
        return []

    async def start() -> tuple[str, ...]:
        said.append("keyfiles")
        return ()

    monkeypatch.setattr(main, "rows", put)
    monkeypatch.setattr(main, "PAUSE", 0.0)
    watch = asyncio.create_task(main._rowed(SimpleNamespace(fleet=Once(), keyfiles=SimpleNamespace(start=start))))
    for _ in range(100):
        if len(said) >= 2:
            break
        await asyncio.sleep(STEP)
    watch.cancel()
    await asyncio.gather(watch, return_exceptions=True)
    assert said == ["rows", "keyfiles"]
