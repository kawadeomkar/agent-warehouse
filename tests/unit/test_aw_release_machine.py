"""Card J13: `aw release <machine>` ends the logins this project made on a listed machine, takes off Remote Control's
units, removes its alias (this fleet's block alone) and this fleet's marker, and uninstalls nothing; engine/release.py's
`letting`, `run_machine` and `run`, guest/layer2/remote_control.py's `take_off`, engine/aliases.py's `unlist`;
docs/architecture/engine/4-engine.md §16.4.

In this process, nothing started: the decision by the marker read for each state and each way the run was asked; the
words that refuse a release before its run (a VM, two names, --confirm naming another, no terminal and no --confirm);
and the sentence of what stays installed, held to the paths layer 1 changes (guest/desired.py's TABLE).

In this process, against F30's stand-in machines listed in machines.yml (test_aw_adopt.py's), each marker read and
removed by J5's helper in the folder that stands for /: pi, adopted by this fleet with Remote Control's units and a
login of the product's for each vendor, each recorded by its marker, and nas, adopted too, with the owner's own logins:
pi's three end and their markers go, nas's are left and said; each alias of this fleet's removed and another fleet's
kept; every file of either machine unchanged by digest but for the marker, the product's logins, their markers and the
units; a machine with no marker released with nothing of a marker to remove, exit 0; one with no key filed has its
alias alone removed. At a terminal: another fleet's marker released by its name typed, an unreadable one refused by
Enter, and Enter on this fleet's declined. Through `aw release` with no terminal: pi released by --confirm and a second
deploy asking the plain y again; another fleet's machine refused with both values.
"""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import os
import re
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from aw_kit import Layer1, run_aw
from aw_machine import SSH_FOLDER, Machine, layer1_host, machine, ssh_stand_in
from fleet_fixture import Template
from harness import REPO
from test_aw_adopt import KNOWN, OTHER, OWNER, _fleet_id, _marker, _planted, _play, _slash, _three, job, made, pki
from test_aw_create import _open
from test_aw_destroy_save import _remote_control

from claude_vm.engine import adoption, fleet, release
from claude_vm.fleet import hosts, overrides, paths
from claude_vm.guest import desired, marker
from claude_vm.hosts.model import Request
from claude_vm.runs import ask
from claude_vm.runs import job as jobs
from claude_vm.schema import check as checks
from claude_vm.schema.words import EXITS
from claude_vm.ssh import runner

__all__ = ["job", "made", "pki"]
EACH_WORKER = {"worker_fleet"}
EMAIL = "dev@example.com"
TOKEN = "gho_unittestreleasemachine000"


@pytest.fixture(scope="module")
def worker_fleet(tmp_path_factory) -> Template:
    """The fleet made copies for this module's tests on this worker, made again on each worker (EACH_WORKER)."""
    return Template(tmp_path_factory.mktemp("worker-fleet"))


LOGS = {"calls.log", "sudo.log", "systemctl.log"}
ASKED = adoption.Asked


def _listed(made, **given: dict) -> dict[str, Machine]:
    """Stand-in machines of the states given, listed in machines.yml, each key filed but a state's unkeyed one, and
    the folder that stands for / made on each (test_aw_adopt.py's _listed, with a state for each)."""
    found = {name: machine(made.root, name, **{k: v for k, v in state.items() if k != "unkeyed"})
             for name, state in given.items()}  # fmt: skip
    ssh_stand_in(made.root, found.values())
    text = "".join(f"{one.name}:\n  address: {one.address}\n  user: {one.account}\n" for one in found.values())
    (paths.fleet_dir(paths.home(REPO)) / "machines.yml").write_text(text)
    known = made.home / KNOWN
    known.parent.mkdir(parents=True, exist_ok=True)
    keyed = [one for name, one in found.items() if not given[name].get("unkeyed")]
    known.open("a").writelines(f"{runner.listed_identity(one.name)} {one.key}\n" for one in keyed)
    for one in found.values():
        _slash(one)
        (one.root_home / ".tailscale-fake").symlink_to(one.home / ".tailscale-fake")
    return found


def _stood(monkeypatch, machines: dict[str, Machine]) -> None:
    """J5's read and remove of each marker in the folder that stands for its /, the machine's sudo for a remove."""
    roots = {runner.listed_identity(name): (str(one.directory / "slash"), *OWNER) for name, one in machines.items()}
    for verb, changes in (("read", False), ("remove", True)):
        real = getattr(marker, verb)

        async def stood(job, target, *args, _real=real, _changes=changes, **more):
            more.update(stand_in=roots[target.identity], python="python3")
            if _changes:
                more["become_exe"] = "sudo"
            return await _real(job, target, *args, **more)

        monkeypatch.setattr(marker, verb, stood)


def _seams(monkeypatch, one: Machine) -> None:
    """release's sudo the stand-in's, its units and Tailscale's markers in one's folders, tailscaled's unit absent."""
    monkeypatch.setattr(release, "SUDO", "sudo")
    monkeypatch.setattr(release, "UNITS", str(one.system / "etc" / "systemd" / "system"))
    monkeypatch.setattr(release, "MARKERS", str(one.home / "markers"))
    monkeypatch.setattr(release, "UNIT", str(one.directory / "no-tailscaled.service"))


def _releasing(job: jobs.Job, name: str, *, terminal: bool = False, fleet_id: str = "") -> tuple[int, list[str]]:
    """run_machine in this process for name, confirmed by --confirm unless at a terminal, Claude Code installed by
    npm so that the stand-in's is found: its exit status and each decline."""
    declined: list[str] = []

    async def body() -> int:
        ctx = SimpleNamespace(job=job, cancelled=asyncio.Event(), stopping=threading.Event(), emit=job.emit,
                              shield=_open, decline=declined.append)  # fmt: skip
        where = paths.home(REPO)
        with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as opened:
            npm = overrides.Value("claude_code_install_method", "npm", overrides.RUN)
            mine = dataclasses.replace(opened.fleet, fleet=fleet_id) if fleet_id else opened.fleet
            host = dataclasses.replace(opened, fleet=mine, values={**opened.values, npm.name: npm})
            return await release.run_machine(ctx, host, release.Asking(name, not terminal, terminal, False))

    return asyncio.run(body()), declined


def _tree(one: Machine) -> dict[str, str]:
    """Every file of one's folder by its path in it, a link by where it points, a log left out: its digest."""
    found = {}
    for path in sorted(one.directory.rglob("*")):
        if path.name in LOGS or path.parent.name == "fake":
            continue
        if path.is_symlink():
            found[str(path.relative_to(one.directory))] = f"-> {os.readlink(path)}"
        elif path.is_file():
            found[str(path.relative_to(one.directory))] = hashlib.sha256(path.read_bytes()).hexdigest()
    return found


def _changed(before: dict[str, str], after: dict[str, str]) -> set[str]:
    return {path for path in before.keys() | after.keys() if before.get(path) != after.get(path)}


def _reports(heard: list[jobs.Event]) -> str:
    return " ".join(" ".join(event.text.split()) for event in heard if event.kind == "report")


def _block(name: str, fleet_id: str) -> str:
    return f"# BEGIN agent-warehouse: {name}\n# origin: machines\n# fleet: {fleet_id}\nHost {name}\n" \
        f"    HostName 192.0.2.9\n# END agent-warehouse: {name}\n"  # fmt: skip


def _aliases(made) -> Path:
    return made.home.joinpath(*hosts.ALIASES)


@pytest.mark.parametrize(
    ("state", "asked", "go", "exit"),
    [
        (adoption.State.THIS, ASKED.PLAIN, True, "done"),
        (adoption.State.ABSENT, ASKED.AGENT, True, "done"),
        (adoption.State.OTHER, ASKED.PLAIN, False, "machine_refused"),
        (adoption.State.OTHER, ASKED.TYPED, True, "done"),
        (adoption.State.CONTROLLER, ASKED.AGENT, False, "machine_refused"),
        (adoption.State.UNREADABLE, ASKED.TYPED, True, "done"),
        (adoption.State.UNREADABLE, ASKED.PLAIN, False, "machine_refused"),
    ],
)
def test_the_marker_decides_a_release_and_another_s_goes_on_by_its_typed_name_alone(state, asked, go, exit) -> None:
    """J6's table read for release (letting): this fleet's marker, or none, goes on; another fleet's, a controller's or
    an unreadable one goes on by its name typed alone, refused otherwise with both values and the way at a terminal."""
    mine, digest = "2b3c4d5e-6f70-4182-93a4-b5c6d7e8f901", "0" * 64
    reads = {
        adoption.State.THIS: marker.Fields(mine, marker.NONE, digest),
        adoption.State.ABSENT: marker.Absent(),
        adoption.State.OTHER: marker.Fields(OTHER, marker.NONE, digest),
        adoption.State.CONTROLLER: marker.Fields(OTHER, OTHER, digest),
        adoption.State.UNREADABLE: marker.Unreadable(marker.CONTENT, digest),
    }
    decided = release.letting(mine, reads[state], asked, machine="pi")
    assert (decided.state, decided.go, decided.exit) == (state, go, EXITS[exit]), decided
    if state in (adoption.State.OTHER, adoption.State.CONTROLLER):
        assert OTHER in decided.sentence and mine in decided.sentence, decided.sentence
    if not go:
        assert "Nothing was released." in decided.sentence and "type pi when it asks" in decided.sentence
        assert ("An agent's tool never" in decided.sentence) is (asked is ASKED.AGENT)
    if state is adoption.State.ABSENT:
        assert decided.sentence == release.NO_MARKER.format(m="pi")


def test_a_vm_two_names_another_confirm_and_no_terminal_are_refused_before_any_run(made, capsys) -> None:
    (paths.fleet_dir(paths.home(REPO)) / "machines.yml").write_text("pi:\n  address: 192.0.2.9\n  user: dev\n")
    made_before = [repr(each) for each in jobs.listed(paths.jobs_dir(paths.home(REPO)))]
    assert release.run(SimpleNamespace(), name="alpha") == EXITS["refused"]
    assert (
        "alpha is no machine machines.yml lists, and release lets go of a listed machine alone"
        in capsys.readouterr().err
    )
    assert checks.check("release", {"name": ["pi", "nas"], "confirm": "pi"}) == (
        "error: release lets go of one machine at a time, not [pi nas]"
    )
    assert checks.check("release", {"name": "pi,nas", "confirm": "pi,nas"}) is not None
    assert checks.check("release", {}) == "error: release lets go of one adopted machine: aw release <machine>"
    assert release.run(SimpleNamespace(), name="pi", confirm="nas") == EXITS["refused"]
    assert "--confirm names nas, but the machine given is pi" in capsys.readouterr().err
    assert release.run(SimpleNamespace(), name="pi") == EXITS["refused"]
    said = " ".join(capsys.readouterr().err.split())
    assert re.search(r"With no terminal to ask at, \S*aw release pi \S+ pi answers it\.", said), said
    assert "--confirm pi answers" in said or "--confirm=pi answers" in said, said
    assert [repr(each) for each in jobs.listed(paths.jobs_dir(paths.home(REPO)))] == made_before


def test_what_stays_installed_names_every_place_layer_1_changes() -> None:
    # guest/desired.py's TABLE reads each place layer 1 changes; release removes none of them (X23, 2026-12-15).
    places = {each.replace("{tailscale_marker_dir}", release.MARKERS) for read in desired.TABLE.values()
              for each in read.paths}  # fmt: skip
    places = {
        re.sub(r"/[^/]*\*[^/]*$", "/", each)
        for each in places
        if each.startswith(("/etc/", "/usr/local/", "/var/lib/agent"))
    }
    said = release.LEFT_INSTALLED
    missing = [each for each in sorted(places) if each not in said and each.rsplit("/", 1)[0] + "/" not in said]
    assert missing == [], missing
    assert "/var/lib/agent-warehouse/" in said and "uninstalls nothing" in said and "Docker and containerd" in said


def test_only_the_product_s_logins_end_and_nothing_else_of_either_machine_changes(
    made, job, engine_guard, monkeypatch
) -> None:
    """pi: Remote Control's units, and a login of the product's for each vendor, each recorded by its marker (J10's
    claude-login, gh-device-login, tailscale-joined); nas: the owner's own logins, recorded by none. Each released:
    pi's three end, their markers and the units go, its alias goes; nas's three are left and said, another fleet's
    alias of its name kept; each adoption marker removed; every other file of either, accounts, sudo, the package list
    and the checkouts among them, unchanged by digest. box, with no marker, has nothing of a marker removed (exit 0)."""
    digest = hashlib.sha256(TOKEN.encode()).hexdigest()
    seeded = {"nodekey": "a1" * 16, "state": "Running", "node-id": "nPI1", "prefs-hostname": "pi"}
    owners = {"nodekey": "b2" * 16, "state": "Running", "node-id": "nNAS2", "prefs-hostname": "nas"}
    machines = _listed(
        made,
        pi={"login": True, "gh": {"fake-token": TOKEN}, "ts": seeded, "marker": "a1" * 16, "projects": True},
        nas={"login": True, "gh": {"fake-token": TOKEN}, "ts": owners, "projects": True},
        box={},
    )
    pi, nas = machines["pi"], machines["nas"]
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _stood(monkeypatch, machines)
    units = _remote_control(pi)
    ours = pi.home / ".config" / "agent-warehouse"
    ours.mkdir(parents=True)
    (ours / "claude-login").write_text(f"{EMAIL}\n")
    (ours / "gh-device-login").write_text(f"{digest}\n")
    mine = _fleet_id()
    _planted(machines, pi=_three("pi", mine), nas=_three("nas", mine))
    _aliases(made).parent.mkdir(parents=True, exist_ok=True)
    _aliases(made).write_text(_block("pi", mine) + _block("nas", OTHER))
    before = {name: _tree(one) for name, one in machines.items()}
    heard: list[jobs.Event] = []
    job.listen(heard.append)

    _seams(monkeypatch, pi)
    assert _releasing(job, "pi") == (EXITS["done"], []), _reports(heard)[-3000:]
    _seams(monkeypatch, nas)
    assert _releasing(job, "nas") == (EXITS["done"], []), _reports(heard)[-3000:]
    _seams(monkeypatch, machines["box"])
    assert _releasing(job, "box") == (EXITS["done"], []), _reports(heard)[-3000:]

    said = _reports(heard)
    assert "Remote Control: its units stopped and removed (claude-remote-control.path, claude-remote-control.service)" \
        in said and "Claude Code: signed out of the login this project made" in said, said  # fmt: skip
    assert "gh signed out; the token this project signed it in with stays valid" in said and "so release does" in said
    assert "Tailscale: logged out; its device stays in your tailnet" in said, said
    owned = "is not one this project made (no marker of its records it), so it is left"
    assert f"Claude Code: its login {owned}; GitHub: the token gh holds {owned}; Tailscale: its node's login {owned}" \
        in said, said  # fmt: skip
    assert "Removed the SSH alias pi." in said and "Kept the SSH alias nas: it is a machine another fleet's" in said
    assert said.count(release.UNMARKED.format(path=marker.PATH)) == 2 and release.NO_MARKER.format(m="box") in said
    assert said.count("Left on ") == 3 and "uninstalls nothing" in said
    assert _aliases(made).read_text() == _block("nas", OTHER)
    assert not any(_marker(one).exists() for one in machines.values())
    assert (
        not (units / "claude-remote-control.path").exists() and not (units / "claude-remote-control.service").exists()
    )
    changed = {name: _changed(before[name], _tree(one)) for name, one in machines.items()}
    held = str(_marker(pi).relative_to(pi.directory))
    assert changed["nas"] == {held} and changed["box"] == set(), changed
    allowed = (held, "home/.claude/.credentials.json", "home/.config/agent-warehouse/", "home/.config/gh/",
               "home/.tailscale-fake/", "home/markers/tailscale-joined", "home/units/", "home/systemd-loaded.json",
               "system/etc/systemd/system/claude-remote-control.")  # fmt: skip
    assert {path for path in changed["pi"] if not path.startswith(allowed)} == set(), changed["pi"]
    gone = {held, "home/.claude/.credentials.json", "home/.config/agent-warehouse/claude-login",
            "home/.config/agent-warehouse/gh-device-login", "home/markers/tailscale-joined"}  # fmt: skip
    assert gone <= changed["pi"] and not any((pi.directory / path).exists() for path in gone), changed["pi"]
    assert "logout" not in (nas.home / ".tailscale-fake" / "calls.log").read_text().split()
    assert "auth logout" not in (nas.home / ".claude" / "fake" / "calls.log").read_text()
    ends = [(event.machine, event.data.get("outcome")) for event in heard if event.kind == "end"]
    assert [outcome for _, outcome in ends] == ["succeeded"] * 3, ends


def test_at_a_terminal_the_typed_name_alone_releases_another_s_and_enter_refuses_or_declines(
    made, job, engine_guard, monkeypatch
) -> None:
    # Another fleet's marker released by its name typed, said with both values; an unreadable marker left by Enter
    # (3); Enter at this fleet's machine declined (1, C38's end). Neither left machine is changed.
    machines = _listed(made, box={}, old={}, pi={})
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _stood(monkeypatch, machines)
    mine = _fleet_id()
    _planted(machines, box=_three("box", OTHER), old=b"adopted as old, by a newer release\n", pi=_three("pi", mine))
    answers = {"box": " box\t", "old": "", "pi": ""}
    asked: list[str] = []

    async def answered(ctx, question, default, *rest, machine=None, **more):
        asked.append(question)
        return answers[next(name for name in answers if f"Type {name} to release it" in question)]

    monkeypatch.setattr(ask, "ask", answered)
    heard: list[jobs.Event] = []
    job.listen(heard.append)
    outcomes = {}
    for name, one in machines.items():
        _seams(monkeypatch, one)
        outcomes[name] = _releasing(job, name, terminal=True)
    assert outcomes == {
        "box": (EXITS["done"], []),
        "old": (EXITS["machine_refused"], []),
        "pi": (EXITS["refused"], [release.DECLINED]),
    }, _reports(heard)[-3000:]
    said = _reports(heard)
    assert f"box: its marker says fleet {OTHER}, controller none, another fleet's; this fleet is {mine}. Released by" \
        " its name typed." in said, said  # fmt: skip
    assert f"fleet {OTHER}" in asked[0] and "nothing is uninstalled" in asked[0], asked
    assert "old: its marker cannot be read (content)" in said and "Nothing was released." in said, said
    assert not _marker(machines["box"]).exists() and _marker(machines["old"]).exists()
    assert _marker(machines["pi"]).read_bytes() == _three("pi", mine)


def test_a_machine_with_no_key_filed_is_said_and_only_its_alias_is_removed(made, job, engine_guard, monkeypatch):
    far = _listed(made, far={"unkeyed": True})["far"]
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _aliases(made).parent.mkdir(parents=True, exist_ok=True)
    _aliases(made).write_text(_block("far", _fleet_id()))
    heard: list[jobs.Event] = []
    job.listen(heard.append)
    assert _releasing(job, "far") == (EXITS["failed"], [])
    said = _reports(heard)
    assert "far: no host key of it is filed here, so it is not reached and nothing on it was released" in said, said
    assert "Removed the SSH alias far." in said and _aliases(made).read_text() == ""
    assert far.calls() == []


def test_aw_release_with_confirm_lets_go_then_deploy_asks_y_again_and_another_s_is_refused(made, tmp_path) -> None:
    machines = _listed(made, pi={}, nas={})
    mine = _fleet_id()
    _planted(machines, pi=_three("pi", mine), nas=_three("nas", OTHER))
    keyed = {runner.listed_identity(name): one for name, one in machines.items()}
    pi = machines["pi"]
    patched = {"SUDO": "sudo", "UNITS": str(pi.system), "MARKERS": str(pi.home / "markers"), "UNIT": "/nowhere"}
    given = Layer1(
        _play(tmp_path),
        {identity: layer1_host(one) for identity, one in keyed.items()},
        {identity: (str(one.directory / "slash"), *OWNER) for identity, one in keyed.items()},
        {"claude_vm.engine.release": patched},
    )

    def aw(*words: str) -> tuple[int, str]:
        ran = run_aw(*words, home=made.home, timeout=180, first_on_path=(made.root / SSH_FOLDER,), layer1=given)
        return ran.returncode, " ".join((ran.stdout + ran.stderr).split())

    status, said = aw("release", "pi", "--confirm=pi", "--set", "claude_code_install_method=npm")
    assert status == EXITS["done"] and not _marker(pi).exists(), said[-3000:]
    assert "Removed its adoption marker" in said and "uninstalls nothing" in said, said[-3000:]
    status, said = aw("deploy", "pi")
    assert status == EXITS["machine_refused"], said[-3000:]
    assert re.search(r"To adopt it, run \S*aw deploy pi at a terminal and answer y\.", said), said[-3000:]
    status, said = aw("release", "nas", "--confirm=nas")
    assert status == EXITS["machine_refused"] and _marker(machines["nas"]).exists(), said[-3000:]
    assert f"its marker says fleet {OTHER}" in said and f"this fleet is {mine}" in said, said[-3000:]
    assert re.search(r"run \S*aw release nas at a terminal and type nas when it asks", said), said[-3000:]
