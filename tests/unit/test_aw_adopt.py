"""A listed machine adopted by its first named deploy (card J7), or taken by its typed name (card J9), its key shown
and filed on the yes (card J8);
lib/claude_vm/engine/deploy.py's `adopting` and `_typed`, engine/configure.py's machine and engine/adoption.py's `kept`;
docs/architecture/engine/4-engine.md §16.4.

In this process, nothing started: the question's list of what changes, by the variables the machine's play is made from
(a switch kept for it, or the run's --set, among them; review 379); --only configure never asking; and `kept`, which
holds a changing read's targets to what the run's start decided, a VM always kept.

Against the fake Proxmox on E4's fleet folder, F30's stand-in machines listed in machines.yml, each reached as a listed
machine, its key filed under its listed identity, its marker read and written by J5's helper over the stand-in ssh in a
folder of the test's own that stands for / (marker.py's `stand_in`, which the kit's SWAPPED hands it by Layer1's
markers). In this process, `adopting` with --adopt and no terminal: a machine with no marker adopted, one another fleet
holds with no controller taken, one a controller holds and one unreadable refused (3); then two fleets take one machine
from each other in turn, each saying its line (M-9 section 3.4). In this process at a terminal (J9), each answer to the
typed name's question: the name takes another fleet's marker, an unreadable one and this fleet's that names a
controller, each line said before the write; Enter, a y, the name in capitals or with a control key leave one; a marker
changed while the name's or J7's y question waits is decided again; a directory at the name asks nothing. With no
terminal, an agent's run is refused each of those markers with no --adopt in its words, --adopt a controller's and an
unreadable one, and a fleet that reaches the machine as a second account is told that taking it takes it from the first
(point 24). Through `aw deploy pi` from an interactive shell: a question stopped (Ctrl-Z) and killed ends 143 with its
lock free; Enter refuses and changes nothing; `y` writes the three lines with this fleet's ID and configures the machine
in the same command; and for another fleet's machine (J9) the same stop and kill, Enter and a y leave it, the name piped
asks nothing, and the name typed takes and configures it. With no terminal: a y piped on standard input is no yes,
nothing changes and the machine has its end; --adopt adopts and configures; a second deploy asks nothing and writes no
marker; and a marker write that fails and a machine not reached are each named, ended and not configured, each locked as
a listed machine. Card J7d: --adopt beside --tags adopts and takes nothing, in this process and once through the
program, and an adopted machine's --tags runs that part alone. Card J7e: a whole configure writes the marker's
configured line; an adoption whose layer 1 fails, whose template step fails or that is stopped after its write is left
unfinished, and --tags is refused on it until a whole deploy finishes it. Card L21a: a run that may write no marker (a
controller's job) refuses an adoption and an unfinished one and changes an adopted one. In this process at a terminal
(J8): a machine with no key filed is reached by a first use whose key's fingerprint each question shows beside the
person's own known_hosts, and a y alone files it (and the vault keeps it, which a second computer's run takes); a no and
a failed read file nothing; this fleet's marker, and --adopt, ask for the key alone; layer 1's base refuses before any
question. A changed key is asked at a terminal with both keys shown, a y alone putting the new one in place of the old
in the file and the vault; every other road keeps the old and says one line, the configure step's reach too. With no
terminal, an unkeyed machine is never dialled. Through `aw deploy pi`, the fingerprint is shown and filed on the y; the
key-only question and a changed key's, stopped and killed, end 143 (a run that does not fails at once), and the changed
key's y replaces it and configures pi. deploy --check of a listed name (J8a), in this process and once through the
program, is an adoption's dry run: each question a terminal would be asked, said whole with its key's fingerprint, and
nothing filed or written.
"""

from __future__ import annotations

import asyncio
import dataclasses
import datetime
import json
import os
import re
import signal
import threading
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import harness
import pytest
from aw_kit import Layer1, environment, nested_aw, run_aw, stand_ins
from aw_machine import SSH_FOLDER, Machine, _made_up_key, also_takes, layer1_host, machine, ssh_stand_in
from fleet_fixture import Template
from harness import REPO
from pki import proxmox_pki
from test_aw_configure import TOUCHED, _tasks
from test_aw_create import _making, _open
from test_aw_hostkeys import RSA
from test_aw_run_lock import stood_lock
from vt import VT

from claude_vm.engine import adoption, claims, configure, create, deploy, fleet, login, routes, template
from claude_vm.fleet import hosts, overrides, paths, sealed
from claude_vm.fleet import record as fleet_record
from claude_vm.guest import marker, system
from claude_vm.hosts.model import Request
from claude_vm.runs import ask, locks, rundir
from claude_vm.runs import job as jobs
from claude_vm.schema.words import EXITS
from claude_vm.ssh import hostkeys, runner

OTHER = "0f1e2d3c-4b5a-4968-8776-a5b4c3d2e1f0"
CONTROLLER = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
THIRD = "5d6c7b8a-9f0e-4d1c-8b2a-3f4e5d6c7b8a"
TYPED = adoption.Asked.TYPED
QUESTION = b"Adopt pi into this fleet?"
KNOWN = Path(".ssh") / "agent-warehouse.known_hosts"
OWNER = (os.getuid(), os.getgid())
# ---------------------------------------------------------------- in this process ----


def test_the_question_lists_what_changes_by_the_variables_its_play_is_made_from(home) -> None:
    # Review 379's medium 1: a switch of the profile the fleet's settings keep for the machine, or the run's --set,
    # turns, and the question says it, so that "Nothing else of it is changed" is true.
    where = paths.home(REPO)
    paths.fleet_dir(where).mkdir(parents=True, exist_ok=True)
    pi = fleet.Target(kind=fleet.MACHINE, name="pi", identity="", host=fleet.LISTED, node="", vmid=0, user="pi")

    def asked(kept: str, *run: str) -> tuple[str, ...]:
        (paths.fleet_dir(where) / "settings.yml").write_text(kept)
        values = overrides.resolve(where, None, overrides.run_values(run, secrets=()))
        host = SimpleNamespace(home=where, environ=os.environ, values=values)
        return configure.changes(host, pi, configure.SYSTEM_PARTS)  # type: ignore[arg-type]

    plain = asked("dev_tools_install_docker: false\n")
    assert plain[: len(configure.CHANGES)] == tuple(text.format(user="pi") for text in configure.CHANGES)
    assert not any(name in text for text in plain for name in configure.SWITCHED), plain
    # X23 on the Pi: the list names what the play puts on every machine, the sign-in page's writer among it.
    assert any("sign-in page writer, a script in /usr/local/bin" in text for text in plain), plain
    turned = asked(
        f"machines:\n  {fleet.LISTED}/pi:\n    common_harden_ssh: true\n    common_masked_units: [snapd.service]\n",
        "common_apt_upgrade=true",
        "dev_tools_install_docker=true",
    )
    assert configure.CHANGES_IF["dev_tools_install_docker"] in turned and "Docker" not in " ".join(plain)
    assert turned[-3:] == (
        configure.SWITCHED["common_harden_ssh"],
        configure.SWITCHED["common_apt_upgrade"],
        configure.SWITCHED["common_masked_units"].format(value="snapd.service"),
    ), turned
    question = deploy.ADOPT.format(name="pi", path=marker.PATH, changes="  - x", key="")
    assert question.endswith("Adopt pi into this fleet? [y/N]") and marker.PATH in question


def test_only_configure_never_asks_at_a_terminal_and_the_chain_does(monkeypatch) -> None:
    # Review 379's medium 2: --only configure adopts by --adopt alone, whoever is at the terminal.
    monkeypatch.setattr(ask, "terminal", lambda: 0)
    assert deploy.asks(None) and deploy.asks(template.STAGE)
    assert not any(deploy.asks(stage) for stage in (configure.STAGE, deploy.STAGE, deploy.ALIASES))
    monkeypatch.setattr(ask, "terminal", lambda: None)
    assert not deploy.asks(None)


@dataclasses.dataclass(frozen=True)
class _Target:
    name: str
    kind: str


def test_kept_holds_a_changing_read_to_the_run_s_start_and_keeps_every_vm() -> None:
    fleet_id = "7c9e6679-7425-40de-944c-e07fc1f90ae7"
    vm, pi, nas, box = _Target("alpha", "vm"), *(_Target(name, "machine") for name in ("pi", "nas", "box"))
    reads = {
        "pi": marker.Absent(),
        "nas": marker.Fields(OTHER, marker.NONE, "0" * 64),
        "box": marker.Fields(fleet_id, marker.NONE, "1" * 64),
    }
    asked = dict.fromkeys(reads, adoption.Asked.PLAIN) | {"pi": adoption.Asked.YES}
    decided = adoption.Decided(fleet_record.first(fleet_id), reads, asked)
    # pi adopted on a y, box this fleet's; nas another fleet's with no answer that takes it; a machine not decided left.
    assert adoption.kept(decided, [vm, pi, nas, box, _Target("old", "machine")]) == (vm, pi, box)
    assert adoption.kept(None, [vm, pi]) == (vm,)


# ---------------------------------------------------------------- against the fake ----


@pytest.fixture
def pki(tmp_path):
    return proxmox_pki(tmp_path / "pki", key_usage=True)


# Made again on each worker that needs it, joining no group: the folder of the fleet whole_fleet copies.
EACH_WORKER = {"worker_fleet"}


@pytest.fixture(scope="module")
def worker_fleet(tmp_path_factory) -> Template:
    return Template(tmp_path_factory.mktemp("worker-fleet"))


@pytest.fixture
def made(home, tmp_path, pki, worker_fleet):
    yield from _making(home, tmp_path, pki, True, worker_fleet)


def _slash(one: Machine) -> Path:
    """The folder that stands for / on one, var/lib in it: where its marker's helper reads and writes."""
    root = one.directory / "slash"
    (root / "var" / "lib").mkdir(parents=True)
    (root / "etc").mkdir()
    (root / "etc" / "os-release").write_text("ID=debian\n")
    return root


def _marker(one: Machine) -> Path:
    return one.directory / "slash" / marker.PATH.lstrip("/")


def _listed(made, *names: str, unkeyed: tuple[str, ...] = ()) -> dict[str, Machine]:
    """names made stand-in machines, listed in machines.yml at their addresses and accounts, each key but unkeyed's
    filed under its listed identity in the product's known-hosts file, as J3's first use files one."""
    root = made.root
    found = {name: machine(root, name) for name in names}
    ssh_stand_in(root, found.values())
    text = "".join(f"{one.name}:\n  address: {one.address}\n  user: {one.account}\n" for one in found.values())
    (paths.fleet_dir(paths.home(REPO)) / "machines.yml").write_text(text)
    known = made.home / KNOWN
    known.parent.mkdir(parents=True, exist_ok=True)
    with known.open("a") as handle:
        handle.writelines(
            f"{runner.listed_identity(one.name)} {one.key}\n" for one in found.values() if one.name not in unkeyed
        )
    for one in found.values():
        _slash(one)
    return found


def _fleet_id() -> str:
    found = fleet_record.read(paths.home(REPO))
    assert found is not None
    return found.fleet


def _three(name: str, fleet_id: str) -> bytes:
    return f"adopted as {name} on {datetime.date.today().isoformat()}\nfleet={fleet_id}\ncontroller=none\n".encode()


def _four(name: str, fleet_id: str) -> bytes:
    """The marker of a machine whose first whole configure in fleet_id succeeded today (card J7e)."""
    return _three(name, fleet_id) + f"configured={datetime.date.today().isoformat()}\n".encode()


def _touched(one: Machine, part: str) -> bool:
    return (one.home / TOUCHED.format(part=part)).exists()


def _writes(one: Machine) -> int:
    """How many calls of the machine's sudo ran: the marker's writes, the swapped play's become off."""
    return len(one.sudo_calls())


@pytest.fixture
def job(made) -> Iterator[jobs.Job]:
    made_job = jobs.create(
        paths.jobs_dir(paths.home(REPO)), "deploy", "deploy pi", fleet.LISTED, ["pi"], {"kind": "terminal"}, True
    )
    rundir.make(made_job)
    yield made_job
    rundir.remove(made_job)
    jobs.drop(made_job)


def _stood(monkeypatch, machines: dict[str, Machine]) -> None:
    """J5's read and write of each of machines' markers, and J8's base read, in the folder that stands for its /
    (_slash), through the stand-in ssh, sudo the machine's own for a write."""
    roots = {runner.listed_identity(name): (str(one.directory / "slash"), *OWNER) for name, one in machines.items()}
    for verb, changes in (("read", False), ("write", True), ("base", False)):
        real = getattr(marker, verb)

        async def stood(job, target, *args, _real=real, _changes=changes, **more):
            more.update(stand_in=roots[target.identity], python="python3")
            if _changes:
                more["become_exe"] = "sudo"
            found = await _real(job, target, *args, **more)
            # A stand-in machine on a Mac says arm64, which no Linux machine does (review 493's F9).
            if isinstance(found, marker.Base) and found.machine == "arm64":
                return dataclasses.replace(found, machine="aarch64")
            return found

        monkeypatch.setattr(marker, verb, stood)
    stood_lock(monkeypatch, roots)


def _planted(machines: dict[str, Machine], **markers: bytes) -> None:
    """Each machine named a marker of the bytes given, root-only as J5's write leaves one."""
    for name, data in markers.items():
        _marker(machines[name]).parent.mkdir(mode=0o755, exist_ok=True)
        _marker(machines[name]).write_bytes(data)
        _marker(machines[name]).chmod(0o644)


def _adopting(
    job: jobs.Job, fleet_id: str, *names: str, configuring: configure.Plan | None = None, **asked: bool
) -> deploy.Adopting:
    """deploy.py's adopting in this process for names, the fleet's ID fleet_id, configuring the configure's plan (every
    part by default), asked as the Asked fields given say."""

    async def body() -> deploy.Adopting:
        ctx = SimpleNamespace(
            job=job, cancelled=asyncio.Event(), stopping=threading.Event(), emit=job.emit, shield=_open
        )
        where = paths.home(REPO)
        with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as opened:
            host = dataclasses.replace(opened, fleet=dataclasses.replace(opened.fleet, fleet=fleet_id))
            parts = configuring or configure.Plan()
            plan = deploy.Asked(None, names, create.Plan(), parts, machines=names, **asked)
            started = await deploy.adopting(ctx, host, plan)
            assert started is not None
            await started.held.ended()
            return started

    return asyncio.run(body())


def _walked(
    job: jobs.Job, fleet_id: str, *names: str, machines: tuple[str, ...], stop: bool = False, **asked: bool
) -> int:
    """deploy.py's walk in this process, a bare deploy of names, machines the listed ones, the fleet's ID fleet_id,
    asked as given, and where stop, stopped as a Ctrl-C stops it once a marker was written: its exit status."""
    written = marker.write

    async def body() -> int:
        ctx = SimpleNamespace(
            job=job, cancelled=asyncio.Event(), stopping=threading.Event(), emit=job.emit, shield=_open
        )

        async def stopped(*args: object, **more: object) -> marker.Changed:
            found = await written(*args, **more)  # type: ignore[arg-type]
            ctx.cancelled.set()
            return found

        if stop:
            marker.write = stopped  # type: ignore[assignment]
        where = paths.home(REPO)
        with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as opened:
            host = dataclasses.replace(opened, fleet=dataclasses.replace(opened.fleet, fleet=fleet_id))
            plan = deploy.Asked(None, names, create.Plan(), configure.Plan(), machines=machines, **asked)
            return await deploy.walk(ctx, host, plan)

    try:
        return asyncio.run(body())
    finally:
        marker.write = written  # type: ignore[assignment]


def _checking(
    job: jobs.Job, fleet_id: str, *names: str, configuring: configure.Plan | None = None, **asked: bool
) -> None:
    """deploy.py's checking in this process, deploy --check of names, the fleet's ID fleet_id, configuring the
    configure's plan (every part by default), asked as given."""

    async def body() -> None:
        ctx = SimpleNamespace(
            job=job, cancelled=asyncio.Event(), stopping=threading.Event(), emit=job.emit, shield=_open
        )
        where = paths.home(REPO)
        with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as opened:
            host = dataclasses.replace(opened, fleet=dataclasses.replace(opened.fleet, fleet=fleet_id))
            parts = configuring or configure.Plan()
            plan = deploy.Asked(None, names, create.Plan(), parts, check=True, machines=names, **asked)
            await deploy.checking(ctx, host, plan)

    asyncio.run(body())


def _configured(job: jobs.Job, fleet_id: str, name: str) -> tuple[configure.Configured, ...]:
    """configure.configure in this process of the listed machine name, whose marker the run's start read as this
    fleet's (fleet_id), as a deploy's configure link runs after adopting."""

    async def body() -> tuple[configure.Configured, ...]:
        ctx = SimpleNamespace(
            job=job, cancelled=asyncio.Event(), stopping=threading.Event(), emit=job.emit, shield=_open
        )
        where = paths.home(REPO)
        read = {name: marker.Fields(fleet_id, marker.NONE, "0" * 64)}
        decided = adoption.Decided(fleet_record.first(fleet_id), read, {name: adoption.Asked.PLAIN})
        with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as opened:
            host = dataclasses.replace(opened, fleet=dataclasses.replace(opened.fleet, fleet=fleet_id))
            return await configure.configure(ctx, host, (name,), configure.Plan(decided=decided))

    return asyncio.run(body())


def _deciding(job: jobs.Job, fleet_id: str, name: str) -> login.Deciding | None:
    """login.py's deciding in this process for the listed machine name, the fleet's ID fleet_id, with no terminal."""

    async def body() -> login.Deciding | None:
        ctx = SimpleNamespace(
            job=job, cancelled=asyncio.Event(), stopping=threading.Event(), emit=job.emit, shield=_open
        )
        where = paths.home(REPO)
        with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as opened:
            host = dataclasses.replace(opened, fleet=dataclasses.replace(opened.fleet, fleet=fleet_id))
            asked = login.Asked((name,), None, False, (), False, False, machines=(name,))
            decided = await login.deciding(ctx, host, await routes.settle(ctx, host, vms=False), asked)
            if decided is not None:
                await decided.held.ended()
            return decided

    return asyncio.run(body())


def _reports(heard: list[jobs.Event]) -> list[str]:
    return [event.text for event in heard if event.kind == "report"]


def _vault(**keep: hostkeys.Key) -> dict[str, tuple[str, ...]]:
    """The host keys the fleet's vault holds, by identity, once each of keep is kept under its listed identity."""
    where = paths.home(REPO)
    with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as opened:
        assert opened.vault_key is not None
        for name, key in keep.items():
            sealed.keep_host_keys(where, opened.vault_key, runner.listed_identity(name), [key.text])
        return dict(sealed.host_keys(where, opened.vault_key))


HELD_BY = f"controller={CONTROLLER}\n".encode()
UNKNOWN = b"adopted as old, by a release this one does not know\n"


def test_adopt_with_no_terminal_takes_an_unmarked_machine_and_another_fleet_s_and_two_fleets_take_turns(
    made, job, engine_guard, monkeypatch
) -> None:
    # --adopt covers a machine with no marker and one another fleet holds with no controller (the owner's word of
    # 2026-11-19), never one a controller holds or one that cannot be read; then fleet B takes pi with --adopt, and A
    # takes it back, each run its line and a marker of its own fleet's (M-9 section 3.4).
    machines = _listed(made, "pi", "nas", "box", "old")
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _stood(monkeypatch, machines)
    mine = _fleet_id()
    box = f"adopted as box on 2026-12-01\nfleet={OTHER}\n".encode() + HELD_BY
    _planted(machines, nas=_three("nas", OTHER), box=box, old=UNKNOWN)
    heard: list[jobs.Event] = []
    job.listen(heard.append)

    first = _adopting(job, mine, "pi", "nas", "box", "old", adopt=True)
    outcomes = [(decision.relation, decision.outcome) for decision in first.decisions]
    assert outcomes == [
        (adoption.Relation.ABSENT, adoption.Outcome.ADOPT),
        (adoption.Relation.OTHER_FLEET, adoption.Outcome.ADOPT),
        (adoption.Relation.OTHER_FLEET_CONTROLLER, adoption.Outcome.REFUSE),
        (adoption.Relation.UNREADABLE, adoption.Outcome.REFUSE),
    ], [decision.sentence for decision in first.decisions]
    assert adoption.run_exit(first.decisions, failed=first.failed) == EXITS["machine_refused"] and first.failed == 0
    assert [_marker(machines[name]).read_bytes() for name in ("pi", "nas")] == [_three("pi", mine), _three("nas", mine)]
    assert _marker(machines["box"]).read_bytes().endswith(HELD_BY)
    assert [_writes(machines[name]) > 0 for name in ("pi", "nas", "box", "old")] == [True, True, False, False]
    said = _reports(heard)
    assert f"nas: taken from fleet {OTHER}, no controller (--adopt), into this fleet, {mine}." in said, said
    assert any(text.startswith("box: its marker says fleet") and "--adopt does not take it" in text for text in said)
    assert any(text.startswith("old: its marker cannot be read (content)") for text in said), said
    for taker, giver in ((OTHER, mine), (mine, OTHER)):
        del heard[:]
        turn = _adopting(job, taker, "pi", adopt=True)
        assert [decision.relation for decision in turn.decisions] == [adoption.Relation.OTHER_FLEET]
        assert adoption.run_exit(turn.decisions) == EXITS["done"]
        assert _marker(machines["pi"]).read_bytes() == _three("pi", taker)
        line = f"pi: taken from fleet {giver}, no controller (--adopt), into this fleet, {taker}."
        assert line in _reports(heard), heard


def test_adopt_beside_tags_takes_no_machine_whose_first_configure_it_would_cut_and_keeps_an_adopted_one(
    made, job, engine_guard, monkeypatch
) -> None:
    # Card J7d (review 526): --tags beside --adopt adopts no machine and takes none from another fleet, since its first
    # configure in this fleet is whole; each is refused (3) naming the line that adopts it, and that the run's --set
    # values are not in it (review 528's L2), its marker untouched and nothing written; a machine this fleet's marker
    # names goes on; five parts, all but tailscale, are refused too (L1); all six are a whole configure. Review 528's
    # L3: --check beside --tags lists what the whole configure changes, a switch kept for pi among it. Card J7e: old,
    # this fleet's marker with no configured line, is an unfinished adoption, refused as an adoption is, naming the
    # plain deploy that configures it whole; box's says its first whole configure succeeded.
    machines = _listed(made, "pi", "nas", "box", "old")
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _stood(monkeypatch, machines)
    mine = _fleet_id()
    _planted(machines, nas=_three("nas", OTHER), box=_four("box", mine), old=_three("old", mine))
    kept = paths.fleet_dir(paths.home(REPO)) / "settings.yml"
    prior = kept.read_text() if kept.exists() else ""
    assert "machines:" not in prior, prior
    kept.write_text(f"{prior}machines:\n  {fleet.LISTED}/pi:\n    common_harden_ssh: true\n")
    heard: list[jobs.Event] = []
    job.listen(heard.append)
    _checking(job, mine, "pi", configuring=configure.Plan.read("claude_code"))
    [checked] = [event.text for event in heard if event.kind == "end"]
    assert configure.SWITCHED["common_harden_ssh"] in checked and "Adopt pi into this fleet?" in checked, checked
    heard[:] = []
    tags = dataclasses.replace(configure.Plan.read("common"), asked={"set": ["common_apt_upgrade=true"]})
    started = _adopting(job, mine, "pi", "nas", "box", "old", configuring=tags, adopt=True)
    outcomes = [(decision.relation, decision.outcome) for decision in started.decisions]
    assert outcomes == [
        (adoption.Relation.ABSENT, adoption.Outcome.REFUSE),
        (adoption.Relation.OTHER_FLEET, adoption.Outcome.REFUSE),
        (adoption.Relation.EQUAL, adoption.Outcome.CHANGE),
        (adoption.Relation.EQUAL, adoption.Outcome.REFUSE),
    ], [decision.sentence for decision in started.decisions]
    assert adoption.run_exit(started.decisions, failed=started.failed) == EXITS["machine_refused"]
    named = [SimpleNamespace(name=name, kind=fleet.MACHINE) for name in machines]
    assert [each.name for each in adoption.kept(started.decided, named)] == ["box"]
    assert not _marker(machines["pi"]).exists() and _marker(machines["nas"]).read_bytes() == _three("nas", OTHER)
    assert _marker(machines["old"]).read_bytes() == _three("old", mine)
    assert [_writes(one) for one in machines.values()] == [0, 0, 0, 0]
    said = _reports(heard)
    before, after = (re.escape(part) for part in deploy.UNFINISHED.format(name="old", line="\0").split("\0"))
    again = re.escape(claims.SET_AGAIN.format(settings="common_apt_upgrade"))
    unfinished = re.compile(rf"{before}\S*aw deploy old{after}{again}")
    assert [bool(unfinished.fullmatch(text)) for text in said if text.startswith("old:")] == [True], said
    # Review 529's L1: --check beside the same --tags says that the run it checks refuses old, naming the whole line.
    heard[:] = []
    _checking(job, mine, "old", configuring=tags)
    [checked] = [event.text for event in heard if event.kind == "end"]
    before, after = (re.escape(part) for part in deploy.CHECK_UNFINISHED.format(name="old", line="\0").split("\0"))
    assert re.fullmatch(rf"{before}\S*aw deploy old{after}{again}", checked), checked
    assert _marker(machines["old"]).read_bytes() == _three("old", mine) and _writes(machines["old"]) == 0
    for name in ("pi", "nas"):
        before, after = (re.escape(part) for part in deploy.WHOLE_FIRST.format(name=name, line="\0").split("\0"))
        adopts = re.escape(f"deploy {name} --adopt")
        again = re.escape(claims.SET_AGAIN.format(settings="common_apt_upgrade"))
        refused = re.compile(rf"{before}\S*aw {adopts}{after}{again}")
        assert [bool(refused.fullmatch(text)) for text in said if text.startswith(f"{name}:")] == [True], said
    assert configure.CONFIGURE_ROLES[-1] == "tailscale"
    five = configure.Plan.read(",".join(configure.CONFIGURE_ROLES[:-1]))
    cut = _adopting(job, mine, "pi", configuring=five, adopt=True)
    assert [each.outcome for each in cut.decisions] == [adoption.Outcome.REFUSE], cut.decisions
    assert not _marker(machines["pi"]).exists() and _writes(machines["pi"]) == 0
    whole = configure.Plan.read(",".join(configure.CONFIGURE_ROLES))
    again = _adopting(job, mine, "pi", configuring=whole, adopt=True)
    assert [each.outcome for each in again.decisions] == [adoption.Outcome.ADOPT]
    assert _marker(machines["pi"]).read_bytes() == _three("pi", mine)


def test_a_run_that_may_write_no_marker_refuses_an_adoption_and_an_unfinished_one_and_changes_an_adopted_one(
    made, job, engine_guard, monkeypatch
) -> None:
    # Card L21a (review 543's round, ruling F7): a controller's job (deploy.Asked.marking false) never writes a
    # marker: pi, with none, refused though --adopt asks (deploy.py's write at its adoption); old, this fleet's with
    # no configured line, refused before its whole configure (configure.py's _finished write); box goes on.
    machines = _listed(made, "pi", "box", "old")
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _stood(monkeypatch, machines)
    mine = _fleet_id()
    _planted(machines, box=_four("box", mine), old=_three("old", mine))
    heard: list[jobs.Event] = []
    job.listen(heard.append)
    started = _adopting(job, mine, "pi", "box", "old", adopt=True, marking=False)
    outcomes = [(decision.relation, decision.outcome) for decision in started.decisions]
    assert outcomes == [
        (adoption.Relation.ABSENT, adoption.Outcome.REFUSE),
        (adoption.Relation.EQUAL, adoption.Outcome.CHANGE),
        (adoption.Relation.EQUAL, adoption.Outcome.REFUSE),
    ], [decision.sentence for decision in started.decisions]
    named = [SimpleNamespace(name=name, kind=fleet.MACHINE) for name in machines]
    assert [each.name for each in adoption.kept(started.decided, named)] == ["box"]
    assert not _marker(machines["pi"]).exists() and _marker(machines["old"]).read_bytes() == _three("old", mine)
    assert [_writes(one) for one in machines.values()] == [0, 0, 0]
    said = [text for text in _reports(heard) if text.startswith(("pi:", "old:"))]
    assert sorted(said) == [deploy.MARKED_AT_THE_COMPUTER.format(name=name) for name in ("old", "pi")], said


def test_a_marker_written_by_a_run_whose_configure_never_came_is_unfinished_and_tags_is_refused_on_it(
    made, job, engine_guard, monkeypatch
) -> None:
    # Card J7e, review 528's two roads, in this process: a bare deploy of a VM and pi whose template step fails, and one
    # of pi stopped right after its marker's write, each leave pi this fleet's marker with no configured line and no
    # part run; --tags common beside it is then refused (3) as an adoption's is, naming aw deploy pi.
    machines = _listed(made, "pi", "nas")
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _stood(monkeypatch, machines)
    mine = _fleet_id()

    async def unbuilt(ctx, host, terminal):
        return EXITS["failed"]

    monkeypatch.setattr(deploy, "_template", unbuilt)
    assert _walked(job, mine, "zeta", "pi", machines=("pi",), adopt=True) == EXITS["failed"]
    assert _walked(job, mine, "nas", machines=("nas",), stop=True, adopt=True) == EXITS["cancelled"]
    for name, one in machines.items():
        assert _marker(one).read_bytes() == _three(name, mine), name
        assert not any(_touched(one, part) for part in system.PARTS), name
    tags = configure.Plan.read("common")
    refused = _adopting(job, mine, "pi", "nas", configuring=tags)
    assert [decision.outcome for decision in refused.decisions] == [adoption.Outcome.REFUSE] * 2
    assert all("no whole configure of it has yet succeeded" in each.sentence for each in refused.decisions)


TAKE = "Type {name} to take it, or press Enter to leave it"


def test_finished_writes_the_configured_line_after_six_parts_alone_and_a_read_or_write_that_fails_fails_the_machine(
    monkeypatch,
) -> None:
    # Review 529's L2 and H1, Configuring._finished in this process, the marker's read and write stood in for: a
    # configure of fewer than the six parts writes nothing; a start read of this fleet's finished marker reads nothing
    # again; another fleet's finished marker at the start (a take) is finished here; a read again that fails (UNREAD)
    # and a write refused (UNMARKED) each fail the machine, its own, naming aw deploy pi.
    mine, day = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b", datetime.date(2026, 12, 1)
    pi = fleet.Target(kind=fleet.MACHINE, name="pi", identity="", host=fleet.LISTED, node="", vmid=0, user="pi")
    calls: list[str] = []
    answers: dict[str, object] = {}

    async def read(job: object, reached: object, *, env: object) -> object:
        calls.append("read")
        return answers["read"]

    async def write(job: object, reached: object, data: bytes, *, env: object, password: object) -> object:
        calls.append(data.decode())
        return answers["write"]

    monkeypatch.setattr(marker, "read", read)
    monkeypatch.setattr(marker, "write", write)
    ours = marker.Fields(mine, marker.NONE, adopted=day)

    def finished(parts: tuple[str, ...], start: object, now: object = ours, wrote: object = None) -> list[str]:
        made = object.__new__(configure.Configuring)
        held = fleet_record.first(mine)
        decided = adoption.Decided(held, {"pi": start}, {"pi": adoption.Asked.ADOPT})  # type: ignore[dict-item]
        plan = SimpleNamespace(decided=decided, parts=parts, asked={})
        host = SimpleNamespace(environ={}, password=None, held=None)
        for key, value in {"target": pi, "plan": plan, "host": host, "ctx": SimpleNamespace(job=None)}.items():
            object.__setattr__(made, key, value)
        answers.update(read=now, write=wrote or marker.Done(True))
        del calls[:]
        asyncio.run(made._finished(SimpleNamespace()))
        return list(calls)

    six, today = configure.CONFIGURE_ROLES, datetime.date.today().isoformat()
    four = f"adopted as pi on 2026-12-01\nfleet={mine}\ncontroller=none\nconfigured={today}\n"
    assert finished(six[:-1], marker.Absent()) == [] and finished(("common",), ours) == []
    assert finished(six, marker.Absent()) == ["read", four]
    assert finished(six, marker.Fields(mine, marker.NONE, configured=day)) == []
    assert finished(six, marker.Fields(OTHER, marker.NONE, configured=day)) == ["read", four]
    assert finished(six, marker.Absent(), now=marker.Fields(OTHER, marker.NONE)) == ["read"]
    for now, wrote, sentence, why in (
        (marker.NotReached("the machine did not answer"), None, configure.UNREAD, "the machine did not answer"),
        (ours, marker.Refused(1, "not-root-only"), configure.UNMARKED, "not-root-only"),
    ):
        with pytest.raises(configure.Failed) as failed:
            finished(six, marker.Absent(), now=now, wrote=wrote)
        head, tail = sentence.format(name="pi", line="\0", why=why).split("\0")
        text = failed.value.sentence
        assert failed.value.own and text.startswith(head) and "aw deploy pi" in text and tail in text, text


def test_at_a_terminal_the_typed_name_alone_takes_each_marker_it_is_asked_for_after_the_line_that_says_from_what(
    made, job, engine_guard, monkeypatch
) -> None:
    # Card J9, in this process, each answer a person types: another fleet's machine taken by its name (spaces and tabs
    # around it trimmed), and left by Enter, a y, the name in capitals, the name with a control key (VT) after it and
    # with a Unicode space before it (review 382, M3 and L4); an unreadable marker taken by its name; this fleet's
    # marker that names a controller taken back to controller none; a directory at the marker's name asks nothing and
    # is named for removal; a machine with no marker adopted on J7's y. Each line, which says what it takes the machine
    # from, is said before its marker is written (on the y's road too). A marker written while either question waits
    # is not taken by the answer and is decided again as the run was asked: another fleet's made a third's, another
    # fleet's removed (not adopted by the name, as a y would), and a marker written while the y waits (review 382, H1);
    # by J6a's token, the bytes read, another fleet's rewritten with the same IDs and an unreadable one replaced by
    # other unreadable bytes (review 381, M3). A machine not reached at the read again is named, failed and not
    # decided (review 385).
    named = ("pi", "nas", "box", "old", "held", "gone", "swap", "vanish", "caps", "ctl", "nbsp", "fresh", "late")
    named += ("same", "bytes", "drop")
    machines = _listed(made, *named)
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _stood(monkeypatch, machines)
    mine = _fleet_id()
    ours = f"adopted as held on 2026-12-01\nfleet={mine}\n".encode() + HELD_BY
    held_by_g = ("pi", "nas", "box", "swap", "vanish", "caps", "ctl", "nbsp", "drop")
    others = {name: _three(name, OTHER) for name in held_by_g}
    others["same"] = f"adopted as same on 2026-01-02\nfleet={OTHER}\ncontroller=none\n".encode()
    _planted(machines, **others, old=UNKNOWN, held=ours, bytes=UNKNOWN)
    _marker(machines["gone"]).mkdir(parents=True)
    heard: list[jobs.Event] = []
    job.listen(heard.append)
    written_at: dict[str, int] = {}
    writing = marker.write

    names = {runner.listed_identity(name): name for name in machines}

    async def watched(job, target, *args, **more):
        written_at[names[target.identity]] = len(_reports(heard))
        return await writing(job, target, *args, **more)

    monkeypatch.setattr(marker, "write", watched)
    reading, read_of = marker.read, {name: 0 for name in machines}

    async def dropped(job, target, *args, **more):
        read_of[names[target.identity]] += 1
        if (names[target.identity], read_of["drop"]) == ("drop", 2):
            return marker.NotReached("it stopped answering")
        return await reading(job, target, *args, **more)

    monkeypatch.setattr(marker, "read", dropped)
    typed = {
        "pi": " pi\t",
        "nas": "",
        "box": "y",
        "old": "old",
        "held": "held",
        "swap": "swap",
        "vanish": "vanish",
        "caps": "CAPS",
        "ctl": "ctl\x0b",
        "nbsp": "\u00a0nbsp",
        "fresh": "y",
        "late": "y",
        "same": "same",
        "bytes": "bytes",
        "drop": "drop",
    }
    meanwhile = {
        "swap": lambda at: at.write_bytes(_three("swap", THIRD)),
        "vanish": lambda at: at.unlink(),
        "late": lambda at: _planted(machines, late=_three("late", OTHER)),
        "same": lambda at: at.write_bytes(_three("same", OTHER)),
        "bytes": lambda at: at.write_bytes(UNKNOWN + b"and more\n"),
    }
    questions: dict[str, str] = {}

    async def answered(ctx, question, default, *_, machine=None, **__):
        name = names[machine]
        questions[name] = question
        assert default == ("n" if name in ("fresh", "late") else "")
        if name in meanwhile:
            meanwhile[name](_marker(machines[name]))
        return typed[name]

    monkeypatch.setattr(ask, "ask", answered)
    started = _adopting(job, mine, *machines, terminal=True)
    assert sorted(questions) == sorted(typed)
    for name, question in questions.items():
        last = "Adopt {name} into this fleet? [y/N]" if name in ("fresh", "late") else TAKE
        assert question.endswith("\n" + last.format(name=name)) and "  - " in question, question
    assert f"fleet {OTHER}, controller none" in questions["pi"] and mine in questions["pi"], questions["pi"]
    assert f"A machine is in one fleet at a time: taking it takes it from fleet {OTHER}" in questions["nas"]
    back = "but for its name typed at a terminal or a run with --adopt, either of which takes it back."
    assert back in questions["nas"], questions["nas"]
    assert f"controller {CONTROLLER}" in questions["held"] and "(content)" in questions["old"]
    decisions = dict(zip(named[:-1], started.decisions, strict=True))
    taken = [name for name, decision in decisions.items() if decision.outcome is adoption.Outcome.ADOPT]
    assert taken == ["pi", "old", "held", "fresh"], {name: each.sentence for name, each in decisions.items()}
    how = {name: started.decided.asked[name] for name in taken}
    assert how == {"pi": TYPED, "old": TYPED, "held": TYPED, "fresh": adoption.Asked.YES}
    assert adoption.run_exit(started.decisions) == EXITS["machine_refused"] and started.failed == 1
    assert "drop: not reached, so nothing was changed on it: it stopped answering" in _reports(heard)
    assert "drop" not in started.decided.asked and _marker(machines["drop"]).read_bytes() == others["drop"]
    for name in taken:
        assert _marker(machines[name]).read_bytes() == _three(name, mine), name
    left = ("nas", "box", "caps", "ctl", "nbsp")
    assert all(_marker(machines[name]).read_bytes() == others[name] for name in left)
    assert [decisions[name].relation for name in left] == [adoption.Relation.OTHER_FLEET] * len(left)
    assert _marker(machines["swap"]).read_bytes() == _three("swap", THIRD) and not _marker(machines["vanish"]).exists()
    assert _marker(machines["late"]).read_bytes() == _three("late", OTHER)
    assert _marker(machines["same"]).read_bytes() == _three("same", OTHER)
    assert _marker(machines["bytes"]).read_bytes() == UNKNOWN + b"and more\n"
    assert [decisions[name].relation for name in ("same", "bytes")] == [
        adoption.Relation.OTHER_FLEET,
        adoption.Relation.UNREADABLE,
    ]
    stale = "{}: its marker changed while the question was asked, so the answer takes nothing; it is decided again."
    assert all(stale.format(name) in _reports(heard) for name in meanwhile), _reports(heard)
    assert f"fleet {THIRD}" in decisions["swap"].sentence, decisions["swap"].sentence
    assert decisions["vanish"].relation is adoption.Relation.ABSENT, decisions["vanish"].sentence
    assert f"fleet {OTHER}" in decisions["late"].sentence and mine in decisions["late"].sentence
    assert _marker(machines["gone"]).is_dir() and sorted(written_at) == sorted(taken)
    assert [_writes(machines[name]) > 0 for name in machines] == [name in taken for name in machines]
    # Card J21 (X77's g5): each take's sentence is said once its marker's write is done, never before it.
    sentences = {
        "pi": f"pi: taken from fleet {OTHER}, no controller (its name typed), into this fleet, {mine}.",
        "old": f"old: taken into this fleet, {mine} (its name typed), from a marker that could not be read (content).",
        "held": f"held: taken from fleet {mine}, controller {CONTROLLER} (its name typed), into this fleet, {mine},"
        " controller none.",
        "fresh": f"fresh: adopted into this fleet, {mine}: it carried no marker.",
    }
    reports = _reports(heard)
    for name, sentence in sentences.items():
        at = written_at[name]
        assert sentence not in reports[:at] and sentence in reports[at:], (name, reports)
    assert decisions["nas"].sentence.endswith("type nas when it asks.") and "A y" not in decisions["nas"].sentence
    assert "A y does not take it: a machine is in one fleet at a time" in decisions["box"].sentence
    gone = decisions["gone"]
    assert gone.question is adoption.Question.REFUSED and "Remove that by hand" in gone.sentence, gone.sentence


def test_no_unattended_run_and_no_agent_gets_past_what_the_typed_name_takes_and_a_second_account_is_told_point_24(
    made, job, engine_guard, monkeypatch
) -> None:
    # Card J9: an agent's tool is refused each marker the typed name takes, asked nothing even where a terminal is
    # said to be there, told the terminal's way and never --adopt; --adopt is refused a controller's marker of this
    # fleet and an unreadable one; a fleet whose machines.yml reaches the machine as a second account is refused it,
    # told that taking it takes it from the first (point 24).
    machines = _listed(made, "pi", "nas", "box", "old", "held")
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _stood(monkeypatch, machines)
    mine = _fleet_id()
    ours = f"adopted as held on 2026-12-01\nfleet={mine}\n".encode() + HELD_BY
    box = f"adopted as box on 2026-12-01\nfleet={OTHER}\n".encode() + HELD_BY
    _planted(machines, pi=_three("pi", mine), nas=_three("nas", OTHER), box=box, old=UNKNOWN, held=ours)
    heard: list[jobs.Event] = []
    job.listen(heard.append)

    async def never(*_, **__):
        raise AssertionError("an agent's run is asked nothing")

    monkeypatch.setattr(ask, "ask", never)
    agent = _adopting(job, mine, "nas", "box", "old", "held", agent=True, terminal=True)
    assert {decision.outcome for decision in agent.decisions} == {adoption.Outcome.REFUSE}
    for name, decision in zip(("nas", "box", "old", "held"), agent.decisions, strict=True):
        assert "An agent's tool never adopts or takes a machine: " in decision.sentence, decision.sentence
        assert decision.sentence.endswith(f"at a terminal and type {name} when it asks."), decision.sentence
    assert not any("--adopt" in text for text in _reports(heard)), _reports(heard)
    script = _adopting(job, mine, "held", "old", adopt=True)
    assert [decision.outcome for decision in script.decisions] == [adoption.Outcome.REFUSE] * 2
    assert all("--adopt does not take it: " in decision.sentence for decision in script.decisions)
    assert not any(_writes(one) for one in machines.values())
    # The second person's fleet lists pi as an account of their own; the marker is the machine's, the first fleet's.
    also_takes(made.root, machines["pi"], "owner2")
    machines_yml = paths.fleet_dir(paths.home(REPO)) / "machines.yml"
    machines_yml.write_text(f"pi:\n  address: {machines['pi'].address}\n  user: owner2\n")
    second = _adopting(job, OTHER, "pi")
    [refused] = second.decisions
    assert (refused.relation, refused.outcome, second.failed) == (
        adoption.Relation.OTHER_FLEET,
        adoption.Outcome.REFUSE,
        0,
    )
    assert f"A machine is in one fleet at a time, so taking it takes it from fleet {mine}: " in refused.sentence
    assert _marker(machines["pi"]).read_bytes() == _three("pi", mine)


def test_at_a_terminal_a_first_use_shows_the_key_s_fingerprint_and_a_y_alone_files_it(
    made, job, engine_guard, monkeypatch
) -> None:
    # Card J8 (X23 cases 5, 6 and 8), in this process at a terminal, every machine with no key filed here: the
    # question shows the fingerprint of the key the first use took, beside what your own known_hosts holds for the
    # address (the same key, another of its type, one of another type alone, or none); a y files it under the identity
    # and keeps it in the vault, Enter files nothing; a machine whose marker says this fleet (a second computer's) is
    # asked for the key alone, and its no files nothing; a marker read that fails and a base layer 1 refuses ask
    # nothing and file nothing. Then --adopt at a terminal asks for the key alone too (review 493's F1); with no
    # terminal, an unkeyed machine is never dialled; and a second computer takes the vault's keys, asked nothing.
    named = ("pi", "nas", "box", "old", "seen", "diff", "rsa", "floor", "arm")
    machines = _listed(made, *named, "lone", "solo", unkeyed=(*named, "lone", "solo"))
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _stood(monkeypatch, machines)
    mine = _fleet_id()
    _planted(machines, box=_three("box", mine), old=_three("old", mine))
    product, pi = made.home / KNOWN, machines["pi"]
    # Review 493's F8: a key of another type alone in your own file is said.
    (made.home / ".ssh" / "known_hosts").write_text(
        f"{machines['seen'].address} {machines['seen'].key}\n{machines['diff'].address} {pi.key}\n"
        f"{machines['rsa'].address} {RSA.text}\n"
    )
    names = {runner.listed_identity(name): name for name in machines}
    reading, basing = marker.read, marker.base

    async def floored(job, target, *args, **more):
        found = await reading(job, target, *args, **more)
        floor = marker.NotReached("its Python is 3.9.2, older than the helper's floor")
        return floor if names[target.identity] == "floor" else found

    async def armed(job, target, *args, **more):
        found = await basing(job, target, *args, **more)
        return marker.Base(("debian",), "armv7l", 32) if names[target.identity] == "arm" else found

    monkeypatch.setattr(marker, "read", floored)
    monkeypatch.setattr(marker, "base", armed)
    answers = {"pi": "y", "nas": "", "box": "y", "old": "n", "seen": "y", "diff": "", "rsa": ""}
    questions: dict[str, str] = {}

    async def answered(ctx, question, default, *_, machine=None, **__):
        questions[names[machine]] = question
        return answers[names[machine]]

    monkeypatch.setattr(ask, "ask", answered)
    heard: list[jobs.Event] = []
    job.listen(heard.append)
    started = _adopting(job, mine, *named, terminal=True)
    said = _reports(heard)
    assert sorted(questions) == sorted(answers), said
    fingerprints = {name: hostkeys.parse(one.key).fingerprint for name, one in machines.items()}
    for name, question in questions.items():
        shown = f"Its SSH host key, as it answered this run, is ssh-ed25519 {fingerprints[name]}"
        assert shown in question and f"under {runner.listed_identity(name)} in" in question, question
    assert questions["pi"].endswith("Adopt pi into this fleet? [y/N]") and "known_hosts holds" not in questions["pi"]
    assert questions["box"].endswith("File this key for box and go on? [y/N]"), questions["box"]
    assert f"the key your own ~/.ssh/known_hosts holds for {machines['seen'].address}." in questions["seen"]
    other = f"holds another key of that type for {machines['diff'].address}, {fingerprints['pi']}: compare both"
    assert other in questions["diff"], questions["diff"]
    alone = f"holds for {machines['rsa'].address} a key of another type alone, ssh-rsa, which this run was not offered"
    assert alone in questions["rsa"], questions["rsa"]
    filed = {name: hostkeys.kept(product, runner.listed_identity(name)) for name in named}
    assert {name for name, keys in filed.items() if keys} == {"pi", "box", "seen"}, filed
    assert all(filed[name] == (hostkeys.parse(machines[name].key),) for name in ("pi", "box", "seen"))
    assert [name for name in named if _marker(machines[name]).exists()] == ["pi", "box", "old", "seen"]
    assert _marker(pi).read_bytes() == _three("pi", mine) and _marker(machines["seen"]).read_bytes() == _three(
        "seen", mine
    )
    assert sorted(started.decided.reads) == ["box", "diff", "nas", "pi", "rsa", "seen"] and started.failed == 3
    assert "old: its SSH host key was not filed, so nothing was changed on it." in said, said
    assert (
        "floor: not reached, so nothing was changed on it: its Python is 3.9.2, older than the helper's floor" in said
    )
    refused = "arm cannot be configured: it is armv7l, and Claude Code runs on x86_64 and aarch64 alone; its userland"
    assert any(text.startswith(refused) for text in said), said
    # Review 493's F1: --adopt at a terminal, of a machine with no key filed and no marker, asks for the key alone,
    # its fingerprint shown: a no files nothing and writes no marker, a y files the key and writes the marker.
    answers.update(lone="n", solo="y")
    adopted = _adopting(job, mine, "lone", "solo", adopt=True, terminal=True)
    for name in ("lone", "solo"):
        assert questions[name].endswith(f"File this key for {name} and go on? [y/N]"), questions[name]
        assert f"is ssh-ed25519 {fingerprints[name]}" in questions[name], questions[name]
    assert adopted.failed == 1 and not hostkeys.kept(product, runner.listed_identity("lone"))
    assert hostkeys.kept(product, runner.listed_identity("solo")) == (hostkeys.parse(machines["solo"].key),)
    assert not _marker(machines["lone"]).exists() and _marker(machines["solo"]).read_bytes() == _three("solo", mine)
    # With no terminal: nas, whose key is still filed nowhere, is not dialled, and its line says the way.
    before, heard[:] = len(machines["nas"].calls()), []
    alone = _adopting(job, mine, "nas", adopt=True)
    assert alone.failed == 1 and len(machines["nas"].calls()) == before and not filed["nas"]
    [unkeyed] = [text for text in _reports(heard) if text.startswith("nas:")]
    assert unkeyed.startswith("nas: no SSH host key of it is filed here, and this run files none") and (
        unkeyed.endswith("aw deploy nas at a terminal, which shows the fingerprint and files the key on your y.")
    ), unkeyed
    # A second computer of the fleet's: the vault keeps each key a y filed, and its run takes them before a first use.
    product.write_text("")
    again = _adopting(job, mine, "pi", "box", "seen")
    assert again.failed == 0 and {decision.relation for decision in again.decisions} == {adoption.Relation.EQUAL}, said
    assert all(filed[name] == hostkeys.kept(product, runner.listed_identity(name)) for name in ("pi", "box", "seen"))


def test_check_is_an_adoption_s_dry_run_saying_each_question_whole_and_filing_and_writing_nothing(
    made, job, engine_guard, monkeypatch
) -> None:
    # Card J8a (J8's Note of 2026-12-07, review 493's F5): deploy --check of a listed name says what a deploy at a
    # terminal would ask of it, whole: the adoption's list with the key's fingerprint where no key is filed (pi), the
    # key alone where its marker says this fleet (box), the typed name's question for another fleet's (nas), nothing
    # for one adopted and keyed (done); a base layer 1 refuses is said (arm); a key the vault keeps is said filed
    # unasked (kept), and another than the vault's asked of (moved), but one of another type, which the real run holds
    # the connection to (typed, review 511's F11). Nobody is asked, no key is filed here or in the vault, no marker is
    # written and no sudo runs; an agent's check dials no machine whose key is filed nowhere here. With --adopt (F1)
    # the line names --adopt, says the adoption and the fleet it takes a machine from, then the key's question.
    named = ("pi", "box", "nas", "done", "arm", "kept", "moved", "typed")
    machines = _listed(made, *named, "new", "far", unkeyed=("pi", "box", "arm", "kept", "moved", "typed", "new", "far"))
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _stood(monkeypatch, machines)
    mine = _fleet_id()
    _planted(machines, box=_three("box", mine), done=_three("done", mine), nas=_three("nas", OTHER))
    _planted(machines, typed=_three("typed", mine), far=_three("far", OTHER))
    old = hostkeys.parse(_made_up_key())
    _vault(kept=hostkeys.parse(machines["kept"].key), moved=old, typed=RSA)
    names = {runner.listed_identity(name): name for name in machines}
    basing = marker.base

    async def armed(job, target, *args, **more):
        found = await basing(job, target, *args, **more)
        return marker.Base(("debian",), "armv7l", 32) if names[target.identity] == "arm" else found

    async def never(*_, **__):
        raise AssertionError("check mode asks nobody")

    monkeypatch.setattr(marker, "base", armed)
    monkeypatch.setattr(ask, "ask", never)
    product = made.home / KNOWN
    planted = {name: _marker(machines[name]).read_bytes() for name in ("box", "done", "nas", "typed", "far")}
    before = (product.read_bytes(), _vault(), planted)
    heard: list[jobs.Event] = []
    job.listen(heard.append)
    _checking(job, mine, *named)
    ends = {names[event.machine]: (event.text, event.data.get("outcome")) for event in heard if event.kind == "end"}
    said = {name: text for name, (text, _) in ends.items()}
    assert {name for name, (_, outcome) in ends.items() if outcome != "succeeded"} == {"arm"}, ends
    fingerprints = {name: hostkeys.parse(one.key).fingerprint for name, one in machines.items()}
    head = "{0}: check mode asks nothing, and files and writes nothing, here or on it; aw deploy {0} at a terminal"
    for name, last in (("pi", "Adopt pi into this fleet? [y/N]"), ("box", "File this key for box and go on? [y/N]")):
        assert said[name].startswith(head.format(name)) and said[name].endswith(last), said[name]
        assert f"Its SSH host key, as it answered this run, is ssh-ed25519 {fingerprints[name]}" in said[name]
    assert "\n  - " in said["pi"] and "\n  - " not in said["box"], said
    assert said["nas"].startswith(head.format("nas")) and said["nas"].endswith("or press Enter to leave it"), said
    assert "Its SSH host key" not in said["nas"] and f"taking it takes it from fleet {OTHER}" in said["nas"], said
    assert said["done"] == (
        "done: adopted into this fleet, so aw deploy done asks nothing of it and configures it; check mode reads no"
        " further of a listed machine"
    )
    assert said["arm"].startswith("arm cannot be configured: it is armv7l"), said["arm"]
    vaulted = "kept: the fleet's vault keeps the host key it answered with, which aw deploy kept files here unasked."
    assert said["kept"].startswith(f"{vaulted}\n{head.format('kept')}"), said["kept"]
    assert "Its SSH host key" not in said["kept"], said["kept"]
    assert said["moved"] == (
        f"moved: it answered with the SSH host key ssh-ed25519 {fingerprints['moved']}, and the fleet's vault keeps"
        f" another for it, ssh-ed25519 {old.fingerprint}: aw deploy moved at a terminal shows both and asks before it"
        " puts the new one in place of the old"
    )
    assert said["typed"] == (
        f"typed: the fleet's vault keeps a host key of it of another type, ssh-rsa {RSA.fingerprint}, which aw deploy"
        " typed files here unasked and holds the connection to; this check was answered with its ssh-ed25519 key, so"
        " it compared none.\ntyped: adopted into this fleet, so aw deploy typed asks nothing of it and configures it;"
        " check mode reads no further of a listed machine"
    )
    heard[:] = []
    _checking(job, mine, "new", "nas", "far", adopt=True)
    said = {names[event.machine]: event.text for event in heard if event.kind == "end"}
    adopts = "aw deploy {0} --adopt adopts it unasked: it writes this fleet's marker on it, says \"{0}: "
    asks = "\n{0}: check mode asks nothing, and files and writes nothing, here or on it; aw deploy {0} --adopt at a"
    asks += " terminal would ask:\n{0}: no SSH host key of it is filed here.\n"
    assert said["new"].startswith(f"new: {adopts.format('new')}adopted into this fleet"), said["new"]
    assert asks.format("new") in said["new"], said["new"]
    assert said["new"].endswith("File this key for new and go on? [y/N]"), said["new"]
    for name in ("nas", "far"):
        assert said[name].startswith(f"{name}: {adopts.format(name)}taken from fleet {OTHER}, no controller (--adopt)")
        assert (asks.format(name) in said[name]) is (name == "far"), said[name]
    after = (product.read_bytes(), _vault(), {name: _marker(machines[name]).read_bytes() for name in planted})
    unmarked = ("pi", "arm", "kept", "moved", "new")
    assert after == before and not any(_marker(machines[name]).exists() for name in unmarked)
    assert all(_writes(one) == 0 for one in machines.values())
    # An agent's check dials no machine whose key is filed nowhere here, and says the deploy at a terminal.
    calls, heard[:] = len(machines["pi"].calls()), []
    _checking(job, mine, "pi", agent=True)
    [(text, outcome)] = [(event.text, event.data.get("outcome")) for event in heard if event.kind == "end"]
    assert text.startswith("pi: no SSH host key of it is filed here, and this run files none") and outcome == "failed"
    assert len(machines["pi"].calls()) == calls


def test_at_a_terminal_a_changed_key_is_replaced_on_a_y_to_both_keys_and_kept_on_every_other_road(
    made, job, engine_guard, monkeypatch
) -> None:
    # Card J8 (review 493's F2, the coordinator's ruling of 2026-12-15): a listed machine that answers with another key
    # than the one kept, here and in the fleet's vault, is asked at a terminal, both fingerprints shown; a y puts the
    # new key in place of the old in the file and the vault, and the run goes on strict; a no and Enter keep the old in
    # both. With no terminal, --adopt with no terminal and an agent's run, it is refused in one line, hostkeys.met's and
    # never ssh's banner, naming the deploy that asks, the old key kept in both. A second computer then takes the new
    # key from the vault, asked nothing.
    named = ("moved", "kept", "quiet")
    machines = _listed(made, *named, unkeyed=named)
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _stood(monkeypatch, machines)
    mine = _fleet_id()
    _planted(machines, **{name: _three(name, mine) for name in named})
    product, old = made.home / KNOWN, hostkeys.parse(_made_up_key())
    with product.open("a") as handle:
        handle.writelines(f"{runner.listed_identity(name)} {old.text}\n" for name in named)
    _vault(**dict.fromkeys(named, old))
    new = {name: hostkeys.parse(one.key) for name, one in machines.items()}
    names = {runner.listed_identity(name): name for name in machines}
    answers = {"moved": "y", "kept": "n", "quiet": ""}
    questions: dict[str, str] = {}

    async def answered(ctx, question, default, *_, machine=None, **__):
        questions[names[machine]] = question
        return answers[names[machine]]

    monkeypatch.setattr(ask, "ask", answered)
    heard: list[jobs.Event] = []
    job.listen(heard.append)
    started = _adopting(job, mine, *named, terminal=True)
    said = _reports(heard)
    assert sorted(questions) == sorted(named), said
    for name, question in questions.items():
        assert f"holds ssh-ed25519 {old.fingerprint} under {runner.listed_identity(name)}" in question, question
        assert f"answered this run with is ssh-ed25519 {new[name].fingerprint}" in question, question
        assert "installed again, or when something else answers at its address" in question, question
        assert question.endswith(f"Replace the SSH host key of {name} and go on? [y/N]"), question
    assert [decision.relation for decision in started.decisions] == [adoption.Relation.EQUAL] and started.failed == 2, (
        said
    )
    left = "{}: its SSH host key was not replaced, so nothing was changed on it, and the key kept for it stays."
    assert left.format("kept") in said and left.format("quiet") in said, said

    def held(name: str) -> tuple[tuple[hostkeys.Key, ...], tuple[str, ...]]:
        return hostkeys.kept(product, runner.listed_identity(name)), _vault()[runner.listed_identity(name)]

    assert held("moved") == ((new["moved"],), (new["moved"].text,))
    assert held("kept") == held("quiet") == ((old,), (old.text,))

    async def never(*_, **__):
        raise AssertionError("nobody is asked with no terminal, or in an agent's run")

    monkeypatch.setattr(ask, "ask", never)
    for asked in ({}, {"adopt": True}, {"agent": True, "terminal": True}):
        heard[:] = []
        refused = _adopting(job, mine, "kept", **asked)
        [line] = [text for text in _reports(heard) if text.startswith("kept:")]
        assert refused.failed == 1 and "@" not in line and "\n" not in line and "ssh-keygen" not in line, line
        assert f"is {new['kept'].fingerprint}, where" in line and old.fingerprint in line, line
        assert "if you know why it changed, run aw deploy kept at a terminal, which shows both keys" in line, line
        assert "hides the change" in line, line
        assert held("kept") == ((old,), (old.text,))
    # Review 498's L1: the configure step's reach, which meets a key that changed after the run's start decided, names
    # the same deploy at a terminal, never a hand edit of this computer's line, which leaves the vault's old key.
    heard[:] = []
    _configured(job, mine, "kept")
    [(why, outcome)] = [(event.text, event.data.get("outcome")) for event in heard if event.kind == "end"]
    assert outcome == "failed" and f"is {new['kept'].fingerprint}, where" in why, why
    assert "if you know why it changed, run aw deploy kept at a terminal, which shows both keys" in why, why
    assert "on the line that begins" not in why and held("kept") == ((old,), (old.text,)), why
    # Review 511's F7: a login's first reach of it says the same, with the deploy as the line to run.
    heard[:] = []
    decided = _deciding(job, mine, "kept")
    assert decided is not None and decided.unreached == 1, decided
    [line] = [text for text in _reports(heard) if text.startswith("kept:")]
    assert "if you know why it changed, run aw deploy kept at a terminal, which shows both keys" in line, line
    kept = runner.listed_identity("kept")
    [after] = [event.text for event in heard if event.kind == "next" and event.machine == kept]
    assert after.endswith("aw deploy kept") and held("kept") == ((old,), (old.text,)), after
    # A second computer: no key filed here, and the vault's is the new one.
    product.write_text("")
    again = _adopting(job, mine, "moved")
    assert again.failed == 0 and [decision.relation for decision in again.decisions] == [adoption.Relation.EQUAL]
    assert held("moved") == ((new["moved"],), (new["moved"].text,))


# ---------------------------------------------------------------- the program's own runs ----


def _given(machines: dict[str, Machine], play: Path) -> Layer1:
    """The run's layer 1 and markers: the play, and by each machine's listed identity layer 1's connection and its /."""
    keyed = {runner.listed_identity(name): one for name, one in machines.items()}
    connections = {identity: layer1_host(one) for identity, one in keyed.items()}
    roots = {identity: (str(one.directory / "slash"), *OWNER) for identity, one in keyed.items()}
    return Layer1(play, connections, roots)


def _play(tmp_path: Path) -> Path:
    play = tmp_path / "play" / "system.yml"
    play.parent.mkdir(exist_ok=True)
    play.write_text(json.dumps([{"hosts": "all", "gather_facts": False, "tasks": _tasks()}]))
    return play


def _no_terminal(made, given: Layer1, *words: str, stdin: str = ""):
    """aw deploy <words> with no terminal, standard input stdin, its system play and markers the test's (given)."""
    first = (made.root / SSH_FOLDER,)
    ran = run_aw("deploy", *words, home=made.home, stdin=stdin, timeout=180, first_on_path=first, layer1=given)
    return ran, " ".join((ran.stdout + ran.stderr).split())


def _ends(*names: str) -> list[dict[str, str]]:
    """Each run's record that ends one of names, in the order they started: each of their ends' outcome, by name."""
    found = []
    for record in [each.read() for each in jobs.listed(paths.jobs_dir(paths.home(REPO)))]:
        ended = record.get("machine_outcomes") or {}
        found.append({name: ended[key]["outcome"] for name in names if (key := runner.listed_identity(name)) in ended})
    return [each for each in found if each]


# A run of aw deploy pi from the shell, its system play and markers the test's (nested_aw's argv), no sign-in after it
# (card J10), and the shell's `kill %1` of a stopped one: up to five seconds for it to be gone, said in words its
# echoed line does not hold.
RUN = b'"$PY" -I -c "$SWAPPED" "$GIVEN" "$AW_PROGRAM" deploy pi --set deploy_sign_in=false\n'
KILLED = (
    b"P=$(jobs -p %1); kill %1; for i in $(seq 100); do kill -0 $P 2>/dev/null || break; sleep 0.05; done; "
    b'if kill -0 $P 2>/dev/null; then echo "stuck=$((1))"; kill -9 %1; else echo "gone=$((1))"; fi\n'
)
ENDED = re.compile(rb"\bended=(\d+)")


def _gone(master: int, output: bytes) -> None:
    """The step after KILLED's word: a run stopped at its question that did not end at kill %1 fails the test at once,
    never at the shell's bound after the steps after it (review 498's L4)."""
    assert b"stuck=1" not in output, output.decode(errors="replace")[-3000:]


# A question stopped with a Ctrl-Z, then killed by KILLED, its end checked at once (_gone).
STOPPED = [(b"Stopped", []), (harness.SHELL_PROMPT, KILLED), (b"=1", _gone)]


def test_at_a_terminal_a_stopped_question_ends_143_enter_refuses_and_y_adopts_and_configures(made, tmp_path) -> None:
    # From an interactive shell, as a person's (C35's case for each question): the question stopped with a Ctrl-Z and
    # the run killed (kill %1: SIGTERM, then SIGCONT) is gone at once, 143, its lock free, as the next run, which asks
    # again, shows; Enter, its no, changes nothing on pi; y writes the marker and configures pi in the same command.
    # Card J8: pi's key is filed nowhere, so each question shows the fingerprint of the key its first use took, and the
    # y alone files it, once.
    pi = _listed(made, "pi", unkeyed=("pi",))["pi"]
    given = _given({"pi": pi}, _play(tmp_path))
    shell = tmp_path / "shell"
    shell.mkdir()
    py, interpreter, code, script, handed, program, *words = nested_aw("deploy", "pi", home=made.home, layer1=given)
    assert (interpreter, code, words) == ("-I", "-c", ["deploy", "pi"]), words
    more = {"PY": py, "SWAPPED": script, "GIVEN": handed, "AW_PROGRAM": program}
    env = environment(made.home, {"TERM": "xterm-256color", **more}, (made.root / SSH_FOLDER,))
    prompt = harness.SHELL_PROMPT
    steps = [(prompt, b"ulimit -c 0\n"), (prompt, RUN), (QUESTION, b"\x1a"), *STOPPED]
    for answer in (b"\n", b"y\n"):
        steps += [(prompt, RUN), (QUESTION, answer), (prompt, b'echo "ended=$?"\n')]
    output, _ = harness._in_a_shell(shell, env, [*steps, (prompt, b"exit\n")], timeout=400)
    harness._fail_if_the_desktop_was_reached(stand_ins(made.home))
    # What the person read (J7c): a line said above the region is wrapped to the terminal's width, and the region may
    # be drawn again between its rows, which the screen shows whole and the bytes do not; _in_a_shell's window.
    screen = VT(100, 30)
    screen.feed(output)
    said = " ".join("\n".join(screen.transcript()).split())
    assert b"stuck=1" not in output and b"gone=1" in output and b"Terminated" in output, said
    assert [int(each) for each in ENDED.findall(output)] == [EXITS["machine_refused"], EXITS["done"]], said[-3000:]
    records = [each.read() for each in jobs.listed(paths.jobs_dir(paths.home(REPO)))]
    assert ("cancelled", 128 + signal.SIGTERM) in [(record["outcome"], record["exit"]) for record in records], said
    assert "pi: it carries no marker, so it is not adopted into this fleet" in said, said
    assert "Docker's apt repository" in said and "Claude Code and its settings in dev's home" in said, said
    assert f"pi: adopted into this fleet, {_fleet_id()}: it carried no marker." in said, said
    assert "nothing to create" in said, said
    assert _marker(pi).read_bytes() == _four("pi", _fleet_id())
    ran = [part for part in system.PARTS if (pi.home / TOUCHED.format(part=part)).exists()]
    assert ran == list(configure.SYSTEM_PARTS), said
    fingerprint = hostkeys.parse(pi.key).fingerprint
    assert "".join(said.split()).count(f"isssh-ed25519{fingerprint}") == 3, said
    assert hostkeys.kept(made.home / KNOWN, runner.listed_identity("pi")) == (hostkeys.parse(pi.key),)
    assert (made.home / KNOWN).read_text().count(pi.key) == 1


KEY_PI = b"File this key for pi and go on?"
REKEY_PI = b"Replace the SSH host key of pi and go on?"
OLD_FILED = b'printf \'%s\\n\' "$OLD" > "$KNOWN"\n'


def test_at_a_terminal_the_key_s_questions_stopped_end_143_and_a_y_puts_the_new_key_in_place_of_the_old(
    made, tmp_path
) -> None:
    # Card J8 (review 493's F11 and F2), from an interactive shell as the test above, pi carrying this fleet's marker:
    # with no key filed, the key-only question stopped (Ctrl-Z) and killed (kill %1) is gone at once, 143, its lock
    # free, nothing filed; with another key filed, the question that shows both, stopped and killed the same, keeps
    # the old; its y puts the new key in place of the old, here and in the vault, and pi is configured in that run.
    # The fault each run catches: the key-only question, then the changed key's, not ending at a SIGTERM while it is
    # stopped (or its lock kept, which the next run would meet); the y, a replaced key the run does not go on with.
    pi = _listed(made, "pi", unkeyed=("pi",))["pi"]
    _planted({"pi": pi}, pi=_three("pi", _fleet_id()))
    old, known = hostkeys.parse(_made_up_key()), made.home / KNOWN
    given = _given({"pi": pi}, _play(tmp_path))
    shell = tmp_path / "shell"
    shell.mkdir()
    py, _, _, script, handed, program, *_ = nested_aw("deploy", "pi", home=made.home, layer1=given)
    more = {"PY": py, "SWAPPED": script, "GIVEN": handed, "AW_PROGRAM": program, "KNOWN": str(known)}
    more["OLD"] = f"{runner.listed_identity('pi')} {old.text}"
    env = environment(made.home, {"TERM": "xterm-256color", **more}, (made.root / SSH_FOLDER,))
    prompt = harness.SHELL_PROMPT
    steps = [(prompt, b"ulimit -c 0\n"), (prompt, RUN), (KEY_PI, b"\x1a"), *STOPPED, (prompt, OLD_FILED)]
    steps += [(prompt, RUN), (REKEY_PI, b"\x1a"), *STOPPED, (prompt, RUN), (REKEY_PI, b"y\n")]
    steps += [(prompt, b'echo "ended=$?"\n'), (prompt, b"exit\n")]
    output, _ = harness._in_a_shell(shell, env, steps, timeout=400)
    harness._fail_if_the_desktop_was_reached(stand_ins(made.home))
    screen = VT(100, 30)
    screen.feed(output)
    said = " ".join("\n".join(screen.transcript()).split())
    assert b"stuck=1" not in output and output.count(b"gone=1") == 2, said[-3000:]
    assert [int(each) for each in ENDED.findall(output)] == [EXITS["done"]], said[-3000:]
    records = [each.read() for each in jobs.listed(paths.jobs_dir(paths.home(REPO)))]
    ended = [(record["outcome"], record["exit"]) for record in records]
    assert ended.count(("cancelled", 128 + signal.SIGTERM)) == 2, ended
    filed = hostkeys.parse(pi.key)
    assert hostkeys.kept(known, runner.listed_identity("pi")) == (filed,), known.read_text()
    assert _vault()[runner.listed_identity("pi")] == (filed.text,)
    assert [part for part in system.PARTS if _touched(pi, part)] == list(configure.SYSTEM_PARTS), said


PIPED = b'echo pi | "$PY" -I -c "$SWAPPED" "$GIVEN" "$AW_PROGRAM" deploy pi\n'
TYPE_PI = b"Type pi to take it"


def test_at_a_terminal_another_fleet_s_machine_is_taken_by_its_typed_name_alone(made, tmp_path) -> None:
    # Card J9, from an interactive shell, as M-9 section 3.1 runs it (another fleet's marker on pi, this fleet naming
    # it): the name's question stopped (Ctrl-Z) and killed ends 143 with its lock free; Enter, and a y, each leave pi
    # (3); the name piped on standard input asks nothing and leaves it (3); the name typed takes it and configures it.
    # The fault each run catches (reviews 382, L6, and 385): the stop and kill, the name's question not ending at a
    # SIGTERM while it is stopped, or its lock kept; the name piped, a run whose standard input is no terminal asked
    # the question and taken by what it reads there; the name typed, a take that the run's later changing reads
    # (`kept`) drop, so that pi is never configured. Enter and the y are the card's cases at a pseudo-terminal: no
    # fault they alone catch, as the in-process test holds both. Review 529's H1: the other fleet's marker says its
    # whole configure succeeded, and the take still ends finished in this fleet.
    pi = _listed(made, "pi")["pi"]
    _planted({"pi": pi}, pi=_four("pi", OTHER))
    given = _given({"pi": pi}, _play(tmp_path))
    shell = tmp_path / "shell"
    shell.mkdir()
    py, _, _, script, handed, program, *_ = nested_aw("deploy", "pi", home=made.home, layer1=given)
    more = {"PY": py, "SWAPPED": script, "GIVEN": handed, "AW_PROGRAM": program}
    env = environment(made.home, {"TERM": "xterm-256color", **more}, (made.root / SSH_FOLDER,))
    prompt, ended = harness.SHELL_PROMPT, (harness.SHELL_PROMPT, b'echo "ended=$?"\n')
    steps = [(prompt, b"ulimit -c 0\n"), (prompt, RUN), (TYPE_PI, b"\x1a"), *STOPPED]
    for answer in (b"\n", b"y\n"):
        steps += [(prompt, RUN), (TYPE_PI, answer), ended]
    steps += [(prompt, PIPED), ended, (prompt, RUN), (TYPE_PI, b"pi\n"), ended]
    output, _ = harness._in_a_shell(shell, env, [*steps, (prompt, b"exit\n")], timeout=400)
    harness._fail_if_the_desktop_was_reached(stand_ins(made.home))
    # What the person read, as in the test above (J7c).
    screen = VT(100, 30)
    screen.feed(output)
    said = " ".join("\n".join(screen.transcript()).split())
    assert b"stuck=1" not in output and b"gone=1" in output and b"Terminated" in output, said
    statuses = list(ENDED.finditer(output))
    assert [int(each[1]) for each in statuses] == [EXITS["machine_refused"]] * 3 + [EXITS["done"]], said[-3000:]
    assert TYPE_PI not in output[statuses[1].end() : statuses[2].start()], said[-3000:]
    records = [each.read() for each in jobs.listed(paths.jobs_dir(paths.home(REPO)))]
    assert ("cancelled", 128 + signal.SIGTERM) in [(record["outcome"], record["exit"]) for record in records], said
    mine = _fleet_id()
    assert f"pi: its marker says fleet {OTHER}, controller none, another fleet's; this fleet is {mine}." in said, said
    assert "A y does not take it: a machine is in one fleet at a time" in said, said
    assert f"pi: taken from fleet {OTHER}, no controller (its name typed), into this fleet, {mine}." in said, said
    assert _marker(pi).read_bytes() == _four("pi", mine)
    ran = [part for part in system.PARTS if _touched(pi, part)]
    assert ran == list(configure.SYSTEM_PARTS), said


def test_with_no_terminal_a_piped_yes_is_none_adopt_adopts_and_a_second_deploy_asks_nothing(made, tmp_path) -> None:
    pi = _listed(made, "pi")["pi"]
    given = _given({"pi": pi}, _play(tmp_path))
    ran, said = _no_terminal(made, given, "pi", stdin="y\n")
    assert ran.returncode == EXITS["machine_refused"] and not _marker(pi).exists() and _writes(pi) == 0, said
    assert "Adopt pi" not in said and re.search(r"To adopt it, run \S*aw deploy pi at a terminal and answer y\.", said)
    # Review 379's low 6: a machine the run's start refused has its end, which the run's summary counts.
    assert _ends("pi") == [{"pi": "failed"}], _ends("pi")
    # Card J8a: --check is the dry run of the adoption, through the program: the question said whole, nothing written.
    ran, said = _no_terminal(made, given, "pi", "--check")
    assert ran.returncode == EXITS["done"] and "would ask: pi carries no marker" in said, said[-3000:]
    assert "Adopt pi into this fleet? [y/N]" in said and not _marker(pi).exists() and _writes(pi) == 0, said
    assert not any(_touched(pi, part) for part in configure.SYSTEM_PARTS), said
    # Card J7e: an adoption whose whole configure succeeds is finished at once, by a second write after it.
    ran, said = _no_terminal(made, given, "--adopt", "pi")
    assert ran.returncode == EXITS["done"] and _marker(pi).read_bytes() == _four("pi", _fleet_id()), said[-3000:]
    writes = _writes(pi)
    for part in configure.SYSTEM_PARTS:
        (pi.home / TOUCHED.format(part=part)).unlink()
    # This fleet's marker: the change goes on with no question and no write, and configures pi again.
    ran, said = _no_terminal(made, given, "pi")
    assert ran.returncode == EXITS["done"] and _writes(pi) == writes and "adopted" not in said, said
    assert all((pi.home / TOUCHED.format(part=part)).exists() for part in configure.SYSTEM_PARTS), said
    # Review 529's H1: --adopt takes pi from a fleet whose whole configure of it succeeded, and it is finished here.
    _planted({"pi": pi}, pi=_four("pi", OTHER))
    ran, said = _no_terminal(made, given, "--adopt", "pi")
    assert ran.returncode == EXITS["done"] and _marker(pi).read_bytes() == _four("pi", _fleet_id()), said[-3000:]


def test_with_no_terminal_adopt_beside_tags_is_refused_whole_and_an_adopted_machine_s_tags_configure_that_part(
    made, tmp_path
) -> None:
    # Card J7d, through the program, one run for each exit: --adopt --tags common on a machine with no marker is
    # refused (3), naming the line that adopts it whole, with no marker, no write and no part run, and has its end;
    # once this fleet's marker names it, --tags common runs that part alone, as for a VM, and writes nothing.
    pi = _listed(made, "pi")["pi"]
    given = _given({"pi": pi}, _play(tmp_path))
    ran, said = _no_terminal(made, given, "--adopt", "pi", "--tags", "common", "--set", "common_apt_upgrade=true")
    assert ran.returncode == EXITS["machine_refused"] and not _marker(pi).exists() and _writes(pi) == 0, said[-3000:]
    assert "a machine's first configure in this fleet is whole" in said and "deploy pi --adopt adopts it" in said, said
    assert "leaves out this run's --set values: give them again (common_apt_upgrade)." in said, said[-3000:]
    assert not any(_touched(pi, part) for part in system.PARTS) and _ends("pi") == [{"pi": "failed"}], said[-3000:]
    _planted({"pi": pi}, pi=_four("pi", _fleet_id()))
    ran, said = _no_terminal(made, given, "pi", "--tags", "common")
    assert ran.returncode == EXITS["done"] and _writes(pi) == 0 and "adopted" not in said, said[-3000:]
    assert [part for part in system.PARTS if _touched(pi, part)] == ["common"], said[-3000:]


def test_an_adoption_whose_layer_1_fails_stays_unfinished_tags_is_refused_on_it_and_a_whole_deploy_finishes_it(
    made, tmp_path
) -> None:
    # Card J7e, through the program, one run for each exit: --adopt pi whose layer 1 fails ends 2, its marker written
    # first and naming no whole configure; --tags common is then refused (3), naming aw deploy pi, with no part run and
    # no write; aw deploy pi, layer 1 whole again, configures it and writes the configured line.
    pi = _listed(made, "pi")["pi"]
    play = _play(tmp_path)
    failing = [*_tasks(), {"name": "Fail", "ansible.builtin.fail": {"msg": "layer 1 failed"}, "tags": ["common"]}]
    whole = play.read_text()
    play.write_text(json.dumps([{"hosts": "all", "gather_facts": False, "tasks": failing}]))
    given = _given({"pi": pi}, play)
    ran, said = _no_terminal(made, given, "--adopt", "pi")
    mine = _fleet_id()
    assert ran.returncode == EXITS["failed"] and _marker(pi).read_bytes() == _three("pi", mine), said[-3000:]
    assert _writes(pi) == 1 and _ends("pi") == [{"pi": "failed"}], said[-3000:]
    for part in system.PARTS:
        (pi.home / TOUCHED.format(part=part)).unlink(missing_ok=True)
    play.write_text(whole)
    ran, said = _no_terminal(made, given, "pi", "--tags", "common")
    assert ran.returncode == EXITS["machine_refused"] and _writes(pi) == 1, said[-3000:]
    assert "no whole configure of it has yet succeeded in this fleet" in said, said[-3000:]
    assert "deploy pi configures it" in said, said[-3000:]
    assert not any(_touched(pi, part) for part in system.PARTS) and _marker(pi).read_bytes() == _three("pi", mine)
    ran, said = _no_terminal(made, given, "pi")
    assert ran.returncode == EXITS["done"] and _marker(pi).read_bytes() == _four("pi", mine), said[-3000:]
    assert all(_touched(pi, part) for part in configure.SYSTEM_PARTS) and _writes(pi) == 2, said[-3000:]


def test_with_no_terminal_a_write_that_fails_and_a_machine_not_reached_are_named_and_neither_is_configured(
    made, tmp_path
) -> None:
    # Review 379's medium 2: --only configure --adopt, pi's marker folder one its sudo cannot write in and nas's key
    # filed nowhere: each named, neither configured, the run failed (2); each locked as a listed machine, never by the
    # Proxmox host's name. Card J8: nas, which no run with no terminal files a key of, is not dialled.
    machines = _listed(made, "pi", "nas", unkeyed=("nas",))
    given = _given(machines, _play(tmp_path))
    lib = machines["pi"].directory / "slash" / "var" / "lib"
    lib.chmod(0o555)
    try:
        ran, said = _no_terminal(made, given, "--only", "configure", "--adopt", "pi", "nas")
    finally:
        lib.chmod(0o755)
    assert ran.returncode == EXITS["failed"], said[-3000:]
    unwritten = "pi: its marker could not be written, so it was not taken into this fleet and nothing was changed"
    assert unwritten in said, said[-3000:]
    # Card J21 (X77's g5): a write that fails says that alone, never "adopted" above it.
    assert "pi: adopted into this fleet" not in said, said[-3000:]
    assert "nas: no SSH host key of it is filed here, and this run files none" in said, said[-3000:]
    assert machines["nas"].calls() == [], machines["nas"].calls()
    assert not any(_marker(one).exists() for one in machines.values())
    ran_parts = [(one.name, part) for one in machines.values() for part in system.PARTS if _touched(one, part)]
    assert ran_parts == [], said[-3000:]
    records = [each.read() for each in jobs.listed(paths.jobs_dir(paths.home(REPO)))]
    [record] = [each for each in records if "--adopt" in str(each.get("command"))]
    held = [name for name in record["locks"] if name.startswith(locks.MACHINE)]
    wanted = [f"{locks.machine_lock(fleet.LISTED, name)}:exclusive" for name in machines]
    assert sorted(held) == sorted(wanted), record["locks"]
    assert _ends("pi", "nas") == [{"pi": "failed", "nas": "failed"}]
