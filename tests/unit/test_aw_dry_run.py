"""`aw deploy --check`, lib/claude_vm/engine/dry_run.py (card G20; docs/architecture/engine/4-engine.md §16.4).

In this process: a name no VM carries said as the VM a deploy would create, no link of a deploy's run; a refusal of the
whole run ending it with exit status 1; each refusal of one VM's said in the real run's words, its line on the VM never
written, however long the check; and layer 2's differences on F30's stand-in machine with no Claude login. Through
tools/aw, once, against the fake: a drifted file said with its diff, the secret it holds struck, and nothing changed on
the machine, in Proxmox, in the fleet's files or under ~/.ssh.
"""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
from aw_kit import Layer1, aw_at_a_terminal
from aw_machine import SSH_FOLDER, Machine, layer1_host
from fleet_fixture import Template
from harness import REPO
from pki import proxmox_pki
from test_aw_claude_settings import _ctx, _reached, _settings, _steps
from test_aw_configure import BECOME, X42_ERROR, _cloud_init_said, _read, _vm_password
from test_aw_create import FIRST, NODE, Made, _making, _ok
from test_aw_deploy import Links, Run, _host
from test_aw_destroy import CSI

from claude_vm.engine import claims, configure, create, deploy, dry_run, fleet, template
from claude_vm.engine.record import Record
from claude_vm.fleet import paths
from claude_vm.guest import layer1, states
from claude_vm.pve.record import Claim
from claude_vm.runs import job as jobs
from claude_vm.schema.words import EXITS

UUID = "00000000-0000-4000-8000-000000000020"
GITHUB = "g20-made-up-github-token"
SIZE = {"vm_cores": 4, "vm_memory_mb": 8192, "vm_disk_size": "32G"}
THEIRS = Claim("3f9a0c1e7b2d4a58", "laptop", "0a1b2c3d4e5f6071", 4242, "2026-12-03T10:00:00Z")
MINE = Claim("4a0b1d2f8c3e5b69", "desk", "1b2c3d4e5f607182", 4243, "2026-12-03T10:01:00Z")


# ---------------------------------------------------------------- in this process: the refusals ----


def _asked(*names: str) -> deploy.Asked:
    plan = configure.Plan(asked={"names": list(names), "check": False})
    return deploy.Asked(None, names, create.Plan(), plan, check=True)


def _fleet(monkeypatch, *, new=(), lost=(), builds=None, refused=None, room=(None, "")) -> Links:
    """The fleet's read, the template's and its node's (room, as create.node_room gives it) as the stand-in links give
    them, and no link of a deploy's run."""
    links = Links(monkeypatch)

    async def foreseen(ctx, host, settings, *, terminal):
        if refused is not None:
            raise template.Refused(refused)
        return SimpleNamespace(said=lambda: "The base template is as found.", node="pve"), builds

    found = SimpleNamespace(targets=(), new=tuple(new), said=(), lost=tuple(lost))
    monkeypatch.setattr(fleet, "requested", lambda host, names, **reading: found)
    monkeypatch.setattr(template, "foreseen", foreseen)
    monkeypatch.setattr(create, "reachable", lambda host: None)
    monkeypatch.setattr(create, "source_of", lambda host: None)
    monkeypatch.setattr(create, "node_room", lambda host, node: room)
    return links


def _reports(run: Run) -> list[str]:
    return [text for kind, _, text, _ in run.events if kind == "report"]


def test_a_name_no_vm_carries_is_said_as_the_vm_a_deploy_would_create_and_no_link_runs(monkeypatch) -> None:
    lost = SimpleNamespace(name="foxtrot", job="2026120310000009")
    links, run = _fleet(monkeypatch, new=("echo", "foxtrot"), lost=(lost,), builds=object()), Run()
    assert asyncio.run(deploy.walk(run, _host(**SIZE), _asked("echo", "foxtrot"))) == EXITS["done"]
    builds, creates, waits = _reports(run)
    assert builds == "The base template is as found. A deploy builds it first."
    assert "so aw deploy echo would create it, with 4 cores, 8192 MiB of memory and a 32G disk" in creates, creates
    assert "2026120310000009" in waits and "aw deploy foxtrot would wait for it" in waits, waits
    assert links.ran == []


def test_a_new_vm_s_size_past_its_node_is_said_as_the_run_s_refusal_and_an_unread_node_as_the_run_says_it(
    monkeypatch,
) -> None:
    """Review 403, H1: --check says what the run would refuse, a new VM whose settings' size its node could never
    start among it, and a lost clone's it would wait for (review 408, H1)."""
    lost = SimpleNamespace(name="foxtrot", job="2026120310000009")
    ran = []
    for room in ((NODE, ""), (None, "UNREAD")):
        _fleet(monkeypatch, new=("echo", "foxtrot"), lost=(lost,), room=room)
        run = Run()
        host = _host(**{**SIZE, "vm_cores": 32})
        assert asyncio.run(deploy.walk(run, host, _asked("echo", "foxtrot"))) == EXITS["done"]
        ran.append(_reports(run))
    (_, refused, waits), (_, unread, creates, _) = ran
    has = "echo: pve has 16 CPU threads and 64.0 GiB of memory: a VM of 32 cores and 8.0 GiB could never start"
    assert refused.startswith(has) and "a deploy would refuse it, creating nothing" in refused, refused
    assert "a deploy would wait for its clone, then leave it unfinished, not given that size" in waits, waits
    assert unread == "UNREAD" and "so aw deploy echo would create it, with 32 cores" in creates, creates


def test_a_refusal_of_the_whole_run_ends_it_with_its_own_status(monkeypatch, capsys) -> None:
    _fleet(monkeypatch, refused="No template here.")
    assert asyncio.run(deploy.walk(Run(), _host(**SIZE), _asked("echo"))) == EXITS["refused"]
    assert capsys.readouterr().err == "error: No template here.\n"


def test_a_new_vm_nothing_could_reach_refuses_the_run_as_the_real_one_does(monkeypatch, capsys) -> None:
    reachable = create.reachable
    _fleet(monkeypatch, new=("echo",), builds=object())
    monkeypatch.setattr(create, "reachable", reachable)
    host = _host(**SIZE, vm_ssh_public_keys=[])
    host.password = None
    assert asyncio.run(deploy.walk(Run(), host, _asked("echo"))) == EXITS["refused"]
    assert capsys.readouterr().err == f"error: {create.UNREACHABLE}\n"


class _Job(Run):
    def __init__(self) -> None:
        super().__init__()
        self.stopping = threading.Event()

    def redact(self, *secrets) -> None:
        pass


def _checked(
    monkeypatch, *, chain=True, running=True, rule="inform", lasts=0.0, **fields
) -> tuple[str, str, Run, list[str]]:
    """What a check of delta, its record fields, ended as, the refusal, what it said, and whether it read the VM; its
    change takes lasts seconds. delta is owned, as a changing read gives it."""
    held = {"stage": "finished", "provisioned": True, "keyed": True, **fields}
    found = Record(kind="vm", uuid=UUID, name="delta", **held)
    identity = f"agent-warehouse-{UUID}"
    aim = SimpleNamespace(
        name="delta",
        identity=identity,
        record=found,
        running=running,
        vmid=9001,
        runs_unread="",
        owned=object(),
        kind="vm",
    )
    host = _host(machine_claims=rule)
    host.tokens, host.password, host.client = {}, None, None
    run, read = _Job(), []
    plan = configure.Plan(asked={"names": ["delta"], **({} if chain else {"only": "configure"})})
    checking = dry_run.Checking(run, host, None, plan, aim, configure.Failures(), mine=MINE, chain=chain)

    async def change(self, found) -> None:
        read.append(self.name)
        await asyncio.sleep(lasts)

    monkeypatch.setattr(dry_run.Checking, "_change", change)
    monkeypatch.setattr(layer1, "key_filed", lambda *given, **more: None)
    try:
        return asyncio.run(checking.run()), "", run, read
    except configure.Failed as failed:
        return "", failed.sentence, run, read


def test_each_refusal_of_one_vm_is_said_in_the_real_run_s_words_and_no_line_is_written_on_it(monkeypatch) -> None:
    """The host has no client here: a write, or a read past the fleet's, would raise."""
    ended, _, run, read = _checked(monkeypatch, provisioned=False, stage="unfinished")
    assert ended == dry_run.LEFT_UNFINISHED and read == []
    assert "aw deploy delta finishes it, then configures it" in _reports(run)[0]
    monkeypatch.setattr(dry_run.hostkeys, "kept", lambda *given: "")
    ended, _, _, read = _checked(monkeypatch, keyed=False)
    assert ended == dry_run.LEFT_UNFINISHED and read == []
    monkeypatch.setattr(dry_run.hostkeys, "kept", lambda *given: "a key")
    assert _checked(monkeypatch, keyed=False)[3] == ["delta"]
    _, refused, _, read = _checked(monkeypatch, chain=False, provisioned=False, stage="unfinished")
    assert "aw deploy delta --only provision finishes it, then run aw deploy delta --only configure" in refused
    ended, _, run, read = _checked(monkeypatch, running=False)
    assert ended == configure.LEFT and read == [] and "aw deploy delta --start" in _reports(run)[0]
    _, refused, _, read = _checked(monkeypatch, rule="refuse", job=THEIRS.line())
    assert THEIRS.said() in refused and "aw deploy delta --take-over takes it over" in refused and read == []
    _, refused, run, read = _checked(monkeypatch, job=THEIRS.line())
    assert (refused, read) == ("", ["delta"]) and THEIRS.said() in _reports(run)[0]


def test_a_check_that_outlasts_the_configure_s_look_for_its_claim_writes_no_line_on_the_vm(monkeypatch) -> None:
    """A check longer than claims.AGAIN writes no line on the VM: not as a configure takes one once another computer's
    line is gone, and none given back."""
    writes = []
    monkeypatch.setattr(claims, "AGAIN", 0.01)
    monkeypatch.setattr(claims.record, "write", lambda client, vm, change, stop=None: writes.append(change))
    _, refused, _, read = _checked(monkeypatch, lasts=0.05)
    assert (refused, read, writes) == ("", ["delta"], [])


def test_tailscale_s_package_is_checked_with_the_system_layer_where_it_is_the_vpn(monkeypatch) -> None:
    played: list[tuple[str, ...]] = []

    async def play(self, child, reached, parts, key):
        played.append(parts)
        return SimpleNamespace(ended=None, tasks=())

    monkeypatch.setattr(dry_run.Checking, "_play", play)
    monkeypatch.setattr(dry_run.Checking, "_failed", lambda self, ended: "")
    aim = SimpleNamespace(name="delta", identity=f"agent-warehouse-{UUID}", kind="vm", record=None)
    for vpn in ("tailscale", "none"):
        host, plan = _host(vpn=vpn), configure.Plan.read("tailscale")
        checking = dry_run.Checking(_Job(), host, None, plan, aim, configure.Failures())  # type: ignore[arg-type]
        assert asyncio.run(checking._system_found(None)) == []  # type: ignore[arg-type]
    assert played == [("tailscale",)]


def test_a_converged_vm_s_package_step_is_checked_past_as_its_configure_goes_past_it(monkeypatch) -> None:
    """Review 304's finding 2: check mode meets the play's cloud-init wait as a configure does, and says what the
    configure would do (card G49), never a repair by hand; the play is checked again without the wait, a check both
    times (review 308's finding 5)."""
    played: list[tuple[object, str, bool]] = []

    async def play(self, child, reached, parts, key, wait=True):
        played.append((child, key, wait))
        if wait:
            self.failures.found[self.key] = (configure.CLOUD_INIT_TASK, "cloud-init status: error")
        counts = SimpleNamespace(unreachable=0, failed=int(wait), recap=1)
        return SimpleNamespace(ended=SimpleNamespace(counts=counts, status=2 * wait, said="", quiet=False), tasks=())

    async def document(job, target, ask, **given):
        assert set(ask) == {"user", "cloud_init"}, ask
        return _read(_cloud_init_said(X42_ERROR))

    monkeypatch.setattr(dry_run.Checking, "_play", play)
    monkeypatch.setattr(states, "document", document)
    held = Record(kind="vm", uuid=UUID, name="delta", stage="finished", provisioned=True, keyed=True)
    aim = SimpleNamespace(name="delta", identity=f"agent-warehouse-{UUID}", record=held, kind="vm")
    host, run = _host(), _Job()
    host.environ = {}
    plan = configure.Plan(asked={"names": ["delta"]})
    checking = dry_run.Checking(run, host, None, plan, aim, configure.Failures())  # type: ignore[arg-type]
    asyncio.run(checking._system_found(SimpleNamespace(account="dev", hop=None)))  # type: ignore[arg-type]
    said = _reports(run)
    assert played == [(layer1.check, "system", True), (layer1.check, "system-again", False)]
    assert configure.PACKAGES_WOULD_PASS.format(name="delta") + configure.PACKAGES_UPGRADED in said, said
    assert not [one for one in said if "Repair it by hand" in one or "went no further" in one], said


# ---------------------------------------------------------------- in this process: layer 2 ----


@pytest.fixture
def job(home: Path) -> Iterator[jobs.Job]:
    made_job = jobs.create(
        paths.jobs_dir(paths.home(REPO)), "deploy", "deploy --check alpha", None, [], {"kind": "terminal"}, True
    )
    yield made_job
    jobs.drop(made_job)


def _files(*folders: Path) -> dict[str, bytes]:
    """Every file under folders, but the sockets and the stand-ins' own logs."""
    return {
        str(path): path.read_bytes()
        for folder in folders
        for path in sorted(folder.rglob("*"))
        if path.is_file() and path.suffix != ".log"
    }


@pytest.mark.parametrize(
    ("version", "line"), [("stable", "autoUpdatesChannel set"), ("2.1.332", "env.DISABLE_AUTOUPDATER set")]
)
def test_layer_2_s_differences_on_a_machine_with_no_claude_login_are_said_and_nothing_is_written(
    job, tmp_path, engine_guard, monkeypatch, version, line
) -> None:
    alpha = _reached(tmp_path, engine_guard, login=False)
    heard: list[jobs.Event] = []
    job.listen(heard.append)
    ctx = SimpleNamespace(job=job, emit=job.emit, cancelled=threading.Event())
    aim = SimpleNamespace(name="alpha", identity=alpha.identity, kind="vm")
    plan = configure.Plan.read("claude_code")
    host = SimpleNamespace(host_flag="")
    checking = dry_run.Checking(ctx, host, None, plan, aim, configure.Failures())  # type: ignore[arg-type]
    settings = _settings(claude_code_version=version)
    monkeypatch.setattr(configure.Configuring, "context", lambda self, reached: _ctx(job, alpha, settings))
    monkeypatch.setattr(configure, "layer_2", lambda part: _steps(alpha))
    before = _files(alpha.home, alpha.system)
    found = asyncio.run(checking._steps_found(None))  # type: ignore[arg-type]
    said, signed_out = [event.text for event in heard if event.kind == "report"]
    assert [each.verdict for each in found] == ["would change", "would change"], said
    assert said.startswith("alpha: what runs after it: 2 would change.\nwould change: "), said
    assert f"~/.claude/settings.json\n  absent -> {line}" in said, said
    assert said.endswith("claude-remote-control.path enabled and started"), said
    assert signed_out == "alpha: Claude Code is not signed in."
    assert _files(alpha.home, alpha.system) == before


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


def _drifted(made: Made, tmp_path: Path) -> tuple[Machine, Path]:
    """delta provisioned, a file of its home drifted, holding vm_password, which the play's child reads, and a secret of
    the vault's it never does; and the play that sets the file."""
    _vm_password(BECOME)
    _vm_password(GITHUB, "github_token")
    machine = made.stand_in("m0", FIRST)
    _ok(made.deploy("delta"))
    drifted = machine.home / "drifted.conf"
    drifted.write_text(f"as it drifted {BECOME} {GITHUB}\n")
    task = {
        "name": "Set the file",
        "ansible.builtin.copy": {"dest": str(drifted), "content": "as wanted\n"},
        "tags": ["common"],
    }
    play = tmp_path / "play" / "system.yml"
    play.parent.mkdir()
    play.write_text(json.dumps([{"hosts": "all", "gather_facts": False, "tasks": [task]}]))
    return machine, play


def test_a_drifted_file_is_said_with_its_diff_struck_of_the_secret_it_holds_and_nothing_is_changed(
    made, tmp_path
) -> None:
    machine, play = _drifted(made, tmp_path)
    kept = (machine.home, machine.system, made.home / ".ssh", paths.home(REPO).root / "fleet")
    before, sent = _files(*kept), len(made.sent())
    rc, output = aw_at_a_terminal(
        "deploy", "--check", "delta", "echo",
        home=made.home,
        first_on_path=(made.root / SSH_FOLDER,),
        layer1=Layer1(play, {machine.identity: layer1_host(machine)}),
        size=(200, 50),
        timeout=180,
    )  # fmt: skip
    shown = CSI.sub("", output.decode(errors="replace")).replace("\r", "")
    assert rc == EXITS["done"], shown
    assert "would change: Set the file" in shown and "+as wanted" in shown and "-as it drifted " in shown, shown
    assert "so aw deploy echo would create it" in " ".join(shown.split()), shown
    records = [each.read() for each in jobs.listed(paths.jobs_dir(paths.home(REPO)))]
    [record] = [each for each in records if "--check" in each["command"]]
    log = Path(record["log"])
    assert "+as wanted" in log.read_text() and record["inputs"] == {} and record["locks"] == []
    for text in (shown, log.read_text(), json.dumps(record)):
        assert BECOME not in text and GITHUB not in text
    assert made.writes(sent) == [] and _files(*kept) == before
