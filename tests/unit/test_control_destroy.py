"""destroy asked of a controller (card L21c): its kind of job, lib/claude_vm/control/job/verbs.py's Destroy, the base's
own reading and deletion of engine/destroy.py on the host its job opens for the run, and its drawing at the client,
lib/claude_vm/control/client/remote.py's Drawer (docs/architecture/engine/11-control.md §16.11).

On a whole fleet against the fake Proxmox (tests/unit/test_aw_destroy.py's), a destroy run by the job runner
(control/job/main.py's Job) and drawn by the client says on standard output and error, and exits with, what
engine/destroy.py's destroy says at a computer with no terminal: a VM deleted, a VM kept unreleased, a refusal before
the run, a machine machines.yml lists beside a VM. A VM made again under its name since the approval is refused by
name, nothing deleted; a stop of the job is the run's first Ctrl-C, a VM's stop left stopped and a deletion sent waited
out past the grace. Production's job (card L46r) held to what the service handed and taking out the key of the VM it
deleted; a release at the controller with what the key holder gives; a release's Tailscale siblings read from the
handed aliases. In process: each refusal the job makes before it opens anything, its --set allow-list, the identity
and VMID held under each name, the save's refusal, the service's ask, the locks beside a sign-in's, the VMs taken
dropped once the job has closed (Q10), and the grant, each name it does not give refused by name.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import functools
import io
import json
import os
import re
import shutil
import tempfile
import threading
from collections.abc import Awaitable, Callable, Iterator, Mapping, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from fleet_fixture import Template, mark_pool
from harness import REPO, _pve, _pve_vm
from pki import proxmox_pki
from test_aw_destroy import ALPHA, BETA, GAMMA, Fake, _fleet, _join, _record, _uuid
from test_aw_destroy_save import Stand
from test_aw_release import _own_names, stand  # noqa: F401
from test_control_job import INVOCATION, UNIT, _events, _handed, _opened, _said
from test_control_job import _asked as _handshake
from test_control_keys import AUDIT, HOST_UUID, SERVICE, _call, _code, _group, _kept, _ok, _redeemed, _unit, _unsealed
from test_control_keys import _job as _peer
from test_control_verbs import Made, a_minute_on, unclocked

from claude_vm.control import names
from claude_vm.control.client import remote
from claude_vm.control.job import drawn, images, opening, verbs
from claude_vm.control.job import main as job_main
from claude_vm.control.keys import service, store
from claude_vm.control.service import api, jobs, signins
from claude_vm.engine import aliases, destroy, fleet, release, routes
from claude_vm.fleet import hosts, mark, overrides, paths, record
from claude_vm.fleet import machines as listing
from claude_vm.guest import marker, runlock
from claude_vm.hosts.model import Request
from claude_vm.pve.ownership import IDENTITY
from claude_vm.runs import job as runs
from claude_vm.runs import live, rundir
from claude_vm.schema import switches
from claude_vm.schema.words import EXITS
from claude_vm.secret import Secret
from claude_vm.ssh import runner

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
        keys.ask = _holding(keys.ask)  # type: ignore[method-assign]
        job, _ = _ctx(folder, names.DESTROY, {verbs.HOSTED: name}, keys, _service_handed())
        found = await opening.Fleet().opened(job, name, words)
        if opened is not None:
            opened.append(name)
        return images.Opened(found.host, run, None)

    return reach


# The host key the stand-in key holder files for each VM, as the hand-over's import files the vault's (card L66).
FILED = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAABAgMEBQYHCAkKCwwNDg8QERITFBUWFxgZGhscHR4f"


Ask = Callable[[str, Mapping[str, str]], Awaitable[dict[str, object]]]


def _holding(
    asked: Ask, approved: Sequence[str] | None = None, unfiled: list[str] | None = None, refused: str = ""
) -> Ask:
    """asked, a key holder stand-in's, answering host.key with FILED for each VM of the fleet's, or of approved alone
    where given, as a grant opened with them answers (Allowed.handed), and host.unfile by putting the VM in unfiled,
    or refusing it with refused's code where given."""

    async def ask(verb: str, given: Mapping[str, str]) -> dict[str, object]:
        host = given.get("host", "")
        if verb == "host.unfile" and refused:
            raise api.Refused(refused)
        if verb == "host.unfile":
            (unfiled if unfiled is not None else []).append(host)
            return {"unfiled": True}
        if verb != "host.key":
            return await asked(verb, given)
        if not host.startswith(IDENTITY):
            raise api.Refused("host.unfiled")
        if approved is not None and host not in approved:
            raise api.Refused("grant.refused")
        return {"key": FILED}

    return ask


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


def _alias_elsewhere() -> str:
    """What a controller's aliases stage says of alpha (aliases.ELSEWHERE_ALIAS), its aw code line the printer's, which
    names no machine: the controller refuses the deleted VM's road, so aw code of it prunes nothing (713's L-a)."""
    from claude_vm.schema.printer import said
    from claude_vm.schema.words import Line

    sentence = said(aliases.ELSEWHERE_ALIAS, {"name": "alpha", "line": Line("code", {}, host_flag="")})
    assert " code there, of any machine the controller gives you." in sentence, sentence
    return sentence


def _as_at_a_computer(there: tuple[int, str, str]) -> tuple[int, str, str]:
    """there with the controller's aliases stage said as a computer's: done, and its sentence that the person's next aw
    code takes the alias out (aliases.ELSEWHERE_ALIAS, review 707's L1) taken out, which must be said (whole in the
    run's lines, cut short in its summary)."""
    status, out, err = there
    said = " ".join(out.split())
    assert _alias_elsewhere() in said and said.count(_alias_elsewhere()[:80]) == 2, out
    out = re.sub(r"(?m)^( ?|  alpha  )The SSH alias of alpha on your computer.*\n( {9}\S.*\n)*", "", out)
    out = re.sub(r"(?m)^(\s*)– SSH aliases(.*?)skipped", lambda found: f"{found[1]}✓ SSH aliases{found[2]}       ", out)
    return status, out.replace(" – SSH aliases 0.0 s", " ✓ SSH aliases 0.0 s"), err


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
    there = _as_at_a_computer(there) if case == "deleted" else there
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
    # An agent's job gives only the switch-off list, which holds no destroy's setting.
    for word in ("destroy_release=false", "destroy_save_sessions=false"):
        assert unset(word, True) == verbs.UNALLOWED.format(name=word.partition("=")[0], listed=switches.LISTED)
    agent = Ctx({**ASKED, "set": ["destroy_allow_unrecorded=true"]}, (ALPHA_OK,), agent=True)
    asyncio.run(verbs.Destroy(opening)(agent))  # type: ignore[arg-type]
    assert _sentences(agent) == [verbs.UNALLOWED.format(name="destroy_allow_unrecorded", listed=switches.LISTED)]
    for name, why in [("vm_cores", verbs.MADE), ("vm_default_name", verbs.NAMED), ("destroy_confirm", verbs.GUARD)]:
        ctx = Ctx({**ASKED, "set": [f"{name}=x"]}, (ALPHA_OK,))
        asyncio.run(verbs.Destroy(opening)(ctx))  # type: ignore[arg-type]
        assert _sentences(ctx) == [verbs.UNSET.format(name=name, why=why)], name


def test_with_the_save_on_and_no_key_to_seal_to_a_destroy_job_refuses_before_its_run_is_declared() -> None:
    """L23: a destroy job seals each save to the keys the service gives it (SEALED); with none, or none of their form,
    it refuses before its run is declared, nothing deleted."""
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


def _destroyed(
    folder: Path,
    handed: Mapping[str, object],
    values: Mapping[str, object],
    machines: list[dict[str, object]],
    unfiled: list[str],
    refused: str = "",
    asked: list[str] | None = None,
    settings: Sequence[str] = OFF,
    filed: Sequence[str] | None = None,
) -> tuple[str, list[dict[str, object]]]:
    """values asked of production's destroy job (job_main.works()), patched in nothing, settings its words, approved for
    machines, its key holder stood in filing a key for those alone, or for filed's identities where given (_holding):
    its end and its events; each VM's key it took out put in unfiled, or each unfile refused with refused's code where
    given; each secret asked put in asked."""
    from test_control_opening import Keys, _ctx, _vault

    host = _host_name()
    keys = Keys(names.DESTROY, host, _vault())
    identities = [str(one["identity"]) for one in machines]
    holds = identities if filed is None else list(filed)
    keys.ask = _holding(keys.ask, holds, unfiled, refused)  # type: ignore[method-assign]
    ctx, job = _ctx(folder, names.DESTROY, {**values, "set": list(settings), verbs.HOSTED: host}, keys, handed)
    approved = tuple(
        job_main.Approved(str(one["name"]), str(one["identity"]), int(str(one["vmid"]))) for one in machines
    )
    job.approved, job.agent, job.machines = tuple(one.name for one in approved), False, approved
    job.shielded, job.outlasting, job.inputs, job.stopping = 0, [], {}, asyncio.Event()
    end = asyncio.run(job_main.works()[names.DESTROY](ctx))
    (asked if asked is not None else []).extend(entry.partition("@")[0] for entry in keys.asked)
    return end, job.events.said


def test_production_s_destroy_job_holds_to_what_the_service_handed_and_takes_out_the_key_of_the_vm_it_deleted(
    fake: Fake, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Card L46r (review 661's H1): production's destroy job, nothing of its reads patched, refuses a machine the
    machines.yml text the service handed lists, and a home handed none, before anything is deleted; it deletes the VM
    approved, ends it succeeded by its identity (the service's Q10 reads that end) and takes its key out of those the
    key holder files for the fleet key (fleet_keys.unheld); with the release and the save off, asks no other secret."""
    from test_control_opening import _handed

    from claude_vm.control import layer

    monkeypatch.setattr(marker, "remove", _unmarked)
    monkeypatch.setattr(runlock, "take", _unlocked)
    alpha, unfiled = _approved(fake, ALPHA, "alpha"), list[str]()
    (paths.fleet_dir(paths.home(REPO)) / listing.FILE).write_text("pi:\n  address: pi.example.net\n  user: pi\n")
    pi = {"name": "pi", "identity": f"{IDENTITY}{'0' * 32}", "vmid": 1}
    one = {"names": ["alpha"], "confirm": "alpha"}
    both = {"names": ["alpha", "pi"], "confirm": "alpha,pi"}
    asked: list[str] = []
    end, said = _destroyed(tmp_path / "listed", _handed(), both, [alpha, pi], unfiled, asked=asked)
    assert end == "failed" and any("pi is a machine machines.yml lists" in str(each["text"]) for each in said), said
    # test: review 707's L2, refused before the host is opened, so no secret is asked
    assert asked == [], asked
    handed = _handed()
    files = {key: value for key, value in cast("dict[str, object]", handed[layer.FILES]).items() if key != layer.LISTED}
    end, said = _destroyed(tmp_path / "unlisted", {**handed, layer.FILES: files}, one, [alpha], unfiled)
    assert end == "failed" and any(opening.UNLISTED in str(each["text"]) for each in said), said
    assert fake.deletions() == [] and ALPHA in fake.listed() and unfiled == []
    end, said = _destroyed(tmp_path / "deleted", _handed(), one, [alpha], unfiled, asked=asked)
    ends = [(each["machine"], each["data"]) for each in said if each["kind"] == "end"]
    assert end == "succeeded" and (alpha["identity"], {"outcome": "succeeded"}) in ends, said
    assert ALPHA not in fake.listed() and GAMMA in fake.listed() and unfiled == [alpha["identity"]]
    # test: review 707's L6 and L1, with the release and the save off only the host's token is asked; the aliases
    # stage, a controller keeping none, says the person's next aw code takes the alias out
    assert asked == [store.CHANGE_TOKEN], asked
    assert any(_alias_elsewhere() == each["text"] for each in said), said


def test_a_vm_whose_key_the_key_holder_files_none_of_is_deleted_by_the_destroy_its_unfiled_refusal_names(
    fake: Fake, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Review 728's H1 (card L88): production's destroy job, of a VM the service's read found but whose key the key
    holder files none of, is refused by fleet.UNFILED with its release on, the VM kept; the destroy that
    refusal names, its --set words taken from its sentence, deletes the VM and ends succeeded."""
    from test_control_opening import _handed

    from claude_vm.control import layer

    monkeypatch.setattr(marker, "remove", _unmarked)
    monkeypatch.setattr(runlock, "take", _unlocked)
    alpha, one = _approved(fake, ALPHA, "alpha"), {"names": ["alpha"], "confirm": "alpha"}
    handed = _handed()
    handed[layer.FILES] = {**cast("dict[str, object]", handed[layer.FILES]), layer.VMS: {_host_name(): ["alpha"]}}
    released = [word for word in OFF if word.startswith("destroy_save")]
    end, said = _destroyed(tmp_path / "kept", handed, one, [alpha], [], settings=released, filed=())
    refusal = [str(each["text"]) for each in said if "reached by no host key" in str(each["text"])]
    assert end == "failed" and len(refusal) == 1 and ALPHA in fake.listed() and fake.deletions() == [], said
    words = [word.rstrip(",") for word in re.findall(r"--set (\S+)", refusal[0])]
    assert sorted(words) == sorted(OFF), refusal
    end, said = _destroyed(tmp_path / "deleted", handed, one, [alpha], [], settings=words, filed=())
    ends = [(each["machine"], each["data"]) for each in said if each["kind"] == "end"]
    assert end == "succeeded" and (alpha["identity"], {"outcome": "succeeded"}) in ends, said
    assert ALPHA not in fake.listed() and GAMMA in fake.listed(), said


def test_production_s_destroy_job_unfiles_a_vm_only_once_it_is_gone_and_says_an_unfile_refused_failing_nothing(
    fake: Fake, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Review 707's M2: a VM whose deletion fails keeps its key filed with the key holder (fleet_keys.unheld runs once
    it is gone, never before); an unfile the key holder refuses is said, the VM deleted and its end succeeded."""
    from test_control_opening import _handed

    monkeypatch.setattr(marker, "remove", _unmarked)
    monkeypatch.setattr(runlock, "take", _unlocked)
    gamma, beta, unfiled = _approved(fake, GAMMA, "gamma"), _approved(fake, BETA, "beta"), list[str]()
    _pve(fake.base, "PUT", "fake/task-fail", type="qmdestroy", error="checksum mismatch (file change by other user?)")
    end, said = _destroyed(tmp_path / "failed", _handed(), {"names": ["gamma"], "confirm": "gamma"}, [gamma], unfiled)
    assert end == "failed" and GAMMA in fake.listed() and unfiled == [], said
    one = {"names": ["beta"], "confirm": "beta"}
    end, said = _destroyed(tmp_path / "refused", _handed(), one, [beta], unfiled, refused="internal")
    stays = "Its SSH host key stays filed with the controller's key holder: "
    ends = [(each["machine"], each["data"]) for each in said if each["kind"] == "end"]
    assert end == "succeeded" and (beta["identity"], {"outcome": "succeeded"}) in ends, said
    assert any(stays in str(each["text"]) for each in said) and BETA not in fake.listed() and unfiled == [], said


def test_a_destroy_with_its_release_off_asks_no_release_secret_and_the_vms_password_only_for_its_save(
    fake: Fake, tmp_path: Path
) -> None:
    """Review 707's L6 and 713's L-d: what a destroy's run leaves unasked of the key holder (opening._left), by its
    --set words: nothing with the release on; github_token and the Tailscale API's rows with it off; vm_password too
    with the save off as well, a save reading the VMs as root."""
    from test_control_opening import Keys, _ctx, _handed, _vault

    from claude_vm.control.keys.service import TAILSCALE_API

    host = _host_name()
    ctx, _ = _ctx(tmp_path, names.DESTROY, {verbs.HOSTED: host}, Keys(names.DESTROY, host, _vault()), _handed())
    released = frozenset({"github_token", *TAILSCALE_API})
    rows = {(): frozenset(), ("destroy_release=false",): released, tuple(OFF): released | {opening.PASSWORD}}
    assert {words: opening._left(ctx, host, list(words)) for words in rows} == rows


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
    # test: card L46r, never beside a sign-in of a VM it names (signins.PLAN, verbs.placed), beside one of another
    signin = signins.PLAN.locks
    for name, clash in (("ALPHA", {"vm:lab/alpha"}), ("beta", set())):
        theirs = dict(signin({signins.IDENTITY: "an-identity", signins.PLACE: {verbs.HOST: "lab", "name": name}}))
        ours = dict(plan.locks({verbs.HOSTED: "lab", "names": ["alpha"]}))
        assert {key for key in ours.keys() & theirs.keys() if exclusive in (ours[key], theirs[key])} == clash, name
    assert verbs.grant(names.DESTROY, {verbs.HOSTED: "nuc"}) == (names.DESTROY, "nuc")
    assert verbs.grant(names.DESTROY, {verbs.HOSTED: "-"}) is None


def test_a_release_s_tailscale_siblings_at_the_controller_are_the_vms_the_service_read_and_a_host_unread_keeps_it(
    fake: Fake, tmp_path: Path
) -> None:
    """A VM with a tailscale_hostname of its own in the fleet's settings.yml is matched by it at a controller too.
    Card L46r (review 707's H1, probe P2): destroy's _elsewhere at a controller, whose service user keeps no SSH
    config at all, takes the other hosts' VMs from the service's reads it handed (layer.VMS), never an alias; a host it
    read none of, or whose files it could not hand (Handed.unread), is unseen, and an alias names none of them."""
    from test_control_opening import Keys, _alias, _ctx, _handed_at, _vault

    from claude_vm.control import layer

    where, host = paths.home(REPO), _host_name()
    layout = hosts.Layout(where)
    fields = dict(overrides.literals(layout.hosts_dir / host / hosts.HOST_FILE, hosts.HOST_FIELDS)[0])
    fields = {key: value for key, value in fields.items() if key not in ("trust_kind", "fingerprint")}
    hosts.write(layout, "nuc", hosts.MISSING, change=lambda held: held.update({**fields, "address": "192.0.2.30"}))
    (layout.hosts_dir / "bad").mkdir()
    (layout.hosts_dir / "bad" / hosts.HOST_FILE).write_text("address: [\n")
    person, keys = tmp_path / "person", Keys(names.DESTROY, host, _vault())
    person.mkdir()
    _own_names({"alpha": "dev-box", "delta": "dev-box-2"})
    unread = _handed_at(person)
    files = cast("dict[str, object]", unread[layer.FILES])
    assert files[layer.VMS] == {} and not (person / ".ssh").exists(), files
    read = {**unread, layer.FILES: {**files, layer.ALIASES: _alias("hotel", "nuc"), layer.VMS: {host: ["echo"]}}}
    read[layer.FILES][layer.VMS]["nuc"] = ["delta", "foxtrot"]  # type: ignore[index]

    async def elsewhere(handed: Mapping[str, object], at: str) -> tuple[list[str], list[str]]:
        ctx, _ = _ctx(tmp_path / at, names.DESTROY, {verbs.HOSTED: host}, keys, handed)
        opened = await opening.Fleet().opened(ctx, host, ())
        with opened.host as found:
            assert found.layout.home.handed is not None and found.layout.home.handed.unread == ("bad",)
            assert release.hostname_of(found, "alpha") == "dev-box"
            assert release.siblings_of(found, "alpha", ["delta"]) == ["delta", "dev-box-2"]
            return destroy._elsewhere(found)

    assert asyncio.run(elsewhere(unread, "unread")) == ([], ["nuc", "bad"])
    assert asyncio.run(elsewhere(read, "read")) == (["delta", "foxtrot"], ["bad"])


def test_a_release_keeps_a_tailscale_device_another_host_s_unread_vms_may_share_and_says_to_delete_it_by_hand(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Card L46r (review 707's H1): with a host of the fleet unseen, the node is logged out (review 713's L-c) and its
    device kept, the person told to delete it by hand, since that host's VMs are not known to tell theirs from it
    (release.UNSEEN); with none unseen, the device is deleted as before (release.device)."""
    from test_aw_release_machine import _Answers

    ran: list[tuple[str, ...]] = []

    class Recorded(_Answers):
        async def run(self, words, as_root=False, limits=release.QUICK):
            ran.append(tuple(words))
            return await super().run(words, as_root, limits)

    joined = json.dumps({"BackendState": "Running", "HaveNodeKey": True, "Self": {"ID": "n1", "PublicKey": "k"}})
    answers = {
        tuple(release._sh(release.START_DAEMON, release.UNIT)): runner.Done(0, ("present",), ""),
        tuple(release.STATUS): runner.Done(0, (joined,), ""),
    }
    deleted: list[tuple[object, ...]] = []

    def device(*given: object) -> tuple[str, bool]:
        deleted.append(given[1:4])
        return "removed from your tailnet", False

    monkeypatch.setattr(release, "device", device)
    api, machine = release.Api(token=Secret("tskey-api-x")), Recorded(answers, "alpha", "alpha", "VM")
    kept = asyncio.run(release.tailscale(machine, api, ["delta"], unseen=["nuc", "bad"]))
    assert tuple(release.LOGOUT) in ran, ran
    gone = asyncio.run(release.tailscale(machine, api, ["delta"]))
    said = release.UNSEEN.format(hosts="nuc, bad", where=f"at {release.ADMIN}")
    assert kept == release.Released(release.TAILSCALE, said, True), kept
    assert gone == release.Released(release.TAILSCALE, "removed from your tailnet", False)
    assert deleted == [("n1", "alpha", ["delta"])], deleted


@pytest.fixture
def tailnet(tmp_path: Path, pki, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """test_aw_release.py's api: the fake Tailscale API over TLS, alpha its node NODE, release.API its address."""
    from harness import FAKES, _start, _stop
    from test_aw_release import NODE
    from test_aw_tailscale_api import _certifi

    _certifi(monkeypatch, tmp_path, pki["ca"])
    served = FAKES / "fake_tailscale_api.py"
    server, port = _start(served, "--tls", str(pki["cert"]), str(pki["key"]), f"{NODE}=alpha")
    monkeypatch.setattr(release, "API", f"https://127.0.0.1:{port}")
    try:
        yield f"https://127.0.0.1:{port}"
    finally:
        _stop(server)


def test_a_destroy_at_the_controller_releases_its_vm_with_what_the_key_holder_gives_then_takes_its_key_out(
    fake: Fake,
    stand: Stand,  # noqa: F811
    tailnet: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Card L46r: a release-on destroy on the host a controller's job opens (opening.Fleet) signs its VM out of Claude
    Code, GitHub (github_token, never revoked) and Tailscale (the API token), each asked of the key holder, never of a
    vault, as test_aw_release.py's first test does at a computer; then deletes it and takes its key out of those the
    key holder files."""
    from test_aw_destroy_save import _reports
    from test_aw_release import GH_TOKEN, RELEASED, _calls, _signed_in
    from test_aw_tailscale_api import API_TOKEN
    from test_control_opening import Keys, _ctx, _handed, _vault

    made, host = _signed_in(stand, monkeypatch), _host_name()
    alpha, unfiled, heard = _approved(fake, ALPHA, "alpha"), list[str](), list[runs.Event]()
    vault = {**_vault(), "tailscale_api_token": Secret(API_TOKEN), "github_token": Secret(GH_TOKEN)}
    keys = Keys(names.DESTROY, host, vault)
    keys.ask = _holding(keys.ask, [str(alpha["identity"])], unfiled)  # type: ignore[method-assign]
    ctx, _ = _ctx(tmp_path / "job", names.DESTROY, {verbs.HOSTED: host}, keys, _handed())
    short = tempfile.mkdtemp(prefix="aw-", dir="/tmp")

    async def released() -> int:
        opened = await opening.Fleet().opened(ctx, host, ())
        opened.run.job.listen(heard.append)
        with opened.host as found:
            npm = overrides.Value("claude_code_install_method", "npm", overrides.RUN)
            values = {**found.values, npm.name: npm}
            env = {**found.environ, "HOME": short}
            reaching = dataclasses.replace(found, environ=env, values=values)
            how = destroy.How(confirmed="alpha", save=False, release=True, held={"alpha": (alpha["identity"], ALPHA)})
            return await destroy.delete(opened.run, reaching, ("alpha",), how)

    try:
        status = asyncio.run(released())
    finally:
        shutil.rmtree(short, ignore_errors=True)
    said = _reports(heard)
    assert status == EXITS["done"] and f"{RELEASED}; GitHub: gh signed out" in said, said
    assert "Tailscale: removed from your tailnet." in said and ALPHA not in fake.listed(), said
    calls = _calls(made)
    assert "auth logout" in calls["claude"] and "auth logout --hostname github.com" in calls["gh"], calls
    assert {"github_token", "tailscale_api_token"} <= set(keys.asked) and unfiled == [alpha["identity"]], keys.asked


@pytest.mark.anyio
async def test_a_deleted_vm_leaves_the_taken_only_once_its_destroy_job_has_closed_and_only_one_its_approval_named(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Card L46r's Q10: the service drops from the VMs taken (Fleet.untook, fleet/taken.py) each VM a destroy's job
    ended succeeded that its approval named, once the job has closed (Jobs' ended), never while its unit lives; a VM
    it failed, one no approval named and another kind's job leave the taken as they were; each start makes it again."""
    from claude_vm.control.service import admission, audit, store
    from claude_vm.control.service import main as service_main
    from claude_vm.fleet import taken

    monkeypatch.setattr(admission, "accounts", lambda: {})
    alpha, beta, gamma = (f"{IDENTITY}0b6c1d2e-3f40-4a5b-8c6d-7e8f90a1b2c{each}" for each in (1, 2, 3))
    dropped: list[str] = []

    class Fleet(service_main.Unopened):
        def untook(self, identity: str) -> None:
            dropped.append(identity)

    class Units:
        living = True

        async def alive(self, job: str) -> bool:
            return self.living

    units, folder = Units(), tmp_path / "jobs"
    approved = [{"name": name, "identity": each, "vmid": 100} for name, each in (("alpha", alpha), ("beta", beta))]
    ended = [(alpha, "succeeded"), (beta, "failed"), (gamma, "succeeded")]
    for job, kind in ((ID, names.DESTROY), ("2026121612000003", names.DEPLOY)):
        (folder / job).mkdir(parents=True)
        (folder / job / jobs.INPUTS).write_text(json.dumps({"method": kind, "machines": approved}))
        lines = [
            {"seq": at, "kind": "end", "machine": each, "text": "", "data": {"outcome": outcome}}
            for at, (each, outcome) in enumerate(ended, 1)
        ]
        (folder / job / jobs.EVENTS).write_text("".join(json.dumps(line) + "\n" for line in lines))
    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        trail = await audit.Trail.open(opened, path=str(tmp_path / "no-journal"))
        starter = cast("Any", lambda granted: units)
        made = service_main.parts(opened, trail, "control", "3.1.0", Fleet(), starter, folder=folder)
        for job, kind in ((ID, names.DESTROY), ("2026121612000003", names.DEPLOY)):
            await opened.write(
                lambda connection, job=job, kind=kind: connection.execute(
                    "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at) "
                    "VALUES (?, ?, 'running', ?, '{}', 0)",
                    (job, kind, job),
                )
            )
        unsettled = await made.jobs.settle(ID)
        await asyncio.gather(*made.watching)
        assert (unsettled, dropped) == (None, [])
        units.living = False
        for job in (ID, "2026121612000003"):
            await made.jobs.settle(job)
        await asyncio.gather(*made.watching)
        closed = list(dropped)
        dropped.clear()
        await service_main._start_untook(made)
        await trail.aclose()
    # test: review 707's L3, a drop the stop cut short made again at the next start (_start_untook)
    assert closed == dropped == [alpha]
    where = paths.held(str(tmp_path / "home"))
    for each in (alpha, beta):
        taken.keep(where, each)
    taken.drop(where, alpha)
    taken.drop(where, gamma)
    assert taken.read(where) == {beta}


@pytest.mark.anyio
async def test_a_destroy_s_grant_gives_its_host_s_token_and_what_a_release_reads_and_refuses_each_other_by_name(
    tmp_path: Path,
) -> None:
    """Cards L21c and L46r: the hop's key beside what a release reads; a grant opened with the approved VM answers
    host.key and host.unfile past its grant for that VM alone, another refused grant.refused (review 707's M1)."""
    holder = _unsealed(tmp_path / "keys")
    given = {"token@lab": HOST_UUID, "vm_password": "a-password", "github_token": "gho_x", "tailscale_api_token": "t"}
    given[store.HOP_KEY] = service._ed25519()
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
    assert service.GRANTS[names.DESTROY].agent is True and service.GRANTS[names.DESTROY].handed is True
    approved, other = (f"{IDENTITY}0b6c1d2e-3f40-4a5b-8c6d-7e8f90a1b2c{each}" for each in (1, 2))
    opened = await _ok(
        holder,
        SERVICE,
        "grant.open",
        job_id="job-2",
        kind=names.DESTROY,
        target="lab",
        unit=_unit("job-2"),
        hosts=approved,
    )
    handed = _peer(_group("job-2"))
    await _ok(holder, handed, "grant.redeem", grant=opened["grant"])
    for verb in (service.HOST_KEY, service.HOST_UNFILE):
        codes = [_code(await _call(holder, handed, verb, host=each)) for each in (approved, other)]
        assert codes == ["agent.unloaded", "grant.refused"], (verb, codes)
