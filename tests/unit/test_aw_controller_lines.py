"""Card J13a: a machine's controllers' key lines on a take and on a release: lib/claude_vm/fleet/record.py's
`controllers`, engine/release.py's `own_lines`, engine/deploy.py's `_strangers` with engine/adoption.py's `strangers`,
and status's probe (guest/helper/status_probe.py's `authorized`); docs/architecture/engine/4-engine.md §16.4,
9-fleet.md §16.9 and 10-guest.md §16.10.

- In this process: the record keeps each controller it named, its key line's key and its state, from the add-on's
  format, written, exported and read back equal, and a record of any other shape is refused; status names no line of
  the record's controllers, and hands their keys to the probe.
- In this process, against F30's stand-in machines listed in machines.yml (test_aw_release_machine.py's), the record
  naming an active controller and a retired one: a release takes both one's lines out of every file sshd reads, after
  the marker (and before Tailscale over its tailnet), from a machine whose marker is this fleet's and from one whose
  marker is gone, every other line byte for byte; one refused for another fleet's marker unattended takes them out
  alone, every login and the marker left, both values said, exit 3; Enter at a terminal leaves the machine as it is.
- In this process, after a take by typed name of markers that named another fleet's controller: that controller's lines
  listed and offered, kept on n, taken out on y, a line of a controller the record names and this computer's own key
  never listed, every other line byte for byte. A release at a client (card L44), through cli/dispatch.py with these
  lines planted, is test_control_released.py's.
- In this process, at a client (card L44b), deploy's adopting with a Handing of the test's own: a machine with no marker
  seen before its question, which names the hand-over, and handed on its y, the run writing no marker, its aw-auto
  account made without the controller's key; one the seam stops never asked; one whose marker names the controller a
  change, never seen nor handed; the names not stopped on told; nothing configured. A typed name's hand-over then takes
  out a retired controller's lines and offers another fleet's, as at a computer, its question naming the controller.
  --check says the hand-over a real run would make, and acts on nothing. The listed machines opened at a client hold no
  vault key, so nothing is filed into a vault there.
- In this process, end to end at a client (review 700's M1): control/client/remote.py's client from a home with no vault
  and no vault key, its record naming C1, against F30's stand-in machines for the walk (their markers and key lines
  test_control_adopted.py's boxes) and a fake controller (the send, the scan and proof, the job): machines.yml sent
  first, each new machine asked and handed over, the names the walk did not stop on and the rest asked of the
  controller's job, and the exit the worse of the two; no vault made.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import os
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from aw_machine import SSH_FOLDER, Machine, reached_over
from fleet_fixture import HOST, Template
from harness import REPO
from pyrage import x25519
from test_aw_adopt import OTHER, _fleet_id, _marker, _planted, _three, job, made, pki
from test_aw_adopt import _listed as _adopt_listed
from test_aw_adopt import _stood as _adopt_stood
from test_aw_create import _open
from test_aw_fleet_export import _made, _no_ask
from test_aw_keylines import _fp, _key, _sshd
from test_aw_keys import _stood as _keylines_stood
from test_aw_release_machine import _changed, _listed, _logged_out, _reports, _seams, _started, _stood, _tree
from test_status_vms import RUNNING

from claude_vm.cli import status_inputs
from claude_vm.engine import adoption, configure, create, deploy, fleet, release
from claude_vm.fleet import export, files, hosts, overrides, paths, record, registry
from claude_vm.guest.helper import status_probe
from claude_vm.hosts.model import Request
from claude_vm.runs import ask
from claude_vm.runs import job as jobs
from claude_vm.schema.words import EXITS
from claude_vm.secret import Secret
from claude_vm.ssh import runner
from claude_vm.status import lines as status_lines

__all__ = ["job", "made", "pki"]
EACH_WORKER = {"worker_fleet"}
C1 = "1c1c1c1c-0000-4000-8000-000000000001"
C2 = "2c2c2c2c-0000-4000-8000-000000000002"
C3 = "3c3c3c3c-0000-4000-8000-000000000003"
# The keys: this fleet's active controller's, its retired one's, another fleet's controller's, the owner's two, this
# computer's own, and one more under another's comment.
ACTIVE, RETIRED, THEIRS, OWNERS, OWNERS_TOO, PERSON, LONE = 21, 22, 23, 24, 25, 26, 27
NAMED = (record.Controller(C1, _key(ACTIVE)), record.Controller(C2, _key(RETIRED), record.RETIRED))
SSHD = "authorizedkeysfile .ssh/authorized_keys .ssh/authorized_keys2"


@pytest.fixture(scope="module")
def worker_fleet(tmp_path_factory) -> Template:
    """The fleet made copies for this module's tests on this worker, made again on each worker (EACH_WORKER)."""
    return Template(tmp_path_factory.mktemp("worker-fleet"))


def _product(fleet_id: str, controller: str) -> str:
    return f"agent-warehouse:fleet={fleet_id}:controller={controller}"


def _files(one: Machine, first: tuple[str, ...], second: tuple[str, ...]) -> tuple[Path, Path]:
    """one's authorized_keys and authorized_keys2 holding first and second, each 0600 in a .ssh of 0700."""
    folder = one.home / ".ssh"
    folder.mkdir(mode=0o700, exist_ok=True)
    made_files = []
    for name, lines in (("authorized_keys", first), ("authorized_keys2", second)):
        path = folder / name
        path.write_text("".join(lines))
        path.chmod(0o600)
        made_files.append(path)
    return made_files[0], made_files[1]


def _without(lines: tuple[str, ...], *taken: int) -> str:
    return "".join(line for at, line in enumerate(lines) if at not in taken)


def _ours(fleet_id: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """authorized_keys with the owner's line, this fleet's active controller's, a commented copy, another fleet's
    controller's and the retired one's under options and an edited comment; authorized_keys2 with a copy of the active
    one's and the owner's other, its last line with no newline."""
    first = (
        _key(OWNERS, "owner@laptop") + "\n",
        _key(ACTIVE, _product(fleet_id, C1)) + "\n",
        "# " + _key(ACTIVE, "commented out, kept") + "\n",
        _key(THEIRS, _product(OTHER, C3)) + "\n",
        _key(RETIRED, "edited by the owner", 'from="10.0.0.0/8"') + "\n",
        "\n",
    )
    return first, (_key(ACTIVE, "a copy") + "\n", _key(OWNERS_TOO, "last, no newline"))


def _releasing(job: jobs.Job, name: str, *, terminal: bool = False) -> int:
    """run_machine in this process for name, --confirm given unless at a terminal, this fleet's record naming NAMED
    at the add-on's format: its exit status."""

    async def body() -> int:
        ctx = SimpleNamespace(job=job, cancelled=asyncio.Event(), stopping=threading.Event(), emit=job.emit,
                              shield=_open, decline=lambda _: None)  # fmt: skip
        where = paths.home(REPO)
        with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as opened:
            npm = overrides.Value("claude_code_install_method", "npm", overrides.RUN)
            ours = dataclasses.replace(opened.fleet, format=record.CONTROLLED, controllers=NAMED)
            host = dataclasses.replace(opened, fleet=ours, values={**opened.values, npm.name: npm})
            return await release.run_machine(ctx, host, release.Asking(name, not terminal, terminal, False))

    return asyncio.run(body())


def test_the_record_keeps_each_controller_it_named_written_exported_and_read_back_equal(monkeypatch, tmp_path) -> None:
    # The add-on's format alone (CONTROLLED, which control writes since card L18j): each controller once, with its key
    # line's key and its state, carried whole by an export; any other shape refused, and below it none at all.
    where, key = _made()
    found = record.path(where)
    fleet_id = record.read(where).fleet  # type: ignore[union-attr]
    written = record.FleetRecord(record.CONTROLLED, fleet_id, record.KNOWN, record.NONE, None, NAMED)
    record.write(where, written)
    assert json.loads(found.read_text())["controllers"] == [
        {"controller": C1, "key": _key(ACTIVE), "state": "active"},
        {"controller": C2, "key": _key(RETIRED), "state": "retired"},
    ]
    assert record.read(where) == written and record.raised(where) is None
    lower = dataclasses.replace(written, stores={**record.KNOWN, "vault": 1})
    found.unlink()
    record.write(where, lower)
    assert record.raised(where) == written == record.read(where)
    mine = x25519.Identity.generate()
    export.write(where, key, tmp_path / "fleet.age", recipient=str(mine.to_public()))
    carried = export.read((tmp_path / "fleet.age").read_bytes(), [Secret(str(mine))], _no_ask)[record.FILE]
    assert carried == found.read_bytes()
    found.unlink()
    files.write(found, carried.decode("utf-8"))
    assert record.read(where) == written
    one = {"controller": C1, "key": _key(ACTIVE), "state": "active"}
    for given in (
        None,
        [],
        {"controller": C1},
        [{"controller": C1, "key": _key(ACTIVE)}],
        [{**one, "since": "2026-12-16"}],
        [{**one, "controller": C1.upper()}],
        [{**one, "state": "gone"}],
        [{**one, "key": _key(ACTIVE, _product(fleet_id, C1))}],
        [{**one, "key": _key(ACTIVE, "", "restrict")}],
        [{**one, "key": "ssh-ed25519 AAAAnokey"}],
        [one, {**one, "state": "retired"}],
    ):
        found.write_text(json.dumps({"format": 2, "fleet": fleet_id, "stores": dict(record.KNOWN), "controller": "none",
                                     "controllers": given}))  # fmt: skip
        with pytest.raises(record.Unreadable, match="is not a fleet's record"):
            record.read(where)
    found.write_text(json.dumps({"format": 1, "fleet": fleet_id, "stores": dict(record.KNOWN), "controllers": [one]}))
    with pytest.raises(record.Unreadable, match="record of format 1: it holds a field that one has not"):
        record.read(where)
    for fields in ((1, NAMED), (2, list(NAMED)), (2, (one,)), (2, (NAMED[0], NAMED[0]))):
        with pytest.raises(ValueError):
            record.FleetRecord(fields[0], fleet_id, record.KNOWN, record.NONE, None, fields[1])  # type: ignore[arg-type]


def test_status_names_no_line_of_an_active_controller_and_hands_their_keys_to_its_probe_for_vms_and_machines(
    made, tmp_path, monkeypatch
) -> None:
    # The line no list names (status/lines.py's unlisted_keys) leaves the record's active controllers' lines out, none
    # of them "missing" (J19's note, 2026-12-15); a retired one's line left is named, with --remove-key's form (the
    # coordinator's ruling on review 530's L4). Both of status's roads hand the keys: a host's VMs (load) and the
    # machines machines.yml lists (hostless), from the record each caller holds (L2).
    account = tmp_path / "account"
    (account / ".ssh").mkdir(parents=True)
    listed, theirs = _key(OWNERS), _key(THEIRS)
    lines = (listed, _key(ACTIVE, _product(OTHER, C1)), _key(RETIRED, "edited"), theirs)
    (account / ".ssh" / "authorized_keys").write_text("".join(line + "\n" for line in lines))
    (account / ".ssh" / "authorized_keys").chmod(0o600)
    asked = {"listed": [listed], "sshd": {"files": [".ssh/authorized_keys"]}}
    named = status_probe.authorized({**asked, "controllers": [_key(ACTIVE)]}, str(account))
    alone = status_probe.authorized(asked, str(account))
    assert [each["fingerprint"] for each in named["unlisted"]] == [_fp(RETIRED), _fp(THEIRS)] and named["missing"] == []
    assert [each["fingerprint"] for each in alone["unlisted"]] == [_fp(ACTIVE), _fp(RETIRED), _fp(THEIRS)]
    remove = "aw deploy pi --only configure --remove-key <fingerprint>"
    assert f"{_fp(RETIRED)} in .ssh/authorized_keys" in status_lines.unlisted_keys(named["unlisted"], remove)
    where = paths.home(REPO)
    (paths.fleet_dir(where) / "machines.yml").write_text("pi:\n  address: 192.0.2.9\n  user: dev\n")
    layers = overrides.read(where, HOST)
    digest = getattr(layers, registry.row("tailscale_hostname").home).digest
    overrides.set(where, "tailscale_hostname", "alpha-box", HOST, digest, machine="alpha")

    def handed() -> list[object]:
        vms = status_inputs.load(where, None, status_inputs.Opts(), environ=os.environ)
        [row] = status_inputs.hostless(where, status_inputs.Opts(), environ=os.environ)["listed"]["machines"]
        keys = (vms["per_vm"]["alpha"]["vm"]["asked"]["keys"], vms["vm"]["asked"]["keys"], row["vm"]["asked"]["keys"])
        return [each.get("controllers") for each in keys]

    assert handed() == [None, None, None]
    monkeypatch.setattr(record, "FORMAT", record.CONTROLLED)
    held = record.read(where)
    assert held is not None
    record.write(where, dataclasses.replace(held, format=record.CONTROLLED, controllers=NAMED))
    assert handed() == [[_key(ACTIVE)]] * 3


def _released(
    made, job, engine_guard, monkeypatch, tmp_path, *, owners: tuple[str, ...] = (), linked: tuple[str, ...] = (),
    **states: tuple[dict, str | None],
) -> SimpleNamespace:  # fmt: skip
    """The machines of states released in this process, each a state and its marker's fleet (None this fleet's, ""
    no marker), Enter pressed at a terminal for "left", --confirm given elsewhere, both files of each holding _ours'
    (owners': the owner's lines alone; linked's authorized_keys2 a hard link, as J17 refuses): what each exited and
    said, its files, what changed of it and its steps begun; what was asked."""
    machines = _listed(made, **{name: state for name, (state, _) in states.items()})
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _stood(monkeypatch, machines)
    _keylines_stood(monkeypatch, _sshd(tmp_path, SSHD)[0])
    fleet_id = _fleet_id()
    _planted(machines, **{name: _three(name, held or fleet_id) for name, (_, held) in states.items() if held != ""})
    first, second = _ours(fleet_id)
    alone = (first[0], second[1])
    kept = {name: _files(one, *((alone[:1], alone[1:]) if name in owners else (first, second))) for name, one in
            machines.items()}  # fmt: skip
    for name in linked:
        os.link(kept[name][1], kept[name][1].with_name("authorized_keys2.linked"))
        if name in owners:
            kept[name][1].write_text(_key(RETIRED, "a copy") + "\n")
    if "gone" in machines:
        reached_over(machines["gone"], "100.101.102.110")
    for name in (name for name, (state, _) in states.items() if "ts" in state):
        (machines[name].home / "units" / "tailscaled").write_text(RUNNING)
    before = {name: _tree(one) for name, one in machines.items()}
    heard: list[jobs.Event] = []
    job.listen(heard.append)
    asked: list[str] = []

    async def entered(ctx, question, default, *_, machine=None, **__):
        asked.append(question)
        return ""

    monkeypatch.setattr(ask, "ask", entered)
    outcomes = {}
    for name, one in machines.items():
        _seams(monkeypatch, one)
        outcomes[name] = _releasing(job, name, terminal=name == "left")
    files_now = {name: (keys.read_text(), keys2.read_text()) for name, (keys, keys2) in kept.items()}
    return SimpleNamespace(
        machines=machines, outcomes=outcomes, files=files_now, first=first, second=second, fleet_id=fleet_id,
        changed={name: _changed(before[name], _tree(one)) for name, one in machines.items()},
        steps={name: _started(heard, one) for name, one in machines.items()}, said=_reports(heard), asked=asked,
    )  # fmt: skip


STEPS = ["find", "marker", "remote-control", "claude", "claude-key", "github"]
BOTH = {"home/.ssh/authorized_keys", "home/.ssh/authorized_keys2"}
CLAUSE = "taken out (2 lines of ~/.ssh/authorized_keys, 1 line of ~/.ssh/authorized_keys2)"


def test_a_release_takes_this_fleet_s_controllers_lines_from_a_machine_whose_marker_is_gone_or_another_s(
    made, job, engine_guard, monkeypatch, tmp_path
) -> None:
    """gone (no marker, reached over its tailnet): both controllers' lines taken out after the marker's step and before
    Tailscale's; other (another fleet's marker, unattended): taken out alone, its Claude login and its marker left,
    both values said, exit 3. Every other line of both files, and every other file of each, byte for byte as it was."""
    run = _released(made, job, engine_guard, monkeypatch, tmp_path, gone=({}, ""), other=({"login": True}, OTHER))
    assert run.outcomes == {"gone": EXITS["done"], "other": EXITS["machine_refused"]}, run.said[-3000:]
    taken = (_without(run.first, 1, 4), _without(run.second, 0))
    assert run.files == {"gone": taken, "other": taken} and run.changed == {"gone": BOTH, "other": BOTH}, run.changed
    assert run.steps == {"gone": [*STEPS, "alias", "unmark", "key-lines", "tailscale"],
                         "other": ["find", "marker", "key-lines"]}, run.steps  # fmt: skip
    assert run.said.count(f"{release.CONTROLLERS}: {CLAUSE}") == 1, run.said
    alone = release.OWN_ONLY.split("{clause}")[0].format(name="other")
    assert f"{alone}{CLAUSE}" in run.said and f"its marker says fleet {OTHER}" in run.said, run.said
    assert run.fleet_id in run.said and run.asked == [], run.asked
    assert _marker(run.machines["other"]).read_bytes() == _three("other", OTHER)


def test_this_fleet_s_marker_has_its_controllers_lines_taken_out_last_and_enter_at_a_terminal_leaves_them(
    made, job, engine_guard, monkeypatch, tmp_path
) -> None:
    """mine (this fleet's marker, not over a tailnet): both controllers' lines taken out last, after the marker; left
    (another fleet's marker, Enter at a terminal, the question naming the lines): nothing of it changed, its lines
    too, since only a run unattended or by an agent's tool takes them out alone."""
    run = _released(made, job, engine_guard, monkeypatch, tmp_path, mine=({}, None), left=({}, OTHER))
    assert run.outcomes == {"mine": EXITS["done"], "left": EXITS["machine_refused"]}, run.said[-3000:]
    held = str(_marker(run.machines["mine"]).relative_to(run.machines["mine"].directory))
    assert run.changed == {"mine": {held, *BOTH}, "left": set()}, run.changed
    taken = (_without(run.first, 1, 4), _without(run.second, 0))
    assert run.files == {"mine": taken, "left": (_without(run.first), _without(run.second))}
    assert run.steps == {"mine": [*STEPS, "tailscale", "alias", "unmark", "key-lines"], "left": ["find", "marker"]}
    assert run.said.count(f"{release.CONTROLLERS}: {CLAUSE}") == 1, run.said
    [question] = run.asked
    assert "and then the key lines of this fleet's 2 control VM(s) from every file its sshd reads" in question, question


def test_a_key_lines_step_that_fails_fails_the_release_and_keeps_tailscale_signed_in_over_its_tailnet(
    made, job, engine_guard, monkeypatch, tmp_path
) -> None:
    """Review 530's M2 and L3, authorized_keys2 a hard link (J17 refuses it): gone (no marker, over its tailnet, its
    Tailscale login the product's) exits 2, authorized_keys' lines taken out, Tailscale left signed in and said so;
    other (another fleet's marker, unattended, its one line in that file) exits 2 with none taken out; bare (another
    fleet's, no line of theirs) exits 3, none on it. Each refused one says what stands, never that lines were taken."""
    login = {"ts": {"nodekey": "c3" * 16, "state": "Running", "node-id": "nGONE", "prefs-hostname": "gone"},
             "marker": "c3" * 16}  # fmt: skip
    run = _released(made, job, engine_guard, monkeypatch, tmp_path, owners=("other", "bare"), linked=("gone", "other"),
                    gone=(login, ""), other=({}, OTHER), bare=({}, OTHER))  # fmt: skip
    failed, refused = EXITS["failed"], EXITS["machine_refused"]
    assert run.outcomes == {"gone": failed, "other": failed, "bare": refused}, run.said[-3000:]
    assert run.files["gone"] == (_without(run.first, 1, 4), _without(run.second)), run.files
    assert run.changed == {"gone": {"home/.ssh/authorized_keys"}, "other": set(), "bare": set()}, run.changed
    assert run.steps == {"gone": [*STEPS, "alias", "unmark", "key-lines", "tailscale"],
                         "other": ["find", "marker", "key-lines"], "bare": ["find", "marker", "key-lines"]}  # fmt: skip
    assert not _logged_out(run.machines["gone"]), run.said
    unread = ".ssh/authorized_keys2 on {} was not changed (hard-links): any line of the key there still logs in"
    taken = f"{release.CONTROLLERS}: taken out (2 lines of ~/.ssh/authorized_keys); {unread.format('gone')}"
    assert taken in run.said and "Tailscale: left signed in, since a step above failed" in run.said, run.said
    alone = release.OWN_ONLY.split("{clause}")[0]
    assert f"{alone.format(name='other')}none taken out; {unread.format('other')}" in run.said, run.said
    assert f"{alone.format(name='bare')}none was on it." in run.said and "were taken out" not in run.said, run.said


def test_after_a_take_every_line_of_another_controller_s_keys_is_listed_kept_on_n_and_taken_out_on_y(
    made, job, engine_guard, monkeypatch, tmp_path, home
) -> None:
    """kept and taken, each marker naming another fleet's controller (C3), taken by the name typed: C3's key chosen by
    its line in the product's form, and every line of it listed, as a y takes them all (a copy under options and
    another comment, one with options under C3's comment); never chosen: a key vm_ssh_public_keys lists or one of a
    controller the record names under C3's comment (review 530's M1, P1), this computer's own, a key under C3's
    comment with options alone (L1), another key under C1's. Kept on n; taken out on y; every other line as it was."""
    machines = _adopt_listed(made, "kept", "taken")
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _adopt_stood(monkeypatch, machines)
    _keylines_stood(monkeypatch, _sshd(tmp_path, SSHD)[0])
    fleet_id, where, c3 = _fleet_id(), paths.home(REPO), _product(OTHER, C3)
    overrides.set(where, "vm_ssh_public_keys", [_key(OWNERS, "listed")], None, overrides.read(where, None).fleet.digest)
    (home / ".ssh").mkdir(mode=0o700, exist_ok=True)
    (home / ".ssh" / "id_ed25519").write_text("")
    (home / ".ssh" / "id_ed25519.pub").write_text(_key(PERSON, "this computer's") + "\n")
    first = (
        _key(OWNERS, "owner@laptop") + "\n",
        _key(THEIRS, c3) + "\n",
        _key(ACTIVE, _product(fleet_id, C1)) + "\n",
        _key(PERSON, c3) + "\n",
        _key(OWNERS, c3) + "\n",
        _key(THEIRS, "the owner's own copy", 'from="10.0.0.0/8"') + "\n",
        _key(LONE, c3, "restrict") + "\n",
        _key(ACTIVE, c3) + "\n",
        _key(THEIRS, c3, "restrict") + "\n",
        _key(OWNERS_TOO, _product(fleet_id, C1)) + "\n",
    )
    second = (_key(THEIRS, c3),)
    _planted(machines, **{name: f"adopted as {name} on 2026-12-01\nfleet={OTHER}\ncontroller={C3}\n".encode()
                          for name in machines})  # fmt: skip
    keys = {name: _files(one, first, second) for name, one in machines.items()}
    heard: list[jobs.Event] = []
    job.listen(heard.append)
    offers: dict[str, str] = {}
    names = {runner.listed_identity(name): name for name in machines}

    async def answered(ctx, question, default, *_, machine=None, **__):
        name = names[machine]
        if "Take them out of every file" not in question:
            return name
        offers[name] = question
        assert default == "n"
        return "y" if name == "taken" else "n"

    monkeypatch.setattr(ask, "ask", answered)

    async def body() -> deploy.Adopting | None:
        ctx = SimpleNamespace(job=job, cancelled=asyncio.Event(), stopping=threading.Event(), emit=job.emit,
                              shield=_open)  # fmt: skip
        with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as opened:
            ours = dataclasses.replace(opened.fleet, format=record.CONTROLLED, controllers=NAMED)
            names = tuple(machines)
            plan = deploy.Asked(None, names, create.Plan(), configure.Plan(), machines=names, terminal=True)
            started = await deploy.adopting(ctx, dataclasses.replace(opened, fleet=ours), plan)
            if started is not None:
                await started.held.ended()
            return started

    started = asyncio.run(body())
    assert started is not None and started.failed == 0
    assert [each.outcome for each in started.decisions] == [adoption.Outcome.ADOPT] * 2
    assert all(_marker(one).read_bytes() == _three(name, fleet_id) for name, one in machines.items())
    assert sorted(offers) == ["kept", "taken"], offers
    shown = (
        f"  - ~/.ssh/authorized_keys, line 2: {_fp(THEIRS)}, fleet {OTHER}, controller {C3}\n",
        f"  - ~/.ssh/authorized_keys, line 6: {_fp(THEIRS)}, the same key under another comment (not this project's",
        f"  - ~/.ssh/authorized_keys, line 9: {_fp(THEIRS)}, fleet {OTHER}, controller {C3}, with options (not",
        f"  - ~/.ssh/authorized_keys2, line 1: {_fp(THEIRS)}, fleet {OTHER}, controller {C3}\n",
    )
    for question in offers.values():
        assert all(each in question for each in shown) and question.count("  - ") == 4, question
        assert "holds 4 key line(s)" in question and "a y takes out every line of those keys" in question, question
        assert not any(_fp(each) in question for each in (OWNERS, ACTIVE, PERSON, LONE, OWNERS_TOO)), question
    assert (keys["kept"][0].read_text(), keys["kept"][1].read_text()) == (_without(first), _without(second))
    assert (keys["taken"][0].read_text(), keys["taken"][1].read_text()) == (_without(first, 1, 5, 8), "")
    said = _reports(heard)
    assert f"kept: kept the key line(s) of control VM {C3}, which still log in to it with sudo:" in said, said
    assert "--remove-key" in said and f"taken: the key line(s) of control VM {C3} taken out" in said, said
    assert "(3 of ~/.ssh/authorized_keys, 1 of ~/.ssh/authorized_keys2)" in said, said


class _Handing:
    """engine/deploy.py's Handing as a test's own: each act recorded, the seam stopping far, every hand-over done."""

    def __init__(self, acts: list[tuple[object, ...]]) -> None:
        self.acts = acts

    def going(self, names: tuple[str, ...]) -> None:
        self.acts.append(("going", *names))

    async def seen(self, target, at, key) -> str:
        self.acts.append(("seen", target.name))
        return "far: the controller does not reach it." if target.name == "far" else ""

    async def handed(self, ctx, host, target, at, read, decision) -> int:
        self.acts.append(("handed", target.name, decision.outcome, decision.actor))
        return EXITS["done"]


def _walked_at_a_client(
    job, where: paths.Home, machines: dict[str, Machine], handing: _Handing, *, check: bool = False
) -> int:
    async def body() -> int:
        ctx = SimpleNamespace(job=job, cancelled=asyncio.Event(), stopping=threading.Event(), emit=job.emit,
                              shield=_open)  # fmt: skip
        with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as opened:
            ours = dataclasses.replace(opened.fleet, format=record.CONTROLLED, controller=C1, controllers=NAMED)
            listed = tuple(machines)
            plan = deploy.Asked(
                None,
                listed,
                create.Plan(),
                configure.Plan(),
                machines=listed,
                terminal=True,
                check=check,
                handing=handing,
            )
            return await deploy.walk(ctx, dataclasses.replace(opened, fleet=ours), plan)

    return asyncio.run(body())


def test_at_a_client_a_new_machine_s_adopt_is_its_controller_s_hand_over_seen_before_its_question(
    made, job, engine_guard, monkeypatch
) -> None:
    """Card L44b, engine/deploy.py's Handing: at a client (the record naming C1), a machine with no marker is seen
    before its question, which names the hand-over, and its y hands it over through the seam, the run writing no
    marker, its aw-auto made with the keys vm_ssh_public_keys lists alone (review 700's M2: the controller's line is
    the hand-over's); one the seam stops is never asked; one whose marker names C1 is a change, never seen nor handed;
    the names not stopped on are told (H2); the walk configures nothing (one stopped makes it failed)."""
    from claude_vm.guest import account

    machines = _adopt_listed(made, "new", "far", "ours", unkeyed=("ours",))
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _adopt_stood(monkeypatch, machines)
    fleet_id, where = _fleet_id(), paths.home(REPO)
    listed = paths.fleet_dir(where) / "machines.yml"
    listed.write_text(listed.read_text().replace("new:\n", "new:\n  automation: true\n"))
    overrides.set(where, "vm_ssh_public_keys", [_key(OWNERS, "listed")], None, overrides.read(where, None).fleet.digest)
    _planted(machines, ours=f"adopted as ours on 2026-12-01\nfleet={fleet_id}\ncontroller={C1}\n".encode())
    names = {runner.listed_identity(name): name for name in machines}
    acts: list[tuple[object, ...]] = []
    questions: dict[str, str] = {}
    made_with: list[list[str]] = []

    async def answered(ctx, question, default, *_, machine=None, **__):
        acts.append(("asked", names[machine]))
        questions[names[machine]] = question
        return "y"

    async def make(job, at, lines, **_):
        made_with.append(list(lines))
        return account.Made(False, (), 0, 0)

    monkeypatch.setattr(ask, "ask", answered)
    monkeypatch.setattr(account, "make", make)

    assert _walked_at_a_client(job, where, machines, _Handing(acts)) == EXITS["failed"]
    assert acts[-1] == ("going", "new", "ours"), acts
    assert made_with == [[_key(OWNERS, "listed")]], made_with
    new = [each for each in acts[:-1] if each[1] == "new"]
    assert new == [("seen", "new"), ("asked", "new"), ("handed", "new", adoption.Outcome.ADOPT, C1)], acts
    assert [each for each in acts if each[1] == "far"] == [("seen", "far")], acts
    assert not [each for each in acts if each[1] == "ours" and each[0] != "asked"], acts
    assert f"Then it is handed over to control VM {C1}: your key adds its key line" in questions["new"]
    # test: review 700's L3, ours's first use asks its key alone, never naming a hand-over it is not given
    assert "File this key for ours" in questions["ours"] and "handed over" not in questions["ours"], questions
    assert not _marker(machines["new"]).exists() and not _marker(machines["far"]).exists()


def test_at_a_client_the_listed_machines_open_with_the_vault_read_where_its_key_is_and_never_written(made) -> None:
    """Review 700's L9: fleet.open_machines at a client (client) reads the vault where its key is there and holds no
    vault key, so a first use files nothing into the vault; at a computer it holds the key."""
    where = paths.home(REPO)
    with fleet.open_machines(where, (), dict(os.environ)) as computer:
        assert computer.vault_key is not None
    with fleet.open_machines(where, (), dict(os.environ), client=True) as client:
        assert client.vault_key is None and client.held is None


def test_at_a_client_a_typed_name_s_hand_over_takes_out_a_retired_controller_s_lines_and_offers_another_s(
    made, job, engine_guard, monkeypatch, tmp_path, home
) -> None:
    """Review 700's H3 and L2: at a client, taken (its marker another fleet's, naming C3) and gone (this fleet's,
    naming the retired C2), each taken by its name typed at the question, which says the marker will name C1, and
    handed over: then, as at a computer, C2's line is taken out of gone unasked (J16), and C3's lines are offered on
    each and taken out on y (J13a); the owner's line stays."""
    machines = _adopt_listed(made, "taken", "gone")
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _adopt_stood(monkeypatch, machines)
    _keylines_stood(monkeypatch, _sshd(tmp_path, SSHD)[0])
    fleet_id, where = _fleet_id(), paths.home(REPO)
    (home / ".ssh").mkdir(mode=0o700, exist_ok=True)
    (home / ".ssh" / "id_ed25519").write_text("")
    (home / ".ssh" / "id_ed25519.pub").write_text(_key(PERSON, "this computer's") + "\n")
    owner, theirs = _key(OWNERS, "owner@laptop") + "\n", _key(THEIRS, _product(OTHER, C3)) + "\n"
    retired = _key(RETIRED, _product(fleet_id, C2)) + "\n"
    _planted(machines, taken=f"adopted as taken on 2026-12-01\nfleet={OTHER}\ncontroller={C3}\n".encode(),
             gone=f"adopted as gone on 2026-12-01\nfleet={fleet_id}\ncontroller={C2}\n".encode())  # fmt: skip
    keys = {name: _files(one, (owner, theirs, retired), ()) for name, one in machines.items()}
    names = {runner.listed_identity(name): name for name in machines}
    questions: dict[str, str] = {}
    offers: list[str] = []

    async def answered(ctx, question, default, *_, machine=None, **__):
        if "Take them out of every file" in question:
            offers.append(names[machine])
            return "y"
        questions[names[machine]] = question
        return names[machine]

    monkeypatch.setattr(ask, "ask", answered)
    acts: list[tuple[object, ...]] = []
    assert _walked_at_a_client(job, where, machines, _Handing(acts)) == EXITS["done"]
    handed = sorted(each for each in acts if each[0] == "handed")
    assert handed == [("handed", name, adoption.Outcome.ADOPT, C1) for name in ("gone", "taken")], acts
    assert all(f"with this fleet's ID and controller {C1}," in each for each in questions.values()), questions
    assert "taken" in offers, offers
    assert keys["taken"][0].read_text() == owner + retired
    assert keys["gone"][0].read_text() == owner


def test_end_to_end_at_a_client_with_no_vault_a_deploy_sends_adopts_hands_over_and_asks_the_controller_the_rest(
    made, engine_guard, monkeypatch
) -> None:
    """Review 700's M1 (H1, H2, its F3 and F4): remote.client's deploy at a client home with neither vault nor vault
    key, naming vm1 (no listed machine), new, shut (whose proof fails) and ours (its marker naming C1): machines.yml
    sent first; new and shut seen and asked, new handed over (its line, the proof, its marker naming C1), shut's line
    taken out again; the controller's job asked of vm1, new and ours, never
    --adopt, with the run's own words; the exit the adoption's failed, the worse; no vault or key made."""
    from test_control_adopted import KEY, Box, Ctl, _stand_in

    from claude_vm.cli.before import RunWords
    from claude_vm.control import bootstrap
    from claude_vm.control.client import handing, remote, state
    from claude_vm.fleet import sealed
    from claude_vm.guest import marker
    from claude_vm.schema.words import VERBS

    machines = _adopt_listed(made, "new", "shut", "ours")
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _adopt_stood(monkeypatch, machines)
    fleet_id, where = _fleet_id(), paths.home(REPO)
    found = record.read(where)
    assert found is not None
    controllers = (record.Controller(C1, f"{KEY.type} {KEY.data}"),)
    client = dataclasses.replace(found, format=record.CONTROLLED, controller=C1, controllers=controllers)
    record.write(where, client)
    where.key_file.unlink(missing_ok=True)
    sealed.path(where).unlink(missing_ok=True)
    ours = f"adopted as ours on 2026-12-01\nfleet={fleet_id}\ncontroller={C1}\n".encode()
    boxes = {
        runner.listed_identity(name): Box(name, [_key(OWNERS)], ours if name == "ours" else None, host=one.key,
                                          shut="Permission denied (publickey)." if name == "shut" else "")
        for name, one in machines.items()
    }  # fmt: skip
    _stand_in(monkeypatch, boxes)
    acts: list[tuple[object, ...]] = []
    questions: list[str] = []
    names = {runner.listed_identity(name): name for name in machines}

    async def answered(ctx, question, default, *_, machine=None, **__):
        questions.append(names[machine])
        return "y"

    class Controller(Ctl):
        async def scanned(self, name: str):
            acts.append(("scan", name))
            return await super().scanned(name)

    def asked(controller, control_dir, verb, run, values, *, browse=None) -> int:
        acts.append(("asked", verb.name, tuple(values["names"]), values.get("adopt"), run))
        return EXITS["done"]

    monkeypatch.setattr(ask, "ask", answered)
    monkeypatch.setattr(deploy, "asks", lambda stage: True)
    monkeypatch.setattr(state, "switch", lambda *_: "the fake controller")
    monkeypatch.setattr(remote, "agents_device", lambda controller: False)
    monkeypatch.setattr(remote, "asked", asked)
    monkeypatch.setattr(bootstrap, "_relisted", lambda *_: acts.append(("sent",)) or bootstrap.LISTED_SENT)
    monkeypatch.setattr(handing, "Relayed", lambda name, *_, **__: Controller(boxes, name))
    run = RunWords(verbosity=1)
    values = {"names": ["vm1", "new", "shut", "ours"]}
    status = remote.client(where, client, VERBS["deploy"], run, values, environ=dict(os.environ))
    assert acts[0] == ("sent",), acts
    assert ("scan", "new") in acts and ("scan", "shut") in acts and ("scan", "ours") not in acts, acts
    assert acts[-1] == ("asked", "deploy", ("vm1", "new", "ours"), None, run), acts
    assert sorted(questions) == ["new", "shut"], questions
    new, shut = boxes[runner.listed_identity("new")], boxes[runner.listed_identity("shut")]
    assert new.acts == ["add", "prove", "swap"] and new.read() == marker.Fields(fleet_id, C1), new
    assert shut.acts == ["add", "undo"] and shut.data is None and shut.lines == [_key(OWNERS)], shut
    assert status == EXITS["failed"]
    assert not where.key_file.exists() and not sealed.path(where).exists()


def test_check_at_a_client_says_the_hand_over_a_real_run_would_make_and_acts_on_nothing(
    made, job, engine_guard, monkeypatch
) -> None:
    """Review 700's M4: deploy --check of a new machine at a client says its question with the hand-over to C1 in it;
    nothing is seen, asked or handed, and no marker written."""
    machines = _adopt_listed(made, "new")
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    _adopt_stood(monkeypatch, machines)
    heard: list[jobs.Event] = []
    job.listen(heard.append)
    acts: list[tuple[object, ...]] = []
    assert _walked_at_a_client(job, paths.home(REPO), machines, _Handing(acts), check=True) == EXITS["done"]
    said = _reports(heard)
    assert f"Then it is handed over to control VM {C1}: your key adds its key line" in said, said
    assert acts == [] and not _marker(machines["new"]).exists()
