"""destroy asked of a controller (card L21c): its kind of job, lib/claude_vm/control/job/verbs.py's Destroy, the base's
own reading and deletion of engine/destroy.py on the host its job opens for the run, and its drawing at the client,
lib/claude_vm/control/client/remote.py's Drawer (docs/architecture/engine/11-control.md §16.11).

On a whole fleet against the fake Proxmox (tests/unit/test_aw_destroy.py's), a destroy run by the job runner
(control/job/main.py's Job) and drawn by the client says on standard output and error, and exits with, what
engine/destroy.py's destroy says at a computer with no terminal: a VM deleted, a VM kept unreleased, a refusal before
the run, a machine machines.yml lists beside a VM. A VM made again under its name since the approval is refused by
name, nothing deleted; a stop of the job is the run's first Ctrl-C, a VM's stop left stopped and a deletion sent waited
out past the grace. In process: each refusal the job makes before it opens anything, its --set allow-list, the identity
and VMID held under each name, the save's refusal, the service's ask, the locks, and the grant, each name it does not
give refused by name.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import io
import json
import os
import tempfile
import threading
from collections.abc import Awaitable, Callable, Iterator, Mapping
from pathlib import Path
from types import SimpleNamespace

import pytest
from fleet_fixture import Template, mark_pool
from harness import REPO, _pve, _pve_vm
from pki import proxmox_pki
from test_aw_destroy import ALPHA, GAMMA, Fake, _fleet, _join, _record, _uuid
from test_control_job import INVOCATION, UNIT, _events, _handed, _opened, _said
from test_control_job import _asked as _handshake
from test_control_keys import AUDIT, HOST_UUID, _call, _code, _kept, _ok, _redeemed, _unsealed
from test_control_verbs import Made, a_minute_on, unclocked

from claude_vm.control import names
from claude_vm.control.client import remote
from claude_vm.control.job import drawn, images, opening, verbs
from claude_vm.control.job import main as job_main
from claude_vm.control.keys import service, store
from claude_vm.control.service import api, jobs
from claude_vm.engine import aliases, destroy, fleet, routes
from claude_vm.fleet import hosts, mark, paths, record
from claude_vm.fleet import machines as listing
from claude_vm.guest import marker, runlock
from claude_vm.hosts.model import Request
from claude_vm.pve.ownership import IDENTITY
from claude_vm.runs import job as runs
from claude_vm.runs import live, rundir
from claude_vm.schema.words import EXITS

ID = "2026121612000002"
OFF = ["destroy_save_sessions=false", "destroy_release=false"]
UNREACHED = "the Proxmox host pve cannot be used as the hop to its VMs: set vm_ssh_route: direct"
KEPT = "kept, neither released nor deleted"


@pytest.fixture
def pki(tmp_path):
    return proxmox_pki(tmp_path / "pki", key_usage=True)


# Made again on each worker that needs it, joining no group: the folder of the fleet whole_fleet copies.
EACH_WORKER = {"worker_fleet"}


@pytest.fixture(scope="module")
def worker_fleet(tmp_path_factory) -> Template:
    return Template(tmp_path_factory.mktemp("worker-fleet"))


@pytest.fixture
def fake(home, tmp_path, pki, worker_fleet) -> Iterator[Fake]:
    """A whole fleet against the fake: alpha and beta running and gamma stopped, each with a record of its own, its
    pool's mark naming the control VM as the hand-over leaves it (test_control_opening.py's handed_over_at: L72)."""
    from test_control_opening import handed_over_at

    for found, _ in _fleet(home, tmp_path, pki, template=worker_fleet):
        handed_over_at(found.base)
        yield found


class Run(SimpleNamespace):
    """The engine's run a deletion works under, in this process: a real job's record and events, its stop, and a shield
    that holds nothing."""

    @contextlib.asynccontextmanager
    async def shield(self, reason: str):
        yield

    def decline(self, why: str) -> None:
        raise AssertionError(f"declined: {why}")


@contextlib.contextmanager
def _run(name: str) -> Iterator[Run]:
    where = paths.home(REPO)
    made = runs.create(
        paths.jobs_dir(where), "destroy", f"destroy at the {name}", "pve", [], {"kind": "terminal"}, True
    )
    rundir.make(made)
    try:
        yield Run(job=made, cancelled=asyncio.Event(), stopping=threading.Event(), emit=made.emit)
    finally:
        rundir.remove(made)
        runs.drop(made)


def _host_name() -> str:
    return hosts.reach(hosts.Layout(paths.home(REPO)), Request()).host.name


def _opening(run: Run, folder: Path, opened: list[str] | None = None) -> verbs.Open:
    """The reach a destroy job takes at the controller (opening.Fleet's opened), from what the service hands after the
    hand-over (test_control_opening.py's jobs, card L72), its job's home in folder, with the run's --set words; its key
    holder files a host key (FILED) for each VM of the fleet's, as the hand-over's import files the vault's."""

    async def reach(ctx: object, name: str, words: object) -> images.Opened:
        from test_control_opening import Keys, _ctx, _vault
        from test_control_opening import _handed as _service_handed

        assert isinstance(words, tuple)
        keys = Keys(names.DESTROY, name, _vault())
        asked = keys.ask

        async def ask(verb: str, given: Mapping[str, str]) -> dict[str, object]:
            if verb != "host.key":
                return await asked(verb, given)
            if not given["host"].startswith(IDENTITY):
                raise api.Refused("host.unfiled")
            return {"key": FILED}

        keys.ask = ask  # type: ignore[method-assign]
        job, _ = _ctx(folder, names.DESTROY, {verbs.HOSTED: name}, keys, _service_handed())
        found = await opening.Fleet().opened(job, name, words)
        if opened is not None:
            opened.append(name)
        return images.Opened(found.host, run, None)

    return reach


# The host key the stand-in key holder files for each VM, as the hand-over's import files the vault's (card L66).
FILED = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAABAgMEBQYHCAkKCwwNDg8QERITFBUWFxgZGhscHR4f"


def _approved(fake: Fake, vmid: int, name: str) -> dict[str, object]:
    return {"name": name, "identity": f"{IDENTITY}{_uuid(fake, vmid)}", "vmid": vmid}


async def _job(
    folder: Path,
    inputs: Mapping[str, object],
    kind: verbs.Destroy,
    stop: Callable[[], Awaitable[bool]] | None = None,
    grace: float = 10,
) -> list[dict[str, object]]:
    """kind run as the job runner runs a job of inputs, its grace grace, stopped once stop returns where it says so: the
    job's events."""
    state, runtime = folder / "jobs", folder / "run"
    (state / ID).mkdir(parents=True)
    runtime.mkdir()
    (state / ID / jobs.INPUTS).write_text(json.dumps(inputs))
    service_end, connection = _handed()
    job = job_main.Job(
        connection, UNIT, invocation=INVOCATION, runtime=runtime, account=os.getuid() + 1, work={names.DESTROY: kind},
        grace=grace, control=str(folder / "cp"), home=str(folder / "home"), environ={},
    )  # fmt: skip
    where = _opened(state / ID)
    try:
        running = asyncio.create_task(job.run())
        reader, writer, _, handed = await _handshake(service_end, where)
        job_main.close_all(handed)
        writer.write(job_main.framed({"grant": None}))
        assert await _said(reader) == {"redeemed": False}
        if stop is not None and await stop():
            writer.write(job_main.framed({"cancel": "a person"}))
            await writer.drain()
        assert await asyncio.wait_for(running, 60) == 0
        writer.close()
    finally:
        os.close(where)
    return _events(state / ID)


def _at_the_controller(values: Mapping[str, object], words: list[str], machines: list[dict[str, object]]):
    """values asked as a destroy job, approved for machines, run by the job runner, its events drawn by the client:
    the exit, standard output and error."""
    arguments = {**values, "set": words, verbs.HOSTED: _host_name()}
    inputs = {"method": names.DESTROY, "arguments": arguments, "approval": "a" * 32, "machines": machines}
    with _run("controller") as run, tempfile.TemporaryDirectory(prefix="l21c-", dir="/tmp") as folder:
        events = asyncio.run(_job(Path(folder), inputs, verbs.Destroy(_opening(run, Path(folder) / "reach"))))
    out, err = io.StringIO(), io.StringIO()
    drawer = remote.Drawer(out, err, clock=lambda: 0.0, declaring=names.DESTROY in remote.DECLARING)
    for event in events:
        drawer.draw(event)
    drawer.close()
    assert drawer.exit is not None, events
    return drawer.exit, out.getvalue(), err.getvalue()


def _at_a_computer(fake: Fake, monkeypatch: pytest.MonkeyPatch, values: Mapping[str, object], words: list[str]):
    """values run by engine/destroy.py's destroy at a computer with no terminal, before the hand-over (the pool's mark
    naming no control VM for its run), the run ended as runs/attached.py ends it: the exit, standard output and
    error."""
    from test_control_opening import handed_over_at

    from claude_vm import runs as base
    from claude_vm.runs import attached

    out, err = io.StringIO(), io.StringIO()
    held = record.read(paths.home(REPO))
    assert held is not None
    mark_pool(fake.base, held.fleet, controller=mark.NONE)
    with _run("computer") as run, monkeypatch.context() as patch:

        def ran(draft: object, body: Callable[[object], Awaitable[int]]) -> int:
            status = asyncio.run(body(run))
            why = attached.DONE if status == 0 else f"exit {status}"
            run.job.emit("end", None, why, outcome="succeeded" if status == 0 else "failed", exit=status)
            return status

        patch.setattr(fleet, "key_ready", lambda *given: None)
        patch.setattr(base, "Draft", lambda *given, **more: None)
        patch.setattr(base, "run", ran)
        patch.setattr(live, "Live", functools.partial(live.Live, clock=lambda: 0.0))
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = destroy.destroy(SimpleNamespace(set=words, verbosity=0), **values)
    handed_over_at(fake.base)
    return status, out.getvalue(), err.getvalue()


def _made_again(fake: Fake, vmid: int, name: str, running: bool) -> None:
    _pve_vm(fake.base, vmid, name, running=running, tags="agent-warehouse", ciuser="dev", onboot="1")
    _join(fake, vmid)
    _record(fake, vmid, name=name)


def _diff(there: tuple[int, str, str], here: tuple[int, str, str]) -> str:
    """Where a run at the controller and one at a computer differ, line by line."""
    import difflib

    lines = [difflib.unified_diff(here[at].splitlines(), there[at].splitlines(), lineterm="") for at in (1, 2)]
    return f"exit {there[0]} against {here[0]}\n" + "\n".join("\n".join(each) for each in lines)


async def _unreached(run: object, host: object) -> object:
    raise routes.Unusable(UNREACHED)


async def _unmarked(*given: object, **more: object) -> object:
    raise AssertionError("a destroy removed a machine's marker")


async def _unlocked(*given: object, **more: object) -> object:
    # Card L20e (§16.10): a destroy refuses every machine machines.yml lists, so it never takes a run lock.
    raise AssertionError("a destroy took a machine's run lock")


@pytest.mark.parametrize("case", ["deleted", "kept-unreleased", "confirm-differs"])
def test_a_destroy_job_drawn_at_its_client_says_and_exits_what_destroy_says_at_a_computer(
    fake: Fake, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    words = OFF if case != "kept-unreleased" else OFF[:1]
    values = {"names": ["alpha"], "confirm": "alpha" if case != "confirm-differs" else "gamma"}
    if case == "kept-unreleased":
        monkeypatch.setattr(routes, "settle", _unreached)
    monkeypatch.setattr(marker, "remove", _unmarked)
    monkeypatch.setattr(runlock, "take", _unlocked)
    here = _at_a_computer(fake, monkeypatch, values, words)
    if case == "deleted":
        assert ALPHA not in fake.listed()
        _made_again(fake, ALPHA, "alpha", running=True)
    if case == "kept-unreleased":
        a_minute_on(monkeypatch)
    there = _at_the_controller(values, words, [_approved(fake, ALPHA, "alpha")])
    assert unclocked(there) == unclocked(here), _diff(there, here)
    status = {"deleted": EXITS["done"], "kept-unreleased": EXITS["failed"], "confirm-differs": EXITS["refused"]}[case]
    assert here[0] == status, here
    said = " ".join((here[1] + here[2]).split())
    assert {
        "deleted": "alpha deleted, with its disks.",
        "kept-unreleased": f"{KEPT} - {UNREACHED}",
        "confirm-differs": "--confirm names gamma, but the VMs given are alpha",
    }[case] in said, said
    assert (ALPHA in fake.listed()) == (case != "deleted") and GAMMA in fake.listed()


def test_a_destroy_job_naming_a_listed_machine_beside_a_vm_is_refused_as_at_a_computer_and_the_vm_is_kept(
    fake: Fake, monkeypatch: pytest.MonkeyPatch
) -> None:
    (paths.fleet_dir(paths.home(REPO)) / listing.FILE).write_text("pi:\n  address: pi.example.net\n  user: pi\n")
    monkeypatch.setattr(marker, "remove", _unmarked)
    monkeypatch.setattr(runlock, "take", _unlocked)
    values = {"names": ["alpha", "pi"], "confirm": "alpha,pi"}
    here = _at_a_computer(fake, monkeypatch, values, OFF)
    pi = {"name": "pi", "identity": f"{IDENTITY}{'0' * 32}", "vmid": 1}
    there = _at_the_controller(values, OFF, [_approved(fake, ALPHA, "alpha"), pi])
    assert unclocked(there) == unclocked(here), _diff(there, here)
    assert here[0] == EXITS["refused"] and "pi is a machine machines.yml lists" in here[2], here
    assert fake.deletions() == [] and ALPHA in fake.listed()


def _stopped(fake: Fake, name: str, vmid: int, sent: Callable[[], bool], grace: float) -> list[dict[str, object]]:
    """A destroy job of name on a base run's real ladder (runs/attached.py), its tasks held running, stopped once sent
    says so; each task ended a moment after the stop: the job's events."""
    from claude_vm.runs import attached

    _pve(fake.base, "PUT", "fake/task-polls", polls=10**6)
    ending: list[asyncio.Task[None]] = []

    async def ended() -> None:
        await asyncio.sleep(0.5)
        await asyncio.to_thread(_pve, fake.base, "PUT", "fake/task-polls", polls=0)
        await asyncio.to_thread(_pve, fake.base, "PUT", "fake/task-end")

    async def stop() -> bool:
        for _ in range(1500):
            if await asyncio.to_thread(sent):
                ending.append(asyncio.create_task(ended()))
                return True
            await asyncio.sleep(0.02)
        raise AssertionError("never sent")

    where = paths.home(REPO)
    base = runs.create(paths.jobs_dir(where), "destroy", f"destroy {name}", "pve", [], {"kind": "terminal"}, True)
    inputs = {
        "method": names.DESTROY,
        "arguments": {"names": [name], "confirm": name, "set": OFF, verbs.HOSTED: _host_name()},
        "approval": "a" * 32,
        "machines": [_approved(fake, vmid, name)],
    }
    try:
        ladder = attached._Ladder(base)
        try:
            with tempfile.TemporaryDirectory(prefix="l21c-", dir="/tmp") as folder:
                kind = verbs.Destroy(_opening(ladder.ctx, Path(folder) / "reach"))  # type: ignore[arg-type]
                return asyncio.run(_job(Path(folder), inputs, kind, stop, grace))
        finally:
            ladder.loop.close()
            rundir.remove(base)
    finally:
        runs.drop(base)


@pytest.mark.parametrize("during", ["deletion", "stop"])
def test_a_stop_of_a_destroy_job_is_a_first_ctrl_c_a_vm_s_stop_left_stopped_and_a_deletion_waited_out(
    fake: Fake, during: str
) -> None:
    if during == "deletion":
        events = _stopped(fake, "gamma", GAMMA, lambda: bool(fake.deletions()), 0.05)
    else:
        stop = f"/qemu/{ALPHA}/status/stop"
        events = _stopped(fake, "alpha", ALPHA, lambda: any(e["path"].endswith(stop) for e in fake.writes()), 10)
    ends = [event["data"] for event in events if event["kind"] == "end" and "exit" in event["data"]]
    said = " ".join(" ".join(str(event["text"]) for event in events).split())
    assert ends[-1] == {"outcome": "cancelled", "exit": EXITS["cancelled"]}, events
    if during == "deletion":
        assert "deleted, with its disks." in said and len(fake.deletions()) == 1, said
        assert GAMMA not in fake.listed()
    else:
        assert fake.deletions() == [] and ALPHA in fake.listed(), said


def test_a_vm_made_again_under_its_name_since_the_approval_is_refused_by_name_and_nothing_is_deleted(
    fake: Fake,
) -> None:
    approved = [_approved(fake, ALPHA, "alpha")]
    _pve(fake.base, "PUT", f"nodes/pve/qemu/{ALPHA}/config", name="alpha-old")
    _made_again(fake, 9013, "alpha", running=False)
    status, out, err = _at_the_controller({"names": ["alpha"], "confirm": "alpha"}, OFF, approved)
    assert status == EXITS["refused"] and fake.deletions() == [], (out, err)
    assert "alpha (VMID 9013) is not the VM whose deletion was approved, alpha of VMID 9010" in " ".join(err.split())
    assert {ALPHA, 9013} <= fake.listed()


# ---------------------------------------------------------------- in this process ----


class Ctx:
    """A job's Context as the kind reads it, stood in: its arguments, approved machines, whether an agent asked, its
    stop, the runs it registers and its events."""

    def __init__(self, arguments: Mapping[str, object], machines: tuple[object, ...] = (), agent: bool = False) -> None:
        self.method, self.id = names.DESTROY, ID
        self.arguments = {**arguments, verbs.HOSTED: "pve"}
        self.machines, self.agent = machines, agent
        self.stopping = asyncio.Event()
        self.events: list[dict[str, object]] = []
        self.registered: list[object] = []

    def emit(self, kind: str, machine: str | None = None, text: str = "", **data: object) -> int:
        self.events.append({"kind": kind, "machine": machine, "text": text, "data": data})
        return len(self.events)

    def register(self, run: object) -> None:
        self.registered.append(run)

    @contextlib.contextmanager
    def shielded(self) -> Iterator[None]:
        yield


ALPHA_OK = job_main.Approved("alpha", "agent-warehouse-a", 101)
ASKED = {"names": ["alpha"], "confirm": "alpha"}
UNSEALED = verbs.UNSEALED
REFUSED_EARLY = [
    ({"confirm": "alpha"}, (ALPHA_OK,), verbs.UNNAMED),
    (ASKED, (), verbs.UNAPPROVED),
    ({"names": ["alpha"]}, (ALPHA_OK,), verbs.UNTYPED),
    ({"names": ["alpha"], "confirm": "beta"}, (ALPHA_OK,), "error: --confirm names beta, but the VMs given are alpha"),
    (
        {"names": ["alpha", "beta"], "confirm": "alpha,beta"},
        (ALPHA_OK,),
        "error: the VMs a person approved deleting are alpha, but the job names alpha,beta (beta is left out)",
    ),
    ({**ASKED, "set": ["tls_ca_file=/elsewhere"]}, (ALPHA_OK,), "error: --set tls_ca_file is refused at a controller"),
]


def _sentences(ctx: Ctx) -> list[str]:
    return [str(event["text"]) for event in ctx.events if event["kind"] == drawn.SAID]


def test_a_destroy_job_refuses_before_it_opens_anything_where_its_approval_or_typed_names_do_not_hold() -> None:
    async def opening(ctx: object, host: str, words: object) -> images.Opened:
        raise AssertionError("opened")

    for arguments, machines, sentence in REFUSED_EARLY:
        ctx = Ctx(arguments, machines)
        assert asyncio.run(verbs.Destroy(opening)(ctx)) == "failed"  # type: ignore[arg-type]
        said = _sentences(ctx)
        assert len(said) == 1 and said[0].startswith(sentence), (arguments, said)
        assert ctx.events[-1]["data"] == {"outcome": "failed", "exit": EXITS["refused"]}


def test_a_destroy_s_set_takes_its_own_rows_a_person_s_and_refuses_each_other_with_why_before_anything_opens() -> None:
    async def opening(ctx: object, host: str, words: object) -> images.Opened:
        raise AssertionError("opened")

    def unset(word: str, agent: bool) -> str | None:
        return verbs._unset([word], agent, names.DESTROY)

    for word in ("destroy_release=false", "destroy_save_sessions=false", "destroy_allow_unrecorded=true"):
        assert unset(word, False) is None, word
    assert unset("destroy_release=false", True) is None and unset("destroy_save_sessions=false", True) is None
    agent = Ctx({**ASKED, "set": ["destroy_allow_unrecorded=true"]}, (ALPHA_OK,), agent=True)
    asyncio.run(verbs.Destroy(opening)(agent))  # type: ignore[arg-type]
    assert _sentences(agent) == [verbs.UNALLOWED.format(name="destroy_allow_unrecorded")]
    for name, why in [("vm_cores", verbs.MADE), ("vm_default_name", verbs.NAMED), ("destroy_confirm", verbs.GUARD)]:
        ctx = Ctx({**ASKED, "set": [f"{name}=x"]}, (ALPHA_OK,))
        asyncio.run(verbs.Destroy(opening)(ctx))  # type: ignore[arg-type]
        assert _sentences(ctx) == [verbs.UNSET.format(name=name, why=why)], name


def test_with_the_save_on_and_no_key_to_seal_to_a_destroy_job_refuses_before_its_run_is_declared() -> None:
    """L23: a destroy job seals each save to the keys the service gives it (SEALED); with none, or none of their form,
    it refuses before its run is declared, nothing deleted; and with no reach it runs on no host."""
    host = SimpleNamespace(name="pve", home=None, values={"destroy_save_sessions": SimpleNamespace(value=True)})
    closed: list[bool] = []

    class Closing(SimpleNamespace):
        def __enter__(self) -> object:
            return self

        def __exit__(self, *raised: object) -> None:
            closed.append(True)

    run = SimpleNamespace(job=SimpleNamespace(listen=lambda listener: None))

    async def opening(ctx: object, name: str, words: object) -> images.Opened:
        return images.Opened(Closing(**vars(host)), run, None)

    ctx = Ctx(ASKED, (ALPHA_OK,))
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(destroy, "listed_of", lambda values, home: None)
        assert asyncio.run(verbs.Destroy(opening)(ctx)) == "failed"  # type: ignore[arg-type]
    assert _sentences(ctx) == [UNSEALED] and closed == [True] and ctx.registered == [run.job]
    assert [event["kind"] for event in ctx.events] == [drawn.SAID, "end"]
    with pytest.raises(verbs.Failed, match="no host is opened for a run from a job yet"):
        asyncio.run(job_main.WORK[names.DESTROY](Ctx(ASKED, (ALPHA_OK,))))  # type: ignore[arg-type]


def test_each_vm_read_is_held_to_the_identity_and_vmid_approved_under_its_name() -> None:
    def target(name: str, identity: str = "agent-warehouse-a", vmid: int = 101) -> fleet.Target:
        return fleet.Target("vm", name, identity, "pve", "pve", vmid, "dev")

    held = {"Alpha_1": ("agent-warehouse-a", 101)}
    rows = [
        ([target("alpha-1")], None),
        ([target("ALPHA_1")], None),
        ([target("alpha-1", vmid=102)], "alpha-1 (VMID 102) is not the VM whose deletion was approved, alpha-1 of"),
        ([target("alpha-1", "agent-warehouse-b")], "alpha-1 (VMID 101) is not the VM whose deletion was approved"),
        ([target("alpha-1"), target("beta", vmid=7)], "beta (VMID 7) is not among the VMs whose deletion was approved"),
    ]
    for targets, sentence in rows:
        said = destroy.held_refusal(targets, held)
        assert (said is None) if sentence is None else (said or "").startswith(sentence), (targets, said)


def test_the_job_s_approved_machines_are_those_its_inputs_give_whole(tmp_path: Path) -> None:
    machines = [
        {"name": "alpha", "identity": "agent-warehouse-a", "vmid": 101},
        {"name": "beta", "identity": "agent-warehouse-b"},
        {"name": "gamma", "identity": "agent-warehouse-c", "vmid": True},
        {"name": "delta", "identity": 4, "vmid": 104},
        "epsilon",
    ]
    (tmp_path / jobs.INPUTS).write_text(json.dumps({"method": names.DESTROY, "arguments": {}, "machines": machines}))
    handle = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    held = job_main.Job(None, "unit", invocation="0" * 32, runtime=tmp_path, account=os.getuid() + 1)  # type: ignore[arg-type]
    try:
        held._named({"id": ID}, [handle])
    finally:
        os.close(handle)
    assert job_main.Context(held).machines == (job_main.Approved("alpha", "agent-warehouse-a", 101),)


# ------------------------------------------------------------------ the service ----


@pytest.mark.parametrize(
    ("found", "given", "answer"),
    [
        (None, {}, "destroy.unopened"),
        (["lab", "nuc"], {}, "destroy.unhosted"),
        (["lab"], {"host": "nuc"}, "destroy.host_unknown"),
        (["lab", "nuc"], {"host": "nuc"}, "nuc"),
    ],
)
def test_the_service_names_a_destroy_s_host_at_the_ask_and_refuses_by_destroy_s_own_codes(found, given, answer):
    async def listed() -> list[str] | None:
        return found

    served = api.Api("3.1.0", (verbs.operation(Made(), listed, names.DESTROY),))  # type: ignore[arg-type]
    caller = api.Caller(frozenset({names.DESTROY}))
    reply = asyncio.run(served.dispatch(api.Request(names.DESTROY, {"names": ["alpha"], **given}), caller))
    if answer.startswith("destroy."):
        assert reply["error"]["data"] == {"code": answer}, reply  # type: ignore[index]
    else:
        assert reply["result"][verbs.HOSTED] == answer and reply["result"][verbs.MANY] is True  # type: ignore[index]


def test_a_destroy_whose_work_opens_no_host_is_refused_before_its_host_or_any_typed_name_is_asked() -> None:
    """Card L67 (X25a's F9): production's destroy is built with verbs.unopened, so the controller refuses it by
    UNBUILT, the guide's "refused for now", before it asks for the fleet's hosts or the approval its typed names
    go with; a destroy whose work opens a host is built."""
    asked: list[str] = []

    async def listed() -> list[str] | None:
        asked.append("hosts")
        return ["lab"]

    assert not verbs.built(job_main.WORK, names.DESTROY) and names.DESTROY in job_main.UNBUILT_KINDS
    assert verbs.built({names.DESTROY: verbs.Destroy(opened=listed)}, names.DESTROY)  # type: ignore[arg-type]
    made = verbs.operation(Made(), listed, names.DESTROY, opens=False)  # type: ignore[arg-type]
    assert made.refusals["destroy.unbuilt"].message == verbs.UNBUILT
    served = api.Api("3.1.0", (made,))
    caller = api.Caller(frozenset({names.DESTROY}))
    reply = asyncio.run(served.dispatch(api.Request(names.DESTROY, {"names": ["alpha"]}), caller))
    assert reply["error"]["data"] == {"code": "destroy.unbuilt"} and asked == [], reply  # type: ignore[index]


def test_a_destroy_holds_its_host_s_vms_shared_and_each_vm_it_names_and_is_granted_for_that_host() -> None:
    plan, vms = verbs.destroying(), verbs.VMS.format(host="lab")
    shared, exclusive = jobs.Mode.SHARED, jobs.Mode.EXCLUSIVE
    rows = [
        (
            {verbs.HOSTED: "lab", "names": ["Alpha", "b_c"]},
            {vms: shared, "vm:lab/alpha": exclusive, "vm:lab/b-c": exclusive},
        ),
        ({verbs.HOSTED: "lab"}, {vms: exclusive}),
        ({"names": ["alpha"]}, {}),
    ]
    assert [dict(plan.locks(given)) for given, _ in rows] == [locks for _, locks in rows]
    assert list(plan.stages({})) == [destroy.CHECK, destroy.RELEASE, destroy.DELETE, aliases.STAGE]
    assert verbs.grant(names.DESTROY, {verbs.HOSTED: "nuc"}) == (names.DESTROY, "nuc")
    assert verbs.grant(names.DESTROY, {verbs.HOSTED: "-"}) is None


@pytest.mark.anyio
async def test_a_destroy_s_grant_gives_its_host_s_token_and_what_a_release_reads_and_refuses_each_other_by_name(
    tmp_path: Path,
) -> None:
    holder = _unsealed(tmp_path / "keys")
    given = {"token@lab": HOST_UUID, "vm_password": "a-password", "github_token": "gho_x", "tailscale_api_token": "t"}
    others = {"token@nuc": HOST_UUID, "audit_token@lab": AUDIT}
    _kept(holder, {**given, **others})
    unread = (*others, "anthropic_api_key", "tailscale_auth_key", "token@other")
    peer = await _redeemed(holder, "job-1", names.DESTROY)
    for name, value in given.items():
        assert await _ok(holder, peer, "secret.get", name=name) == {"value": value, "version": 1}, name
    refused = [
        *(("secret.get", {"name": name}) for name in unread),
        ("secret.get", {"name": store.FLEET_KEY}),
        ("secret.put", {"name": "vm_password", "value": "another"}),
        ("sign.jwt", {"name": store.GITHUB_APP_KEY, "issuer": "1"}),
        ("store.export", {}),
    ]
    for method, params in refused:
        assert _code(await _call(holder, peer, method, **params)) == "grant.refused", (method, params)
    assert service.GRANTS[names.DESTROY].agent is True
