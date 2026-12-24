"""The golden image built in the background and removed on a clock, and the base template's repair offered at a
computer: lib/claude_vm/control/job/images.py, with its rows in the scheduler (control/service/schedule.py), its grant
in the key holder's table and its repair in the attention list (docs/architecture/engine/11-control.md §16.11; card
L32), against the fake Proxmox, the engine's token held to its table of privileges.

A row for each host's build each day and one collection each hour, put where missing or changed and never moved where
they are as they should be, and none changed by a put that is given no hosts. A build is a job of one host's, holding
that host's base template only while it runs: exclusively where the seed route may rebuild it, else shared, as a clone
holds it; a host its hook opens that is not its own fails it before anything is done. It judges the template by
engine/template.py's judged, compare's GETs, first, on either route, as foreseen does: one refused, unread or with no
cloud-init drive fails the job; one to be built is built on the seed route by ensure with nobody there, through the
token's storage grant, and is otherwise left to a computer as an item whose command is `aw deploy --only template`, or
`aw init` where the grant is what the seed route lacks, its why said within status's limit, listed while its host has
a row, and waiting while judged finds it one a build is for or cannot read it; for a template it
refuses, why is given in its place. Then the golden of the key is built, as a deploy's last link builds it, the build
VM taking the fleet key; a golden that fails fails the job. A collection deletes the goldens past their age and the
build VMs runs left; an error on one host is that host's line, and it goes on to the next. No job of these kinds is
granted anything but the change token, a build its own host's alone, only a build may sign through the key holder's
relay, and none reaches the hypervisor as root. Each judges its host's pool's mark before anything, as a changing run's
requested judges it at a controller (card L79): a mark that is not its own control VM's fails it, nothing written.
"""

from __future__ import annotations

import asyncio
import contextlib
import copy
import dataclasses
import os
import threading
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote

import pytest
from fleet_fixture import mark_pool
from harness import ENGINE_POOL, _pve
from test_aw_create import DIGEST
from test_aw_engine_golden import BUILD_PREFIX, PREFIX, THIS_KEY, Lab, lab, pki, where  # noqa: F401
from test_aw_engine_template import API_GRANTS, FREE, Api, _ApiRun, api  # noqa: F401
from test_control_keys import HOST_UUID, _kept
from test_control_opening import CONTROLLER
from test_control_relay import SERVICE, _call, _code, _group, _ok, _unit
from test_control_schedule import Read, _service

from claude_vm import proxmox
from claude_vm.control import names
from claude_vm.control.job import images, main, opening
from claude_vm.control.keys import relay, service, store
from claude_vm.control.names import Role
from claude_vm.control.service import api as served
from claude_vm.control.service import attention, schedule
from claude_vm.engine import golden, template
from claude_vm.engine.record import Record
from claude_vm.fleet import mark, paths, secrets
from claude_vm.fleet import record as fleet_record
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
FLEET_ID = "f1ee7000-0000-4000-8000-00000000f1ee"
OTHER = "0be70000-0000-4000-8000-0000000000be"
HANDED_RECORD = dataclasses.replace(fleet_record.first(FLEET_ID), format=fleet_record.CONTROLLED, controller=CONTROLLER)


@pytest.fixture(autouse=True)
def handed_over(request: pytest.FixtureRequest) -> None:
    """The pool's mark of a test's fake naming the control VM, as a hand-over leaves it, since these jobs run only at
    a controller (test_control_opening.py's CONTROLLER, card L72); its host given the record the import writes, naming
    it, and the own ID the service hands (paths.Handed.controller), by which the job judges that mark (card L79)."""
    for name, base in (("lab", lambda found: found.base), ("api", lambda found: found.fleet.base)):
        if name in request.fixturenames:
            found = request.getfixturevalue(name)
            mark_pool(base(found), FLEET_ID, controller=CONTROLLER)
            host = found.host
            host.fleet, host.home = HANDED_RECORD, _home(CONTROLLER)


def _home(own: str) -> SimpleNamespace:
    """A job's fleet's home as the images' work reads it: what the service handed, the control VM's own ID own."""
    return SimpleNamespace(handed=paths.Handed("", "", "", lambda name: None, (), own))


class Ctx:
    """A job's Context as a kind's work reads it, stood in: its method and arguments, its events, the base runs it
    registers on the job's ladder, the hosts it takes out of the key holder's known hosts."""

    def __init__(self, method: str, arguments: Mapping[str, object] | None = None) -> None:
        self.method = method
        self.arguments = dict(arguments or {})
        self.events: list[dict[str, object]] = []
        self.runs: list[object] = []
        self.unfiled: list[str] = []

    async def file(self, host: str, key: str) -> bool:
        raise AssertionError("a bake stood in files nothing")

    async def unfile(self, host: str) -> bool:
        self.unfiled.append(host)
        return True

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


def _opened(
    *hosts: object, run: object | None = None, keys: tuple[str, ...] = (), route: object | None = None
) -> images.Hosts:
    async def opened(ctx: object, name: str | None) -> list[images.Opened]:
        return [images.Opened(host, run or Run(), route, keys) for host in hosts]

    return opened


def _built(
    host: object, *more: object, run: object | None = None, keys: tuple[str, ...] = (), route: object | None = None
) -> tuple[Ctx, str]:
    """A build job of host's run on host and more, as the hosts hook opens them: its Context, and how it ended."""
    ctx = Ctx(BUILD, {images.HOST: host.name})  # type: ignore[attr-defined]
    opened = _opened(host, *more, run=run, keys=keys, route=route)
    ended = asyncio.run(images.Build(opened)(ctx))  # type: ignore[arg-type]
    return ctx, ended


# A route whose machines share the run's connections, so a build is made on it (golden.build).
SHARED = SimpleNamespace(shares=lambda user: True)
BUILD_VM = "agent-warehouse-0b6c1d2e-3f40-4a5b-8c6d-7e8f90a1b2c3"


def _baked(
    monkeypatch: pytest.MonkeyPatch, made_in: Lab, *, fails: bool = False, files: str = ""
) -> list[tuple[int, str]]:
    """golden.bake stood in, as tests/unit/test_aw_engine_golden.py stands it in: the VMID it was given and the keys
    its build VM takes, each time; the build VM files filed through the job's route (routes.Filing), failing where
    fails says."""
    baked: list[tuple[int, str]] = []

    async def stand_in(ctx, host, route, machine, key):
        config = _pve(made_in.base, "GET", f"nodes/pve/qemu/{machine.vmid}/config")["data"]
        baked.append((machine.vmid, unquote(str(config.get("sshkeys", "")))))
        if files:
            route.filed.append(files)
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


def _unread(*given: object, **named: object) -> None:
    raise Unreachable("the host did not answer")


def _set(host: SimpleNamespace, **given: object) -> None:
    host.values = {**host.values, **{name: Value(name, value, "fleet") for name, value in given.items()}}


@pytest.mark.anyio
async def test_a_row_for_each_host_s_build_and_one_collection_are_put_where_missing_or_changed_and_each_holds_its_host(
    tmp_path: Path,
) -> None:
    """A build of each host each day and a collection each hour, put due now where missing, a host's row named by a
    digest, since a row's name holds 32 characters and a host's 31; put again as they are they keep their due time
    (L14's Note on put), read back; one changed is put again; a host gone takes its row with it, and a put given no
    hosts, a fleet that could not be read, takes none and moves no due time. A tick starts each as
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
        assert await images.put(running.scheduler, 3000, []) == []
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
async def test_a_build_alone_may_sign_through_the_relay_and_is_granted_its_own_host_s_change_token_alone(
    tmp_path: Path,
) -> None:
    """The control VM never holds root on the hypervisor: the key holder gives a job of either kind the change token,
    a row of the vault's closed list, and nothing else: a build its own host's alone, the target images.grant opens it
    for, and a collection, which works every host, each host's. A build's ssh to its build VM signs with the fleet key
    through the relay, which forwards to a build's unit and refuses a collection's. The job's table runs both kinds:
    a build takes its host alone and a collection nothing, and until the controller's fleet is opened from a job each
    ends with that sentence."""
    assert service.GRANTS[BUILD] == service.Allowed(
        frozenset({store.CHANGE_TOKEN}), agent=True, file=True, unfile=True, public=True
    )
    assert service.GRANTS[COLLECT] == service.Allowed(frozenset({store.CHANGE_TOKEN}), every_host=True)
    holder = service.Holder({os.getuid(): Role.JOB}, tmp_path, group=lambda pid: "", kinds=service.GRANTS)
    holder.store = store.Store.create(tmp_path, {})
    _kept(holder, {f"{store.CHANGE_TOKEN}@{host}": HOST_UUID for host in HOSTS})
    jobs = {BUILD: ("job-1", {images.HOST: "lab"}), COLLECT: ("job-2", {})}
    tokens: dict[str, list[object]] = {}
    for kind, (job, given) in jobs.items():
        asked = images.grant(kind, given)
        assert asked == (kind, "lab" if kind == BUILD else images.CONTROLLER)
        opened = await _ok(holder, SERVICE, "grant.open", job_id=job, kind=kind, target=asked[1], unit=_unit(job))
        peer = service.Peer(103, Role.JOB, _group(job))
        await _ok(holder, peer, "grant.redeem", grant=opened["grant"])
        replies = [await _call(holder, peer, "secret.get", name=f"{store.CHANGE_TOKEN}@{host}") for host in HOSTS]
        tokens[kind] = ["given" if "result" in reply else _code(reply) for reply in replies]
    assert tokens == {BUILD: ["given", "grant.refused"], COLLECT: ["given", "given"]}
    asked = bytes([relay.IDENTITIES])
    assert {kind: relay.Relay(holder).refusal(_unit(job), asked)[0] for kind, (job, _) in jobs.items()} == {
        BUILD: None,
        COLLECT: "grant",
    }
    for kind in (BUILD, COLLECT):
        worked = main.WORK[kind]
        assert isinstance(worked, images.Build if kind == BUILD else images.Collect)
        assert isinstance(getattr(worked.hosts, "__self__", None), opening.Fleet)
    refused = ((BUILD, {}), (BUILD, {images.HOST: "lab", "vm": "x"}), (BUILD, {images.HOST: ""}), (COLLECT, {"x": 1}))
    for kind, given in refused:
        with pytest.raises(images.Failed, match="takes the host it builds on|takes no arguments"):
            await main.WORK[kind](Ctx(kind, given))  # type: ignore[arg-type]
    assert images.grant(names.READ_STATUS, {}) is None and images.grant(BUILD, {images.HOST: "-"}) is None
    [row] = [row for row in secrets.ROWS if row.name == store.CHANGE_TOKEN]
    assert row.scope == "host" and set(names.JOB_KINDS) >= {BUILD, COLLECT}


@pytest.mark.anyio
async def test_each_host_s_newest_build_says_whose_template_waits_for_a_computer_while_the_host_has_a_row(
    tmp_path: Path,
) -> None:
    """Each host's newest build job that ended says whether its template waits for a computer: each such event an
    item of the list with its command, an older build's of that host and any other event none, a build of another
    host's older still read. A host gone from the fleet, its row deleted, takes its build's repair and failure off the
    list."""
    events = {
        "0000000000000001": [{"kind": images.REPAIR, "machine": "lab", "text": "gone", "data": {"command": "x"}}],
        "0000000000000002": [
            {"kind": images.SAID, "machine": "lab", "text": "a line", "data": {}},
            {"kind": images.REPAIR, "machine": "lab", "text": "the template\nis missing", "data": {"command": "aw y"}},
            {"kind": images.REPAIR, "machine": None, "text": "no host", "data": {"command": "aw y"}},
            {"kind": images.REPAIR, "machine": "nuc", "text": "no command", "data": {}},
        ],
        "0000000000000003": [{"kind": images.REPAIR, "machine": "nuc", "text": "nuc's", "data": {"command": "aw z"}}],
        "0000000000000004": [{"kind": images.REPAIR, "machine": "gone", "text": "gone's", "data": {"command": "aw g"}}],
    }

    async def said(job: str) -> list[dict[str, object]]:
        return events.get(job, [])

    ended = (("0000000000000001", "lab", "succeeded", 900), ("0000000000000002", "lab", "failed", 950))
    more = (("0000000000000003", "nuc", "succeeded", 800), ("0000000000000004", "gone", "failed", 990))
    async with _service(tmp_path) as running:
        await images.put(running.scheduler, 0, HOSTS)
        for job, host, state, at in (*ended, *more):
            await running.store.write(
                lambda c, job=job, host=host, state=state, at=at: c.execute(
                    "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at, ended_at) "
                    "VALUES (?, ?, ?, ?, ?, 0, ?)",
                    (job, BUILD, state, schedule.request_id(images.build_row(host), at), f'{{"host":"{host}"}}', at),
                )
            )
        listed = await attention.Attention(running.store, Read(), running.seal, said=said).items()
        unsaid = await attention.Attention(running.store, Read(), running.seal).items()
    items = [item for item in listed if item.kind == images.REPAIR]
    assert [(item.machine, item.line["text"], item.line["command"]) for item in items] == [
        ("lab", "the template is missing", "aw y"),
        ("nuc", "nuc's", "aw z"),
    ]
    assert [(item.kind, item.machine) for item in listed if item.kind != images.REPAIR] == [
        ("jobs.failed", "0000000000000002")
    ]
    assert [item for item in unsaid if item.kind == images.REPAIR] == []


@pytest.mark.anyio
async def test_a_repair_a_computer_made_is_marked_made_until_a_newer_build_of_its_host_lists_it_again(
    tmp_path: Path,
) -> None:
    """Card L82 (review 715's M1): Attention.made marks the repair the list holds of a host made, by the build job that
    listed it (item.job, item.made_at), as the asking computer's audited act (review 719's L2), so the service offers it
    no computer again, and it reads dismissed meanwhile: the page and a deploy job's line no longer say it (review
    719's L3), forget keeping it; a newer build's item of the host is not made, and forget takes the older build's mark
    away; a host with no repair marks nothing."""
    from claude_vm.control.job import verbs

    line = {"kind": images.REPAIR, "machine": "lab", "text": "waits", "data": {"command": "aw y"}}
    events = {job: [line] for job in ("0000000000000001", "0000000000000002")}

    async def said(job: str) -> list[dict[str, object]]:
        return events.get(job, [])

    async with _service(tmp_path) as running:
        await images.put(running.scheduler, 0, HOSTS)

        async def built(job: str, at: int) -> None:
            await running.store.write(
                lambda c: c.execute(
                    "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at, ended_at) "
                    "VALUES (?, ?, 'succeeded', ?, '{\"host\":\"lab\"}', 0, ?)",
                    (job, BUILD, schedule.request_id(images.build_row("lab"), at), at),
                )
            )

        acts: list[tuple[object, ...]] = []

        async def act(*given: object) -> None:
            acts.append(given)

        async def lines() -> list[object]:
            found = await verbs.named(None, listed.items, {verbs.HOSTED: "lab", "only": "template"})  # type: ignore[arg-type]
            return list(found[verbs.REPAIRS])

        listed = attention.Attention(running.store, Read(), running.seal, clock=lambda: 7, said=said, act=act)
        computer = served.Caller(frozenset(), role=Role.BRIDGE, device="laptop1")
        await built("0000000000000001", 900)
        assert len(await lines()) == 1 and acts == []
        assert await listed.made("lab", computer) and not await listed.made("nuc", computer)
        assert acts == [(computer, names.DEPLOY, attention.MADE, "lab")]
        [item] = [item for item in await listed.items() if item.kind == images.REPAIR]
        assert (item.job, item.made_at, item.dismissed_at) == ("0000000000000001", 7, 7) and await lines() == []
        assert await listed.forget() == 0
        await built("0000000000000002", 950)
        [item] = [item for item in await listed.items() if item.kind == images.REPAIR]
        assert (item.job, item.made_at, item.dismissed_at) == ("0000000000000002", None, None) and len(
            await lines()
        ) == 1
        assert await listed.forget() == 1 and await listed.forget() == 0


def test_on_the_root_ssh_route_the_build_job_compares_by_gets_and_builds_the_golden_its_build_vm_taking_the_fleet_key(
    lab: Lab,  # noqa: F811
    monkeypatch,
) -> None:
    """The base template as its settings would build it, judged by GETs alone; then the golden of its key built from
    it in a build VM, as a deploy's last link builds it, the job's run registered on its ladder, its build VM taking the
    fleet key beside the person's; no road of the template's that reaches the host as root is taken, and a repair
    listed for that template is no longer offered; a key given under two comments taken once (review 711's L2)."""
    _recorded(lab)
    baked, run = _baked(monkeypatch, lab, files=BUILD_VM), Run()
    _no_root(monkeypatch)
    [pool] = _pve(lab.base, "GET", "pools", poolid=ENGINE_POOL)["data"]
    assert mark.parse(pool["comment"]) == mark.Mark(FLEET_ID, CONTROLLER)
    _set(lab.host, **{golden.SETTING: True})
    other = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIEw4MTogdGhlIGZsZWV0IGtleSBvZiBhIHRlc3QuLi4u"
    ctx, ended = _built(lab.host, run=run, keys=(FLEET, f"{other} a", f"{other} b"), route=SHARED)
    assert ended == images.SUCCEEDED and ctx.runs == [run.job], ctx.events
    # The build VM it filed is taken out again once the build has ended (review 623's M3).
    assert ctx.unfiled == [BUILD_VM]
    [(_, keys)] = baked
    assert keys.splitlines() == [THIS_KEY, FLEET, f"{other} a"], keys
    [made] = lab.named(PREFIX)
    assert made["template"] == 1 and not lab.named(BUILD_PREFIX)
    assert any("is made: the next VMs of its key clone it" in text for text in ctx.said()), ctx.said()
    assert ctx.said(images.REPAIR) == []
    listed = attention.Item(images.REPAIR, "lab", attention.line("todo", "waits", "aw deploy --only template"))
    assert asyncio.run(images.waiting([listed], lab.host)) is None


def test_a_build_route_settle_made_a_filing_is_wrapped_once_and_the_build_vm_it_filed_taken_out(
    lab: Lab,  # noqa: F811
    monkeypatch,
) -> None:
    """Review 683's L3: a build's route that routes.settle already made a Filing (Host.held) is the one the build is
    made on, never wrapped in another whose filed stays empty, and the build VM it filed is taken out once the build
    has ended."""
    from claude_vm.engine import routes

    _recorded(lab)
    _baked(monkeypatch, lab)
    bake, given = golden.bake, []

    async def taken(ctx, host, route, machine, key):
        given.append(route)
        route.filed.append(BUILD_VM)
        await bake(ctx, host, route, machine, key)

    async def never(*_given: object) -> bool:
        raise AssertionError("the build stood in files nothing itself")

    monkeypatch.setattr(golden, "bake", taken)
    _no_root(monkeypatch)
    _set(lab.host, **{golden.SETTING: True})
    filing = routes.Filing(SHARED, never, never)
    ctx, ended = _built(lab.host, keys=(FLEET,), route=filing)
    assert ended == images.SUCCEEDED, ctx.events
    assert given == [filing] and given[0] is filing and ctx.unfiled == [BUILD_VM]


def test_a_template_the_job_may_not_build_waits_for_a_computer_said_whole_within_status_s_limit(
    lab: Lab,  # noqa: F811
    monkeypatch,
) -> None:
    """Missing on the root SSH route, on a host whose name is as long as a name may be: REPAIR, its item's sentence
    whole at status's 120 characters and saying that the controller holds no root there, its command `aw deploy
    --only template`, the long sentence among the job's lines; nothing but GETs sent, no golden built, the job not
    failed. It waits while compare finds it missing or cannot read it, and for another host never."""
    baked = _baked(monkeypatch, lab)
    _no_root(monkeypatch)
    _set(lab.host, **{golden.SETTING: True}, proxmox_template_vmid=FREE)
    lab.host.name = LONG
    ctx, ended = _built(lab.host)
    assert ended == images.SUCCEEDED, ctx.events
    [repair] = [event for event in ctx.events if event["kind"] == images.REPAIR]
    assert repair["machine"] == LONG and repair["data"] == {"command": "aw deploy --only template"}, repair
    [item] = attention.repairs(ctx.events)
    why = f"The base template on {LONG} waits for a computer: the controller holds no root there."
    assert item.line["text"] == repair["text"] == why, item
    assert len(images.UNGRANTED.format(host=LONG)) <= attention.FIELD_LIMIT
    assert any("not on the host" in text and f"no root on {LONG}" in text for text in ctx.said()), ctx.said()
    assert lab.writes() == [] and baked == [] and not lab.named(PREFIX)
    assert asyncio.run(images.waiting([item], lab.host)) == item
    assert asyncio.run(images.waiting([item], SimpleNamespace(**{**vars(lab.host), "name": "nuc"}))) is None
    # Card L59b, Q8: a deploy job never offers it; it says it as the template's line with its command, at any kind.
    assert _said_at_a_job([item], lab.host) == [("report", why), ("next", "aw deploy --only template")]
    assert _said_at_a_job([], lab.host) == []
    with monkeypatch.context() as patched:
        patched.setattr(template, "compare", _unread)
        assert asyncio.run(images.waiting([item], lab.host)) == item
        assert _said_at_a_job([item], lab.host) == [("report", why), ("next", "aw deploy --only template")]


def _said_at_a_job(items: list[attention.Item], host: object) -> list[tuple[str, str]]:
    """What images.said says on a deploy job's run of host, each event's kind and text."""
    said: list[tuple[str, str]] = []
    run = SimpleNamespace(emit=lambda kind, machine, text, **data: said.append((kind, text)))
    asyncio.run(images.said(run, items, host))
    return said


def test_a_template_refused_unread_or_without_its_drive_a_golden_that_fails_and_an_error_fail_the_job_on_either_route(
    lab: Lab,  # noqa: F811
    monkeypatch,
) -> None:
    """Judged first on either route by engine/template.py's judged, as foreseen judges: a VM at the template's ID that
    is none of this fleet's is refused, and a read that failed is said; neither is a repair, and on the seed route
    nothing is asked to build. A repair listed for the refused one is not offered: why is given in its place, since
    the item's command would be refused too. A golden whose bake fails fails the job, its line a sentence of its own.
    An error on the seed route's host, not answering mid-build, is that host's line. A template judged usable with no
    cloud-init drive is said as deploy says it, and no golden is built from it."""
    _recorded(lab)
    _no_root(monkeypatch)

    def failed(ctx: Ctx, ended: str, said: str) -> None:
        assert ended == images.FAILED and ctx.said(images.REPAIR) == [], ctx.events
        assert any(said in text for text in ctx.said()), ctx.said()

    listed = attention.Item(images.REPAIR, "lab", attention.line("todo", "waits", "aw deploy --only template"))
    for route in ("ssh", "api"):
        _set(lab.host, proxmox_template_vmid=9010, proxmox_template_route=route)
        ctx, ended = _built(lab.host)
        failed(ctx, ended, "the base template on lab is refused.")
        why = asyncio.run(images.waiting([listed], lab.host))
        assert isinstance(why, str) and "holds a VM, not the finished template" in why and why in ctx.said(), ctx.said()
        assert _said_at_a_job([listed], lab.host) == [("report", why), ("next", "")]
        with monkeypatch.context() as patched:
            patched.setattr(template, "compare", _unread)
            failed(*_built(lab.host), "could not be read: the host did not answer")
    assert lab.writes() == []
    _set(lab.host, proxmox_template_vmid=9000, proxmox_template_route="ssh", **{golden.SETTING: True})
    with monkeypatch.context() as patched:
        baked = _baked(patched, lab, fails=True, files=BUILD_VM)
        ctx, ended = _built(lab.host, route=SHARED)
    failed(ctx, ended, "could not be built: the probe's bake failed.")
    assert ctx.unfiled == [BUILD_VM]
    assert len(baked) == 1 and all(not text.startswith("new VMs") and "cloned" not in text for text in ctx.said())
    _set(lab.host, proxmox_template_vmid=FREE, proxmox_template_route="api")
    with monkeypatch.context() as patched:
        patched.setattr(template, "ensure", lambda *given, **named: _unread())
        failed(*_built(lab.host), "No golden template is built: the host did not answer.")
    _set(lab.host, proxmox_template_vmid=9000, proxmox_template_route="ssh")
    _pve(lab.base, "PUT", "nodes/pve/qemu/9000/config", delete="ide2")
    baked = _baked(monkeypatch, lab)
    failed(*_built(lab.host), "has no cloud-init drive, which a VM's user and keys reach it by")
    assert baked == []


def test_the_build_job_and_deploy_judge_the_template_by_one_function(lab: Lab, monkeypatch) -> None:  # noqa: F811
    """engine/template.py's judged is the one judgement by GETs: what it refuses, the build job and deploy's foreseen
    both refuse, in its words, and waiting gives as why, never a copy of it beside them (review 501, G)."""

    def judged(host: object, settings: object) -> None:
        raise template.Refused("The probe judged the template refused.")

    monkeypatch.setattr(template, "judged", judged)
    failed = _built(lab.host)
    assert failed[1] == images.FAILED and "The probe judged the template refused." in failed[0].said(), failed
    settings = {name: value.value for name, value in lab.host.values.items()}
    with pytest.raises(template.Refused, match="The probe judged"):
        asyncio.run(template.foreseen(Run(), lab.host, settings, terminal=False))  # type: ignore[arg-type]
    listed = attention.Item(images.REPAIR, "lab", attention.line("todo", "waits", "aw deploy --only template"))
    assert asyncio.run(images.waiting([listed], lab.host)) == "The probe judged the template refused."


def test_a_build_works_its_own_host_alone_and_fails_where_its_hook_opens_another() -> None:
    """A build holds its own host's template alone, so a host its hook opens that is not its argument fails the job,
    said, before anything is done on any host: another alone (review 501's probe P2), or another beside its own."""
    own, nuc = SimpleNamespace(name="lab"), SimpleNamespace(name="nuc")
    for opened in ((nuc,), (own, nuc)):
        ctx = Ctx(BUILD, {images.HOST: "lab"})
        with pytest.raises(images.Failed, match="name nuc besides"):
            asyncio.run(images.Build(_opened(*opened))(ctx))  # type: ignore[arg-type]
        said = "Nothing is done on nuc: this job builds on lab alone, whose template it holds."
        assert ctx.runs == [] and ctx.events == [{"kind": images.SAID, "machine": "nuc", "text": said, "data": {}}]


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
    why = "The base template on lab waits for a computer: the seed route lacks its grant or storage."
    assert repair["data"] == {"command": "aw init"} and repair["text"] == why, repair
    [said] = [text for text in ctx.said() if "lacks the seed route's grant" in text]
    assert api.writes() == [] and FREE not in api.guests()
    assert all(f"{name} on " in said for _, held in privileges.SEED_ROUTE for name in held), said


def test_an_image_job_changes_nothing_on_a_pool_whose_mark_is_not_its_control_vm_s_and_runs_on_one_that_is(
    lab: Lab,  # noqa: F811
    monkeypatch,
) -> None:
    """Card L79: before anything on its host, a build and a collection judge the pool's mark as requested judges a
    changing run's at a controller (mark.at_control, by the own ID the service hands, never the record's): another
    control VM's mark, a mark of none, none at all, another fleet's, and the hand-over's mark where the job's own ID is
    another's each fail the job in the mark's words, the template neither read nor built (review 702's L1), no write to
    the host; the hand-over's mark of its own ID lets the collection delete what it would have."""
    _recorded(lab)
    _no_root(monkeypatch)
    baked = _baked(monkeypatch, lab, files=BUILD_VM)
    _set(lab.host, **{golden.SETTING: True})
    old = {"kind": "golden", "uuid": "{uuid}", "job": JOB, "key": "e" * 64, "built": OLD, "build": "1"}
    lab.plant(9300, PREFIX + "e" * 12, old, template=True)
    refused = (
        (mark.Mark(FLEET_ID, OTHER).line, CONTROLLER, "which holds the pool: change the fleet at that control VM"),
        (mark.Mark(FLEET_ID, mark.NONE).line, CONTROLLER, "names no control VM: the hand-over to it"),
        ("", CONTROLLER, "the pool's comment carries no mark of a fleet"),
        (mark.Mark(OTHER, CONTROLLER).line, CONTROLLER, f"the pool's mark names another fleet, {OTHER}"),
        (mark.Mark(FLEET_ID, CONTROLLER).line, OTHER, f"this fleet has a control VM ({CONTROLLER}): change it there"),
    )

    def read(*given: object, **named: object) -> None:
        raise AssertionError("the template was read or built before the mark was judged")

    for comment, own, words in refused:
        _pve(lab.base, "PUT", "pools", poolid=ENGINE_POOL, comment=comment)
        lab.host.home = _home(own)
        with monkeypatch.context() as unread:
            unread.setattr(template, "judged", read)
            unread.setattr(template, "ensure", read)
            build, ended = _built(lab.host, route=SHARED)
            collect = Ctx(COLLECT)
            swept = asyncio.run(images.Collect(_opened(lab.host))(collect))  # type: ignore[arg-type]
        assert (ended, swept) == (images.FAILED, images.FAILED), (words, build.events, collect.events)
        for ctx, unworked in ((build, images.UNBUILT), (collect, images.UNTENDED)):
            [said] = ctx.said()
            assert said.startswith(unworked.format(why="")) and words in said, (words, said)
        assert lab.writes() == [] and baked == [] and 9300 in lab.vms(), words
    mark_pool(lab.base, FLEET_ID, controller=CONTROLLER)
    lab.host.home = _home(CONTROLLER)
    assert asyncio.run(images.Collect(_opened(lab.host))(Ctx(COLLECT))) == images.SUCCEEDED  # type: ignore[arg-type]
    assert 9300 not in lab.vms() and lab.writes() != []


def test_a_pool_read_says_a_mark_naming_no_control_vm_yet_succeeds_where_one_names_this_and_fails_for_another(
    lab: Lab,  # noqa: F811
) -> None:
    """L43's fourth round (L19c, L66): the pool read (images.Pools) of a mark of this fleet naming no control VM, the
    record naming this one, succeeds, the wait said and told (UNNAMED); of one naming this controller, untold; of one
    naming another control VM, or a pool that cannot be read, fails, said. It writes nothing."""
    read = names.READ_POOLS
    ended = []
    for controller in (mark.NONE, CONTROLLER, OTHER):
        mark_pool(lab.base, FLEET_ID, controller=controller)
        ctx = Ctx(read)
        found = asyncio.run(images.Pools(_opened(lab.host))(ctx))  # type: ignore[arg-type]
        ended.append((found, ctx.said(images.UNNAMED), ctx.said()))
    _pve(lab.base, "PUT", "fake/refuse", suffix="pools", methods="GET")
    ctx = Ctx(read)
    found = asyncio.run(images.Pools(_opened(lab.host))(ctx))  # type: ignore[arg-type]
    ended.append((found, [], [text[:30] for text in ctx.said()]))
    assert ended[:2] == [
        (images.SUCCEEDED, [images.WAITS.format(host="lab")], []),
        (images.SUCCEEDED, [], []),
    ], ended
    (failed, untold, [said]), last = ended[2], ended[3]
    assert failed == images.FAILED and untold == [] and said.startswith(images.UNREAD_POOL.format(why="")), said
    assert OTHER in said and last == (images.FAILED, [], [images.UNREAD_POOL.format(why="")[:30]]), last
    assert lab.writes() == []
    with pytest.raises(images.Failed, match="takes no arguments"):
        asyncio.run(images.Pools(_opened(lab.host))(Ctx(read, {"host": "lab"})))  # type: ignore[arg-type]


def test_the_collection_job_deletes_the_goldens_past_their_age_and_the_build_vms_left(
    lab: Lab,  # noqa: F811
    monkeypatch,
) -> None:
    """A golden past its age and a build VM another run left are deleted by their records alone; a fresh golden, the
    base and a VM of the person's are left; each line said. An error on one host is that host's line, and the next
    host is still collected, the job failing at its end; a pool that cannot be read is said, and fails the job."""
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
    lab.plant(9303, PREFIX + "d" * 12, {**old, "key": "d" * 64}, template=True)
    nuc = copy.copy(lab.host)
    nuc.name = "nuc"
    left = golden.leftovers

    def leftovers(host: SimpleNamespace, *given: object) -> object:
        return _unread() if host.name == "lab" else left(host, *given)

    with monkeypatch.context() as patched:
        patched.setattr(golden, "leftovers", leftovers)
        ctx = Ctx(COLLECT)
        assert asyncio.run(images.Collect(_opened(lab.host, nuc))(ctx)) == images.FAILED  # type: ignore[arg-type]
    lines = [(event["machine"], event["text"]) for event in ctx.events]
    assert lines[0] == ("lab", "The images could not be looked after: the host did not answer."), lines
    assert any(machine == "nuc" and "past its age, is deleted" in text for machine, text in lines[1:]), lines
    assert 9303 not in lab.vms()
    _pve(lab.base, "PUT", "fake/refuse", suffix="pools", methods="GET")
    ctx = Ctx(COLLECT)
    assert asyncio.run(images.Collect(_opened(lab.host))(ctx)) == images.FAILED  # type: ignore[arg-type]
    assert ctx.said()[-1].startswith("The images could not be looked after"), ctx.said()
