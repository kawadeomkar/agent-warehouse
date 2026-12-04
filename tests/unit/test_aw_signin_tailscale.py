"""Tailscale's web login, lib/claude_vm/guest/signin/tailscale.py's attend (docs/architecture/engine.md §16.10).

Every machine is F30's stand-in (tests/unit/aw_machine.py), reached through B3's runner and the stand-in ssh, as root by
its sudo, its tailscale tests/molecule/fake_tailscale.sh, the node's state files in the machine's home. It carries
test_tailscale.py's web-login cases, which stays as it is and still holds today's role: one up an attempt and its page
read once, the page marked pending before it is said, a page approved after up has exited joining, an admin's
approval ending the wait, a wait that runs out a report with the page still pending, an expired node's own key never
taken for the login to come, a page approved after the run the role's login, a page that is not Tailscale's or the
control server's never opened, and a machine it cannot sign in, over an expired login made by hand above all, given
one line and no up. Its own: a trusted page opened by a child meant to outlive the run, and only with login_desktop; a
stop during the wait ending it; an up tailscale refuses failing in its words; the settings held before any read.
"""

from __future__ import annotations

import ast
import asyncio
import json
import os
import re
import threading
import time
from pathlib import Path

import pytest
from aw_machine import Machine, filed, machine, ssh_stand_in, target
from harness import REPO
from test_tailscale import KEYS, NODE

from claude_vm.fleet import registry
from claude_vm.guest.layer2 import step, tailscale
from claude_vm.guest.layer2.tailscale import VpnJoin
from claude_vm.guest.signin import tailscale as signin
from claude_vm.runs import children
from claude_vm.runs import job as jobs
from claude_vm.secret import Secret
from claude_vm.ssh import runner

SOURCE = Path(signin.__file__)
FLAGS = "--reset --hostname=alpha --ssh=false --accept-routes=false --accept-dns=false"
UP = f"up --timeout=5s {FLAGS}"
LATE = {"up-waits": "0", "approve-at-read": "2"}
PAGE = re.compile(r"https://login\.tailscale\.com/a/[0-9a-f]{14}")
WAITS = (
    " This run waits up to 30 seconds; Ctrl-C ends the whole run, and the page stays valid for 7 days either way."
    " Joined this way, alpha is your own device, which your tailnet's policy lets reach the devices your other ones"
    ' can: "Keeping an agent VM off your other devices" in docs/guides/tailscale.md says how to tag it.'
)
FOREIGN = "- not Tailscale's sign-in page, so it is not opened here: check where it leads before you follow it."
ADMIN = (
    "alpha: signed in to Tailscale and waiting for an admin to approve it at"
    " https://login.tailscale.com/admin/machines; it connects by itself once approved."
)


@pytest.fixture
def job(home: Path):
    """A job of this process's own, as a run that starts the runner's children has; dropped after the test."""
    from claude_vm.fleet import paths

    made = jobs.create(
        paths.jobs_dir(paths.home(REPO)), "login", "login alpha", None, ["alpha"], {"kind": "terminal"}, True
    )
    yield made
    jobs.drop(made)


@pytest.fixture
def reach(tmp_path, engine_guard, monkeypatch):
    """A maker of stand-in machines, as test_aw_tailscale.py's: the node's state seeded from ts, the role's joined
    marker of marker (a node key's hex, or "pending"), the installed marker unless ours is false, the package unless
    package is false, and a Tailscale outside dpkg where outside."""
    root = tmp_path / "machines"
    made: list[Machine] = []
    foreign = tmp_path / "foreign"
    monkeypatch.setattr(tailscale, "FOREIGN", (str(foreign / "tailscaled"),))
    engine_guard.first_on_path(ssh_stand_in(root, made))

    def make(*, ts=None, marker=None, ours=True, package=True, outside=False) -> Machine:
        one = machine(root, "alpha", ts=ts or {}, marker=None if marker == tailscale.PENDING else marker)
        filed(one)
        (one.root_home / ".tailscale-fake").symlink_to(one.home / ".tailscale-fake")
        if marker == tailscale.PENDING:
            (one.home / "markers" / tailscale.JOINED).write_text("pending\n")
        if not ours:
            (one.home / "markers" / tailscale.INSTALLED).unlink()
        if not package:
            (one.home / "dpkg-status").unlink()
        if outside:
            foreign.mkdir()
            (foreign / "tailscaled").write_text("")
        made.append(one)
        ssh_stand_in(root, made)
        return one

    return make


@pytest.fixture
def quick(monkeypatch):
    """A wait for the approval read a fifth of a second apart, and the state settled with no pause between reads."""
    monkeypatch.setattr(signin, "POLL", 0.2)
    monkeypatch.setattr(tailscale, "PAUSE", 0.0)


@pytest.fixture
def opened(monkeypatch):
    """Every page opener attend starts, by its words, in place of starting it."""
    started: list[list[str]] = []
    monkeypatch.setattr(children, "outlive", lambda job, argv, env: started.append(list(argv)))
    return started


def _joined(made: Machine) -> str | None:
    path = made.home / "markers" / tailscale.JOINED
    return path.read_text() if path.exists() else None


def _fake(made: Machine, name: str) -> Path:
    return made.home / ".tailscale-fake" / name


def _calls(made: Machine) -> list[str]:
    path = _fake(made, "calls.log")
    return path.read_text().splitlines() if path.exists() else []


def _ups(made: Machine) -> list[str]:
    return [call for call in _calls(made) if call.startswith("up")]


def _settings(made: Machine, **over: object) -> dict[str, object]:
    return {
        "vpn": "tailscale",
        "tailscale_auth_method": "auto",
        "tailscale_ssh": False,
        "tailscale_accept_routes": False,
        "tailscale_accept_dns": False,
        "tailscale_advertise_tags": (),
        "tailscale_login_server": "",
        "tailscale_hostname": "",
        "tailscale_up_args": (),
        "vm_label": "claude",
        "tailscale_marker_dir": str(made.home / "markers"),
        "vm_name": made.name,
        "tailscale_joined_before": False,
        "tailscale_sign_in_follows": False,
        "tailscale_login_timeout": 30,
        "login_desktop": False,
        **over,
    }


def _ctx(job, made, cancelled=None, env=None, **over) -> step.Context:
    return step.Context(
        job,
        target(made),
        made.identity,
        _settings(made, **over),
        dict(os.environ) if env is None else env,
        threading.Event() if cancelled is None else cancelled,
        become_exe="sudo",
    )


def _attend(job, made, **over) -> bool:
    return asyncio.run(signin.attend(_ctx(job, made, **over)))


def _heard(job: jobs.Job) -> list[jobs.Event]:
    heard: list[jobs.Event] = []
    job.listen(heard.append)
    return heard


def _pages(heard: list[jobs.Event]) -> list[tuple[str, str]]:
    return [(event.text, event.data["page"]) for event in heard if event.kind == "waiting" and event.text]


def _reports(heard: list[jobs.Event]) -> list[str]:
    return [event.text for event in heard if event.kind == "report"]


def _nexts(heard: list[jobs.Event]) -> dict[str, str]:
    return {event.data["matter"]: event.text for event in heard if event.kind == "next"}


# ------------------------------------------------------------------ the web login ----


def test_a_machine_with_no_key_joins_by_one_up_its_page_read_once_approved_after_up_exited(job, reach):
    made = reach(ts=LATE)
    heard = _heard(job)
    assert _attend(job, made) is True
    assert _ups(made) == [UP] and "--auth-key" not in " ".join(_calls(made))
    [(said, page)] = _pages(heard)
    assert PAGE.fullmatch(page), page
    assert said == f"alpha: sign in to Tailscale at {page}{WAITS}"
    kinds = [(event.kind, event.text) for event in heard]
    assert kinds.index(("waiting", "")) > kinds.index(("waiting", said))
    [report] = _reports(heard)
    assert report.startswith("alpha: joined Tailscale in the tailnet you@example.com "), report
    assert kinds.index(("report", report)) > kinds.index(("waiting", ""))
    assert _nexts(heard) == {"tailscale": ""}
    assert _joined(made) == f"nodekey:{_fake(made, 'nodekey').read_text()}\n"


def test_the_page_is_marked_pending_before_it_is_said(job, reach):
    made = reach(ts=LATE)
    marked: list[str | None] = []
    job.listen(lambda event: marked.append(_joined(made)) if event.kind == "waiting" and event.text else None)
    _attend(job, made)
    assert marked == ["pending\n"]


def test_a_login_already_waiting_for_an_admin_shows_no_page_and_is_said(job, reach):
    made = reach(ts={"up-waits": "0", "approve-at-read": "1", "needs-approval": ""})
    heard = _heard(job)
    assert _attend(job, made) is True
    assert _pages(heard) == [] and _reports(heard) == [ADMIN]
    assert _joined(made) == f"nodekey:{_fake(made, 'nodekey').read_text()}\n"


def test_an_approval_that_waits_for_an_admin_ends_the_wait_and_is_said(job, reach, monkeypatch):
    monkeypatch.setattr(signin, "POLL", 60.0)
    made = reach(ts={**LATE, "needs-approval": ""})
    heard = _heard(job)
    began = time.monotonic()
    assert _attend(job, made, tailscale_login_timeout=300) is True
    assert time.monotonic() - began < 30
    assert len(_pages(heard)) == 1 and _reports(heard) == [ADMIN]


def test_a_wait_that_runs_out_is_a_report_and_the_page_stays_pending(job, reach, quick):
    made = reach(ts={"up-waits": "0"})
    heard = _heard(job)
    assert _attend(job, made, tailscale_login_timeout=1) is True
    assert _reports(heard) == [
        "alpha: not signed in to Tailscale yet - the page stays valid for 7 days and alpha joins by itself once you"
        " approve it; aw login alpha --only tailscale gives a fresh page."
    ]
    assert len(_ups(made)) == 1 and _joined(made) == "pending\n"


def test_an_expired_node_s_wait_that_runs_out_keeps_no_old_key_for_the_login_to_come(job, reach, quick):
    made = reach(ts={"expired": NODE, "up-waits": "0"}, marker=NODE)
    heard = _heard(job)
    assert _attend(job, made, tailscale_login_timeout=1) is True
    [report] = _reports(heard)
    assert report.startswith("alpha: not signed in to Tailscale yet - the page stays valid for 7 days"), report
    assert _joined(made) == "pending\n"


def test_a_node_whose_key_expired_signs_in_again_by_the_web(job, reach):
    made = reach(ts={"expired": NODE, "approve-after": "0"}, marker=NODE)
    heard = _heard(job)
    assert _attend(job, made) is True
    assert _ups(made) == [UP] and "--auth-key" not in " ".join(_calls(made))
    assert _reports(heard)[0].startswith("alpha: joined Tailscale ")
    assert _joined(made) == f"nodekey:{_fake(made, 'nodekey').read_text()}\n" != f"nodekey:{NODE}\n"


def test_a_page_approved_after_the_run_is_the_role_s_login_and_keeps_its_settings(job, reach, quick):
    made = reach(ts={"up-waits": "0"})
    assert _attend(job, made, tailscale_login_timeout=1) is True
    _fake(made, "approve-after").write_text("0")
    _fake(made, "prefs-hostname").write_text("drifted")
    ran = asyncio.run(step.run_steps(_ctx(job, made, tailscale_joined_before=True), [VpnJoin()]))
    assert ran == step.Ran("succeeded", (("vpn-join", True),))
    assert _joined(made) == f"nodekey:{_fake(made, 'nodekey').read_text()}\n"
    assert [call for call in _calls(made) if call.startswith("set ")] == ["set --hostname=alpha"]


# ------------------------------------------------------------------ the page ----


def test_a_trusted_page_opens_in_a_child_meant_to_outlive_the_run(job, reach, tmp_path):
    opener = tmp_path / "opener"
    opener.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$0.got"\n')
    opener.chmod(0o755)
    made = reach(ts=LATE)
    heard = _heard(job)
    _attend(job, made, env={**os.environ, "BROWSER": str(opener)}, login_desktop=True)
    [(said, page)] = _pages(heard)
    assert said.startswith(f"alpha: sign in to Tailscale at {page} (the page opens in your browser, if this machine")
    got = tmp_path / "opener.got"
    end = time.monotonic() + 10
    while not got.exists() and time.monotonic() < end:
        time.sleep(0.05)
    assert got.read_text() == f"{page}\n"


def test_a_page_is_opened_only_with_login_desktop(job, reach, opened):
    made = reach(ts=LATE)
    heard = _heard(job)
    _attend(job, made)
    [(said, _)] = _pages(heard)
    assert opened == [] and "opens in your browser" not in said and FOREIGN not in said


def test_a_page_that_is_not_tailscale_s_is_never_opened(job, reach, opened):
    made = reach(ts={**LATE, "authurl-base": "https://evil.example"})
    heard = _heard(job)
    _attend(job, made, login_desktop=True)
    [(said, page)] = _pages(heard)
    assert page.startswith("https://evil.example/a/") and f"{page} {FOREIGN} This run waits" in said
    assert opened == []


@pytest.mark.parametrize(
    ("server", "base", "trusted"),
    [
        ("https://hs.example.test/", "https://hs.example.test/register/nodekey:0a1b", True),
        ("https://hs.example.test", "https://hs.example.test.evil.example", False),
    ],
    ids=["headscale-old", "headscale-elsewhere"],
)
def test_a_page_under_the_control_server_is_trusted_however_its_address_ends(job, reach, opened, server, base, trusted):
    made = reach(ts={**LATE, "authurl-base": base})
    heard = _heard(job)
    _attend(job, made, tailscale_login_server=server, login_desktop=True)
    [(said, page)] = _pages(heard)
    assert page.startswith(f"{base}/a/")
    warned = "- not your control server's sign-in page, so it is not opened here: check where it leads before you"
    assert (warned in said) is not trusted
    assert opened == ([[os.environ["BROWSER"], page]] if trusted else [])


@pytest.mark.parametrize(
    ("page", "server", "held"),
    [
        ("https://login.tailscale.com/a/0a1b", "", True),
        ("https://login.tailscale.com/a/0a1b\n", "", False),
        ("https://login.tailscale.com/a/0a1b.evil.example", "", False),
        ("https://login.tailscale.com/a/0a1b/../../x", "", False),
        ("https://hs.example.test/register/0a1b", "https://hs.example.test", True),
        ("https://hs.example.test/register/0a1b\n", "https://hs.example.test", False),
        ("https://hs.example.test/register/0a1b x", "https://hs.example.test", False),
    ],
)
def test_a_page_past_the_end_of_a_trusted_one_is_not_trusted(page, server, held):
    assert signin.trusted(page, server) is held


# ------------------------------------------------------------------ machines it does not sign in ----


@pytest.mark.parametrize(
    ("case", "said", "left", "seen"),
    [
        (
            "not-installed",
            "alpha: Tailscale is not installed; aw deploy alpha --tags tailscale installs it, and aw"
            " login alpha --only tailscale then signs it in.",
            True,
            False,
        ),
        (
            "switched-off",
            "alpha: Tailscale is off (vpn is not tailscale), so there is nothing to sign in.",
            False,
            False,
        ),
        (
            "installed-by-hand",
            "alpha: Tailscale is installed (NeedsLogin) outside this project, so it is left as it is.",
            False,
            False,
        ),
        (
            "installed-outside-dpkg",
            "alpha: Tailscale is installed (NeedsLogin) outside this project, so it is left as it is.",
            False,
            False,
        ),
        (
            "key-only",
            "alpha: Tailscale is installed but not signed in. aw deploy alpha --tags tailscale joins it with"
            " vault_tailscale_auth_key (tailscale_auth_method: key).",
            True,
            False,
        ),
        ("signed-in", "alpha: on Tailscale in the tailnet you@example.com as ", False, True),
        (
            "expired-by-hand",
            "alpha: signed out of Tailscale (its key expired). It was signed in outside this project",
            True,
            True,
        ),
    ],
)
def test_a_machine_it_cannot_sign_in_gets_one_line_and_no_up(job, reach, case, said, left, seen):
    made, over = {
        "not-installed": lambda: (reach(package=False), {}),
        "switched-off": lambda: (reach(), {"vpn": "none"}),
        "installed-by-hand": lambda: (reach(ours=False), {}),
        "installed-outside-dpkg": lambda: (reach(ours=False, package=False, outside=True), {}),
        "key-only": lambda: (
            reach(),
            {"tailscale_auth_method": "key", "tailscale_auth_key": Secret(KEYS["good"]), tailscale.FILED: True},
        ),
        "signed-in": lambda: (
            reach(ts={"nodekey": NODE, "state": "Running", "prefs-hostname": "alpha"}, marker=NODE),
            {},
        ),
        "expired-by-hand": lambda: (reach(ts={"expired": "f" * 64, "approve-after": "1"}, marker=NODE), {}),
    }[case]()
    heard = _heard(job)
    assert _attend(job, made, **over) is seen
    assert _ups(made) == [] and [call for call in _calls(made) if not call.startswith(("status", "debug"))] == []
    [report] = _reports(heard)
    assert report.startswith(said), report
    assert (_nexts(heard)["tailscale"] != "") is left
    assert _pages(heard) == []


@pytest.mark.parametrize("key", [None, KEYS["good"]], ids=["none-in-the-store", "one-in-the-store"])
def test_the_method_key_gets_its_line_with_the_key_never_read(job, reach, monkeypatch, key):
    """The key's line where one is filed (the flag the queue's provider sets from the store); where none is, how to
    file one, never that configure joins it with the key (G42)."""

    def refused(self):
        raise AssertionError("the web login read the store's key")

    monkeypatch.setattr(Secret, "reveal", refused)
    made = reach()
    heard = _heard(job)
    over = {} if key is None else {"tailscale_auth_key": Secret(key), tailscale.FILED: True}
    assert _attend(job, made, tailscale_auth_method="key", **over) is False
    said = {
        None: "alpha: Tailscale is installed but not signed in, and tailscale_auth_method is key with no"
        " tailscale_auth_key filed: put one in the vault (aw vault tailscale_auth_key), then aw deploy alpha --tags"
        " tailscale joins it; or, with tailscale_auth_method auto, aw login alpha --only tailscale signs it in from"
        " your browser.",
        KEYS["good"]: "alpha: Tailscale is installed but not signed in. aw deploy alpha --tags tailscale joins it with"
        " vault_tailscale_auth_key (tailscale_auth_method: key).",
    }
    assert _reports(heard) == [said[key]]
    assert _ups(made) == []


# ------------------------------------------------------------------ the attempt's own rules ----


def test_a_stop_during_the_wait_ends_it_with_no_second_up_and_the_page_pending(job, reach):
    made = reach(ts={"up-waits": "0"})
    stop = threading.Event()
    heard = _heard(job)
    job.listen(lambda event: stop.set() if event.kind == "waiting" and event.text else None)
    began = time.monotonic()
    assert _attend(job, made, cancelled=stop, tailscale_login_timeout=300) is True
    assert time.monotonic() - began < 30
    assert len(_ups(made)) == 1 and _joined(made) == "pending\n"
    assert [event.text for event in heard if event.kind == "waiting"][-1] == "" and _reports(heard) == []


@pytest.mark.parametrize("when", ["before", "during"])
def test_a_stop_before_or_during_the_up_says_no_page_and_opens_nothing(job, reach, opened, monkeypatch, when):
    made = reach(ts=LATE)
    stop = threading.Event()
    real = tailscale.run

    async def stopped(ctx, words, limits=tailscale.QUICK, stdin=b""):
        done = await real(ctx, words, limits, stdin)
        if list(words[:2]) == ["tailscale", "up"]:
            stop.set()
        return done

    if when == "before":
        stop.set()
    else:
        monkeypatch.setattr(tailscale, "run", stopped)
    heard = _heard(job)
    assert _attend(job, made, cancelled=stop, login_desktop=True) is (when == "during")
    assert len(_ups(made)) == (1 if when == "during" else 0)
    assert _joined(made) == ("pending\n" if when == "during" else None)
    assert _pages(heard) == [] and opened == [] and _reports(heard) == []


def test_an_up_tailscale_refuses_fails_in_its_words_with_no_page(job, reach):
    made = reach()
    heard = _heard(job)
    with pytest.raises(step.Failed) as failed:
        _attend(job, made, tailscale_up_args=("--bogus",))
    assert str(failed.value) == "tailscale would not start the sign-in on alpha: flag provided but not defined: -bogus"
    assert len(_ups(made)) == 1 and _joined(made) is None and _pages(heard) == []


def test_a_state_of_the_machine_s_reaches_a_failure_one_line_and_bounded(job, reach, monkeypatch):
    made = reach()
    real = tailscale.run
    odd = json.dumps({"BackendState": "\u001b[2J\u001b]0;x\u0007" + "W" * 900})

    async def answers(ctx, words, limits=tailscale.QUICK, stdin=b""):
        if list(words) == list(tailscale.STATUS) and _ups(made):
            return runner.Done(0, (odd,), "")
        return await real(ctx, words, limits, stdin)

    monkeypatch.setattr(tailscale, "run", answers)
    monkeypatch.setattr(signin, "PAGE_READS", 1)
    with pytest.raises(step.Failed) as failed:
        _attend(job, made)
    said = str(failed.value)
    assert said.startswith("tailscale on alpha gave no sign-in page within 1 seconds (WWW"), said
    assert "\x1b" not in said and "\x07" not in said and len(said) < 200, said


@pytest.mark.parametrize(
    ("over", "said"),
    [
        ({"tailscale_login_timeout": 0}, "tailscale_login_timeout is a whole number of seconds, 1 or more"),
        ({"tailscale_login_timeout": True}, "tailscale_login_timeout is a whole number of seconds, 1 or more"),
        ({"tailscale_login_timeout": "300"}, "tailscale_login_timeout is a whole number of seconds, 1 or more"),
        ({"login_desktop": "yes"}, "login_desktop is true or false"),
    ],
)
def test_settings_the_web_login_cannot_take_are_refused_before_the_machine_is_read(job, reach, over, said):
    made = reach()
    with pytest.raises(step.Failed, match=re.escape(said)):
        _attend(job, made, **over)
    assert _calls(made) == [] and made.calls() == []


def test_the_settings_read_are_its_rows_and_the_join_s():
    every = {row.name for row in registry.rows()}
    assert all(registry.row(name).name == name for name in signin.ROWS)
    named = {
        node.value
        for node in ast.walk(ast.parse(SOURCE.read_text()))
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in every
    }
    assert named == set(signin.ROWS)
