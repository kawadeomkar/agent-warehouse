"""A listed machine adopted by its first named deploy (card J7; lib/claude_vm/engine/deploy.py's `adopting`,
engine/configure.py's machine and engine/adoption.py's `kept`; docs/architecture/engine.md §16.4).

In this process, nothing started: the question's list of what changes, by the variables the machine's play is made from
(a switch kept for it, or the run's --set, among them; review 379); --only configure never asking; and `kept`, which
holds a changing read's targets to what the run's start decided, a VM always kept.

Against the fake Proxmox on E4's fleet folder, F30's stand-in machines listed in machines.yml, each reached as a listed
machine, its key filed under its listed identity, its marker read and written by J5's helper over the stand-in ssh in a
folder of the test's own that stands for / (marker.py's `stand_in`, which the kit's SWAPPED hands it by Layer1's
markers). In this process, `adopting` with --adopt and no terminal: a machine with no marker adopted, one another fleet
holds with no controller taken, one a controller holds and one unreadable refused (3); then two fleets take one machine
from each other in turn, each saying its line (M-9 section 3.4). Through `aw deploy pi` from an interactive shell: a
question stopped (Ctrl-Z) and killed ends 143 with its lock free; Enter refuses and changes nothing; `y` writes the
three lines with this fleet's ID and configures the machine in the same command. With no terminal: a y piped on standard
input is no yes, nothing changes and the machine has its end; --adopt adopts and configures; a second deploy asks
nothing and writes no marker; and a marker write that fails and a machine not reached are each named, ended and not
configured, each locked as a listed machine.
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
from aw_machine import SSH_FOLDER, Machine, layer1_host, machine, ssh_stand_in
from fleet_fixture import Template
from harness import REPO
from live_kit import ESCAPES
from pki import proxmox_pki
from test_aw_configure import TOUCHED, _tasks
from test_aw_create import _making, _open

from claude_vm.engine import adoption, configure, create, deploy, fleet, template
from claude_vm.fleet import hosts, overrides, paths
from claude_vm.fleet import record as fleet_record
from claude_vm.guest import marker, system
from claude_vm.hosts.model import Request
from claude_vm.runs import ask, locks, rundir
from claude_vm.runs import job as jobs
from claude_vm.schema.words import EXITS
from claude_vm.ssh import runner

OTHER = "0f1e2d3c-4b5a-4968-8776-a5b4c3d2e1f0"
CONTROLLER = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"
QUESTION = b"Adopt pi into this fleet?"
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
    question = deploy.ADOPT.format(name="pi", path=marker.PATH, changes="  - x")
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
        "nas": marker.Fields(OTHER, marker.NONE),
        "box": marker.Fields(fleet_id, marker.NONE),
    }
    asked = dict.fromkeys(reads, adoption.Asked.PLAIN) | {"pi": adoption.Asked.YES}
    decided = adoption.Decided(fleet_id, reads, asked)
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
    known = made.home / ".ssh" / "agent-warehouse.known_hosts"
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


def test_adopt_with_no_terminal_takes_an_unmarked_machine_and_another_fleet_s_and_two_fleets_take_turns(
    made, job, engine_guard, monkeypatch
) -> None:
    # --adopt covers a machine with no marker and one another fleet holds with no controller (the owner's word of
    # 2026-11-19), never one a controller holds or one that cannot be read; then fleet B takes pi with --adopt, and A
    # takes it back, each run its line and a marker of its own fleet's (M-9 section 3.4).
    machines = _listed(made, "pi", "nas", "box", "old")
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    roots = {runner.listed_identity(name): (str(one.directory / "slash"), *OWNER) for name, one in machines.items()}
    for verb, changes in (("read", False), ("write", True)):
        real = getattr(marker, verb)

        async def stood(job, target, *args, _real=real, _changes=changes, **more):
            more.update(stand_in=roots[target.identity], python="python3")
            if _changes:
                more["become_exe"] = "sudo"
            return await _real(job, target, *args, **more)

        monkeypatch.setattr(marker, verb, stood)
    mine = _fleet_id()
    for name, data in (
        ("nas", _three("nas", OTHER)),
        ("box", f"adopted as box on 2026-12-01\nfleet={OTHER}\ncontroller={CONTROLLER}\n".encode()),
        ("old", b"adopted as old, by a release this one does not know\n"),
    ):
        _marker(machines[name]).parent.mkdir(mode=0o755)
        _marker(machines[name]).write_bytes(data)
        _marker(machines[name]).chmod(0o644)
    heard: list[jobs.Event] = []
    job.listen(heard.append)
    where = paths.home(REPO)

    def adopting(fleet_id: str, *names: str) -> deploy.Adopting:
        async def body() -> deploy.Adopting:
            ctx = SimpleNamespace(
                job=job, cancelled=asyncio.Event(), stopping=threading.Event(), emit=job.emit, shield=_open
            )
            with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as opened:
                host = dataclasses.replace(opened, fleet=dataclasses.replace(opened.fleet, fleet=fleet_id))
                asked = deploy.Asked(None, names, create.Plan(), configure.Plan(), machines=names, adopt=True)
                started = await deploy.adopting(ctx, host, asked)
                assert started is not None
                return started

        return asyncio.run(body())

    first = adopting(mine, "pi", "nas", "box", "old")
    outcomes = [(decision.state, decision.outcome) for decision in first.decisions]
    assert outcomes == [
        (adoption.State.ABSENT, adoption.Outcome.ADOPT),
        (adoption.State.OTHER, adoption.Outcome.ADOPT),
        (adoption.State.CONTROLLER, adoption.Outcome.REFUSE),
        (adoption.State.UNREADABLE, adoption.Outcome.REFUSE),
    ], [decision.sentence for decision in first.decisions]
    assert adoption.run_exit(first.decisions, failed=first.failed) == EXITS["machine_refused"] and first.failed == 0
    assert [_marker(machines[name]).read_bytes() for name in ("pi", "nas")] == [_three("pi", mine), _three("nas", mine)]
    assert _marker(machines["box"]).read_bytes().endswith(f"controller={CONTROLLER}\n".encode())
    assert [_writes(machines[name]) > 0 for name in ("pi", "nas", "box", "old")] == [True, True, False, False]
    said = [event.text for event in heard if event.kind == "report"]
    assert f"nas: taken into this fleet, {mine}: its marker said fleet {OTHER}, controller none." in said, said
    assert any(text.startswith("box: its marker says fleet") and "--adopt does not take it" in text for text in said)
    assert any(text.startswith("old: its marker cannot be read (content)") for text in said), said
    for taker, giver in ((OTHER, mine), (mine, OTHER)):
        del heard[:]
        turn = adopting(taker, "pi")
        assert [decision.state for decision in turn.decisions] == [adoption.State.OTHER]
        assert adoption.run_exit(turn.decisions) == EXITS["done"]
        assert _marker(machines["pi"]).read_bytes() == _three("pi", taker)
        line = f"pi: taken into this fleet, {taker}: its marker said fleet {giver}, controller none."
        assert line in [event.text for event in heard if event.kind == "report"], heard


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


# A run of aw deploy pi from the shell, its system play and markers the test's (nested_aw's argv), and the shell's
# `kill %1` of a stopped one: up to five seconds for it to be gone, said in words its echoed line does not hold.
RUN = b'"$PY" -I -c "$SWAPPED" "$GIVEN" "$AW_PROGRAM" deploy pi\n'
KILLED = (
    b"P=$(jobs -p %1); kill %1; for i in $(seq 100); do kill -0 $P 2>/dev/null || break; sleep 0.05; done; "
    b'if kill -0 $P 2>/dev/null; then echo "stuck=$((1))"; kill -9 %1; else echo "gone=$((1))"; fi\n'
)
ENDED = re.compile(rb"\bended=(\d+)")


def test_at_a_terminal_a_stopped_question_ends_143_enter_refuses_and_y_adopts_and_configures(made, tmp_path) -> None:
    # From an interactive shell, as a person's (C35's case for each question): the question stopped with a Ctrl-Z and
    # the run killed (kill %1: SIGTERM, then SIGCONT) is gone at once, 143, its lock free, as the next run, which asks
    # again, shows; Enter, its no, changes nothing on pi; y writes the marker and configures pi in the same command.
    pi = _listed(made, "pi")["pi"]
    given = _given({"pi": pi}, _play(tmp_path))
    shell = tmp_path / "shell"
    shell.mkdir()
    py, interpreter, code, script, handed, program, *words = nested_aw("deploy", "pi", home=made.home, layer1=given)
    assert (interpreter, code, words) == ("-I", "-c", ["deploy", "pi"]), words
    more = {"PY": py, "SWAPPED": script, "GIVEN": handed, "AW_PROGRAM": program}
    env = environment(made.home, {"TERM": "xterm-256color", **more}, (made.root / SSH_FOLDER,))
    prompt = harness.SHELL_PROMPT
    steps = [(prompt, b"ulimit -c 0\n"), (prompt, RUN), (QUESTION, b"\x1a"), (b"Stopped", []), (prompt, KILLED)]
    for answer in (b"\n", b"y\n"):
        steps += [(prompt, RUN), (QUESTION, answer), (prompt, b'echo "ended=$?"\n')]
    output, _ = harness._in_a_shell(shell, env, [*steps, (prompt, b"exit\n")], timeout=400)
    harness._fail_if_the_desktop_was_reached(stand_ins(made.home))
    said = " ".join(ESCAPES.sub("", output.decode(errors="replace")).replace("\r", "").split())
    assert b"stuck=1" not in output and b"gone=1" in output and b"Terminated" in output, said
    assert [int(each) for each in ENDED.findall(output)] == [EXITS["machine_refused"], EXITS["done"]], said[-3000:]
    records = [each.read() for each in jobs.listed(paths.jobs_dir(paths.home(REPO)))]
    assert ("cancelled", 128 + signal.SIGTERM) in [(record["outcome"], record["exit"]) for record in records], said
    assert "pi: it carries no marker, so it is not adopted into this fleet" in said, said
    assert "Docker's apt repository" in said and "Claude Code and its settings in dev's home" in said, said
    assert f"pi: adopted into this fleet, {_fleet_id()}: it carried no marker." in said, said
    assert "nothing to create" in said, said
    assert _marker(pi).read_bytes() == _three("pi", _fleet_id())
    ran = [part for part in system.PARTS if (pi.home / TOUCHED.format(part=part)).exists()]
    assert ran == list(configure.SYSTEM_PARTS), said


def test_with_no_terminal_a_piped_yes_is_none_adopt_adopts_and_a_second_deploy_asks_nothing(made, tmp_path) -> None:
    pi = _listed(made, "pi")["pi"]
    given = _given({"pi": pi}, _play(tmp_path))
    ran, said = _no_terminal(made, given, "pi", stdin="y\n")
    assert ran.returncode == EXITS["machine_refused"] and not _marker(pi).exists() and _writes(pi) == 0, said
    assert "Adopt pi" not in said and re.search(r"To adopt it, run \S*aw deploy pi at a terminal and answer y\.", said)
    # Review 379's low 6: a machine the run's start refused has its end, which the run's summary counts.
    assert _ends("pi") == [{"pi": "failed"}], _ends("pi")
    ran, said = _no_terminal(made, given, "--adopt", "pi")
    assert ran.returncode == EXITS["done"] and _marker(pi).read_bytes() == _three("pi", _fleet_id()), said[-3000:]
    writes = _writes(pi)
    for part in configure.SYSTEM_PARTS:
        (pi.home / TOUCHED.format(part=part)).unlink()
    # This fleet's marker: the change goes on with no question and no write, and configures pi again.
    ran, said = _no_terminal(made, given, "pi")
    assert ran.returncode == EXITS["done"] and _writes(pi) == writes and "adopted" not in said, said
    assert all((pi.home / TOUCHED.format(part=part)).exists() for part in configure.SYSTEM_PARTS), said


def test_with_no_terminal_a_write_that_fails_and_a_machine_not_reached_are_named_and_neither_is_configured(
    made, tmp_path
) -> None:
    # Review 379's medium 2: --only configure --adopt, pi's marker folder one its sudo cannot write in and nas's key
    # filed nowhere: each named, neither configured, the run failed (2); each locked as a listed machine, never by the
    # Proxmox host's name.
    machines = _listed(made, "pi", "nas", unkeyed=("nas",))
    given = _given(machines, _play(tmp_path))
    lib = machines["pi"].directory / "slash" / "var" / "lib"
    lib.chmod(0o555)
    try:
        ran, said = _no_terminal(made, given, "--only", "configure", "--adopt", "pi", "nas")
    finally:
        lib.chmod(0o755)
    assert ran.returncode == EXITS["failed"], said[-3000:]
    assert "pi: its marker could not be written, so nothing was changed on it:" in said, said[-3000:]
    assert "nas: not reached, so nothing was changed on it:" in said, said[-3000:]
    assert not any(_marker(one).exists() for one in machines.values())
    ran_parts = [(one.name, part) for one in machines.values() for part in system.PARTS if _touched(one, part)]
    assert ran_parts == [], said[-3000:]
    records = [each.read() for each in jobs.listed(paths.jobs_dir(paths.home(REPO)))]
    [record] = [each for each in records if "--adopt" in str(each.get("command"))]
    held = [name for name in record["locks"] if name.startswith(locks.MACHINE)]
    wanted = [f"{locks.machine_lock(fleet.LISTED, name)}:exclusive" for name in machines]
    assert sorted(held) == sorted(wanted), record["locks"]
    assert _ends("pi", "nas") == [{"pi": "failed", "nas": "failed"}]
