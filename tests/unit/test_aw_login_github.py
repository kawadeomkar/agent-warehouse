"""GitHub in the sign-in queue, lib/claude_vm/engine/signin_github.py (card G12a; §16.4).

It carries test_sign_in_plays.py's GitHub cases, which stays as it is: the device flow decided machine by machine from
that machine's own Claude sign-in (skipped: held back, said with the line that starts it; answered or not asked:
started, or asked first with github_login_auto_start off), a run with no terminal asking nothing and starting nothing,
its line kept, and the work after the sign-in, gh's step and the clones, run after the last prompt for every machine
signed in, its failure raised inside deploy too. The decisions are held in process (decided, attend's ways with F18's
attend stood in, the pool counted for GitHub's ten); the queue with two device flows on F30's stand-in machines, F38's
gh and the fake GitHub API; and `aw login delta echo --only github` at a terminal walks two stand-in VMs through the
fake's device flow, each cloning its private repository after.
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
import test_aw_clones
import test_aw_login
from aw_kit import aw_at_a_terminal
from aw_machine import SSH_FOLDER, Machine, filed, machine, ssh_stand_in, target
from aw_signins import DEVICE_CODE
from harness import REPO, _lines
from test_aw_clones import _settings as clone_settings
from test_aw_clones import _there
from test_aw_configure import _provisioned
from test_aw_destroy import CSI
from vt import VT

from claude_vm.engine import configure, fleet, login, routes, signin_github
from claude_vm.fleet import paths
from claude_vm.guest.layer2 import step
from claude_vm.guest.layer2.clones import Clones
from claude_vm.guest.layer2.github import GitHubAuth
from claude_vm.guest.signin import github as device
from claude_vm.runs import ask, detached
from claude_vm.runs import job as jobs

api = test_aw_clones.api
made = test_aw_login.made
QUICK = {"fake-approve-after": "0.1"}
TERM = {"TERM": "xterm-256color"}
WHOLE = re.compile(
    rf"echo enter the code {DEVICE_CODE} at https://github\.com/login/device and authorise GitHub CLI there\. This run"
    r" waits for that: .* This is GitHub CLI sign-in 2 of the ten GitHub keeps: .* makes at most ten in an hour\."
)


@pytest.fixture
def job(home: Path):
    made = jobs.create(paths.jobs_dir(paths.home(REPO)), "login", "login a b c", None, [], {"kind": "terminal"}, True)
    yield made
    jobs.drop(made)


@pytest.fixture
def heard(job) -> list[jobs.Event]:
    found: list[jobs.Event] = []
    job.listen(found.append)
    return found


def _run(job) -> SimpleNamespace:
    return SimpleNamespace(job=job, cancelled=threading.Event(), emit=job.emit)


def _said(heard: list[jobs.Event], machine: str) -> list[tuple[str, str]]:
    """Each report of machine under github, with the NEXT STEPS line recorded straight after it."""
    found, text = [], None
    for event in heard:
        if event.machine != machine:
            continue
        if event.kind == "report":
            text = event.text
        elif event.kind == "next" and text is not None:
            if event.data["matter"] == "github":
                found.append((text, event.text))
            text = None
    return found


# ------------------------------------------------------------------ in process ----


def test_how_the_flow_goes_is_decided_from_each_machine_s_own_facts() -> None:
    """2.x's sign-in variables (K24 deleted them): started where Claude was not asked, or auto_start is on and Claude's
    sign-in was not skipped; held back where it was skipped; with auto_start off, Enter starts it where Claude signed
    in, y elsewhere, a failed Claude sign-in too, where today a code entered and refused takes Enter (§16.4 says the one
    case). The work after is configure's github_projects steps."""
    rows = [
        (None, True, signin_github.GO),
        (None, False, signin_github.GO),
        (login.SKIPPED, True, signin_github.HELD),
        (login.SKIPPED, False, signin_github.HELD),
        (login.SIGNED_IN, True, signin_github.GO),
        (login.NOT_WANTED, True, signin_github.GO),
        (login.FAILED, True, signin_github.GO),
        (login.SIGNED_IN, False, signin_github.ENTER),
        (login.NOT_WANTED, False, signin_github.ASK),
        (login.FAILED, False, signin_github.ASK),
    ]
    found = []
    for claude, auto, _ in rows:
        facts = login.Facts(ended={} if claude is None else {"claude": claude})
        found.append((claude, auto, signin_github.decided(facts, auto)))
    assert found == rows
    provider = signin_github.GitHub()
    settings = {"github_login_auto_start": False}
    one = login.Target("a", "id-a", SimpleNamespace(settings=settings), None, "", SimpleNamespace(name="a", kind="vm"))
    due = login.State(True, "a: not signed in")
    assert not provider.wanted(one, login.Facts(states={"github": login.State(False, "a: signed in")}))
    assert provider.wanted(one, login.Facts(states={"github": due}, ended={"claude": login.SIGNED_IN}))
    assert provider.how == {"id-a": signin_github.ENTER}
    configured = [type(each) for each in configure.layer_2("github_projects")]
    assert [type(each) for each in signin_github.steps()] == configured


class _Attended:
    """F18's attend stood in: each call's ctx, fleet, run, show and uncounted kept, ending as given: a Signin, None,
    raising, or stopping the run."""

    def __init__(self, ends=None) -> None:
        self.calls: list[dict] = []
        self.ends = ends

    async def __call__(self, ctx, *, fleet, run, show, uncounted):
        self.calls.append({"ctx": ctx, "fleet": fleet, "run": run, "show": show, "uncounted": uncounted})
        if isinstance(self.ends, BaseException):
            raise self.ends
        if self.ends == "cancel":
            run.cancelled.set()
            raise asyncio.CancelledError
        if self.ends == "stop":
            run.cancelled.set()
            return device.Signin(ctx.machine, "cancelled")
        return device.Signin(ctx.machine, "signed_in") if self.ends is None else self.ends


def _attend(job, monkeypatch, how, *, here=True, shows=True, desktop=False, answer=None, show=None, ends=None):
    """GitHub's attend on machine a, as decided how; here, a terminal to ask at; shows, one that shows the code; answer,
    what the person types at its question (None: never asked). What it ended, F18's attend's calls and the questions."""
    attended, asked = _Attended(ends), []

    async def answered(run, question, default, choices, *, machine, enter):
        assert default == signin_github.NO, "Esc signs nothing in"
        asked.append((question, enter, machine))
        return enter if answer == "" else answer

    monkeypatch.setattr(device, "attend", attended)
    monkeypatch.setattr(device, "at_terminal", lambda job: shows)
    monkeypatch.setattr(ask, "terminal", lambda: 0 if here else None)
    monkeypatch.setattr(ask, "ask", answered)
    run = _run(job)
    ctx = SimpleNamespace(job=job, machine="id-a", settings={"login_desktop": desktop}, cancelled=run.cancelled)
    provider = signin_github.GitHub(show=show)
    one = login.Target("a", "id-a", ctx, run, "nuc", SimpleNamespace(name="a", kind="vm"))
    provider.how["id-a"] = how
    ended = asyncio.run(provider.attend(one))
    return ended, attended.calls, asked, run


LINE = "aw login a --only github --host nuc"
HERE = "aw login a --only github"


def test_attend_starts_the_flow_only_where_someone_can_answer_and_be_given_its_code(job, heard, monkeypatch) -> None:
    """Started: at a terminal that shows the code, with a caller's show, or with no terminal under login_desktop, which
    copies it; asked first where decided so, Enter or y as the decision says; never with no terminal to ask at or no one
    to give the code to, nor held back: each said with the line that starts it. F18's attend is handed the pool counted
    and the run that asks."""
    shown: list[str] = []
    rows = [
        (signin_github.GO, {}, login.SIGNED_IN, None, ""),
        (signin_github.GO, {"here": False, "shows": False, "show": shown.append}, login.SIGNED_IN, None, ""),
        (signin_github.GO, {"here": False, "shows": False, "desktop": True}, login.SIGNED_IN, None, ""),
        (signin_github.GO, {"here": False, "shows": False}, login.SKIPPED, None, signin_github.NO_ONE),
        (signin_github.HELD, {}, login.SKIPPED, None, signin_github.HELD_BACK),
        (signin_github.ENTER, {"answer": ""}, login.SIGNED_IN, signin_github.YES, ""),
        (signin_github.ASK, {"answer": ""}, login.SKIPPED, signin_github.NO, signin_github.ANSWERED_NO),
        (signin_github.ASK, {"answer": "y"}, login.SIGNED_IN, signin_github.NO, ""),
        (signin_github.ENTER, {"here": False, "answer": "y"}, login.SKIPPED, None, signin_github.UNASKED),
        (signin_github.GO, {"ends": device.Signin("id-a", "cancelled")}, login.SKIPPED, None, ""),
        (signin_github.GO, {"ends": "stop"}, login.STOPPED, None, ""),
    ]
    for how, given, end, enter, sentence in rows:
        before = len(heard)
        ended, calls, asked, run = _attend(job, monkeypatch, how, **given)
        assert ended.end == end, (how, given, ended)
        assert [each[1] for each in asked] == ([] if enter is None else [enter]), (how, given)
        assert all(question.startswith("a: gh is not signed in to GitHub.") for question, *_ in asked)
        started = end in (login.SIGNED_IN, login.STOPPED) or "ends" in given
        assert len(calls) == int(started), (how, given)
        for call in calls:
            assert (call["fleet"], call["run"], call["show"]) == ({}, run, given.get("show")), call
        said = _said(heard[before:], "id-a")
        expected = [] if not sentence else [(sentence.format(name="a", login=LINE), LINE)]
        assert said == expected, (how, given, said)


def test_a_failed_sign_in_is_said_with_its_line_and_a_ctrl_c_at_the_question_leaves_attend(
    job, heard, monkeypatch
) -> None:
    """F18's failure kept in its own words where it names the machine, else said with the line that signs it in later;
    a Ctrl-C at the question, or inside F18's flow (the eleventh's question, the wait), the run's stop and a cancel, is
    not caught here, so the queue ends the run (130)."""
    expired = "a: the GitHub sign-in did not complete. The code expired after fifteen minutes. aw login a gives one."
    ended, *_ = _attend(job, monkeypatch, signin_github.GO, ends=step.Failed(expired))
    assert ended == login.Ended(login.FAILED, expired)
    ended, *_ = _attend(job, monkeypatch, signin_github.GO, ends=step.Failed("login_desktop is true or false"))
    broke = f"a: GitHub's sign-in failed: login_desktop is true or false. {LINE} signs it in later."
    assert ended == login.Ended(login.FAILED, broke)
    ended, *_ = _attend(job, monkeypatch, signin_github.GO, ends=detached.Unhanded(detached.UNHANDED))
    gone = f"a: GitHub's sign-in failed: {detached.UNHANDED} {LINE} signs it in later."
    assert ended == login.Ended(login.FAILED, gone)
    assert _said(heard, "id-a") == [(expired, LINE), (broke, LINE), (gone, LINE)]
    with pytest.raises(asyncio.CancelledError):
        _attend(job, monkeypatch, signin_github.GO, ends="cancel")
    assert _said(heard, "id-a") == [(expired, LINE), (broke, LINE), (gone, LINE)]

    async def stopped(run, question, default, choices, *, machine, enter):
        run.cancelled.set()
        raise asyncio.CancelledError

    monkeypatch.setattr(ask, "ask", stopped)
    monkeypatch.setattr(ask, "terminal", lambda: 0)
    run = _run(job)
    ctx = SimpleNamespace(job=job, machine="id-a", settings={}, cancelled=run.cancelled)
    one = login.Target("a", "id-a", ctx, run, "", SimpleNamespace(name="a", kind="vm"))
    provider = signin_github.GitHub()
    provider.how["id-a"] = signin_github.ASK
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(provider.attend(one))


def _member(name: str, running: bool, *, address: str = "", unread: str = "", runs_unread: str = "", said: str = ""):
    return SimpleNamespace(
        name=name,
        said=said or f"{name} (VMID 9000)",
        running=running,
        address=address,
        unread=unread,
        runs_unread=runs_unread,
    )


def test_the_pool_counted_is_every_machine_by_name_read_once_a_run_and_handed_to_the_flow(job, monkeypatch) -> None:
    """F27's fleet, as F45 takes it: a machine reached by its runner Target, asked of the route one machine at a time;
    a running one with no address by NO_ADDRESS's sentence, one the route refuses by its refusal; one whose
    configuration or state was not read by that sentence (review 242, 1); one whose record alone was not read by it
    where it runs, None where Proxmox says it is stopped (review 244, 4); a stopped one None; one with no name by its
    target.said, UNNAMED where it runs; a member the read left out by its said; the other hosts' (review 244, 1), each
    VM by its name and VMID, two of one name two logins, their host's reason said once (review 250, 1 and 5)."""
    hidden = "the token may not read the configuration of hidden (VMID 9015), a member of the pool: it is never changed"
    twice = "Left out: twin, each the name of more than one VM of the pool aw-fleet, and a VM is found by its name."
    dark = "whether dark runs could not be read (Proxmox answered 500: refused)"
    scrawl = "the record of VM 9020 cannot be read: it is never changed or deleted"
    vms = [
        _member("on", True, address="192.0.2.1"),
        _member("off", False),
        _member("new", True),
        _member("odd", True, address="192.0.2.2"),
        _member("hidden", False, unread=hidden, runs_unread=hidden),
        _member("dark", False, runs_unread=dark),
        _member("scrawled", False, unread=scrawl),
        _member("scrawling", True, address="192.0.2.3", unread=scrawl),
        _member("", False, said="the VM with no name (VMID 9017)"),
        _member("", True, said="the VM with no name (VMID 9018)"),
    ]
    left = (
        (_member("twin", True, said="twin (VMID 9013)"), twice),
        (_member("twin", False, said="twin (VMID 9014)"), twice),
        (_member("twin", False, said="twin (VMID 9016)", unread=hidden, runs_unread=hidden), twice),
        (_member("twin", False, said="twin (VMID 9019)", runs_unread=dark), twice),
        (_member("twin", False, said="twin (VMID 9021)", unread=scrawl), twice),
    )
    unlisted = "mini did not answer: the connection timed out"
    running = (("nuc", "delta (VMID 9031)"), ("nuc", "delta (VMID 9032)"), ("nuc", "the VM with no name (VMID 9030)"))
    elsewhere = fleet.Elsewhere(running, (("mini", unlisted),))
    monkeypatch.setattr(signin_github.fleet, "elsewhere", lambda host: elsewhere)
    reads, asked, reached = [], [], SimpleNamespace(identity="on")

    def requested(host, names, *, change):
        reads.append((names, change))
        return SimpleNamespace(targets=tuple(vms), left=left)

    async def targets(machines):
        asked.append([each.name for each in machines])
        if machines[0].name == "odd":
            raise routes.Refused("odd's vm_ssh_options name UserKnownHostsFile, which only the product sets.")
        return (reached,)

    monkeypatch.setattr(signin_github.fleet, "requested", requested)
    monkeypatch.setattr(signin_github.fleet, "listed_names", lambda home, names: ())
    nuc = SimpleNamespace(host_flag="nuc", home=None, proxmox=True)
    provider = signin_github.GitHub(nuc, SimpleNamespace(targets=targets))
    pool = asyncio.run(provider.counted())
    no_address = (
        "new is running and reported no address, so there is nothing to connect to: aw status --host nuc shows the"
        " fleet; wait for its guest agent, then aw login new --only github --host nuc signs it in."
    )
    assert pool == {
        "on": reached,
        "off": None,
        "new": no_address,
        "odd": "odd's vm_ssh_options name UserKnownHostsFile, which only the product sets.",
        "hidden": hidden,
        "dark": dark,
        "scrawled": None,
        "scrawling": scrawl,
        "the VM with no name (VMID 9017)": None,
        "the VM with no name (VMID 9018)": signin_github.UNNAMED,
        "twin (VMID 9013)": twice,
        "twin (VMID 9014)": None,
        "twin (VMID 9016)": hidden,
        "twin (VMID 9019)": dark,
        "twin (VMID 9021)": None,
        "delta (VMID 9031) on nuc": signin_github.ELSEWHERE.format(host="nuc"),
        "delta (VMID 9032) on nuc": signin_github.ELSEWHERE.format(host="nuc"),
        "the VM with no name (VMID 9030) on nuc": signin_github.ELSEWHERE.format(host="nuc"),
        "mini's machines": signin_github.UNLISTED.format(host="mini", why=unlisted),
    }
    found = asyncio.run(device.count(job, {key: pool[key] for key in pool if key != "on"}, env={}))
    line = device.counted(found)
    assert "not mini's machines: mini could not be read, so which of its machines run is not known: mini did" in line
    assert (
        "not delta (VMID 9031) on nuc, delta (VMID 9032) on nuc, the VM with no name (VMID 9030) on nuc: nuc is another"
        " host of the fleet, and this run does not read the gh of its machines;"
    ) in line
    assert line.count("nuc is another host") == 1 and found.number == len(found.unread) + 1 == 14, found
    assert asyncio.run(provider.counted()) is pool and reads == [((), False)]
    assert asked == [["on"], ["odd"]]
    attended = _Attended()
    monkeypatch.setattr(device, "attend", attended)
    monkeypatch.setattr(device, "at_terminal", lambda job: True)
    run = _run(job)
    ctx = SimpleNamespace(job=job, machine="id-a", settings={})
    one = login.Target("a", "id-a", ctx, run, "", SimpleNamespace(name="a", kind="vm"))
    assert asyncio.run(provider.attend(one)) == login.Ended(login.SIGNED_IN)
    assert attended.calls[0]["fleet"] is pool and attended.calls[0]["run"] is run and not attended.calls[0]["uncounted"]

    async def unusable(machines):
        raise routes.Unusable("the host will not forward to its VMs: set vm_route to direct.")

    stopped = signin_github.GitHub(SimpleNamespace(host_flag="", proxmox=True), SimpleNamespace(targets=unusable))
    with pytest.raises(routes.Unusable):
        asyncio.run(stopped.counted())


# ------------------------------------------------------------------ on stand-in machines ----


def test_the_work_after_runs_on_every_machine_signed_in_at_once(job, monkeypatch) -> None:
    """after's steps begin on each machine before either's end: each stand-in waits until both have begun, so steps run
    one machine after another would fail the first (card G12c)."""
    begun: list[str] = []
    both = asyncio.Event()

    async def run_steps(ctx, steps) -> step.Ran:
        begun.append(ctx.machine)
        if len(begun) == 2:
            both.set()
        await asyncio.wait_for(both.wait(), 2.0)
        return step.Ran("succeeded")

    monkeypatch.setattr(step, "run_steps", run_steps)
    run = _run(job)
    targets = [
        login.Target(
            name,
            f"id-{name}",
            SimpleNamespace(job=job, machine=f"id-{name}", settings={}),
            run,
            "",
            SimpleNamespace(kind="vm"),
        )
        for name in ("a", "b")
    ]
    assert asyncio.run(signin_github.GitHub().after(targets)) == {}
    assert sorted(begun) == ["id-a", "id-b"]


def test_the_work_after_leaves_the_clones_out_where_github_username_names_no_account(job, monkeypatch) -> None:
    """Review 478, 4: configure said the checkouts' line once; a sign-in after it runs gh's step alone there."""
    ran: dict[str, list[str]] = {}

    async def run_steps(ctx, steps) -> step.Ran:
        ran[ctx.machine] = [each.name for each in steps]
        return step.Ran("succeeded")

    monkeypatch.setattr(step, "run_steps", run_steps)
    run = _run(job)
    targets = []
    for name, user in (("named", "octocat"), ("unnamed", "")):
        ctx = SimpleNamespace(job=job, machine=name, settings={"github_username": user})
        targets.append(login.Target(name, name, ctx, run, "", SimpleNamespace()))
    assert asyncio.run(signin_github.GitHub().after(targets)) == {}
    assert ran == {"named": ["github-auth", "clones"], "unnamed": ["github-auth"]}, ran


@pytest.fixture
def stood(tmp_path: Path, engine_guard):
    """A maker of stand-in machines, gh's device flow approving at once, reached through the stand-in ssh first on the
    test's PATH."""
    root = tmp_path / "machines"
    made: list[Machine] = []
    engine_guard.first_on_path(ssh_stand_in(root, made))

    def make(name: str, **gh: str) -> Machine:
        one = machine(root, name, gh={**QUICK, **gh})
        filed(one)
        made.append(one)
        ssh_stand_in(root, made)
        return one

    return make


class _Claude:
    """Claude's sign-in stood in: each machine's ending as ends gives it, wanted where that is no NOT_WANTED."""

    name = "claude"

    def __init__(self, ends: dict[str, str]) -> None:
        self.ends = ends

    async def state(self, target: login.Target) -> login.State:
        return login.State(self.ends[target.name] != login.NOT_WANTED, f"{target.name}: claude read")

    def wanted(self, target: login.Target, facts: login.Facts) -> bool:
        return facts.states["claude"].wanted

    async def attend(self, target: login.Target) -> login.Ended:
        return login.Ended(self.ends[target.name])

    async def after(self, targets) -> dict[str, str]:
        return {}


def _flows(made: Machine) -> list[str]:
    log = made.home / ".config" / "gh" / "calls.log"
    return [line for line in _lines(log) if line.startswith("auth login ")]


def test_github_held_where_claude_was_skipped_clones_after_the_last_flow_a_failure_raised_in_deploy(
    job, heard, stood, api, tmp_path, monkeypatch
) -> None:
    """Three machines in deploy's queue: a's Claude sign-in skipped, so no flow there, said with its line; b signed in
    to Claude and c showing no Claude prompt each sign gh in by the device flow; once c's flow, the last, has ended,
    gh's step and the clones run on b and c, each private repository cloned with gh's stored token; c's repository
    that cannot be cloned is raised at the end, inside deploy too, with the line that does it again."""
    good, bad = api("pub-one", "secret:private"), api("secret:private", "pub-two")
    shutil.rmtree(tmp_path / "git-1" / "pub-two.git")
    machines = {"a": stood("a"), "b": stood("b"), "c": stood("c")}
    monkeypatch.setattr(signin_github, "steps", lambda: (GitHubAuth(), Clones(python="python3")))
    run, shown = _run(job), []
    targets = []
    for name, each in machines.items():
        settings = clone_settings(bad if name == "c" else good, vm_name=name, login_desktop=False)
        ctx = step.Context(job, target(each), each.identity, settings, dict(os.environ), run.cancelled)
        targets.append(login.Target(name, each.identity, ctx, run, "", SimpleNamespace(name=name, kind="vm")))

    async def ready():
        return None

    claude = _Claude({"a": login.SKIPPED, "b": login.SIGNED_IN, "c": login.NOT_WANTED})
    asked = (claude, signin_github.GitHub(show=shown.append))
    queue = login.Queue(run, SimpleNamespace(ready=ready), asked, True, True, in_deploy=True)
    asyncio.run(queue.sign_in(targets))
    a, b, c = machines.values()
    assert [len(_flows(each)) for each in (a, b, c)] == [0, 1, 1]
    assert len(shown) == 2 and all(DEVICE_CODE in line for line in shown)
    held = f"a: GitHub's sign-in was not started, since its Claude sign-in was skipped: {HERE} starts it."
    assert _said(heard, a.identity)[-1] == (held, HERE)
    assert [queue.facts[each.identity].ended["github"] for each in (a, b, c)] == [login.SKIPPED, *[login.SIGNED_IN] * 2]
    assert _there(b) == ["pub-one", "secret"] and _there(c) == ["secret"]
    last_flow = (c.home / ".config" / "gh" / "fake-token").stat().st_mtime_ns
    assert last_flow <= (b.home / "projects" / "secret").stat().st_mtime_ns
    [late] = queue.raised()[c.identity]
    assert late.startswith("c is signed in to GitHub, but configuring its repositories failed: 1 of 2 repositories")
    assert "molecule/pub-two (" in late and late.endswith("aw deploy c --tags github_projects does it again.")
    assert set(queue.raised()) == {c.identity}
    assert DEVICE_CODE not in " ".join(event.text for event in heard)


def test_gh_s_state_wants_the_device_flow_only_where_it_signs_gh_in_its_line_the_one_that_starts_it(job, stood) -> None:
    out, signed = stood("out"), stood("in", **{"fake-token": "gho_signedin0000000000\n"})
    provider = signin_github.GitHub()

    def read(made: Machine, **over: object) -> login.State:
        settings = clone_settings("http://127.0.0.1:9", vm_name=made.name, host_flag="nuc", login_desktop=False, **over)
        ctx = step.Context(job, target(made), made.identity, settings, dict(os.environ), threading.Event())
        one = login.Target(made.name, made.identity, ctx, _run(job), "nuc", SimpleNamespace(name=made.name, kind="vm"))
        return asyncio.run(provider.state(one))

    wanted, held = read(out), read(signed)
    assert wanted.wanted and wanted.left == "aw login out --only github --host nuc", wanted
    assert wanted.said.startswith("out: not signed in to GitHub"), wanted
    assert not held.wanted and held.left == "" and held.said.startswith("in: already signed in to GitHub as molecule")
    # test: card L13, a token withheld from an agent's run is the sign-in's way still, so no code is shown for it
    assert not read(out, github_token_withheld=True).wanted
    assert _flows(out) == [] and _flows(signed) == []


def test_under_the_github_app_s_opt_in_deploy_and_login_start_no_device_flow_and_say_the_mint_s_line(
    job, heard, stood
) -> None:
    """Review 525's M2 (card L29e): under the opt-in, on a machine whose gh is signed out and one whose App login is
    past its hour, deploy's queue and aw login's start no device flow and show no code: each machine is not wanted, and
    says layer 2's line, a mint next, left to do. The opt-in off, gh signed out wants the flow, as before, and so it
    does where the fleet's record names no controller, on which the opt-in waits (review 531's L3: settings_of)."""
    out, old = stood("out"), stood("old", **{"fake-token": "ghs_424242_eyJh.eyJ_old-00.sig\n", "fake-refused": ""})
    run, shown = _run(job), []

    async def ready():
        return None

    def targets(app: bool, controller: str = "0b0e3a8c-5d2f-4e61-9a7b-3c4d5e6f7a8b") -> list[login.Target]:
        made = []
        for each in (out, old):
            given = clone_settings("http://127.0.0.1:9", vm_name=each.name, login_desktop=False, github_app=app)
            values = {name: SimpleNamespace(value=value, layer="fleet") for name, value in given.items()}
            record = SimpleNamespace(controller=controller)
            host = SimpleNamespace(name="pve", values=values, own={}, secrets={}, host_flag="", fleet=record)
            vm = fleet.Target("vm", each.name, "id", "pve", "pve", 4013, "dev")
            settings = {**configure.settings_of(host, vm), "host_flag": ""}  # type: ignore[arg-type]
            assert settings["github_app"] is (app and controller != "none"), settings["github_app"]
            ctx = step.Context(job, target(each), each.identity, settings, dict(os.environ), run.cancelled)
            vm = SimpleNamespace(name=each.name, kind="vm")
            made.append(login.Target(each.name, each.identity, ctx, run, "", vm))
        return made

    for in_deploy in (True, False):
        provider = signin_github.GitHub(show=shown.append)
        queue = login.Queue(run, SimpleNamespace(ready=ready), (provider,), True, True, in_deploy=in_deploy)
        asyncio.run(queue.sign_in(targets(True)))
        assert [queue.facts[each.identity].ended["github"] for each in (out, old)] == [login.NOT_WANTED] * 2
    assert _flows(out) == [] and _flows(old) == [] and shown == []
    for each, why in ((out, "is not signed in"), (old, "Its hour is out")):
        said = _said(heard, each.identity)
        assert len(said) == 2 and all(text == left for text, left in said), said
        assert why in said[0][0] and "a mint now (credentials.mint)" in said[0][0], said
        assert "aw login" not in said[0][0] and "device flow" not in said[0][0], said
    assert asyncio.run(signin_github.GitHub().state(targets(False)[0])).wanted
    assert asyncio.run(signin_github.GitHub().state(targets(True, controller="none")[0])).wanted


# ------------------------------------------------------------------ aw login, against the fake ----


def test_aw_login_two_names_only_github_walks_two_stand_in_machines_through_the_device_flow_each_cloning_after(
    made, api
) -> None:
    """The card's done line, `aw login alpha beta --only github`, under the names the fake leaves free, at a terminal of
    80 columns under the region: each machine signs gh in by the fake's device flow, its code shown above the region
    whole with the count, echo's second of the ten once delta signed in, the code on the region's line of the wait
    (C59), and in no record or log; then each clones its private repository, after the last flow."""
    vms = _provisioned(made, "delta", "echo")
    for name, approve in (("delta", "0.1"), ("echo", "0.6")):
        (vms[name][1].home / ".config" / "gh" / "fake-approve-after").write_text(approve)
    url = api("pub-one", "secret:private")
    sets = ("login_desktop=false", "github_username=molecule", f"github_projects_api_url={url}")
    asked = ("login", "delta", "echo", "--only", "github", *(word for each in sets for word in ("--set", each)))
    folder = made.root / SSH_FOLDER
    screen, seen = VT(80, 50), {}
    region = re.compile(rf"^ ⏸ GitHub: enter {DEVICE_CODE} at github\.com/login/device · echo · \d:\d\d$")

    def act(chunk: bytes, output: bytes, master: int, process) -> None:
        screen.feed(chunk)
        lines = [line.rstrip() for line in screen.lines]
        if "echo" not in seen and not screen.in_frame and any(region.match(line) for line in lines):
            seen["echo"] = lines

    rc, output = aw_at_a_terminal(
        *asked, home=made.home, env=TERM, first_on_path=(folder,), size=(80, 50), act=act, timeout=240, poll=0.05
    )
    shown = " ".join(CSI.sub("", output.decode(errors="replace")).split())
    assert rc == 0, shown
    codes = [match.start() for match in re.finditer(f"enter the code {DEVICE_CODE}", shown)]
    assert len(codes) == 2 and shown.index("delta enter the code") < shown.index("echo enter the code"), shown
    assert "This is GitHub CLI sign-in 2 of the ten" in shown[codes[1] :], shown
    on_screen = " ".join(" ".join(seen.get("echo", [])).split())
    assert WHOLE.search(on_screen), "\n".join(seen.get("echo", [])) or shown
    assert screen.frame_wraps == 0
    ran = [job for job in jobs.listed(paths.jobs_dir(paths.home(REPO))) if job.read().get("verb") == "login"]
    files = [path for job in ran for path in sorted(job.folder.rglob("*")) if path.is_file()]
    files += [Path(str(job.read().get("log"))) for job in ran]
    assert len(ran) == 1 and all(path.is_file() for path in files), files
    assert [path for path in files if DEVICE_CODE.encode() in path.read_bytes()] == []
    (_, delta), (_, echo) = vms["delta"], vms["echo"]
    assert _there(delta) == ["pub-one", "secret"] and _there(echo) == ["pub-one", "secret"], shown
    last_flow = (echo.home / ".config" / "gh" / "fake-token").stat().st_mtime_ns
    assert last_flow <= (delta.home / "projects" / "secret").stat().st_mtime_ns
