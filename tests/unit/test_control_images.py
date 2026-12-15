"""The golden image built in the background and removed on a clock, and the base template's repair offered at a
computer: lib/claude_vm/control/job/images.py, with its rows in the scheduler (control/service/schedule.py), its grant
in the key holder's table and its repair in the attention list (docs/architecture/engine/11-control.md §16.11; card
L32), against the fake Proxmox, the engine's token held to its table of privileges.

Two rows: a build each day and a collection each hour, put where missing or changed and never moved where they are as
they should be. A build job compares the base template first: on the root SSH route by GETs alone, and a template to be
built is left to a computer as an item whose command is `aw deploy --only template`, offered first at a computer and at
no other device; on the seed route through engine/template.py's ensure with nobody there, which builds through the
token's storage grant and, without it, leaves the repair as `aw init` names it. Then the golden of the key is built, as
a deploy's last link builds it. A collection deletes the goldens past their age and the build VMs runs left. No job of
these kinds is granted anything but the change token, nor reaches the hypervisor as root.
"""

from __future__ import annotations

import asyncio
import contextlib
import threading
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace

import pytest
from harness import _pve
from test_aw_create import DIGEST
from test_aw_engine_golden import BUILD_PREFIX, PREFIX, Lab, lab, pki, where  # noqa: F401
from test_aw_engine_template import API_GRANTS, FREE, Api, _ApiRun, api  # noqa: F401
from test_control_schedule import Read, _service

from claude_vm import proxmox
from claude_vm.control import names
from claude_vm.control.job import images, main
from claude_vm.control.keys import service, store
from claude_vm.control.service import api as served
from claude_vm.control.service import attention
from claude_vm.engine import golden, template
from claude_vm.engine.record import Record
from claude_vm.fleet import secrets
from claude_vm.fleet.overrides import Value
from claude_vm.pve import privileges
from claude_vm.pve import record as block

JOB = "2026121512000001"
HOSTS = ("lab", "nuc")
OLD = "2026-11-01T00:00:00Z"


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


def _opened(host: object, run: object | None = None) -> images.Hosts:
    async def hosts(ctx: object) -> list[images.Opened]:
        return [images.Opened(host, run or Run(), None)]

    return hosts


def _baked(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """golden.bake stood in, as tests/unit/test_aw_engine_golden.py stands it in: the VMIDs it was given."""
    baked: list[int] = []

    async def stand_in(ctx, host, route, machine, key):
        baked.append(machine.vmid)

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
async def test_the_two_rows_are_put_where_missing_or_changed_and_a_tick_starts_each_with_its_locks(
    tmp_path: Path,
) -> None:
    """The build each day and the collection each hour, put due now where missing; put again as they are they keep
    their due time (L14's Note on put); one changed is put again. A tick starts each as its kind, through the one
    dispatch, a build holding each host's template exclusively and a collection nothing: the engine's ages and records
    keep it apart from a build and a clone (§4.14), as they keep two computers' runs apart."""
    async with _service(tmp_path) as running:
        hosts = list(HOSTS)
        operations = [
            running.jobs.operation(row.operation, None, images.plan(row.operation, lambda: hosts))
            for row in images.ROWS
        ]
        running.api = served.Api("3.1.0", (*operations, running.scheduler.operation()))
        assert await images.put(running.scheduler, 1000) == [images.BUILD_ROW, images.COLLECT_ROW]
        rows = await running.rows("SELECT name, operation, arguments, period, due_at FROM schedules ORDER BY name")
        assert rows == [
            (images.BUILD_ROW, names.BUILD_IMAGES, "{}", images.DAY, 1000),
            (images.COLLECT_ROW, names.COLLECT_IMAGES, "{}", images.HOUR, 1000),
        ]
        assert await images.put(running.scheduler, 2000) == []
        changed = "UPDATE schedules SET period = 60 WHERE name = ?"
        await running.store.write(lambda connection: connection.execute(changed, (images.COLLECT_ROW,)))
        assert await images.put(running.scheduler, 1000) == [images.COLLECT_ROW]
        assert sorted(await running.scheduler.tick(running.api)) == [images.BUILD_ROW, images.COLLECT_ROW]
        held = await running.rows(
            "SELECT jobs.kind, resource, mode FROM job_locks JOIN jobs ON jobs.id = job_locks.job ORDER BY 1, 2"
        )
        started = await running.rows("SELECT kind FROM jobs ORDER BY kind")
    assert held == [(names.BUILD_IMAGES, f"template:{host}", "exclusive") for host in HOSTS]
    assert started == [(names.BUILD_IMAGES,), (names.COLLECT_IMAGES,)]
    collect = images.plan(names.COLLECT_IMAGES, lambda: hosts)
    assert collect.locks({}) == {} and collect.stages({}) == ["collect"]


def test_a_job_of_these_kinds_is_granted_the_change_token_alone_and_runs_nothing_unwired() -> None:
    """The control VM never holds root on the hypervisor: the key holder gives a job of either kind each host's change
    token, a row of the vault's closed list, and nothing else; the job's table runs both kinds, and until the
    controller's fleet is opened from a job, each ends with that sentence; a row's arguments are none."""
    for kind in (names.BUILD_IMAGES, names.COLLECT_IMAGES):
        assert service.GRANTS[kind] == service.Allowed(frozenset({store.CHANGE_TOKEN}), every_host=True)
        assert images.grant(kind, {}) == (kind, images.CONTROLLER)
        assert isinstance(main.WORK[kind], images.Build if kind == names.BUILD_IMAGES else images.Collect)
        with pytest.raises(images.Failed, match="no host is opened from a job yet"):
            asyncio.run(main.WORK[kind](Ctx(kind)))  # type: ignore[arg-type]
        with pytest.raises(images.Failed, match="takes no arguments"):
            asyncio.run(main.WORK[kind](Ctx(kind, {"host": "lab"})))  # type: ignore[arg-type]
    assert images.grant(names.READ_STATUS, {}) is None
    [row] = [row for row in secrets.ROWS if row.name == store.CHANGE_TOKEN]
    assert row.scope == "host" and set(names.JOB_KINDS) >= {names.BUILD_IMAGES, names.COLLECT_IMAGES}


@pytest.mark.anyio
async def test_a_repair_the_newest_build_said_is_an_item_offered_first_at_a_computer_alone(tmp_path: Path) -> None:
    """The newest build job that ended says which host's template waits for a computer: each such event an item of
    the list with its command, an older build's and any other event none; deploy offers it first at a computer, and
    at an agent or an editor never, nor for another host."""
    events = {
        "0000000000000001": [{"kind": images.REPAIR, "machine": "old", "text": "gone", "data": {"command": "x"}}],
        "0000000000000002": [
            {"kind": images.SAID, "machine": "lab", "text": "a line", "data": {}},
            {"kind": images.REPAIR, "machine": "lab", "text": "the template\nis missing", "data": {"command": "aw y"}},
            {"kind": images.REPAIR, "machine": None, "text": "no host", "data": {"command": "aw y"}},
            {"kind": images.REPAIR, "machine": "nuc", "text": "no command", "data": {}},
        ],
    }

    async def said(job: str) -> list[dict[str, object]]:
        return events.get(job, [])

    async with _service(tmp_path) as running:
        for job, state, ended in (("0000000000000001", "succeeded", 900), ("0000000000000002", "failed", 950)):
            await running.store.write(
                lambda c, job=job, state=state, ended=ended: c.execute(
                    "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at, ended_at) "
                    "VALUES (?, ?, ?, ?, '{}', 0, ?)",
                    (job, names.BUILD_IMAGES, state, job, ended),
                )
            )
        listed = attention.Attention(running.store, Read(), running.seal, said=said)
        items = [item for item in await listed.items() if item.kind == images.REPAIR]
        unsaid = await attention.Attention(running.store, Read(), running.seal).items()
    assert [(item.machine, item.line["text"], item.line["command"]) for item in items] == [
        ("lab", "the template is missing", "aw y")
    ]
    assert [item for item in unsaid if item.kind == images.REPAIR] == []
    assert images.offered(items, "lab", "computer") == items[0]
    assert [images.offered(items, "lab", kind) for kind in ("agent", "editor")] == [None, None]
    assert images.offered(items, "nuc", "computer") is None


def test_on_the_root_ssh_route_the_build_job_compares_by_gets_and_builds_the_golden(
    lab: Lab,  # noqa: F811
    monkeypatch,
) -> None:
    """The base template as its settings would build it, judged by GETs alone; then the golden of its key built from
    it in a build VM, as a deploy's last link builds it, the job's run registered on its ladder; and no road of the
    template's that reaches the host as root is taken."""
    _recorded(lab)
    baked, run = _baked(monkeypatch), Run()
    _no_root(monkeypatch)
    _set(lab.host, **{golden.SETTING: True})
    ctx = Ctx(names.BUILD_IMAGES)
    assert asyncio.run(images.Build(_opened(lab.host, run))(ctx)) == images.SUCCEEDED  # type: ignore[arg-type]
    assert len(baked) == 1 and ctx.runs == [run.job], ctx.events
    [made] = lab.named(PREFIX)
    assert made["template"] == 1 and not lab.named(BUILD_PREFIX)
    assert any("is made: the next VMs of its key clone it" in text for text in ctx.said()), ctx.said()
    assert ctx.said(images.REPAIR) == []


def test_a_template_the_job_may_not_build_waits_for_a_computer_and_a_refused_one_fails_it(
    lab: Lab,  # noqa: F811
    monkeypatch,
) -> None:
    """Missing on the root SSH route: REPAIR, the sentence saying the controller holds no root there and its command
    `aw deploy --only template`, nothing but GETs sent, no golden built, the job not failed; a template at the ID that
    is no template of this engine's is refused, and the job fails."""
    baked = _baked(monkeypatch)
    _no_root(monkeypatch)
    _set(lab.host, **{golden.SETTING: True}, proxmox_template_vmid=FREE)
    ctx = Ctx(names.BUILD_IMAGES)
    assert asyncio.run(images.Build(_opened(lab.host))(ctx)) == images.SUCCEEDED  # type: ignore[arg-type]
    [repair] = [event for event in ctx.events if event["kind"] == images.REPAIR]
    assert repair["machine"] == "lab" and repair["data"] == {"command": "aw deploy --only template"}, repair
    assert "The controller holds no root on lab" in str(repair["text"]), repair
    assert lab.writes() == [] and baked == [] and not lab.named(PREFIX)
    _set(lab.host, proxmox_template_vmid=9010)
    ctx = Ctx(names.BUILD_IMAGES)
    assert asyncio.run(images.Build(_opened(lab.host))(ctx)) == images.FAILED  # type: ignore[arg-type]
    assert ctx.said(images.REPAIR) == [] and "is refused" in ctx.said()[-1], ctx.events
    assert lab.writes() == []


@pytest.mark.parametrize(
    ("api", "granted"), [(API_GRANTS, True), ((), False)], ids=["granted", "ungranted"], indirect=["api"]
)
def test_on_the_seed_route_the_job_builds_through_the_grant_and_without_it_leaves_the_repair_to_init(
    api: Api,  # noqa: F811
    granted: bool,
    monkeypatch,
) -> None:
    """With the storage grant and nobody there, the job builds the missing template through the API alone, as E17's
    deploy does; without it nothing is created and the repair is init's line, which offers the grant at a computer."""
    _no_root(monkeypatch)
    given = api.settings(proxmox_template_route="api", proxmox_template_file_storage="local")
    api.host.values = {name: Value(name, value, "fleet") for name, value in given.items()}
    api.host.values[golden.SETTING] = Value(golden.SETTING, False, "fleet")
    ctx = Ctx(names.BUILD_IMAGES)
    ended = asyncio.run(images.Build(_opened(api.host, _ApiRun(api.said)))(ctx))  # type: ignore[arg-type]
    assert ended == images.SUCCEEDED, ctx.events
    if granted:
        assert ctx.said(images.REPAIR) == [] and ctx.said() == [images.OFF], ctx.events
        assert api.fleet.config(FREE)["template"] == 1
        return
    [repair] = [event for event in ctx.events if event["kind"] == images.REPAIR]
    said = str(repair["text"])
    assert repair["data"] == {"command": "aw init"} and "lacks the seed route's grant" in said, repair
    assert api.writes() == [] and FREE not in api.guests()
    assert all(f"{name} on " in said for _, held in privileges.SEED_ROUTE for name in held), said


def test_the_collection_job_deletes_the_goldens_past_their_age_and_the_build_vms_left(
    lab: Lab,  # noqa: F811
) -> None:
    """A golden past its age and a build VM another run left are deleted by their records alone; a fresh golden, the
    base and a VM of the person's are left; each line said."""
    old = {"kind": "golden", "uuid": "{uuid}", "job": JOB, "key": "e" * 64, "built": OLD, "build": "1"}
    left = {"kind": "build", "uuid": "{uuid}", "job": JOB, "key": "0" * 64, "built": OLD}
    lab.plant(9300, PREFIX + "e" * 12, old, template=True)
    lab.plant(9301, PREFIX + "f" * 12, {**old, "key": "f" * 64, "built": golden.now()}, template=True)
    lab.plant(9201, BUILD_PREFIX + "0" * 12, left, tags="agent-warehouse-build")
    lab.plant(9302, "mine", "mine")
    ctx = Ctx(names.COLLECT_IMAGES)
    assert asyncio.run(images.Collect(_opened(lab.host))(ctx)) == images.SUCCEEDED  # type: ignore[arg-type]
    assert not {9300, 9201} & set(lab.vms()) and {9000, 9010, 9301, 9302} <= set(lab.vms())
    assert len([text for text in ctx.said() if "past its age, is deleted" in text]) == 2, ctx.said()
    _pve(lab.base, "PUT", "fake/refuse", suffix="pools", methods="GET")
    ctx = Ctx(names.COLLECT_IMAGES)
    assert asyncio.run(images.Collect(_opened(lab.host))(ctx)) == images.FAILED  # type: ignore[arg-type]
    assert ctx.said()[-1].startswith("The images could not be looked after"), ctx.said()
