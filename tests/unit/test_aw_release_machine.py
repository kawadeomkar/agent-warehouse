"""Card J13: `aw release <machine>` ends the logins this project made on a listed machine, takes off Remote Control's
units and the vault's API key, removes its alias (this fleet's block alone) and this fleet's marker, and uninstalls
nothing; engine/release.py's `letting`, `run_machine` and `run`, guest/layer2/remote_control.py's `take_off`,
engine/aliases.py's `unlist`, engine/signin_claude.py's `account`; docs/architecture/engine/4-engine.md §16.4.

In this process, nothing started: the decision by the marker read for each state and each way the run was asked; the
words that refuse a release before its run (a VM, two names, --confirm naming another, no terminal and no --confirm);
and the sentence of what stays installed, held to the paths layer 1 changes (guest/desired.py's TABLE).

In this process, against F30's stand-in machines listed in machines.yml (test_aw_adopt.py's), each marker read and
removed by J5's helper in the folder that stands for /: pi, adopted by this fleet with Remote Control's units and a
login of the product's for each vendor and the vault's API key, each recorded by its marker, and nas, adopted too, with
the owner's own: pi's end and their markers go, Tailscale last over its tailnet, its logout detached; nas's are left
and said in X23's order; each alias of this fleet's removed and another fleet's kept; every file of either machine
unchanged by digest but for the marker, the product's logins, their markers and the units; a machine with no marker
released with nothing of a marker to remove; a product login left fails the run and keeps the marker, and over its
tailnet keeps Tailscale's login too; one with no key filed has its alias alone removed. At a terminal: another
fleet's marker released by its name typed, an unreadable one refused by Enter, Enter on this fleet's declined and
--confirm asking nothing, a marker changed at the question decided again; started by an agent's tool (I7), nothing
asked and another fleet's refused. Through `aw release` with no terminal: pi released by --confirm and a second deploy
asking the plain y again; another fleet's machine refused with both values.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from aw_kit import Layer1, run_aw
from aw_machine import SSH_FOLDER, Machine, layer1_host, machine, reached_over, ssh_stand_in
from fleet_fixture import Template
from harness import REPO
from test_aw_adopt import (
    KNOWN,
    OTHER,
    OWNER,
    _fleet_id,
    _four,
    _marker,
    _planted,
    _play,
    _slash,
    _three,
    job,
    made,
    pki,
)
from test_aw_adopt import _stood as _adopt_stood
from test_aw_create import _open
from test_aw_destroy_save import _remote_control
from test_aw_run_lock import stood_lock
from test_aw_run_lock_wired import _asked, _ctx, _until
from test_aw_run_lock_wired import other as other
from test_status_vms import RUNNING

from claude_vm.engine import adoption, aliases, deploy, fleet, release, runlocks, signin_claude
from claude_vm.fleet import hosts, overrides, paths, record
from claude_vm.guest import desired, marker, remote, runlock
from claude_vm.guest.layer2 import claude_settings, remote_control, step
from claude_vm.guest.layer2 import github as gh_step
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
VAULT_TOKEN = "github_pat_unittestreleasevault000"
KEY = "sk-ant-api03-unittestreleasemachine"


@pytest.fixture(scope="module")
def worker_fleet(tmp_path_factory) -> Template:
    """The fleet made copies for this module's tests on this worker, made again on each worker (EACH_WORKER)."""
    return Template(tmp_path_factory.mktemp("worker-fleet"))


LOGS = {"calls.log", "sudo.log", "lock-sudo.log", "systemctl.log"}
RUN = ("slash", "run")
ASKED = adoption.Asked


def _listed(made, **given: dict) -> dict[str, Machine]:
    """Stand-in machines of the states given, listed in machines.yml, each key filed but a state's unkeyed one, and
    the folder that stands for / and tailscaled's unit file made on each (test_aw_adopt.py's _listed, with a state for
    each)."""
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
        (one.directory / "tailscaled.service").touch()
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
    stood_lock(monkeypatch, roots)


def _seams(monkeypatch, one: Machine) -> None:
    """release's sudo the stand-in's, its units and Tailscale's markers in one's folders, tailscaled's unit present
    (H1 of review 521): its state the stand-in systemctl's, stopped unless home/units/tailscaled says otherwise."""
    monkeypatch.setattr(release, "SUDO", "sudo")
    monkeypatch.setattr(release, "UNITS", str(one.system / "etc" / "systemd" / "system"))
    monkeypatch.setattr(release, "MARKERS", str(one.home / "markers"))
    monkeypatch.setattr(release, "UNIT", str(one.directory / "tailscaled.service"))
    monkeypatch.setattr(release, "LOGOUT_AFTER", 0)


def _logged_out(one: Machine, within: float = 0.0) -> bool:
    """Whether one's Tailscale was logged out, as its stand-in's calls.log says, waited for within seconds at most (a
    logout started detached)."""
    calls, deadline = one.home / ".tailscale-fake" / "calls.log", time.monotonic() + within
    while True:
        if calls.exists() and "logout" in calls.read_text().split():
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.05)


def _started(heard: list[jobs.Event], one: Machine) -> list[str]:
    """Each step of one's release begun, in its order (X23's, L1 of review 521)."""
    return [each.text for each in heard if each.kind == "step" and each.machine == runner.listed_identity(one.name)
            and "outcome" not in each.data]  # fmt: skip


def _settings(one: Machine, key: str, *, marked: bool, owners: bool = True) -> dict:
    """one's ~/.claude/settings.json holding key as claude-settings writes it, beside a setting of the owner's in its
    env (owners) and one outside it; marked, with claude-settings' marker of it (§16.10): what it holds."""
    held = {"env": {"ANTHROPIC_API_KEY": key, **({"OWNERS_OWN": "1"} if owners else {})}, "model": "opus"}
    (one.home / ".claude").mkdir(parents=True, exist_ok=True)
    (one.home / ".claude" / "settings.json").write_text(json.dumps(held, indent=2, sort_keys=True) + "\n")
    if marked:
        ours = one.home / ".config" / "agent-warehouse"
        ours.mkdir(parents=True, exist_ok=True)
        (ours / "claude-api-key").write_text(hashlib.sha256(key.encode()).hexdigest() + "\n")
    return held


def _releasing(
    job: jobs.Job,
    name: str,
    *,
    terminal: bool = False,
    fleet_id: str = "",
    confirmed: bool | None = None,
    agent: bool = False,
) -> tuple[int, list[str]]:
    """run_machine in this process for name, confirmed by --confirm unless at a terminal (or as confirmed says), started
    by an agent's tool where agent says, Claude Code installed by npm so that the stand-in's is found: its exit status
    and each decline."""
    declined: list[str] = []

    async def body() -> int:
        ctx = SimpleNamespace(job=job, cancelled=asyncio.Event(), stopping=threading.Event(), emit=job.emit,
                              shield=_open, decline=declined.append)  # fmt: skip
        where = paths.home(REPO)
        with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as opened:
            npm = overrides.Value("claude_code_install_method", "npm", overrides.RUN)
            mine = dataclasses.replace(opened.fleet, fleet=fleet_id) if fleet_id else opened.fleet
            host = dataclasses.replace(opened, fleet=mine, values={**opened.values, npm.name: npm})
            sure = not terminal if confirmed is None else confirmed
            return await release.run_machine(ctx, host, release.Asking(name, sure, terminal, agent))

    return asyncio.run(body()), declined


def _tree(one: Machine) -> dict[str, str]:
    """Every file of one's folder by its path in it, a link by where it points, a log and the run lock's file in /run
    (card L20e: a tmpfs, emptied at each start) left out: its digest."""
    found = {}
    for path in sorted(one.directory.rglob("*")):
        if path.name in LOGS or path.parent.name == "fake" or path.relative_to(one.directory).parts[:2] == RUN:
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


def test_claude_s_marker_is_a_digest_of_the_account_and_none_names_no_account(monkeypatch) -> None:
    # L7 of review 521: what claude-login records, never the e-mail itself, and nothing where no account is named,
    # which mark says; a status not read after the sign-in fails it (Low 6 of review 524).
    plain = signin_claude.account({"loggedIn": True, "email": EMAIL})
    assert plain == hashlib.sha256(f"{EMAIL}\n".encode()).hexdigest() and EMAIL not in plain
    assert signin_claude.account({"loggedIn": True, "email": EMAIL, "orgId": "org-1"}) not in ("", plain)
    assert signin_claude.account({"loggedIn": True}) == signin_claude.account({"email": " "}) == ""
    written: list[str] = []
    statuses = iter(({}, {"loggedIn": True}, {"loggedIn": True, "email": EMAIL}))

    async def auth(ctx):
        return "/usr/bin/claude", next(statuses)

    async def write(ctx, path, mode, content):
        written.append(content)

    monkeypatch.setattr(remote_control, "auth", auth)
    monkeypatch.setattr(claude_settings, "write_file", write)
    with pytest.raises(step.Failed, match="claude auth status"):
        asyncio.run(signin_claude.mark(SimpleNamespace()))
    assert asyncio.run(signin_claude.mark(SimpleNamespace())) == signin_claude.NO_ACCOUNT and written == []
    assert asyncio.run(signin_claude.mark(SimpleNamespace())) == "" and written == [f"{plain}\n"]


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
    stays = ("docker group", "~/.claude/settings.json", "~/.claude/CLAUDE.md", "~/.ansible")
    assert all(each in said for each in stays), said
    missing = [each for each in sorted(places) if each not in said and each.rsplit("/", 1)[0] + "/" not in said]
    assert missing == [], missing
    assert "/var/lib/agent-warehouse/" in said and "uninstalls nothing" in said and "Docker and containerd" in said


def test_only_the_product_s_logins_end_and_nothing_else_of_either_machine_changes(
    made, job, engine_guard, monkeypatch
) -> None:
    """pi, reached over its tailnet: Remote Control's units, a login of the product's for each vendor recorded by its
    marker (J10's claude-login digest, gh-device-login, tailscale-joined, tailscaled running) and the vault's API key by
    claude-api-key: each ends, gh by --user where it holds two accounts, Tailscale last, its logout started detached
    (M1 of review 524); nas: the owner's own logins and key, its product markers stale, in X23's order: left and said,
    the markers removed; every other file unchanged by digest. box, with no adoption marker, reached over its tailnet:
    its vault-token gh login signed out, its stopped tailscaled neither started nor logged out, which fails the run."""
    digest = hashlib.sha256(TOKEN.encode()).hexdigest()
    seeded = {"nodekey": "a1" * 16, "state": "Running", "node-id": "nPI1", "prefs-hostname": "pi"}
    owners = {"nodekey": "b2" * 16, "state": "Running", "node-id": "nNAS2", "prefs-hostname": "nas"}
    boxes = {"nodekey": "e5" * 16, "state": "Running", "node-id": "nBOX5", "prefs-hostname": "box"}
    machines = _listed(
        made,
        pi={"login": True, "gh": {"fake-token": TOKEN, "fake-two-accounts": ""}, "ts": seeded, "marker": "a1" * 16,
            "projects": True},
        nas={"login": True, "gh": {"fake-token": TOKEN}, "ts": owners, "marker": "d4" * 16, "projects": True},
        box={"gh": {"fake-token": VAULT_TOKEN}, "ts": boxes, "marker": "e5" * 16},
    )  # fmt: skip
    pi, nas, box = machines["pi"], machines["nas"], machines["box"]
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _stood(monkeypatch, machines)
    units = _remote_control(pi)
    (pi.home / "units" / "tailscaled").write_text(RUNNING)
    (nas.home / "units" / "tailscaled").write_text(RUNNING)
    reached_over(pi, "100.101.102.103")
    reached_over(box, "100.101.102.104")
    ours = pi.home / ".config" / "agent-warehouse"
    ours.mkdir(parents=True, exist_ok=True)
    (ours / "claude-login").write_text(hashlib.sha256(f"{EMAIL}\n".encode()).hexdigest() + "\n")
    (ours / "gh-device-login").write_text(f"{digest}\n")
    (box.home / ".config" / "agent-warehouse").mkdir(parents=True, exist_ok=True)
    vault = hashlib.sha256(VAULT_TOKEN.encode()).hexdigest()
    (box.home / ".config" / "agent-warehouse" / "gh-login").write_text(f"{vault}\n")
    _settings(pi, KEY, marked=True, owners=False)
    _settings(nas, "sk-ant-owners-own-key", marked=False)
    stale = nas.home / ".config" / "agent-warehouse"
    stale.mkdir(parents=True, exist_ok=True)
    (stale / "claude-login").write_text(hashlib.sha256(b"someone-else@example.com\n").hexdigest() + "\n")
    (stale / "gh-login").write_text(hashlib.sha256(b"a token since replaced").hexdigest() + "\n")
    (stale / "claude-api-key").write_text(hashlib.sha256(KEY.encode()).hexdigest() + "\n")
    mine = _fleet_id()
    _planted(machines, pi=_three("pi", mine), nas=_three("nas", mine))
    _aliases(made).parent.mkdir(parents=True, exist_ok=True)
    _aliases(made).write_text(_block("pi", mine) + _block("nas", OTHER))
    before = {name: _tree(one) for name, one in machines.items()}
    heard: list[jobs.Event] = []
    job.listen(heard.append)

    for one in machines.values():
        _seams(monkeypatch, one)
        exit = EXITS["failed" if one is box else "done"]
        assert _releasing(job, one.name) == (exit, []), _reports(heard)[-3000:]

    said = _reports(heard)
    assert "Remote Control: its units stopped and removed (claude-remote-control.path, claude-remote-control.service)" \
        in said and "Claude Code: signed out of the login this project made" in said, said  # fmt: skip
    assert f"Claude Code's API key: {release.KEY_TAKEN}" in said and KEY not in repr(heard), said
    assert "gh signed out; the token this project signed it in with stays valid" in said and "so release does" in said
    assert "GitHub: gh signed out (github_token is the fleet's, so it is not revoked)" in said, said
    assert f"Tailscale: {release.LATER}; its device stays in your tailnet" in said, said
    assert "or the machine, should it join again, joins as pi-1" in said and "a VM built again" not in said, said
    owned = "is not one this project made (no marker of its records it), so it is left"
    assert f"Claude Code: its login {owned}; Claude Code's API key: {release.KEY_OWNERS}; GitHub: the token gh holds" \
        f" {owned}; Tailscale: its node's login {owned}" in said, said  # fmt: skip
    assert "Tailscale: tailscaled is stopped, so its node, the login this project made, was not logged out" in said
    assert "Removed the SSH alias pi." in said and "Kept the SSH alias nas: it is a machine another fleet's" in said
    assert said.count(release.UNMARKED.format(path=marker.PATH)) == 2 and release.NO_MARKER.format(m="box") in said
    assert said.count("Left on ") == 3 and "uninstalls nothing" in said
    steps = ["find", "marker", "remote-control", "claude", "claude-key", "github", "alias", "unmark", "tailscale"]
    assert _started(heard, pi) == _started(heard, box) == steps, (_started(heard, pi), _started(heard, box))
    assert _started(heard, nas) == [*steps[:6], "tailscale", "alias", "unmark"], _started(heard, nas)
    assert _aliases(made).read_text() == _block("nas", OTHER)
    assert not any(_marker(one).exists() for one in machines.values())
    assert (
        not (units / "claude-remote-control.path").exists() and not (units / "claude-remote-control.service").exists()
    )
    assert json.loads((pi.home / ".claude" / "settings.json").read_text()) == {"model": "opus"}
    changed = {name: _changed(before[name], _tree(one)) for name, one in machines.items()}
    held = str(_marker(pi).relative_to(pi.directory))
    stales = ("home/markers/tailscale-joined", *(f"home/.config/agent-warehouse/{each}" for each in
              ("claude-login", "gh-login", "claude-api-key")))  # fmt: skip
    assert changed["nas"] == {held, *stales} and not any(stale.iterdir()), changed
    assert changed["box"] == {"home/.config/agent-warehouse/gh-login", "home/.config/gh/fake-token"}, changed
    allowed = (held, "home/.claude/.credentials.json", "home/.claude/settings.json", "home/.config/agent-warehouse/",
               "home/.config/gh/", "home/.tailscale-fake/", "home/markers/tailscale-joined", "home/units/",
               "home/systemd-loaded.json", "system/etc/systemd/system/claude-remote-control.")  # fmt: skip
    assert {path for path in changed["pi"] if not path.startswith(allowed)} == set(), changed["pi"]
    gone = {held, "home/.claude/.credentials.json", "home/.config/agent-warehouse/claude-login",
            "home/.config/agent-warehouse/claude-api-key", "home/.config/agent-warehouse/gh-device-login",
            "home/markers/tailscale-joined"}  # fmt: skip
    assert gone <= changed["pi"] and not any((pi.directory / path).exists() for path in gone), changed["pi"]
    assert "auth logout --hostname github.com --user molecule" in (pi.home / ".config" / "gh" / "calls.log").read_text()
    assert _logged_out(pi, within=10.0) and not _logged_out(nas) and not _logged_out(box)
    assert "start" not in (box.home / "systemctl.log").read_text().split()
    assert "start" not in [json.loads(each)["args"][0] for each in (pi.home / "systemctl.log").read_text().splitlines()]
    assert "auth logout" not in (nas.home / ".claude" / "fake" / "calls.log").read_text()
    ends = [event.data.get("outcome") for event in heard if event.kind == "end"]
    assert ends == ["succeeded", "succeeded", "failed"], ends


def test_at_a_terminal_the_typed_name_alone_releases_another_s_and_enter_refuses_or_declines(
    made, job, engine_guard, monkeypatch
) -> None:
    # Another fleet's marker released by its name typed, said with both values; an unreadable marker left by Enter
    # (3); Enter at this fleet's machine declined (1, C38's end), then --confirm there asks nothing (F4 of review 521);
    # a marker that changes while its name is typed read again and decided again (F3). No left machine is changed. box,
    # tailscaled's unit present and no tailscale-joined: Tailscale untouched, never started (H1 of review 521).
    machines = _listed(made, box={}, old={}, pi={}, moved={})
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _stood(monkeypatch, machines)
    mine = _fleet_id()
    _planted(machines, box=_three("box", OTHER), old=b"adopted as old, by a newer release\n", pi=_three("pi", mine),
             moved=_three("moved", OTHER))  # fmt: skip
    answers = {"box": " box\t", "old": "", "pi": "", "moved": "moved"}
    asked: list[str] = []
    third = _three("moved", "5c6d7e8f-9012-4345-a678-90abcdef1234")

    async def answered(ctx, question, default, *rest, machine=None, **more):
        asked.append(question)
        name = next(name for name in answers if f"Type {name} to release it" in question)
        if name == "moved":
            _planted(machines, moved=third)
        return answers[name]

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
        "moved": (EXITS["machine_refused"], []),
    }, _reports(heard)[-3000:]
    said = _reports(heard)
    assert f"box: its marker says fleet {OTHER}, controller none, another fleet's; this fleet is {mine}. Released by" \
        " its name typed." in said, said  # fmt: skip
    assert f"fleet {OTHER}" in asked[0] and "nothing is uninstalled" in asked[0], asked
    assert "old: its marker cannot be read (content)" in said and "Nothing was released." in said, said
    assert not _marker(machines["box"]).exists() and _marker(machines["old"]).exists()
    box = machines["box"].home
    assert (
        not (box / ".tailscale-fake" / "calls.log").exists()
        and "start" not in (box / "systemctl.log").read_text().split()
    )
    assert f"Tailscale: {release.UNTOUCHED}" in said, said
    assert _marker(machines["pi"]).read_bytes() == _three("pi", mine)
    assert release.STALE.format(name="moved") in said and _marker(machines["moved"]).read_bytes() == third, said
    asking = len(asked)
    _seams(monkeypatch, machines["pi"])
    assert _releasing(job, "pi", terminal=True, confirmed=True) == (EXITS["done"], []), _reports(heard)[-3000:]
    assert len(asked) == asking and not _marker(machines["pi"]).exists(), asked[asking:]


def test_an_agent_s_release_asks_nothing_and_leaves_another_s_marker_to_a_person(
    made, job, engine_guard, monkeypatch
) -> None:
    """I7: a release an agent's tool started, --confirm given by the server once its dialog was answered, asks nothing
    even with a terminal, and refuses another fleet's marker with the way at a terminal (AGENT_WAY): no tool types a
    name past it."""
    machines = _listed(made, box={})
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _stood(monkeypatch, machines)
    _planted(machines, box=_three("box", OTHER))
    asked: list[str] = []

    async def answered(ctx, question, *rest, **more):
        asked.append(question)
        return "box"

    monkeypatch.setattr(ask, "ask", answered)
    heard: list[jobs.Event] = []
    job.listen(heard.append)
    _seams(monkeypatch, machines["box"])
    outcome = _releasing(job, "box", terminal=True, confirmed=True, agent=True)
    said = _reports(heard)
    assert outcome == (EXITS["machine_refused"], []) and asked == [], said[-3000:]
    assert _marker(machines["box"]).read_bytes() == _three("box", OTHER)
    assert re.search(r"An agent's tool never releases it from that marker: run \S*aw release box at a terminal and type"
                     r" box when it asks\.", said), said  # fmt: skip


def test_a_product_login_left_fails_and_keeps_the_marker_and_over_its_tailnet_its_tailscale_login_too(
    made, job, engine_guard, monkeypatch
) -> None:
    """edge, reached over the tailnet the product joined it to: a settings.json naming the vault's key that is no
    longer JSON, beside its marker, fails that step (M3 of review 524), and an alias that could not be removed fails
    too (L5): the run fails (2), its adoption marker kept and said (M1 of review 521); Tailscale's login, which the
    line said would cut off, is left and said, its marker kept, no logout run (M2 of review 524)."""
    over = release.over_tailnet
    connections = ("1 2 100.101.102.103 22", "1 2 fd7a:115c:a1e0::1 22", "1 2 192.0.2.9 22", "", "edge.ts.net")
    assert [over(each) for each in connections] == [True, True, False, False, False]
    seeded = {"nodekey": "c3" * 16, "state": "Running", "node-id": "nEDGE3", "prefs-hostname": "edge"}
    machines = _listed(made, edge={"ts": seeded, "marker": "c3" * 16})
    edge = machines["edge"]
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _stood(monkeypatch, machines)
    _planted(machines, edge=_three("edge", _fleet_id()))
    (edge.home / "units" / "tailscaled").write_text(RUNNING)
    reached_over(edge, "100.101.102.105")
    _settings(edge, KEY, marked=True)
    broken = (edge.home / ".claude" / "settings.json").read_text().replace('"opus"', '"opus",')
    (edge.home / ".claude" / "settings.json").write_text(broken)
    _aliases(made).parent.mkdir(parents=True, exist_ok=True)
    _aliases(made).write_text(_block("edge", _fleet_id()))

    async def refused(*given) -> None:
        raise OSError("Read-only file system")

    monkeypatch.setattr(aliases, "_cut_ours", refused)
    heard: list[jobs.Event] = []
    job.listen(heard.append)
    _seams(monkeypatch, edge)

    assert _releasing(job, "edge") == (EXITS["failed"], []), _reports(heard)[-3000:]
    said = _reports(heard)
    assert f"Claude Code's API key: {release.UNPARSED}" in said and "Its SSH alias was not removed" in said, said
    assert re.search(r"its adoption marker, \S+, stays, since the release failed for Claude Code's API key and its SSH"
                     r" alias: \S*aw release edge goes on from it\.", said), said  # fmt: skip
    assert re.search(r"Tailscale: left signed in, since a step above failed and this run came in over its tailnet:"
                     r" \S*aw release edge reaches it again", said), said  # fmt: skip
    joined = edge.home / "markers" / "tailscale-joined"
    assert _marker(edge).exists() and joined.exists() and not _logged_out(edge)
    assert (edge.home / ".config" / "agent-warehouse" / "claude-api-key").exists() and KEY not in repr(heard)


@dataclasses.dataclass
class _Answers:
    """A listed machine whose commands answer from answers, by their words; any other succeeds, saying nothing."""

    answers: dict[tuple[str, ...], runner.Done]
    name: str = "pi"
    hostname: str = "pi"
    kind: str = "machine"

    async def run(self, words, as_root=False, limits=release.QUICK):
        return self.answers.get(tuple(words), runner.Done(0, (), ""))


def test_a_product_login_not_read_or_ended_or_its_program_gone_fails_its_step() -> None:
    # Lows 1, 3 and 4 of review 524, in this process: Claude's sign-out failing, gh's token unread, either program
    # gone where a marker records its login, and tailscale not answering where tailscale-joined records one.
    sh, done = (lambda *words: tuple(release._sh(*words))), runner.Done
    status = json.dumps({"loggedIn": True, "email": EMAIL})
    recorded = {sh(release.READ, release.CLAUDE_MARKER): done(0, (signin_claude.account({"email": EMAIL}),), "")}
    claude = {sh(release.CLAUDE_AUTH, "npm", "status"): done(0, (status,), ""), **recorded,
              sh(release.CLAUDE_AUTH, "npm", "logout"): done(1, (), "network down")}  # fmt: skip
    gone = {sh(release.CLAUDE_AUTH, "npm", "status"): done(0, ("absent",), ""), **recorded}
    marks = {sh(release.READ, release.GITHUB_MARKERS[0]): done(0, ("0" * 64,), "")}
    gh = {sh(gh_step.FIND): done(0, ("found",), ""), sh(gh_step.STORED): done(1, (), "boom"), **marks}
    no_gh = {sh(gh_step.FIND): done(0, ("absent",), ""), **marks}
    node = {release.STATUS: done(1, (), "tailscaled is not running")}
    api = release.Api(method="none")
    got = {
        "claude": asyncio.run(release.caught(release.CLAUDE, release.claude_made(_Answers(claude), "npm"))),
        "claude gone": asyncio.run(release.caught(release.CLAUDE, release.claude_made(_Answers(gone), "npm"))),
        "gh": asyncio.run(release.caught(release.GITHUB, release.github_made(_Answers(gh)))),
        "gh gone": asyncio.run(release.caught(release.GITHUB, release.github_made(_Answers(no_gh)))),
    }
    assert {name: (each.left, each.failed) for name, each in got.items()} == dict.fromkeys(got, (True, True)), got
    assert got["claude"].said.startswith("could not sign out") and got["gh"].said.startswith("the token gh holds")
    assert got["claude gone"].said == release.CLAUDE_GONE.format(method="npm"), got
    assert got["gh gone"].said == release.GH_GONE, got
    assert "gh auth logout --hostname github.com --no-revoke by hand" in got["gh gone"].said, got
    down = release.DAEMON_DOWN.format(where=f"at {release.ADMIN}")
    node_left = asyncio.run(release.tailscale(_Answers(node), api, [], "a1" * 16, "absent"))
    assert node_left == release.Released(release.TAILSCALE, down, True), node_left
    nothing = {sh(release.CLAUDE_AUTH, "npm", "status"): done(0, ("absent",), "")}
    assert asyncio.run(release.claude_made(_Answers(nothing), "npm")) == release.Released(release.CLAUDE, "")


def test_a_release_leaves_a_machine_whose_run_lock_another_run_holds(made, job, other, engine_guard, monkeypatch):
    """Q1 of card L20e: a release takes box's run lock at its decision, before its first change; with no terminal,
    box held by a deploy's run is refused (3) naming that run, and nothing of it changes, its marker kept."""
    machines = _listed(made, box={})
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _adopt_stood(monkeypatch, machines)
    _stood(monkeypatch, machines)
    _seams(monkeypatch, machines["box"])
    mine = _fleet_id()
    _planted(machines, box=_four("box", mine))
    before = _tree(machines["box"])
    heard: list[jobs.Event] = []
    job.listen(heard.append)

    async def body() -> int:
        where = paths.home(REPO)
        with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as opened:
            host = dataclasses.replace(opened, fleet=dataclasses.replace(opened.fleet, fleet=mine))
            holder = await deploy.adopting(_ctx(other), host, _asked("box"))
            assert holder is not None
            try:
                ctx = _ctx(job)
                ctx.decline = lambda *_: None
                return await release.run_machine(ctx, host, release.Asking("box", True, False, False))
            finally:
                await holder.held.ended()

    status = asyncio.run(body())
    said = _reports(heard)
    assert status == EXITS["machine_refused"], said[-3000:]
    holds = rf"box: fleet {mine}'s run {other.id} \(since \d\d:\d\d:\d\d UTC\) holds its run lock, so this run changes"
    assert re.search(holds + r" nothing there\. Run \S*aw release box again once that run ends\.", said), said
    assert _changed(before, _tree(machines["box"])) == set(), said
    assert _marker(machines["box"]).read_bytes() == _four("box", mine)
    assert _started(heard, machines["box"]) == ["find", "marker"], _started(heard, machines["box"])


def test_a_release_whose_lock_is_lost_or_that_is_cancelled_at_its_first_step_begins_no_other(
    made, job, engine_guard, monkeypatch
):
    """H1 and L2 (FF) of review 634: box's lease lost as its first step runs, the run is stopped (LOST), begins no
    further step, keeps box's marker (the lock's next holder may have written its own) and fails; a second release,
    cancelled at that step, gives box's lock up all the same."""
    machines = _listed(made, box={})
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _adopt_stood(monkeypatch, machines)
    _stood(monkeypatch, machines)
    _seams(monkeypatch, machines["box"])
    mine = _fleet_id()
    _planted(machines, box=_four("box", mine))
    leases: list[tuple[runlock.Lease, runner.Target]] = []
    taking, hung = runlock.take, []

    async def kept(job, target, **more):
        found = await taking(job, target, **more)
        if isinstance(found, runlock.Lease):
            leases.append((found, target))
        return found

    async def units(ctx, *_):
        if leases[1:]:
            hung.append(True)
            await asyncio.Event().wait()
        await leases[0][0].session.end()
        await _until(ctx.cancelled.is_set, "the stop")
        return release.Released(release.REMOTE_CONTROL, "")

    monkeypatch.setattr(runlock, "take", kept)
    monkeypatch.setattr(release, "_units", units)
    heard: list[jobs.Event] = []
    job.listen(heard.append)
    stops: list[str] = []

    async def body() -> tuple[int, object]:
        where = paths.home(REPO)
        with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as opened:
            host = dataclasses.replace(opened, fleet=dataclasses.replace(opened.fleet, fleet=mine))
            asking = release.Asking("box", True, False, False)
            status = await asyncio.wait_for(release.run_machine(_ctx(job, stops), host, asking), 60)
            again = asyncio.ensure_future(release.run_machine(_ctx(job), host, asking))
            await _until(lambda: again.done() or bool(hung), "the second release's first step")
            again.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.wait_for(again, 60)
            password = remote.Password(lambda: host.password)
            env = dict(host.environ)
            box = leases[1][1]
            free = await runlock.take(job, box, fleet=OTHER, run="after", wait=False, env=env, password=password)
            if isinstance(free, runlock.Lease):
                await free.release()
            return status, free

    status, free = asyncio.run(body())
    said = _reports(heard)
    lost = runlocks.LOST.format(name="box", why="its session ended")
    assert (status, stops) == (EXITS["failed"], [lost]), said[-3000:]
    begun = _started(heard, machines["box"])
    assert begun == ["find", "marker", release.UNITS_STEP] * 2, begun
    never = [release.CLAUDE_STEP, release.KEY_STEP, release.GITHUB_STEP, release.TAILSCALE_STEP, "alias", "unmark"]
    assert _skipped(heard, machines["box"]) == never, _skipped(heard, machines["box"])
    assert _halted_line(heard), [each.text for each in heard if each.kind == "next"]
    assert _marker(machines["box"]).read_bytes() == _four("box", mine)
    assert hung and isinstance(free, runlock.Lease), free


def _skipped(heard: list[jobs.Event], one: Machine) -> list[str]:
    return [each.text for each in heard if each.kind == "step" and each.machine == runner.listed_identity(one.name)
            and each.data.get("outcome") == "skipped"]  # fmt: skip


def _halted_line(heard: list[jobs.Event]) -> bool:
    """Whether the NEXT STEPS line said with box's HALTED is the command to run, aw release box (M1 of review 637)."""
    said = release.HALTED.format(name="box")
    at = next(i for i, each in enumerate(heard) if each.kind == "report" and each.text == said)
    line = next(each.text for each in heard[at:] if each.kind == "next")
    return re.fullmatch(r"\S*aw release box", line) is not None


def test_a_marker_another_party_wrote_during_the_release_is_kept(made, job, engine_guard, monkeypatch):
    """M3 of review 637: box's marker rewritten by another fleet while its alias is removed (as a run that took the
    lock this computer has not yet heard it lost would write it): read again before the removal, it is kept, said, and
    the release fails (2)."""
    machines = _listed(made, box={})
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _adopt_stood(monkeypatch, machines)
    _stood(monkeypatch, machines)
    _seams(monkeypatch, machines["box"])
    mine = _fleet_id()
    _planted(machines, box=_four("box", mine))
    unlisting = aliases.unlist

    async def unlist(*args, **more):
        found = await unlisting(*args, **more)
        _planted(machines, box=_four("box", OTHER))
        return found

    monkeypatch.setattr(aliases, "unlist", unlist)
    heard: list[jobs.Event] = []
    job.listen(heard.append)
    status, _ = _releasing(job, "box", fleet_id=mine)
    said = _reports(heard)
    assert status == EXITS["failed"], said[-3000:]
    changed = f"box: its adoption marker, {marker.PATH}, changed during this release (a file whose SHA-256"
    assert changed in said, said[-3000:]
    assert _marker(machines["box"]).read_bytes() == _four("box", OTHER)


@pytest.mark.parametrize("at", ["alias", "unmark", "key-lines"])
def test_a_release_stopped_after_its_alias_its_marker_or_its_key_lines_begins_nothing_after(
    made, job, engine_guard, monkeypatch, at
):
    """L1 and L2 of review 637: box's lease lost during its alias, or during its marker's removal (sent: X75's known
    gap), or a person's Ctrl-C during the controllers' key lines: no step after begins, each said skipped and HALTED
    said with the line; the marker removed only once its step ran; a lost lock fails (2), a Ctrl-C ends it cancelled."""
    machines = _listed(made, box={})
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _adopt_stood(monkeypatch, machines)
    _stood(monkeypatch, machines)
    _seams(monkeypatch, machines["box"])
    mine = _fleet_id()
    _planted(machines, box=_four("box", mine))
    leases: list[runlock.Lease] = []
    ctxs: list[SimpleNamespace] = []
    taking, unlisting, removing = runlock.take, aliases.unlist, marker.remove

    async def kept(job, target, **more):
        found = await taking(job, target, **more)
        if isinstance(found, runlock.Lease):
            leases.append(found)
        return found

    async def stopped() -> None:
        if at == "key-lines":
            ctxs[0].cancelled.set()
            return
        await leases[0].session.end()
        await _until(ctxs[0].cancelled.is_set, "the stop")

    async def unlist(*args, **more):
        found = await unlisting(*args, **more)
        if at == "alias":
            await stopped()
        return found

    async def remove(*args, **more):
        found = await removing(*args, **more)
        if at == "unmark":
            await stopped()
        return found

    async def own_lines(*_):
        if at == "key-lines":
            await stopped()
        return release.Released(release.CONTROLLERS, "")

    for module, name, function in ((runlock, "take", kept), (aliases, "unlist", unlist), (marker, "remove", remove),
                                   (release, "own_lines", own_lines)):  # fmt: skip
        monkeypatch.setattr(module, name, function)
    heard: list[jobs.Event] = []
    job.listen(heard.append)

    async def body() -> int:
        where = paths.home(REPO)
        with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as opened:
            controller = record.Controller("1c1c1c1c-0000-4000-8000-000000000001", machines["box"].key)
            named = dataclasses.replace(opened.fleet, fleet=mine, format=2, controllers=(controller,))
            host = dataclasses.replace(opened, fleet=named)
            ctxs.append(_ctx(job))
            asking = release.Asking("box", True, False, False)
            return await asyncio.wait_for(release.run_machine(ctxs[0], host, asking), 60)

    status = asyncio.run(body())
    said = _reports(heard)
    begun = _started(heard, machines["box"])
    skipped = [step for step in _skipped(heard, machines["box"]) if step not in begun]
    after = ["alias", "unmark", release.LINES_STEP]
    assert begun[-1] == at and skipped == after[after.index(at) + 1 :], (begun, skipped)
    assert _halted_line(heard), said[-3000:]
    assert _marker(machines["box"]).exists() == (at == "alias"), at
    box = runner.listed_identity("box")
    [end] = [each.data["outcome"] for each in heard if each.kind == "end" and each.machine == box]
    cancelled = at == "key-lines"
    assert (status, end) == ((EXITS["cancelled"], "cancelled") if cancelled else (EXITS["failed"], "failed")), said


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
