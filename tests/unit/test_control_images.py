"""The golden image built in the background and removed on a clock, and the base template's repair offered at a
computer: lib/claude_vm/control/job/images.py, with its rows in the scheduler (control/service/schedule.py), its grant
in the key holder's table and its repair in the attention list (docs/architecture/engine/11-control.md §16.11; card
L32), against the fake Proxmox, the engine's token held to its table of privileges.

A row for each host's build each day and one collection each hour, put where missing or changed and never moved where
they are as they should be. A build is a job of one host's, holding that host's base template only while it runs:
exclusively where the seed route may rebuild it, else shared, as a clone holds it. It judges the template by compare's
GETs first, on either route: one refused, unread or with no cloud-init drive fails the job; one to be built is built on
the seed route by engine/template.py's ensure with nobody there, through the token's storage grant, and is otherwise
left to a computer as an item whose command is `aw deploy --only template`, or `aw init` where the grant is what the
seed route lacks, said whole within status's limit and offered at a computer alone while compare still finds it
unusable. Then the golden of the key is built, as a deploy's last link builds it, the build VM taking the fleet key; a
golden that fails fails the job. A collection deletes the goldens past their age and the build VMs runs left. An error
on one host is that host's line, and the job goes on to the next. No job of these kinds is granted anything but the
change token, only a build may sign through the key holder's relay, and none reaches the hypervisor as root.
"""

from __future__ import annotations

import asyncio
import contextlib
import copy
import os
import threading
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote

import pytest
from harness import _pve
from test_aw_create import DIGEST
from test_aw_engine_golden import BUILD_PREFIX, PREFIX, THIS_KEY, Lab, lab, pki, where  # noqa: F401
from test_aw_engine_template import API_GRANTS, FREE, Api, _ApiRun, api  # noqa: F401
from test_control_relay import _redeemed, _unit
from test_control_schedule import Read, _service

from claude_vm import proxmox
from claude_vm.control import names
from claude_vm.control.job import images, main
from claude_vm.control.keys import relay, service, store
from claude_vm.control.names import Role
from claude_vm.control.service import api as served
from claude_vm.control.service import attention
from claude_vm.engine import golden, template
from claude_vm.engine.record import Record
from claude_vm.fleet import secrets
from claude_vm.fleet.overrides import Value
from claude_vm.pve import privileges
from claude_vm.pve import record as block
from claude_vm.vendors.transport import Unreachable

JOB = "2026121512000001"
HOSTS = ("lab", "nuc")
LONG = "l" * 31
OLD = "2026-11-01T00:00:00Z"
BUILD, COLLECT = names.BUILD_IMAGES, names.COLLECT_IMAGES
FLEET = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIF7FleetsTestKeyDoNotUse0000000000000000000 aw-fleet"


class Ctx:
    """A job's Context as a kind's work reads it, stood in: its method and arguments, its events, the base runs it
    registers on the job's ladder."""

    def __init__(self, method: str, arguments: Mapping[str, object] | None = None) -> None:
        self.method = method
        self.arguments = dict(arguments or {})
        self.events: list[dict[str, object]] = []
        self.runs: list[object] = []

    def emit(self, kind: str, machine: str | None = None, text: str = "", **data: object) -> int:
        self.events.append({"kind": kind, "machine": machine, "text": text, "data": data})
        return len(self.events)

    def register(self, run: object) -> None:
        self.runs.append(run)

    def said(self, kind: str = images.SAID) -> list[str]:
        return [str(event["text"]) for event in self.events if event["kind"] == kind]


class Run:
    """The engine's run a host's workflows run under, stood in: its job, what it says, its stop and its shield."""

    def __init__(self) -> None:
        self.job = SimpleNamespace(id=JOB)
        self.lines: list[tuple[object, ...]] = []
        self.cancelled = asyncio.Event()
        self.stopping = threading.Event()

    def emit(self, *line: object, **more: object) -> None:
        self.lines.append(line)

    @contextlib.asynccontextmanager
    async def shield(self, reason: str):
        yield


def _opened(*hosts: object, run: object | None = None, keys: tuple[str, ...] = ()) -> images.Hosts:
    async def opened(ctx: object, name: str | None) -> list[images.Opened]:
        return [images.Opened(host, run or Run(), None, keys) for host in hosts]

    return opened


def _built(host: object, *more: object, run: object | None = None, keys: tuple[str, ...] = ()) -> tuple[Ctx, str]:
    """A build job of host's run on host and more, as the hosts hook opens them: its Context, and how it ended."""
    ctx = Ctx(BUILD, {images.HOST: host.name})  # type: ignore[attr-defined]
    ended = asyncio.run(images.Build(_opened(host, *more, run=run, keys=keys))(ctx))  # type: ignore[arg-type]
    return ctx, ended


def _baked(monkeypatch: pytest.MonkeyPatch, made_in: Lab, *, fails: bool = False) -> list[tuple[int, str]]:
    """golden.bake stood in, as tests/unit/test_aw_engine_golden.py stands it in: the VMID it was given and the keys
    its build VM takes, each time; failing where fails says."""
    baked: list[tuple[int, str]] = []

    async def stand_in(ctx, host, route, machine, key):
        config = _pve(made_in.base, "GET", f"nodes/pve/qemu/{machine.vmid}/config")["data"]
        baked.append((machine.vmid, unquote(str(config.get("sshkeys", "")))))
        if fails:
            raise golden.Failed("the probe's bake failed")

    monkeypatch.setattr(golden, "bake", stand_in)
    return baked


def _no_root(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every road of engine/template.py that reaches the host as root, or asks whether it may, made to fail the test."""

    def reached(*given: object, **named: object) -> None:
        raise AssertionError("the job reached the host as root")

    for road in ("build", "_standing", "_target"):
        monkeypatch.setattr(template, road, reached)


def _recorded(made_in: Lab) -> None:
    """The lab's template given this engine's record, as its build writes it (test_aw_create.py's _built, the lab's
    pool already holding it): the template its settings build."""
    settings = {name: value.value for name, value in made_in.host.values.items()}
    wanted, config = template.wanted(settings), made_in.config(9000)
    made = Record(
        kind="template",
        uuid=proxmox.smbios_uuid(config),
        build=template.BUILD,
        image=DIGEST,
        image_url=str(wanted["image"]),
        packages=tuple(str(wanted["packages"]).split(",")),
    )
    _pve(
        made_in.base,
        "PUT",
        "nodes/pve/qemu/9000/config",
        description=block.render(config.get("description", ""), made.fields()),
    )


def _set(host: SimpleNamespace, **given: object) -> None:
    host.values = {**host.values, **{name: Value(name, value, "fleet") for name, value in given.items()}}


@pytest.mark.anyio
async def test_a_row_for_each_host_s_build_and_one_collection_are_put_where_missing_or_changed_and_each_holds_its_host(
    tmp_path: Path,
) -> None:
    """A build of each host each day and a collection each hour, put due now where missing, a host's row named by a
    digest, since a row's name holds 32 characters and a host's 31; put again as they are they keep their due time
    (L14's Note on put), read back; one changed is put again; a host gone takes its row with it. A tick starts each as
    its kind, through the one dispatch: a build holds its own host's template alone, exclusively where the seed route
    may rebuild it and shared where it only clones, so a create elsewhere waits on nothing; a collection holds nothing,
    the engine's ages and records keeping it apart from a build and a clone (§4.14)."""
    hosts = (*HOSTS, LONG)
    seeded = {"lab": True, "nuc": False, LONG: False}
    lab_row, nuc_row, long_row, gone = (images.build_row(host) for host in (*hosts, "gone"))
    async with _service(tmp_path) as running:
        operations = [
            running.jobs.operation(kind, None, images.plan(kind, seeded.__getitem__), images.ARGUMENTS[kind])
            for kind in (BUILD, COLLECT)
        ]
        running.api = served.Api("3.1.0", (*operations, running.scheduler.operation()))
        read = "SELECT name, operation, arguments, period, due_at FROM schedules"
        assert await images.put(running.scheduler, 500, ["gone"]) == [gone, images.COLLECT_ROW]
        assert await images.put(running.scheduler, 1000, hosts) == [lab_row, nuc_row, long_row]
        assert await images.put(running.scheduler, 2000, hosts) == []
        due = {row[0]: row[1:] for row in await running.rows(read)}
        assert due == {
            **{images.build_row(host): (BUILD, f'{{"host":"{host}"}}', images.DAY, 1000) for host in hosts},
            images.COLLECT_ROW: (COLLECT, "{}", images.HOUR, 500),
        }
        changed = "UPDATE schedules SET period = 60 WHERE name = ?"
        await running.store.write(lambda connection: connection.execute(changed, (images.COLLECT_ROW,)))
        assert await images.put(running.scheduler, 1000, hosts) == [images.COLLECT_ROW]
        started_rows = await running.scheduler.tick(running.api)
        assert sorted(started_rows) == sorted([lab_row, nuc_row, long_row, images.COLLECT_ROW])
        held = await running.rows(
            "SELECT jobs.arguments, resource, mode FROM job_locks JOIN jobs ON jobs.id = job_locks.job ORDER BY 2"
        )
        started = await running.rows("SELECT kind, arguments FROM jobs ORDER BY kind, arguments")
    modes = {True: "exclusive", False: "shared"}
    assert held == sorted(
        [(f'{{"host":"{host}"}}', f"template:{host}", modes[seeded[host]]) for host in hosts], key=lambda row: row[1]
    )
    assert started == [*sorted((BUILD, f'{{"host":"{host}"}}') for host in hosts), (COLLECT, "{}")]
    collect = images.plan(COLLECT, seeded.__getitem__)
    assert collect.locks({}) == {} and collect.stages({}) == ["collect"]


@pytest.mark.anyio
async def test_a_build_alone_may_sign_through_the_relay_and_neither_kind_is_granted_but_the_change_token(
    tmp_path: Path,
) -> None:
    """The control VM never holds root on the hypervisor: the key holder gives a job of either kind each host's change
    token, a row of the vault's closed list, and nothing else; a build's ssh to its build VM signs with the fleet key
    through the relay, which forwards to a build's unit and refuses a collection's. The job's table runs both kinds:
    a build takes its host alone and a collection nothing, and until the controller's fleet is opened from a job each
    ends with that sentence."""
    assert service.GRANTS[BUILD] == service.Allowed(frozenset({store.CHANGE_TOKEN}), every_host=True, agent=True)
    assert service.GRANTS[COLLECT] == service.Allowed(frozenset({store.CHANGE_TOKEN}), every_host=True)
    holder = service.Holder({os.getuid(): Role.JOB}, tmp_path, group=lambda pid: "", kinds=service.GRANTS)
    holder.store = store.Store.create(tmp_path, {})
    jobs = {BUILD: "job-1", COLLECT: "job-2"}
    for kind, job in jobs.items():
        await _redeemed(holder, job, kind)
    asked = bytes([relay.IDENTITIES])
    assert {kind: relay.Relay(holder).refusal(_unit(job), asked)[0] for kind, job in jobs.items()} == {
        BUILD: None,
        COLLECT: "grant",
    }
    for kind, given in ((BUILD, {images.HOST: "lab"}), (COLLECT, {})):
        assert images.grant(kind, given) == (kind, images.CONTROLLER)
        assert isinstance(main.WORK[kind], images.Build if kind == BUILD else images.Collect)
        with pytest.raises(images.Failed, match="no host is opened from a job yet"):
            await main.WORK[kind](Ctx(kind, given))  # type: ignore[arg-type]
    refused = ((BUILD, {}), (BUILD, {images.HOST: "lab", "vm": "x"}), (BUILD, {images.HOST: ""}), (COLLECT, {"x": 1}))
    for kind, given in refused:
        with pytest.raises(images.Failed, match="takes the host it builds on|takes no arguments"):
            await main.WORK[kind](Ctx(kind, given))  # type: ignore[arg-type]
    assert images.grant(names.READ_STATUS, {}) is None
    [row] = [row for row in secrets.ROWS if row.name == store.CHANGE_TOKEN]
    assert row.scope == "host" and set(names.JOB_KINDS) >= {BUILD, COLLECT}


@pytest.mark.anyio
async def test_each_host_s_newest_build_says_whose_template_waits_for_a_computer(tmp_path: Path) -> None:
    """Each host's newest build job that ended says whether its template waits for a computer: each such event an
    item of the list with its command, an older build's of that host and any other event none, a build of another
    host's older still read."""
    events = {
        "0000000000000001": [{"kind": images.REPAIR, "machine": "lab", "text": "gone", "data": {"command": "x"}}],
        "0000000000000002": [
            {"kind": images.SAID, "machine": "lab", "text": "a line", "data": {}},
            {"kind": images.REPAIR, "machine": "lab", "text": "the template\nis missing", "data": {"command": "aw y"}},
            {"kind": images.REPAIR, "machine": None, "text": "no host", "data": {"command": "aw y"}},
            {"kind": images.REPAIR, "machine": "nuc", "text": "no command", "data": {}},
        ],
        "0000000000000003": [{"kind": images.REPAIR, "machine": "nuc", "text": "nuc's", "data": {"command": "aw z"}}],
    }

    async def said(job: str) -> list[dict[str, object]]:
        return events.get(job, [])

    ended = (("0000000000000001", "lab", "succeeded", 900), ("0000000000000002", "lab", "failed", 950))
    async with _service(tmp_path) as running:
        for job, host, state, at in (*ended, ("0000000000000003", "nuc", "succeeded", 800)):
            await running.store.write(
                lambda c, job=job, host=host, state=state, at=at: c.execute(
                    "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at, ended_at) "
                    "VALUES (?, ?, ?, ?, ?, 0, ?)",
                    (job, BUILD, state, job, f'{{"host":"{host}"}}', at),
                )
            )
        listed = attention.Attention(running.store, Read(), running.seal, said=said)
        items = [item for item in await listed.items() if item.kind == images.REPAIR]
        unsaid = await attention.Attention(running.store, Read(), running.seal).items()
    assert [(item.machine, item.line["text"], item.line["command"]) for item in items] == [
        ("lab", "the template is missing", "aw y"),
        ("nuc", "nuc's", "aw z"),
    ]
    assert [item for item in unsaid if item.kind == images.REPAIR] == []


def test_on_the_root_ssh_route_the_build_job_compares_by_gets_and_builds_the_golden_its_build_vm_taking_the_fleet_key(
    lab: Lab,  # noqa: F811
    monkeypatch,
) -> None:
    """The base template as its settings would build it, judged by GETs alone; then the golden of its key built from
    it in a build VM, as a deploy's last link builds it, the job's run registered on its ladder, its build VM taking the
    fleet key beside the person's; no road of the template's that reaches the host as root is taken, and a repair
    listed for that template is no longer offered."""
    _recorded(lab)
    baked, run = _baked(monkeypatch, lab), Run()
    _no_root(monkeypatch)
    _set(lab.host, **{golden.SETTING: True})
    ctx, ended = _built(lab.host, run=run, keys=(FLEET,))
    assert ended == images.SUCCEEDED and ctx.runs == [run.job], ctx.events
    [(_, keys)] = baked
    assert keys.splitlines() == [THIS_KEY, FLEET], keys
    [made] = lab.named(PREFIX)
    assert made["template"] == 1 and not lab.named(BUILD_PREFIX)
    assert any("is made: the next VMs of its key clone it" in text for text in ctx.said()), ctx.said()
    assert ctx.said(images.REPAIR) == []
    listed = attention.Item(images.REPAIR, "lab", attention.line("todo", "waits", "aw deploy --only template"))
    assert asyncio.run(images.offered([listed], lab.host, "computer")) is None


def test_a_template_the_job_may_not_build_waits_for_a_computer_said_whole_within_status_s_limit(
    lab: Lab,  # noqa: F811
    monkeypatch,
) -> None:
    """Missing on the root SSH route, on a host whose name is as long as a name may be: REPAIR, its item's sentence
    whole at status's 120 characters and saying that the controller holds no root there, its command `aw deploy
    --only template`, the long sentence among the job's lines; nothing but GETs sent, no golden built, the job not
    failed. It is offered at a computer, while compare finds it missing, and at an agent, an editor or another host
    never."""
    baked = _baked(monkeypatch, lab)
    _no_root(monkeypatch)
    _set(lab.host, **{golden.SETTING: True}, proxmox_template_vmid=FREE)
    lab.host.name = LONG
    ctx, ended = _built(lab.host)
    assert ended == images.SUCCEEDED, ctx.events
    [repair] = [event for event in ctx.events if event["kind"] == images.REPAIR]
    assert repair["machine"] == LONG and repair["data"] == {"command": "aw deploy --only template"}, repair
    [item] = attention.repairs(ctx.events)
    assert item.line["text"] == repair["text"] == images.UNROOTED.format(host=LONG), item
    assert len(images.UNGRANTED.format(host=LONG)) <= attention.FIELD_LIMIT
    assert any("not on the host" in text and f"no root on {LONG}" in text for text in ctx.said()), ctx.said()
    assert lab.writes() == [] and baked == [] and not lab.named(PREFIX)
    offered = [asyncio.run(images.offered([item], lab.host, kind)) for kind in ("computer", "agent", "editor")]
    assert offered == [item, None, None]
    assert asyncio.run(images.offered([item], SimpleNamespace(**{**vars(lab.host), "name": "nuc"}), "computer")) is None


def test_a_template_refused_unread_or_without_its_drive_a_golden_that_fails_and_an_error_fail_the_job_on_either_route(
    lab: Lab,  # noqa: F811
    monkeypatch,
) -> None:
    """Judged by compare first on either route: a VM at the template's ID that is none of this fleet's is refused, and
    a read that failed is said; neither is a repair, and on the seed route nothing is asked to build. A golden whose
    bake fails fails the job, its line a sentence of its own. An error on one host, the seed route's host not
    answering mid-build, is that host's line, and the next host is still built. A template judged usable with no
    cloud-init drive is said as deploy says it, and no golden is built from it."""
    _recorded(lab)
    _no_root(monkeypatch)

    def failed(ctx: Ctx, ended: str, said: str) -> None:
        assert ended == images.FAILED and ctx.said(images.REPAIR) == [], ctx.events
        assert any(said in text for text in ctx.said()), ctx.said()

    def unread(*given: object, **named: object) -> None:
        raise Unreachable("the host did not answer")

    for route in ("ssh", "api"):
        _set(lab.host, proxmox_template_vmid=9010, proxmox_template_route=route)
        failed(*_built(lab.host), "the base template on lab is refused.")
        with monkeypatch.context() as patched:
            patched.setattr(template, "compare", unread)
            failed(*_built(lab.host), "could not be read: the host did not answer")
    assert lab.writes() == []
    _set(lab.host, proxmox_template_vmid=9000, proxmox_template_route="ssh", **{golden.SETTING: True})
    with monkeypatch.context() as patched:
        baked = _baked(patched, lab, fails=True)
        ctx, ended = _built(lab.host)
    failed(ctx, ended, "could not be built: the probe's bake failed.")
    assert len(baked) == 1 and all(not text.startswith("new VMs") and "cloned" not in text for text in ctx.said())
    nuc = copy.copy(lab.host)
    nuc.name = "nuc"
    _set(nuc, **{golden.SETTING: False})
    _set(lab.host, proxmox_template_vmid=FREE, proxmox_template_route="api")
    with monkeypatch.context() as patched:
        patched.setattr(template, "ensure", lambda *given, **named: unread())
        ctx, ended = _built(lab.host, nuc)
    failed(ctx, ended, "No golden template is built: the host did not answer.")
    assert [event["machine"] for event in ctx.events] == ["lab", "nuc"] and ctx.said()[-1] == images.OFF
    _set(lab.host, proxmox_template_vmid=9000, proxmox_template_route="ssh")
    _pve(lab.base, "PUT", "nodes/pve/qemu/9000/config", delete="ide2")
    baked = _baked(monkeypatch, lab)
    failed(*_built(lab.host), "has no cloud-init drive, which a VM's user and keys reach it by")
    assert baked == []


@pytest.mark.parametrize(
    ("api", "granted"), [(API_GRANTS, True), ((), False)], ids=["granted", "ungranted"], indirect=["api"]
)
def test_on_the_seed_route_the_job_builds_through_the_grant_and_without_it_leaves_the_repair_to_init(
    api: Api,  # noqa: F811
    granted: bool,
    monkeypatch,
) -> None:
    """With the storage grant and nobody there, the job builds the missing template through the API alone, as E17's
    deploy does, and a build that fails once begun (review 485's Failed) fails the job and is no repair; without the
    grant nothing is created and the repair is init's line, which offers the grant at a computer, its item saying
    why within status's limit."""
    _no_root(monkeypatch)
    given = api.settings(proxmox_template_route="api", proxmox_template_file_storage="local")
    api.host.values = {name: Value(name, value, "fleet") for name, value in given.items()}
    api.host.values[golden.SETTING] = Value(golden.SETTING, False, "fleet")
    ctx, ended = _built(api.host, run=_ApiRun(api.said))
    assert ended == images.SUCCEEDED, ctx.events
    if granted:
        assert ctx.said(images.REPAIR) == [] and ctx.said() == [images.OFF], ctx.events
        assert api.fleet.config(FREE)["template"] == 1

        async def refused(*given: object, **named: object) -> None:
            raise template.Refused("the probe's build failed after its build VM was made.")

        monkeypatch.setattr(template, "build_by_api", refused)
        _set(api.host, proxmox_template_vmid=FREE + 1)
        ctx, ended = _built(api.host, run=_ApiRun(api.said))
        assert ended == images.FAILED and ctx.said(images.REPAIR) == [], ctx.events
        assert any("the probe's build failed" in text for text in ctx.said()), ctx.said()
        return
    [repair] = [event for event in ctx.events if event["kind"] == images.REPAIR]
    assert repair["data"] == {"command": "aw init"} and repair["text"] == images.UNGRANTED.format(host="lab"), repair
    [said] = [text for text in ctx.said() if "lacks the seed route's grant" in text]
    assert api.writes() == [] and FREE not in api.guests()
    assert all(f"{name} on " in said for _, held in privileges.SEED_ROUTE for name in held), said


def test_the_collection_job_deletes_the_goldens_past_their_age_and_the_build_vms_left(
    lab: Lab,  # noqa: F811
) -> None:
    """A golden past its age and a build VM another run left are deleted by their records alone; a fresh golden, the
    base and a VM of the person's are left; each line said. A pool that cannot be read is said, and fails the job."""
    old = {"kind": "golden", "uuid": "{uuid}", "job": JOB, "key": "e" * 64, "built": OLD, "build": "1"}
    left = {"kind": "build", "uuid": "{uuid}", "job": JOB, "key": "0" * 64, "built": OLD}
    lab.plant(9300, PREFIX + "e" * 12, old, template=True)
    lab.plant(9301, PREFIX + "f" * 12, {**old, "key": "f" * 64, "built": golden.now()}, template=True)
    lab.plant(9201, BUILD_PREFIX + "0" * 12, left, tags="agent-warehouse-build")
    lab.plant(9302, "mine", "mine")
    ctx = Ctx(COLLECT)
    assert asyncio.run(images.Collect(_opened(lab.host))(ctx)) == images.SUCCEEDED  # type: ignore[arg-type]
    assert not {9300, 9201} & set(lab.vms()) and {9000, 9010, 9301, 9302} <= set(lab.vms())
    assert len([text for text in ctx.said() if "past its age, is deleted" in text]) == 2, ctx.said()
    _pve(lab.base, "PUT", "fake/refuse", suffix="pools", methods="GET")
    ctx = Ctx(COLLECT)
    assert asyncio.run(images.Collect(_opened(lab.host))(ctx)) == images.FAILED  # type: ignore[arg-type]
    assert ctx.said()[-1].startswith("The images could not be looked after"), ctx.said()
