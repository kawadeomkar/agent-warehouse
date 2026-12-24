"""A deploy of several machines, side by side: each VM's work on runs/fleet_run.py's runner under run_forks, and each VM
with its own outcome (card G11; docs/architecture/engine/4-engine.md §16.4 and §16.8).

In this process: provision's and configure's work over several VMs goes through the runner (`fleet_run.each`), its
bound the setting run_forks, a VM not yet made named by its name, and each VM's end read back into the verb's own
outcome; a VM begun once the route kept a stop fails before its clone, and a route that cannot be used fails one VM,
said.

Through tools/aw against the fake (tests/molecule/fake_pve_api.py) and F30's stand-in machines: five VMs created at
once, each clone sent while the clone tasks before it still run, so five VMIDs, one each; one VM whose resize the fake
refuses fails alone, the four others provisioned, the run exiting 2 with each VM's end in the job's record and each
VM's line in the summary; a whole deploy of three VMs configures them side by side, each one's layer-1 child waiting
until all three are under way, and exits 0 with each VM's code line.
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
from collections.abc import Iterator
from types import SimpleNamespace

import pytest
from aw_kit import Layer1, aw_at_a_terminal
from aw_machine import SSH_FOLDER, layer1_host
from fleet_fixture import Template
from harness import _pve
from pki import proxmox_pki
from test_aw_code import Editors, no_editor_but_the_test_s  # noqa: F401
from test_aw_create import FIRST, SECOND, TEMPLATE, Made, _last_job, _making, _ok
from test_aw_deploy import OFF, SIZE, Run
from test_aw_destroy import CSI
from test_aw_login import _native

from claude_vm.engine import claims, configure, create, fleet, golden, routes, template
from claude_vm.guest import system
from claude_vm.pve import record as block
from claude_vm.runs import fleet_run
from claude_vm.runs import job as jobs
from claude_vm.schema.words import EXITS

# The VMIDs the fake's next clones take, the lowest free from its floor: 9003 is its container.
VMIDS = (FIRST, SECOND, 9004, 9005, 9006)
NAMES = ("delta", "echo", "foxtrot", "golf", "hotel")
# The VM whose resize the fake refuses.
FAILS = 9004
# How long a poll for what the run has sent goes on before the test fails it.
FOR_AT_MOST = 60.0


# ---------------------------------------------------------------- in this process: the runner ----


def _value(value: object) -> SimpleNamespace:
    return SimpleNamespace(value=value)


def test_each_vm_s_work_goes_through_the_runner_under_run_forks(monkeypatch) -> None:
    from claude_vm.pve import template as judging

    given: list[tuple[list[str], int, dict[str, str]]] = []

    async def each(context, machines, body, most, *, names=None):
        given.append((list(machines), most, dict(names or {})))
        outcomes = iter(("succeeded", "failed", "cancelled"))
        return {machine: fleet_run.Ended(next(outcomes), None, "") for machine in machines}

    def requested(host, names, **reading):
        targets = [
            SimpleNamespace(name=name, identity=f"id-{name}", kind="vm", node="pve", record=None)
            for name in names
            if name != "echo"
        ]
        return SimpleNamespace(lost=(), said=(), new=[name for name in names if name == "echo"], targets=targets)

    async def ready() -> None:
        return None

    monkeypatch.setattr(fleet_run, "each", each)
    monkeypatch.setattr(fleet, "requested", requested)
    monkeypatch.setattr(claims, "this", lambda job: block.Claim("3f9a0c1e7b2d4a58"))
    same = judging.Compared("same", "aw-template", 9000, "pve", "aw")
    monkeypatch.setattr(template, "compare", lambda *_, **__: same)
    monkeypatch.setattr(create, "_has_cloud_init", lambda host, source: True)
    monkeypatch.setattr(create, "node_room", lambda host, node: (None, ""))
    values = {"run_forks": _value(3), "vm_ssh_public_keys": _value(["ssh-ed25519 AAAA"])}
    values[system.PASSWORDLESS], values[golden.SETTING] = _value(True), _value(False)
    host = SimpleNamespace(name="pve", host_flag="", pool="aw", client=None, password=None, values=values, aliases=())
    route = SimpleNamespace(through=False, ready=ready)
    making = create.provisioned(Run(), host, ["delta", "echo"], create.Plan(), route=route)  # type: ignore[arg-type]
    made = asyncio.run(making)
    [(machines, most, names)] = given
    assert most == 3 and machines[0] == "id-delta" and jobs.is_stand_in(machines[1]), given
    assert names == {"id-delta": "delta", machines[1]: "echo"}
    assert made == {"delta": create.PROVISIONED, "echo": create.FAILED}
    given.clear()
    names = ["delta", "foxtrot", "golf"]
    configuring = configure.configure(Run(), host, names, configure.Plan(), route=route)  # type: ignore[arg-type]
    ended = asyncio.run(configuring)
    assert given == [(["id-delta", "id-foxtrot", "id-golf"], 3, {})]
    assert [(each.name, each.outcome) for each in ended] == [
        ("delta", "succeeded"),
        ("foxtrot", "failed"),
        ("golf", "cancelled"),
    ]


def test_a_vm_begun_once_the_route_kept_a_stop_fails_before_its_clone_and_an_unusable_route_fails_one_vm(
    monkeypatch,
) -> None:
    # Review 259's findings 5 and 6: under the runner, a route that cannot be used is one VM's failure, said.
    run = Run()
    route = SimpleNamespace(stopped="the host refused to forward")
    host = SimpleNamespace(name="pve", host_flag="", values={})
    first = create.Making(run, host, route, create.Plan(), None, "delta", "delta")  # type: ignore[arg-type]
    with pytest.raises(create.Failed, match="delta: the host refused to forward"):
        asyncio.run(first.run())

    async def converge(self) -> None:
        raise routes.Unusable("ssh could not log in there")

    monkeypatch.setattr(create.Making, "_converge", converge)
    route.stopped = ""
    made = SimpleNamespace(record=SimpleNamespace(stage="provisioned"))
    second = create.Making(run, host, route, create.Plan(), None, "echo", "echo", target=made)  # type: ignore[arg-type]
    with pytest.raises(create.Failed, match="echo: ssh could not log in there"):
        asyncio.run(second.run())
    failed = [(machine, data["why"]) for kind, machine, _, data in run.events if data.get("outcome") == "failed"]
    assert failed == [
        ("delta", "delta: the host refused to forward"),
        ("echo", "echo: ssh could not log in there"),
    ], run.events


# ---------------------------------------------------------------- through tools/aw, against the fake ----


@pytest.fixture
def pki(tmp_path):
    return proxmox_pki(tmp_path / "pki", key_usage=True)


EACH_WORKER = {"worker_fleet"}


@pytest.fixture(scope="module")
def worker_fleet(tmp_path_factory) -> Template:
    """The fleet whole_fleet copies for this module's tests on this worker: a folder of its own, empty until the first
    test that asks makes the fleet there (fleet_fixture.Template)."""
    return Template(tmp_path_factory.mktemp("worker-fleet"))


@pytest.fixture
def made(home, tmp_path, pki, worker_fleet) -> Iterator[Made]:
    yield from _making(home, tmp_path, pki, True, worker_fleet)


def _clones(made: Made) -> list[dict]:
    return [entry for entry in made.sent() if entry["path"].endswith(f"/qemu/{TEMPLATE}/clone")]


def _sent_while_running(made: Made, count: int) -> list[dict]:
    """The clones the run sent, once count of them are sent, or FOR_AT_MOST seconds on: every task the fake makes runs
    until the test ends it, so each clone counted was sent while every clone before it still ran."""
    end = time.monotonic() + FOR_AT_MOST
    while len(_clones(made)) < count and time.monotonic() < end:
        time.sleep(0.05)
    return _clones(made)


def test_five_vms_are_created_at_once_and_one_that_fails_stops_none_of_the_others(made) -> None:
    for index, vmid in enumerate(VMIDS):
        made.stand_in(f"m{index}", vmid)
    _pve(made.base, "PUT", "fake/refuse", suffix=f"qemu/{FAILS}/resize", methods="PUT")
    _pve(made.base, "PUT", "fake/task-polls", polls=10**6)
    ran: dict = {}
    deploying = threading.Thread(target=lambda: ran.update(it=made.deploy(*NAMES)))
    deploying.start()
    try:
        clones = _sent_while_running(made, len(NAMES))
    finally:
        _pve(made.base, "PUT", "fake/task-polls", polls=0)
        _pve(made.base, "PUT", "fake/task-end")
        deploying.join(240)
    said = ran["it"].stdout + ran["it"].stderr
    assert sorted(int(entry["params"]["newid"]) for entry in clones) == sorted(VMIDS), said
    _ok(ran["it"], EXITS["failed"])
    found = {vmid: made.record(vmid) for vmid in VMIDS}
    assert sorted(each.name for each in found.values()) == sorted(NAMES)
    assert [vmid for vmid, each in found.items() if not each.provisioned] == [FAILS], found
    assert made.members() >= set(VMIDS)
    ends = _last_job()["machine_outcomes"]
    outcomes = sorted((end["outcome"], end["stage"]) for end in ends.values())
    assert outcomes == [("failed", "provision")] + [("succeeded", "provision")] * 4, ends
    [why] = [end["why"] for end in ends.values() if end["outcome"] == "failed"]
    assert f"{found[FAILS].name}:" in why and "refused by the fixture" in why, why
    summary = said[said.rindex("STEPS") :]
    assert all(name in summary for name in NAMES), summary


def test_a_whole_deploy_of_three_vms_configures_them_side_by_side_and_says_each_one_s_code_line(made, tmp_path) -> None:
    machines = [made.stand_in(f"m{index}", vmid) for index, vmid in enumerate(VMIDS[:3])]
    for machine in machines:
        _native(machine)
        (machine.home / "projects").mkdir()
    met = tmp_path / "met"
    met.mkdir()
    identities = [machine.identity for machine in machines]
    here = f"{met}/{{{{ inventory_hostname }}}}"
    each = f"{met}/{{{{ item }}}}"
    tasks = [
        {"name": "Converge common", "ansible.builtin.file": {"path": here, "state": "touch"}, "tags": ["common"]},
        {
            "name": "Wait common",
            "ansible.builtin.wait_for": {"path": each, "timeout": FOR_AT_MOST},
            "loop": identities,
            "tags": ["common"],
        },
    ]
    play = tmp_path / "play" / "system.yml"
    play.parent.mkdir()
    play.write_text(json.dumps([{"hosts": "all", "gather_facts": False, "tasks": tasks}]))
    editors = Editors(tmp_path / "e", extension=True)
    rc, output = aw_at_a_terminal(
        "deploy", *NAMES[:3], *OFF, "--set", "deploy_sign_in=false", home=made.home,
        first_on_path=(made.root / SSH_FOLDER, editors.folder),
        layer1=Layer1(play, {machine.identity: layer1_host(machine) for machine in machines}), size=SIZE, timeout=240,
    )  # fmt: skip
    shown = CSI.sub("", output.decode(errors="replace")).replace("\r", "")
    assert rc == EXITS["done"], shown
    assert sorted(path.name for path in met.iterdir()) == sorted(identities)
    assert [made.record(vmid).stage for vmid in VMIDS[:3]] == ["finished"] * 3
    assert editors.started() == [], editors.started()
    joined = " ".join(shown.split())
    assert all(f"aw code {name}" in joined for name in NAMES[:3]), joined
    ends = _last_job()["machine_outcomes"]
    assert sorted((end["outcome"], end["stage"]) for end in ends.values()) == [("succeeded", "configure")] * 3, ends
