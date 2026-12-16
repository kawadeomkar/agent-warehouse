"""deploy asked of a controller (card L21a): its kind of job, lib/claude_vm/control/job/verbs.py, the base's own reading
and walk of engine/deploy.py on the host its job opens for the run; and its drawing at the client,
lib/claude_vm/control/client/remote.py's Drawer, by runs/live.py's view (docs/architecture/engine/11-control.md §16.11).

In this process, against the base's own stand-ins of a deploy's links (tests/unit/test_aw_deploy.py's Links): a deploy
run as the job's work and drawn by the client says on standard output and error, and exits with, what the same run says
at a computer, whose view hears the run's own events: a whole deploy, one whose configure failed, and the refusals
before the run. A stop asked of the job is the run's cancel. Under the GitHub App's opt-in, a first list's --repos for a
VM the fleet holds by the time the job runs is refused, unless the approval that admitted the job named it; the
approval's machines are the job's from its inputs. The service names the host at the ask, the one --host names or the
fleet's one, and refuses where it cannot; the grant is that host's, every vault value and the fleet key's signatures,
nothing else of the key holder's. A lock held by an image build on the host's base template is said as such at the
client. A run's declaration goes to the client and back whole, and one that is not one is drawn as lines.
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import json
import os
import sys
import threading
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_aw_deploy import SETTINGS, Links, _ended
from test_aw_deploy import Run as LinksRun
from test_control_client import JOB, Fake, _asked
from test_control_keys import AUDIT, HOST_UUID, _call, _code, _ok, _redeemed, _unsealed

from claude_vm.control import names
from claude_vm.control.client import remote, transport
from claude_vm.control.job import drawn, images, verbs
from claude_vm.control.job import main as job_main
from claude_vm.control.keys import service, store
from claude_vm.control.service import api, jobs
from claude_vm.engine import configure, deploy, golden
from claude_vm.fleet import secrets
from claude_vm.runs import job as runs
from claude_vm.runs import live
from claude_vm.schema.words import EXITS

HOST = "pve"
ID = "2026121612000001"
PASSWORD = "a-password-for-the-vms"
NAMED = {**SETTINGS, "vm_default_name": "dev", golden.SETTING: False, "github_username": "someone"}


class Run(LinksRun):
    """The engine's run a deploy works under, as tests/unit/test_aw_deploy.py's, each event handed its listeners as
    runs/job.py hands it, at time 0, and read as a job's record is by a view."""

    def __init__(self, folder: str) -> None:
        super().__init__()
        self.folder, self.id = folder, folder.strip("/")

    def read(self) -> dict[str, object]:
        return {"started": 0.0}

    def emit(self, kind: str, machine: str | None, text: str, **data: object) -> None:
        self.events.append((kind, machine, text, data))
        for listener in self.listeners:
            listener(runs.Event(0.0, kind, machine, text, dict(data)))


class Host(SimpleNamespace):
    """A host as a run opens it: its name, flag, settings and secrets; closed once the run is done with it."""

    closed = False

    def __enter__(self) -> Host:
        return self

    def __exit__(self, *raised: object) -> None:
        self.closed = True


def _host(**settings: object) -> Host:
    values = {name: SimpleNamespace(value=value) for name, value in {**NAMED, **settings}.items()}
    return Host(name=HOST, host_flag="", values=values, secrets={})


class Ctx:
    """A job's Context as a kind's work reads it, stood in: its method, arguments, approval's machines, stop, the runs
    it registers and its events, numbered as the job's event file numbers them, at time 0."""

    def __init__(self, arguments: Mapping[str, object], approved: tuple[str, ...] = ()) -> None:
        self.method, self.id = names.DEPLOY, ID
        self.arguments = {**arguments, verbs.HOSTED: HOST}
        self.approved = approved
        self.stopping = asyncio.Event()
        self.runs: list[object] = []
        self.events: list[dict[str, object]] = []

    def emit(self, kind: str, machine: str | None = None, text: str = "", **data: object) -> int:
        seq = len(self.events) + 1
        self.events.append({"seq": seq, "time": 0.0, "kind": kind, "machine": machine, "text": text, "data": data})
        return seq

    def register(self, run: object) -> None:
        self.runs.append(run)


def _opening(host: Host, run: Run) -> verbs.Open:
    async def opened(ctx: object, name: str, words: object) -> images.Opened:
        assert name == HOST
        return images.Opened(host, run, None)

    return opened


async def _on(ctx: object) -> bool:
    return True


def _at_the_controller(values: Mapping[str, object], host: Host, case: str, **kind: object) -> tuple[int, str, str]:
    """values asked as a deploy job, its events drawn by the client: the exit, standard output and error."""
    ctx = Ctx(values, **kind)  # type: ignore[arg-type]
    asyncio.run(verbs.Deploy(_opening(host, Run(f"/{case}-job")))(ctx))  # type: ignore[arg-type]
    out, err = io.StringIO(), io.StringIO()
    drawer = remote.Drawer(out, err, clock=lambda: 0.0)
    drawer.named = f"{case}-controller"
    for event in ctx.events:
        drawer.draw(event)
    drawer.close()
    assert drawer.exit is not None
    return drawer.exit, out.getvalue(), err.getvalue()


def _at_a_computer(values: Mapping[str, object], host: Host, case: str) -> tuple[int, str, str]:
    """values run as deploy runs them at a computer, its view hearing the run's events, ended as runs/attached.py ends
    a run: the exit, standard output and error."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        status = _computer(values, host, Run(f"/{case}-computer"), out)
    return status, out.getvalue(), err.getvalue()


def _computer(values: Mapping[str, object], host: Host, run: Run, out: io.StringIO) -> int:
    refused = deploy.refusal(values)
    if refused is not None:
        print(refused, file=sys.stderr)
        return EXITS["refused"]
    read = deploy.parsed(values, values.get("set") or ())  # type: ignore[arg-type]
    try:
        asked = deploy.asked_of(
            values, read, host.values, os.environ, listing=lambda chosen: (), many=False, host_name=""
        )
    except deploy.Unread as unread:
        print(unread.sentence, file=sys.stderr)
        return EXITS["refused"]
    title = deploy.title_of(values, HOST, False)
    view = live.Live(run, deploy.drawn(asked, host.values), out, title=title, check=asked.check, clock=lambda: 0.0)  # type: ignore[arg-type]
    status = asyncio.run(deploy.walk(run, host, asked))  # type: ignore[arg-type]
    outcome = "succeeded" if status == 0 else "failed"
    run.emit("end", None, "done" if status == 0 else f"exit {status}", outcome=outcome, exit=status)
    assert view.ended
    return status


CASES = {
    "two-vms": ({"names": ["alpha", "beta"]}, {}, {}, 0),
    "configure-failed": ({"names": ["alpha"]}, {"alpha": _ended("alpha", "failed")}, {}, EXITS["failed"]),
    "only-configure": ({"names": ["alpha"], "only": "configure", "tags": "claude_code"}, {}, {}, 0),
    "unnamed-repos": ({"names": ["alpha"], "repos": "app"}, {}, {"github_username": ""}, EXITS["refused"]),
    "remove-key-outside-configure": ({"names": ["alpha"], "remove_key": "SHA256:x"}, {}, {}, EXITS["refused"]),
}


@pytest.mark.parametrize("case", list(CASES))
def test_a_deploy_job_drawn_at_its_client_says_and_exits_what_it_would_at_a_computer(monkeypatch, case) -> None:
    values, configures, settings, status = CASES[case]
    Links(monkeypatch, configures=configures)
    there = _at_the_controller(values, _host(**settings), case)
    here = _at_a_computer(values, _host(**settings), case)
    assert there == here
    assert here[0] == status and (here[1] if status != EXITS["refused"] else here[2]), here


def test_the_job_closes_its_host_registers_its_run_and_declares_it_first(monkeypatch) -> None:
    Links(monkeypatch)
    host, run = _host(), Run("/declared-job")
    ctx = Ctx({"names": ["alpha"]})
    assert asyncio.run(verbs.Deploy(_opening(host, run))(ctx)) == "succeeded"  # type: ignore[arg-type]
    kinds = [event["kind"] for event in ctx.events]
    assert kinds[0] == drawn.DECLARED and kinds[-1] == "end" and ctx.events[-1]["data"]["exit"] == 0
    assert host.closed and ctx.runs == [run]
    drawing = drawn.read(ctx.events[0]["data"])  # type: ignore[arg-type]
    assert drawing is not None and drawing.title == "aw deploy alpha"


def test_a_stop_asked_of_the_job_is_the_run_s_cancel(monkeypatch) -> None:
    async def walked(run: Run, host: object, asked: object) -> int:
        while not run.cancelled.is_set():
            await asyncio.sleep(0.01)
        return EXITS["cancelled"]

    monkeypatch.setattr(deploy, "walk", walked)

    async def stopped() -> tuple[str, Ctx]:
        ctx = Ctx({"names": ["alpha"]})
        task = asyncio.create_task(verbs.Deploy(_opening(_host(), Run("/stop-job")))(ctx))  # type: ignore[arg-type]
        await asyncio.sleep(0.02)
        ctx.stopping.set()
        return await asyncio.wait_for(task, 5), ctx

    outcome, ctx = asyncio.run(stopped())
    assert outcome == "cancelled" and ctx.events[-1]["data"] == {"outcome": "cancelled", "exit": EXITS["cancelled"]}


def test_with_no_reach_a_deploy_job_runs_on_no_host() -> None:
    ctx = Ctx({"names": ["alpha"]})
    with pytest.raises(verbs.Failed, match="no host is opened for a run from a job yet"):
        asyncio.run(job_main.WORK[names.DEPLOY](ctx))  # type: ignore[arg-type]
    assert [event["kind"] for event in ctx.events] == []


HELD = verbs.HELD.format(name="alpha")


@pytest.mark.parametrize(
    ("opted", "approved", "status"),
    [(True, (), EXITS["refused"]), (True, ("alpha",), 0), (False, (), 0)],
)
def test_under_the_opt_in_a_first_list_for_a_vm_held_by_now_is_refused_unless_the_approval_named_it(
    monkeypatch, opted, approved, status
) -> None:
    from claude_vm.engine import fleet

    Links(monkeypatch)
    links = fleet.requested

    def requested(*given: object, **reading: object) -> object:
        if reading == {"change": False, "addresses": False}:
            return SimpleNamespace(names=("Alpha", "other"))
        return links(*given, **reading)

    monkeypatch.setattr(fleet, "requested", requested)

    async def opt(ctx: object) -> bool:
        return opted

    ctx = Ctx({"names": ["alpha"], "repos": "app"}, approved=approved)
    asyncio.run(verbs.Deploy(_opening(_host(), Run("/held-job")), opt)(ctx))  # type: ignore[arg-type]
    said = [event["text"] for event in ctx.events if event["kind"] == drawn.SAID]
    assert ctx.events[-1]["data"]["exit"] == status
    assert (HELD in said) == (status != 0)


def test_the_job_s_approved_machines_are_the_names_its_inputs_carry(tmp_path: Path) -> None:
    folder = tmp_path / "job"
    folder.mkdir()
    inputs = {"method": names.DEPLOY, "arguments": {}, "machines": [{"name": "alpha", "identity": "i", "vmid": 101}]}
    (folder / jobs.INPUTS).write_text(json.dumps(inputs))
    handle = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    held = job_main.Job(None, "unit", invocation="0" * 32, runtime=tmp_path, account=os.getuid() + 1)  # type: ignore[arg-type]
    try:
        held._named({"id": ID}, [handle])
        assert job_main.Context(held).approved == ("alpha",)
    finally:
        os.close(handle)


# ------------------------------------------------------------------ the service ----


class Made:
    """jobs.Jobs's making of an operation, stood in: its handler answers what it was given."""

    def operation(self, method: str, verb: str, plan: jobs.Plan, own: Mapping[str, api.Own]) -> api.Operation:
        async def echo(given: Mapping[str, object], caller: api.Caller) -> object:
            return dict(given)

        self.plan = plan
        return api.Operation(method, verb, echo, own={**own, jobs.REQUEST_ID: api.Own("value")})


@pytest.mark.parametrize(
    ("hosts", "given", "answer"),
    [
        (None, {}, verbs.UNOPENED),
        ([], {}, verbs.UNOPENED),
        (["lab"], {}, "lab"),
        (["lab", "nuc"], {}, verbs.UNHOSTED),
        (["lab", "nuc"], {"host": "nuc"}, "nuc"),
        (["lab"], {"host": "nuc"}, verbs.UNKNOWN),
        (["lab"], {verbs.HOSTED: "nuc"}, "lab"),
    ],
)
def test_the_service_names_the_host_at_the_ask_and_refuses_where_it_cannot(hosts, given, answer) -> None:
    async def listed() -> list[str] | None:
        return hosts

    served = api.Api("3.1.0", (verbs.operation(Made(), listed),))  # type: ignore[arg-type]
    caller = api.Caller(frozenset({names.DEPLOY}))
    reply = asyncio.run(served.dispatch(api.Request(names.DEPLOY, {"names": ["alpha"], **given}), caller))
    if answer in verbs.REFUSALS:
        assert reply["error"]["data"] == {"code": answer}  # type: ignore[index]
    else:
        assert reply["result"][verbs.HOSTED] == answer  # type: ignore[index]


def test_a_deploy_holds_its_host_s_template_and_each_vm_it_names_and_is_granted_for_that_host() -> None:
    plan = verbs.plan()
    template = images.TEMPLATE.format(host="lab")
    shared, exclusive = jobs.Mode.SHARED, jobs.Mode.EXCLUSIVE
    rows = [
        (
            {verbs.HOSTED: "lab", "names": ["Alpha", "b_c"]},
            {template: shared, "vm:lab/alpha": exclusive, "vm:lab/b-c": exclusive},
        ),
        ({verbs.HOSTED: "lab", "only": "template"}, {template: exclusive}),
        ({verbs.HOSTED: "lab"}, {template: shared}),
        ({"names": ["alpha"]}, {}),
    ]
    assert [dict(plan.locks(given)) for given, _ in rows] == [locks for _, locks in rows]
    assert list(plan.stages({"only": "configure", "names": ["a"]})) == [configure.STAGE]
    assert list(plan.stages({})) == list(deploy.LINKS[None])
    assert verbs.grant(names.DEPLOY, {verbs.HOSTED: "nuc"}) == (names.DEPLOY, "nuc")
    assert [verbs.grant(names.DEPLOY, {}), verbs.grant(names.DEPLOY, {verbs.HOSTED: "-"})] == [None, None]
    assert verbs.grant(names.BUILD_IMAGES, {verbs.HOSTED: "lab"}) is None


@pytest.mark.anyio
async def test_a_deploy_s_grant_gives_its_host_s_token_and_the_vault_s_values_and_refuses_each_other_by_name(
    tmp_path: Path,
) -> None:
    allowed = service.GRANTS[names.DEPLOY]
    assert allowed == service.Allowed(frozenset(row.name for row in secrets.ROWS), agent=True)
    holder = _unsealed(tmp_path / "keys")
    from test_control_keys import SERVICE

    for name, value in (("token@lab", HOST_UUID), ("token@nuc", HOST_UUID), ("vm_password", PASSWORD)):
        await _ok(holder, SERVICE, "secret.put", name=name, value=value)
    await _ok(holder, SERVICE, "secret.put", name="audit_token@lab", value=AUDIT)
    peer = await _redeemed(holder, "job-1", names.DEPLOY)
    assert await _ok(holder, peer, "secret.get", name="token@lab") == {"value": HOST_UUID, "version": 1}
    assert await _ok(holder, peer, "secret.get", name="vm_password") == {"value": PASSWORD, "version": 1}
    refused = [
        ("secret.get", {"name": "token@nuc"}),
        ("secret.get", {"name": "audit_token@lab"}),
        ("secret.get", {"name": store.FLEET_KEY}),
        ("secret.get", {"name": store.GITHUB_LOGIN}),
        ("secret.put", {"name": "vm_password", "value": PASSWORD}),
        ("sign.jwt", {"name": store.GITHUB_APP_KEY, "issuer": "1"}),
        ("store.export", {}),
    ]
    for method, params in refused:
        assert _code(await _call(holder, peer, method, **params)) == "grant.refused", (method, params)


def test_a_lock_an_image_build_holds_on_the_template_is_said_as_that_build_s_at_the_client(tmp_path: Path) -> None:
    message = "a lock the request takes is held by another run"
    for resource, said in (
        ("template:lab", f"job {JOB}, the golden image's build on lab, holds that host's base template"),
        ("vm:lab/a", f"{message} (job {JOB} holds it)"),
    ):
        held = transport.Answered("lock.held", message, {"holder": JOB, "resource": resource})
        got, _, err, _ = _asked(tmp_path, "deploy", {"names": ["a"]}, Fake([], answers={"deploy": held}))
        assert got == EXITS["refused"] and err.startswith("error: the controller refused aw deploy") and said in err


def test_a_run_s_declaration_goes_to_the_client_whole_and_one_that_is_not_one_is_drawn_as_lines() -> None:
    plan = configure.Plan()
    for declared in (deploy.declared(None, True, plan), deploy.declared(configure.STAGE, False, plan, check=True)):
        drawing = drawn.Drawing(declared, "aw deploy alpha", "lab", True)
        assert drawn.read(drawn.data(drawing)) == drawing
    whole = drawn.data(drawn.Drawing(deploy.declared(None, True, plan), "aw deploy"))
    unsaid = {"key": "a", "label": "A", "steps": []}
    broken = [{**whole, "stages": []}, {**whole, "stages": [unsaid]}, {**whole, "check": "yes"}, {}]
    assert [drawn.read(given) for given in broken] == [None] * len(broken)
    out, err = io.StringIO(), io.StringIO()
    drawer = remote.Drawer(out, err)
    for event in (
        {"kind": drawn.DECLARED, "data": broken[0], "text": ""},
        {"kind": "job.started", "data": {}, "text": ""},
        {"kind": "step", "machine": "alpha", "data": {}, "text": "one"},
        {"kind": drawn.SAID, "data": {"stream": "stderr"}, "text": "error: said"},
    ):
        drawer.draw(event)
    assert (out.getvalue(), err.getvalue(), drawer.exit) == ("step alpha: one\n", "error: said\n", None)


@pytest.fixture(autouse=True)
def _no_threads_left() -> object:
    before = threading.active_count()
    yield
    assert threading.active_count() <= before
