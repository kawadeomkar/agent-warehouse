"""Tailscale in the sign-in queue, lib/claude_vm/engine/signin_tailscale.py (card G12b;
§16.4).

It carries test_sign_in_plays.py's and test_tailscale.py's cases of Tailscale's turn in the queue, which stay as they
are: decided machine by machine from that machine's facts, the web login started by itself where Claude's sign-in was
answered or not wanted, and never where it was skipped, which is said with the line that starts it; asked first where
tailscale_login_auto_start is off, Enter going only where Claude's was signed in, and nothing started with no terminal
to ask at; with nobody to answer, nothing started and the state's line left. Against F30's stand-ins, whose tailscale
is tests/molecule/fake_tailscale.sh, and the fake's notes: `aw login delta --only tailscale` in this process (the
markers' folder is no setting a process takes) joins a stand-in VM by the fake's page and records the join, the store's
key never on the provider's Context, which is told only whether one is filed. The decisions and the record's writes
are held with the web login swapped, record.write stood in: a login seen, by the web login or by the state of a named
run, added to the record by configure's one writer of the join field (card G12c), never clearing a join recorded.
"""

from __future__ import annotations

import asyncio
import dataclasses
import os
import threading
from collections.abc import Iterator
from pathlib import Path
from types import MappingProxyType, SimpleNamespace

import pytest
from aw_machine import SSH_FOLDER, Machine, filed, machine, ssh_stand_in, target
from harness import REPO
from pki import proxmox_pki
from test_aw_configure import _provisioned
from test_aw_create import Made, _making, _open
from test_aw_release import _own_names
from test_aw_signin_tailscale import LATE, _calls, _joined, _settings, _ups
from test_aw_tailscale import NODE

from claude_vm.engine import configure, fleet, login, record, signin_tailscale
from claude_vm.fleet import hosts, overrides, paths
from claude_vm.guest.layer2 import step, tailscale
from claude_vm.guest.signin import tailscale as web
from claude_vm.hosts.model import Request
from claude_vm.runs import ask
from claude_vm.runs import job as jobs
from claude_vm.secret import Secret

CANARY = "tskey-auth-g12b-canary"
CLIENT = "tskey-client-g42-canary"
HELD = "{0}: Tailscale's sign-in was not started, since {1}: aw login {0} --only tailscale starts it."
RECORD = record.Record(kind="vm", uuid="0b0e8a54-3c1a-4f0e-9d2b-6a7c1e2f3a4b", stage="finished", name="delta")
HOST = SimpleNamespace(client="client")
SIGNED = {"nodekey": NODE, "state": "Running"}


@pytest.fixture
def job(home: Path) -> Iterator[jobs.Job]:
    made = jobs.create(paths.jobs_dir(paths.home(REPO)), "login", "login", None, [], {"kind": "terminal"}, True)
    yield made
    jobs.drop(made)


@pytest.fixture
def heard(job) -> list[jobs.Event]:
    found: list[jobs.Event] = []
    job.listen(found.append)
    return found


@pytest.fixture
def quick(monkeypatch, tmp_path) -> None:
    """The approval read a fifth of a second apart, the state settled with no pause, and no Tailscale outside dpkg."""
    monkeypatch.setattr(web, "POLL", 0.2)
    monkeypatch.setattr(tailscale, "PAUSE", 0.0)
    monkeypatch.setattr(tailscale, "FOREIGN", (str(tmp_path / "foreign" / "tailscaled"),))


@pytest.fixture
def written(monkeypatch) -> SimpleNamespace:
    """record.write stood in: the record at write time (now, RECORD at first), and what each write's change gave (made,
    None where nothing would be sent); the client "refusing" refuses."""
    kept = SimpleNamespace(now=RECORD, made=[])

    def write(client, owned, change):
        assert owned == "owned", owned
        if client == "refusing":
            raise OSError("the notes would pass 8192 characters")
        kept.made.append(change(kept.now))
        return kept.made[-1]

    monkeypatch.setattr(record, "write", write)
    return kept


@pytest.fixture
def stood(tmp_path, engine_guard, quick):
    """A maker of stand-in machines by name, each signed out of the role's Tailscale, approved at its second read, or
    in the state given."""
    root = tmp_path / "machines"
    made: list[Machine] = []
    engine_guard.first_on_path(ssh_stand_in(root, made))

    def make(*names: str, **state: object) -> dict[str, Machine]:
        for name in names:
            one = machine(root, name, **{"ts": LATE, **state})
            filed(one)
            (one.root_home / ".tailscale-fake").symlink_to(one.home / ".tailscale-fake")
            made.append(one)
        ssh_stand_in(root, made)
        return {each.name: each for each in made}

    return make


class Claude:
    """Claude's sign-in as the queue sees it, of the test's own: each machine's end by name, not wanted where none."""

    name = "claude"

    def __init__(self, ends: dict[str, str]) -> None:
        self.ends = ends

    async def state(self, target: login.Target) -> login.State:
        return login.State(target.name in self.ends, f"{target.name}: claude read")

    def wanted(self, target: login.Target, facts: login.Facts) -> bool:
        return facts.states["claude"].wanted

    async def attend(self, target: login.Target) -> login.Ended:
        return login.Ended(self.ends[target.name])

    async def after(self, targets) -> dict[str, str]:
        return {}


def _run(job) -> SimpleNamespace:
    return SimpleNamespace(job=job, cancelled=threading.Event(), emit=job.emit)


def _target(job, run, made: Machine, vm=None, **over: object) -> login.Target:
    settings = {**_settings(made), "host_flag": "", tailscale.SECRET: Secret(CANARY), **over}
    ctx = step.Context(job, target(made), made.identity, settings, dict(os.environ), run.cancelled, become_exe="sudo")
    held = vm or SimpleNamespace(name=made.name, vmid=9001, record=None, owned="owned")
    return login.Target(made.name, made.identity, ctx, run, "", held)


async def _ready() -> None:
    return None


def _queue(run, providers, targets, *, answers=True) -> login.Queue:
    queue = login.Queue(run, SimpleNamespace(ready=_ready), tuple(providers), True, answers)
    asyncio.run(queue.sign_in(targets))
    return queue


def _next(heard, machine: str) -> str | None:
    """The last NEXT STEPS line of Tailscale's that machine's reports left, None for none."""
    told = [e.text for e in heard if e.kind == "next" and e.machine == machine and e.data.get("matter") == "tailscale"]
    return told[-1] if told else None


def _reports(heard, machine: str) -> list[str]:
    return [each.text for each in heard if each.kind == "report" and each.machine == machine]


def test_the_web_login_starts_by_itself_where_claude_s_was_answered_or_not_wanted_never_where_it_was_skipped(
    job, heard, stood, written
) -> None:
    made = stood("typed", "quiet", "skipped")
    run = _run(job)
    provider = signin_tailscale.Tailscale(HOST)
    targets = [_target(job, run, made[name]) for name in made]
    queue = _queue(run, [Claude({"typed": login.SIGNED_IN, "skipped": login.SKIPPED}), provider], targets)
    assert {name: len(_ups(each)) for name, each in made.items()} == {"typed": 1, "quiet": 1, "skipped": 0}
    assert all(_joined(made[name]) not in (None, "pending\n") for name in ("typed", "quiet"))
    ended = {each.name: queue.facts[each.key].ended["tailscale"] for each in targets}
    assert ended == {"typed": login.SIGNED_IN, "quiet": login.SIGNED_IN, "skipped": login.NOT_WANTED}
    skipped = made["skipped"].identity
    held = HELD.format("skipped", signin_tailscale.CLAUDE_SKIPPED)
    assert _reports(heard, skipped)[-1] == held and _next(heard, skipped) == held
    assert _next(heard, made["typed"].identity) == "" and queue.raised() == {}
    assert not any("auth-key" in call for each in made.values() for call in _calls(each))
    assert all(tailscale.SECRET not in provider.context(each).settings for each in targets)
    assert [each.joined for each in written.made] == [("tailscale",)] * 2


def test_with_nobody_to_answer_no_web_login_starts_and_the_state_s_line_is_left(job, heard, stood) -> None:
    """The step says why and what to do: run it at a terminal (card G12c)."""
    made = stood("alpha")["alpha"]
    run = _run(job)
    queue = _queue(run, [signin_tailscale.Tailscale(HOST)], [_target(job, run, made)], answers=False)
    assert _ups(made) == [] and queue.facts[made.identity].ended["tailscale"] == login.SKIPPED
    left = _next(heard, made.identity)
    assert left is not None and "aw login alpha --only tailscale" in left, left
    assert _reports(heard, made.identity) == [left]
    skipped = [each.data for each in heard if each.kind == "step" and each.data.get("outcome") == "skipped"]
    assert [each["why"] for each in skipped] == ["nobody to ask: run it at a terminal"] == [login.NOBODY]


def test_each_machine_is_decided_by_its_own_facts_and_asked_first_where_auto_start_is_off(
    job, heard, tmp_path, monkeypatch, written
) -> None:
    """Rows: name, Claude's end (None: not asked this run), whether the state wants a sign-in, auto start, a terminal,
    the answer typed, and what follows: the web login run, the end, the question asked (here: Enter goes)."""
    rows = [
        ("typed", login.SIGNED_IN, True, False, True, "", True, login.SIGNED_IN, "here"),
        ("refused", login.SIGNED_IN, True, False, True, "n", False, login.SKIPPED, "here"),
        ("quiet", login.NOT_WANTED, True, False, True, "", False, login.SKIPPED, "y"),
        ("quiety", login.NOT_WANTED, True, False, True, " Y ", True, login.SIGNED_IN, "y"),
        ("failed", login.FAILED, True, False, True, "", False, login.SKIPPED, "y"),
        ("auto", login.NOT_WANTED, True, True, True, "", True, login.SIGNED_IN, None),
        ("alone", None, True, False, True, "", True, login.SIGNED_IN, None),
        ("unasked", login.SIGNED_IN, True, False, False, "", False, login.SKIPPED, None),
        ("skipped", login.SKIPPED, True, True, True, "", None, None, None),
        ("signedin", login.SIGNED_IN, False, True, True, "", None, None, None),
    ]
    run = _run(job)
    provider = signin_tailscale.Tailscale(HOST)
    attended: list[str] = []
    asked: list[tuple[str, str]] = []
    terminal = {"at": 0}
    answers = {row[0]: row[5] for row in rows}

    async def attend(ctx: step.Context) -> bool:
        assert tailscale.SECRET not in ctx.settings
        attended.append(ctx.settings["vm_name"])
        return True

    async def asking(context, question, default, choices=(), hidden=False, *, machine=None):
        assert (context, default, machine) == (run, "", f"id-{question.split(':')[0]}")
        asked.append((question.split(":")[0], question))
        return answers[question.split(":")[0]]

    monkeypatch.setattr(web, "attend", attend)
    monkeypatch.setattr(ask, "ask", asking)
    monkeypatch.setattr(ask, "terminal", lambda: terminal["at"])
    for name, claude, wants, auto, here, _, starts, end, question in rows:
        made = machine(tmp_path / "machines", name)
        each = _target(job, run, made, tailscale_login_auto_start=auto)
        each = dataclasses.replace(each, key=f"id-{name}")
        provider.read[each.key] = signin_tailscale.Read(True, f"aw login {name} --only tailscale")
        facts = login.Facts({"tailscale": login.State(wants, "")}, {} if claude is None else {"claude": claude})
        terminal["at"] = 0 if here else None
        if starts is None:
            assert provider.wanted(each, facts) is False, name
            continue
        assert provider.wanted(each, facts) is True, name
        ended = asyncio.run(provider.attend(each))
        assert (name in attended, ended.end) == (starts, end), name
        said = [text for who, text in asked if who == name]
        assert len(said) == (question is not None), (name, said)
        if question is not None:
            wanted = "Enter signs it in now" if question == "here" else "Type y and Enter to sign it in now"
            assert wanted in said[0] and "waits up to 30 seconds for the approval" in said[0], said
    assert _reports(heard, "id-skipped") == [HELD.format("skipped", signin_tailscale.CLAUDE_SKIPPED)]
    assert _reports(heard, "id-unasked") == [HELD.format("unasked", signin_tailscale.NO_TERMINAL)]
    assert _next(heard, "id-unasked") == HELD.format("unasked", signin_tailscale.NO_TERMINAL)
    assert _reports(heard, "id-signedin") == []
    pending = dataclasses.replace(_target(job, run, machine(tmp_path / "machines", "waiting")), key="id-waiting")
    provider.read[pending.key] = signin_tailscale.Read(False, "waiting: not signed in to Tailscale yet")
    facts = login.Facts({"tailscale": login.State(True, "")}, {"claude": login.SKIPPED})
    assert provider.wanted(pending, facts) is False
    assert _next(heard, "id-waiting") == "waiting: not signed in to Tailscale yet"


def test_a_login_seen_is_added_to_the_record_by_configure_s_writer_never_clearing_one_and_a_failed_write_fails_it(
    job, heard, tmp_path, monkeypatch, written
) -> None:
    """Written by configure.record_joined where the record read lacks the join; a join another run recorded is kept:
    nothing seen writes nothing, and the record at write time is merged with, never replaced by the machine's word (a
    VPN beside Tailscale a stand-in's, since the record's format names Tailscale alone). _record asserts the run's host
    and the VM's Owned. A write that fails fails the machine with the line that records it."""
    run = _run(job)
    seen = {"now": True}
    called: list[tuple[str, ...]] = []
    joined = configure.record_joined

    async def attend(ctx: step.Context) -> bool:
        return seen["now"]

    def spied(client, owned, vpns, **fields) -> None:
        called.append(tuple(vpns))
        joined(client, owned, vpns, **fields)

    monkeypatch.setattr(web, "attend", attend)
    monkeypatch.setattr(configure, "record_joined", spied)
    made = machine(tmp_path / "machines", "delta")

    def ended(read: tuple[str, ...], *, client: str = "client", owned: object = "owned", stop=False) -> login.Ended:
        vm = SimpleNamespace(name="delta", vmid=9001, record=dataclasses.replace(RECORD, joined=read), owned=owned)
        each = _target(job, run, made, vm)
        if stop:
            run.cancelled.set()
        return asyncio.run(signin_tailscale.Tailscale(SimpleNamespace(client=client)).attend(each))

    assert ended(()) == login.Ended(login.SIGNED_IN)
    assert [each.joined for each in written.made] == [("tailscale",)] and called == [("tailscale",)]
    assert ended(("tailscale",)) == login.Ended(login.SIGNED_IN) and len(written.made) == 1
    written.now = dataclasses.replace(RECORD, joined=("tailscale",))
    assert ended(()) == login.Ended(login.SIGNED_IN) and written.made[1:] == [None]
    other = SimpleNamespace(joined=("other",))
    assert configure.kept_joined(other, ("tailscale",)) == ("other", "tailscale")
    written.now = RECORD
    with pytest.raises(AssertionError):
        ended((), owned=None)
    with pytest.raises(AssertionError):
        asyncio.run(signin_tailscale.Tailscale().attend(_target(job, run, made)))
    refused = ended((), client="refusing")
    said = (
        "delta has had a Tailscale login, but its record could not say so: the notes would pass 8192 characters."
        " aw deploy delta --tags tailscale records it."
    )
    assert refused == login.Ended(login.FAILED, said)
    assert _reports(heard, made.identity) == [said]
    assert _next(heard, made.identity) == "aw deploy delta --tags tailscale"
    assert ended((), stop=True) == login.Ended(login.STOPPED) and len(written.made) == 3
    run.cancelled.clear()
    seen["now"] = False
    assert ended(("tailscale",)) == login.Ended(login.NOT_WANTED) and len(written.made) == 3
    assert ended(()) == login.Ended(login.NOT_WANTED) and len(written.made) == 3


def test_the_keyless_state_is_told_whether_the_key_is_filed_so_a_vm_that_joined_before_is_told_it_is_held_back(
    job, heard, stood
) -> None:
    """A VM whose record says it joined, signed out, method auto: with a key filed its line says the key is not sent
    again, as configure's does, never that it joins it on the next configure; with none filed it names no key (G42);
    the Context holds a flag, not the key."""
    made = stood("joined")["joined"]
    run = _run(job)
    provider = signin_tailscale.Tailscale(HOST)
    said: dict[bool, str] = {}
    for kept in (True, False):
        each = _target(job, run, made, tailscale_joined_before=True, **({} if kept else {tailscale.SECRET: None}))
        settings = provider.context(each).settings
        assert settings[tailscale.FILED] is kept and tailscale.SECRET not in settings
        said[kept] = asyncio.run(provider.state(each)).said
    assert "; tailscale_auth_key is not sent again to a VM that joined before" in said[True], said
    assert "joins it on the next" not in said[True] and "tailscale_auth_key" not in said[False], said
    assert CANARY not in " ".join(event.text for event in heard)


def test_the_keyless_state_says_an_oauth_client_s_secret_with_no_tags_is_refused_never_that_it_joins(
    job, heard, stood
) -> None:
    """A VM that never joined, method auto, no tailscale_advertise_tags: with an OAuth client's secret filed its line
    says configure refuses it, as configure does and aw status says, never that the key joins it on the next configure;
    a key that would be sent keeps its line. The Context holds the key's kind as a flag, never the key (review 255,
    3)."""
    made = stood("fresh")["fresh"]
    run = _run(job)
    provider = signin_tailscale.Tailscale(HOST)
    said: dict[str, str] = {}
    for key in (CANARY, CLIENT):
        each = _target(job, run, made, **{tailscale.SECRET: Secret(key)})
        settings = provider.context(each).settings
        assert settings[tailscale.FILED_CLIENT] is (key == CLIENT) and tailscale.SECRET not in settings
        said[key] = asyncio.run(provider.state(each)).said
    assert "; tailscale_auth_key joins it on the next aw deploy --only configure" in said[CANARY], said
    assert "an OAuth client secret needs the tags it may apply in tailscale_advertise_tags" in said[CLIENT], said
    assert "joins it on the next" not in said[CLIENT], said
    told = " ".join(event.text for event in heard)
    assert CANARY not in told and CLIENT not in told


def test_a_named_login_of_a_machine_signed_in_records_the_join_it_finds_and_a_bare_one_writes_nothing(
    job, heard, stood, written
) -> None:
    """2.x recorded every login it found: so does a named run's state, by configure's writer, where the record read
    lacks the join (card G12c); a failed write fails the machine as a failure to record, with the deploy line that
    records it, as attend's does, never as a failed sign-in (review 250, 4)."""
    made = stood("signed", ts={**SIGNED, "prefs-hostname": "signed"}, marker=NODE)["signed"]
    key = made.identity
    run = _run(job)

    def vm(read: tuple[str, ...], owned: object = "owned") -> SimpleNamespace:
        return SimpleNamespace(name="signed", vmid=9001, record=dataclasses.replace(RECORD, joined=read), owned=owned)

    queue = _queue(run, [signin_tailscale.Tailscale(HOST)], [_target(job, run, made, vm(()))])
    assert [each.joined for each in written.made] == [("tailscale",)]
    assert queue.facts[key].ended["tailscale"] == login.NOT_WANTED and queue.raised() == {} and _ups(made) == []
    _queue(run, [signin_tailscale.Tailscale(HOST)], [_target(job, run, made, vm(("tailscale",)))])
    bare = login.Queue(run, SimpleNamespace(ready=_ready), (signin_tailscale.Tailscale(HOST),), False, False)
    asyncio.run(bare.report([_target(job, run, made, vm((), None))]))
    assert len(written.made) == 1 and bare.raised() == {}
    failing = signin_tailscale.Tailscale(SimpleNamespace(client="refusing"))
    queue = _queue(run, [failing], [_target(job, run, made, vm(()))])
    assert queue.raised() == {
        key: [
            "signed has had a Tailscale login, but its record could not say so: the notes would pass 8192 characters."
            " aw deploy signed --tags tailscale records it."
        ]
    }
    assert _next(heard, key) == "aw deploy signed --tags tailscale"
    assert queue.facts[key].ended["tailscale"] == login.FAILED


@pytest.fixture
def made(home, tmp_path) -> Iterator[Made]:
    """A whole fleet against the fake, as test_aw_configure.py's."""
    # aw init per test, no worker_fleet (card A49): one test makes a fleet here; a worker's template is an init too
    yield from _making(home, tmp_path, proxmox_pki(tmp_path / "pki", key_usage=True), True, None)


@pytest.mark.parametrize(("own", "asked_for"), [({}, "delta"), ({"delta": "dev-delta"}, "dev-delta")])
def test_aw_login_only_tailscale_joins_a_stand_in_vm_by_the_fake_s_page_and_records_the_join(
    made, job, engine_guard, quick, monkeypatch, own, asked_for
) -> None:
    """The card's done line, under the name the fake leaves free (its alpha is a VM outside the pool); under the
    tailscale_hostname the fleet keeps for that VM alone, where it keeps one."""
    _own_names(own)
    [(vmid, each)] = _provisioned(made, "delta").values()
    for name, content in LATE.items():
        (each.home / ".tailscale-fake" / name).write_text(content)
    (each.root_home / ".tailscale-fake").symlink_to(each.home / ".tailscale-fake")
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    monkeypatch.setattr(login, "SUDO", "sudo")
    where = paths.home(REPO)
    given = {
        "vpn": "tailscale",
        "tailscale_marker_dir": str(each.home / "markers"),
        "tailscale_login_timeout": 30,
        "login_desktop": False,
    }

    async def body() -> int:
        run = SimpleNamespace(job=job, cancelled=threading.Event(), stopping=threading.Event(), emit=job.emit)
        run.shield = _open
        with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as opened:
            values = {name: overrides.Value(name, value, overrides.RUN) for name, value in given.items()}
            secrets = MappingProxyType({**opened.secrets, tailscale.SECRET: Secret(CANARY)})
            host = dataclasses.replace(opened, values={**opened.values, **values}, secrets=secrets)
            asked = login.Asked(("delta",), "tailscale", False, (), True, False)
            return await login.signed_in(run, host, asked)

    assert asyncio.run(body()) == 0
    assert len(_ups(each)) == 1 and f"--hostname={asked_for} " in _ups(each)[0], _ups(each)
    assert _joined(each) not in (None, "pending\n")
    assert made.record(vmid).joined == ("tailscale",)
    assert not any("auth-key" in call for call in _calls(each))
