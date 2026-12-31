"""GitHub's device flow, lib/claude_vm/guest/signin/github.py's attend (docs/architecture/engine/10-guest.md §16.10).

Every machine is F30's stand-in (tests/unit/aw_machine.py), reached through B3's runner and the stand-in ssh, which runs
a command as sshd does (F39); its gh is F38's (tests/unit/aw_signins.py), which prints its device flow as gh 2.106.0
does, all of it on standard error, and never reads its input nor ends with its channel. It carries the device-flow cases
of the deleted github_projects role's tests (card K28): the code and GitHub's own page shown, the approval found by gh's
state and not its words, an expired code, a gh that shows no code or hangs, one that quits after naming another page,
never quoted, the scopes set, the desktop's steps off, and its two opened_* runs with recorders first on PATH. Its own:
the flow under timeout 930 and its end removing its own mark alone, a link or another run's left, the code read from
standard error, the code shown and in no event, record or text log, the default shown only at an attached run's terminal
and in no detached run's log, due's gates and the unchecked login it leaves, the login marked as the product's by its
own marker, the flow ended at Ctrl-C, at the run's end and with the run killed with nothing of it left on the machine,
gh's sign-out recording its revoke, and a private repository cloned after the sign-in.
"""

from __future__ import annotations

import ast
import asyncio
import dataclasses
import hashlib
import io
import json
import os
import pickle
import shlex
import signal
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
import test_aw_clones
from aw_machine import Machine, filed, left, machine, ssh_stand_in, target
from aw_signins import DEVICE_CODE, DEVICE_TOKEN, EXPIRED
from harness import REPO, _default_signals, _lines
from test_aw_clones import _settings as clone_settings
from test_aw_clones import _there
from test_aw_github_credential import CANNED, FOREIGN_PAGE, TOKENS, USERNAME

from claude_vm.fleet import paths, registry
from claude_vm.guest.layer2 import github, step
from claude_vm.guest.layer2.clones import Clones
from claude_vm.guest.layer2.github import GitHubAuth
from claude_vm.guest.signin import github as signin
from claude_vm.runs import ask, children, textlog
from claude_vm.runs import job as jobs

PAGE = "https://github.com/login/device"
DEVICE_FLOW = ["gh", "auth", "login", "--hostname", "github.com", "--git-protocol", "https", "--web", "--skip-ssh-key"]
FIRST = signin.counted(signin.Count())
WAITS = (
    " This run waits for that: the wait ends by itself when the code expires, after fifteen minutes, and Ctrl-C ends"
    f" the whole run. {FIRST}"
)
SHOWN = f"alpha: enter the code {DEVICE_CODE} at {PAGE} and authorise GitHub CLI there.{WAITS}"
OPENS = " (the page opens in your browser and the code is on your clipboard, if this machine allows it)"
ELSEWHERE = (
    " gh on the machine named another page, not GitHub's own, so it is neither shown nor opened here: authorise only if"
    " this machine is one you just created or know to be yours."
)
FRESH = "aw login alpha --only github gives a fresh code."
AGAIN = "aw login alpha --only github tries again."
SIGNED_IN = "alpha: signed in to GitHub as molecule through a device-flow login."
OPEN_PAGE_SAID = f"Open this URL to continue in your web browser: {PAGE}."
AT_TERMINAL = (
    f"alpha: GitHub's device flow waits for the code this run's terminal shows to be entered at {PAGE}. {FIRST}"
)
GAVE = f"alpha: GitHub's device flow waits for the code this run gave to be entered at {PAGE}. {FIRST}"
ON_CLIPBOARD = (
    f"alpha: GitHub's device flow waits for the code put on this computer's clipboard to be entered at {PAGE}."
)
NEEDS = (
    "alpha: GitHub's device flow needs a terminal: this run shows its code only at one and copies it only under"
    f" login_desktop, so it waits for a code no one was given, at {PAGE}. aw login alpha --only github at a terminal"
    f" gives a fresh code. {FIRST}"
)
LEFT = 15
api = test_aw_clones.api
RECORDER = '#!/bin/sh\nprintf \'%s %s\\n\' "${0##*/}" "$*" >> "$(dirname "$0")/desktop.log"\n'
CLIP_RECORDER = '#!/bin/sh\nprintf \'%s [%s] %s\\n\' "${0##*/}" "$*" "$(cat)" >> "$(dirname "$0")/desktop.log"\n'


@pytest.fixture
def job(home: Path):
    """A job of this process's own, as a run that holds the runner's children has; dropped after the test."""
    made = jobs.create(
        paths.jobs_dir(paths.home(REPO)), "login", "login alpha", None, ["alpha"], {"kind": "terminal"}, True
    )
    yield made
    jobs.drop(made)


@pytest.fixture
def detached_job(home: Path):
    """A job of this process's own, as a detached run's: not attached."""
    made = jobs.create(
        paths.jobs_dir(paths.home(REPO)), "login", "login alpha", None, ["alpha"], {"kind": "detach"}, False
    )
    yield made
    jobs.drop(made)


@pytest.fixture
def reach(tmp_path, engine_guard):
    """A maker of stand-in machines, each reached through the stand-in ssh first on this test's PATH, gh's state files
    seeded from gh."""
    root = tmp_path / "machines"
    made: list[Machine] = []
    engine_guard.first_on_path(ssh_stand_in(root, made))

    def make(name: str = "alpha", **gh: str) -> Machine:
        one = machine(root, name, gh=gh)
        filed(one)
        made.append(one)
        ssh_stand_in(root, made)
        return one

    return make


@pytest.fixture
def desktop(tmp_path, engine_guard):
    """Recorders of open and pbcopy first on PATH, each writing what it was given to desktop.log beside them."""
    folder = tmp_path / "desktop"
    folder.mkdir()
    for name, text in (("open", RECORDER), ("pbcopy", CLIP_RECORDER)):
        (folder / name).write_text(text)
        (folder / name).chmod(0o755)
    engine_guard.first_on_path(folder)
    return folder / "desktop.log"


def _settings(**over: object) -> dict[str, object]:
    return clone_settings("", **{"login_desktop": False, **over})


def _ctx(job, made, settings=None, cancelled=None, env=None) -> step.Context:
    return step.Context(
        job,
        target(made),
        made.identity,
        _settings() if settings is None else settings,
        dict(os.environ) if env is None else env,
        threading.Event() if cancelled is None else cancelled,
        become_exe="sudo",
    )


def _attend(job, made, shown: list[str] | None = None, **over) -> signin.Signin | None:
    said = [] if shown is None else shown
    return asyncio.run(signin.attend(_ctx(job, made, _settings(**over)), fleet={}, run=_Run(job), show=said.append))


def _failed(job, made, shown: list[str] | None = None, **over) -> str:
    with pytest.raises(step.Failed) as failed:
        _attend(job, made, shown, **over)
    return str(failed.value)


class _Run:
    """What runs/ask.py asks through, of a run's Context: its job, its cancel flag and its events."""

    def __init__(self, job: jobs.Job) -> None:
        self.job = job
        self.cancelled = threading.Event()

    def emit(self, kind: str, machine: str | None, text: str, **data: object) -> jobs.Event:
        return self.job.emit(kind, machine, text, **data)


def _heard(job: jobs.Job) -> list[jobs.Event]:
    heard: list[jobs.Event] = []
    job.listen(heard.append)
    return heard


def _waits(heard: list[jobs.Event]) -> list[tuple[str, object]]:
    return [(event.text, event.data.get("page")) for event in heard if event.kind == "waiting"]


def _handed(heard: list[jobs.Event]) -> list[object]:
    """What each wait says of its code's line: handed, gone to show (the agents' server's pipe), so that the server
    shows it there (cli/mcp_runs.py's handed_over), and not at a terminal's or the clipboard's wait (review 256, 2)."""
    return [event.data.get("handed") for event in heard if event.kind == "waiting" and event.text]


def _reports(heard: list[jobs.Event]) -> list[str]:
    return [event.text for event in heard if event.kind == "report"]


def _gh(made: Machine) -> Path:
    return made.home / ".config" / "gh"


def _gh_log(made: Machine) -> list[str]:
    log = _gh(made) / "calls.log"
    return _lines(log)


def _logins(made: Machine) -> list[str]:
    return [line for line in _gh_log(made) if line.startswith("auth login ")]


def _marker(made: Machine) -> Path:
    return made.home / signin.DEVICE_MARKER


def _files(made: Machine) -> set[str]:
    """Every file of the machine's home, gh's own log of its calls left out."""
    return {
        str(path.relative_to(made.home))
        for path in made.home.rglob("*")
        if path.is_file() and path != _gh(made) / "calls.log"
    }


def _nothing_left(made: Machine) -> None:
    for _ in range(LEFT * 10):
        if not left(made):
            return
        time.sleep(0.1)
    pytest.fail(f"the flow left processes on the machine: {left(made)}")


def _flow_calls(made: Machine) -> list[str]:
    return [call["argv"][-1] for call in made.calls() if "--web" in call["argv"][-1]]


def _anywhere(job: jobs.Job, heard: list[jobs.Event], *more: Path) -> dict[str, str]:
    places = {"events": json.dumps([[event.text, dict(event.data)] for event in heard])}
    for folder in (job.folder, *more):
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                places[str(path)] = path.read_bytes().decode("utf-8", "replace")
    return places


@pytest.mark.parametrize(
    ("said", "code"),
    [
        ("! First copy your one-time code: AB12-CD34\nOpen this URL ...", "AB12-CD34"),
        ("XAB12-CD34", None),
        ("AB12-CD345", None),
        ("ab12-cd34", None),
        ("AB12-CD34-EF56", None),
        ("AB1-CD34", None),
    ],
)
def test_the_code_is_a_word_of_its_own_in_github_s_shape(said: str, code: str | None) -> None:
    found = signin.CODE.search(said)
    assert (found.group(0) if found else None) == code


# ------------------------------------------------------------------ the flow ----


def test_an_approved_code_signs_gh_in_and_the_product_marks_the_login_as_its_own(job, reach):
    made, heard, shown = reach(), _heard(job), []
    made_files = _files(made)
    found = _attend(job, made, shown)
    assert found is not None and (found.state, found.account, found.page) == ("signed_in", USERNAME, PAGE)
    assert found.code is not None and found.code.reveal() == DEVICE_CODE and DEVICE_CODE not in repr(found)
    assert shown == [SHOWN]
    assert _waits(heard) == [(GAVE, PAGE), ("", None)]
    assert _reports(heard) == [SIGNED_IN]
    assert [(event.data["matter"], event.text) for event in heard if event.kind == "next"] == [("github", "")]
    digest = hashlib.sha256(DEVICE_TOKEN.encode()).hexdigest()
    assert _marker(made).read_text() == f"{digest}\n"
    assert stat.S_IMODE(_marker(made).stat().st_mode) == 0o600
    # The vault token's marker is F12's alone: a device-flow login is never recorded there.
    assert not (made.home / github.MARKER).exists()
    assert _files(made) - made_files == {".config/gh/fake-token", signin.DEVICE_MARKER}
    assert _logins(made) == [" ".join(DEVICE_FLOW[1:])]
    _nothing_left(made)


def _ended_with(job: jobs.Job, made: Machine, planted: str) -> Path:
    """A flow on made, ended by the run's Ctrl-C once its code is shown, its mark replaced first by one naming another
    run or by a link to one naming this run, where planted says so: the mark's path."""
    mark, cancelled, shown = made.home / signin.FLOW_MARK, threading.Event(), []

    async def scenario():
        task = asyncio.ensure_future(
            signin.attend(_ctx(job, made, cancelled=cancelled), fleet={}, run=_Run(job), show=shown.append)
        )
        for _ in range(LEFT * 10):
            if shown:
                break
            await asyncio.sleep(0.1)
        assert shown and mark.read_text().splitlines()[:1] == [job.id], "the flow never waited, marked, on the machine"
        if planted == "another run's":
            mark.write_text("0123456789abcdef\n")
        elif planted == "a link":
            mark.unlink()
            (made.home / "elsewhere").write_text(f"{job.id}\n")
            mark.symlink_to(made.home / "elsewhere")
        cancelled.set()
        return await asyncio.wait_for(task, LEFT)

    ended = asyncio.run(scenario())
    assert isinstance(ended, signin.Signin) and ended.state == "cancelled", ended
    _nothing_left(made)
    return mark


def test_the_command_is_x26_s_wrapper_word_for_word_under_today_s_wait(job, reach):
    made = reach(**{"fake-approve-after": "60"})
    own = _ended_with(job, made, "")
    assert not own.exists() and not own.is_symlink()
    mark = _ended_with(job, made, "another run's")
    assert mark.read_text() == "0123456789abcdef\n"
    mark.unlink()
    assert _ended_with(job, made, "a link").is_symlink()
    calls = [shlex.split(call)[:2] for call in _flow_calls(made)]
    assert calls == [["timeout", "930"]] * 3, calls


def test_the_scopes_set_and_the_clone_protocol_are_gh_s_words(job, reach):
    made = reach()
    _attend(job, made, github_login_scopes=["workflow", "read:project"], github_projects_clone_protocol="ssh")
    words = [*DEVICE_FLOW[:6], "ssh", *DEVICE_FLOW[7:], "--scopes", "workflow,read:project"]
    assert _logins(made) == [" ".join(words[1:])]


@pytest.mark.parametrize("silenced", ["lines", "errors"])
def test_the_code_is_read_from_standard_error_where_gh_prints_it(job, reach, monkeypatch, silenced):
    """gh 2.106.0 with no terminal prints its whole device flow on standard error (X26 section 5): with its output
    unread the code is still found, and with its error unread none is, within the time to show one."""

    async def nothing(self):
        if False:
            yield ""
        await self.process.wait()

    monkeypatch.setattr(signin, "START", 3.0)
    monkeypatch.setattr(signin.runner.Held, silenced, nothing)
    made = reach()
    if silenced == "lines":
        assert _attend(job, made).state == "signed_in"
    else:
        assert _failed(job, made).startswith("gh on alpha did not start the device flow")
    _nothing_left(made)


def test_the_code_is_shown_and_in_no_event_record_or_text_log(job, reach, tmp_path):
    made, heard, shown = reach(), _heard(job), []
    logs = tmp_path / "logs"
    log = textlog.start(job, textlog.Logs(logs), "login", True)
    assert log is not None
    _attend(job, made, shown)
    assert DEVICE_CODE in shown[0]
    assert _handed(heard) == [True]
    places = _anywhere(job, heard, logs)
    assert any(SIGNED_IN in said for where, said in places.items() if where.startswith(str(logs))), places
    assert [where for where, said in places.items() if DEVICE_CODE in said] == []
    assert [f"{token} in {where}" for where, said in places.items() for token in CANNED if token in said] == []
    assert job.redacted[-1].reveal() == DEVICE_CODE


class _Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


@pytest.mark.parametrize(
    ("attached", "terminal", "stream", "shows"),
    [
        (True, 0, _Terminal, True),
        (False, 0, _Terminal, False),
        (True, None, _Terminal, False),
        (True, 0, io.StringIO, False),
    ],
    ids=["attached at a terminal", "detached", "input no terminal", "error no terminal"],
)
def test_the_default_shows_the_code_only_on_an_attached_run_s_terminal(
    job, detached_job, reach, monkeypatch, attached, terminal, stream, shows
):
    """With no show of the caller's, the code goes on standard error only where the job is attached, its standard
    input a terminal whose foreground it is and its standard error a terminal: a detached run's standard error is its
    text log. Anywhere else nothing shows it, and the waiting event says the flow needs a terminal."""
    made, run, err = reach(), job if attached else detached_job, stream()
    heard = _heard(run)
    monkeypatch.setattr(ask, "terminal", lambda: terminal)
    monkeypatch.setattr(sys, "stderr", err)
    found = asyncio.run(signin.attend(_ctx(run, made), fleet={}, run=_Run(run)))
    assert found is not None and found.state == "signed_in"
    assert (SHOWN in err.getvalue().splitlines()) is shows
    assert (DEVICE_CODE in err.getvalue()) is shows
    assert _waits(heard) == [(AT_TERMINAL if shows else NEEDS, PAGE), ("", None)]
    assert _handed(heard) == [False]


# A detached run that signs a machine in with attend's default show: its standard output and error its text log.
DETACHED_RUN = r"""
import asyncio, os, pickle, sys, threading, types
from pathlib import Path

lib, jobs_dir, given = sys.argv[1:]
sys.path.insert(0, lib)
from claude_vm.guest.layer2 import step
from claude_vm.guest.signin import github
from claude_vm.runs import detached, textlog
from claude_vm.runs import job as jobs

made_target, identity, settings = pickle.loads(Path(given).read_bytes())
job = jobs.create(Path(jobs_dir), "login", "login alpha", None, ["alpha"], {"kind": "detach"}, False)
textlog.start(job, textlog.Logs(None), "login", False)
detached.under_way(job)
ctx = step.Context(job, made_target, identity, settings, dict(os.environ), threading.Event(), become_exe="sudo")
run = types.SimpleNamespace(job=job, cancelled=ctx.cancelled, emit=job.emit)
print("ended", asyncio.run(github.attend(ctx, fleet={}, run=run)).state, flush=True)
"""


def test_the_default_shows_no_code_in_a_detached_run_s_text_log(reach, tmp_path):
    """A detached run, every run of the agents' server's, points its standard output and error at its text log
    (runs/detached.py's under_way): the default show writes nothing there, and the log says the flow needs a
    terminal."""
    made = reach()
    given = tmp_path / "given.pickle"
    given.write_bytes(pickle.dumps((target(made), made.identity, _settings())))
    jobs_dir = paths.jobs_dir(paths.home(REPO))
    argv = [sys.executable, "-I", "-c", DETACHED_RUN, str(REPO / "lib"), str(jobs_dir), str(given)]
    ran = subprocess.run(
        argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60, preexec_fn=_default_signals
    )
    assert ran.returncode == 0, ran.stderr
    word, job_id = ran.stdout.split()
    assert word == "started", ran.stdout
    places = {
        str(path): path.read_bytes().decode("utf-8", "replace")
        for path in (jobs_dir / job_id).rglob("*")
        if path.is_file()
    }
    [log] = [said for said in places.values() if "ended signed_in" in said]
    assert SIGNED_IN in log and "GitHub's device flow needs a terminal" in log, log
    assert [where for where, said in places.items() if DEVICE_CODE in said] == []
    assert DEVICE_CODE not in ran.stdout + ran.stderr


@pytest.mark.parametrize("page", [None, FOREIGN_PAGE], ids=["genuine", "foreign"])
def test_with_no_terminal_the_code_goes_to_the_clipboard_alone_under_login_desktop(detached_job, reach, desktop, page):
    """With no terminal the waiting event says where the code went, and warns of a page gh named that is not GitHub's
    own, which no line showing the code said."""
    made, heard = reach(**({} if page is None else {"fake-page": page})), _heard(detached_job)
    env = {name: value for name, value in os.environ.items() if name != "BROWSER"}
    ctx = _ctx(detached_job, made, _settings(login_desktop=True), env=env)
    assert asyncio.run(signin.attend(ctx, fleet={}, run=_Run(ctx.job))).state == "signed_in"
    assert _waits(heard) == [(ON_CLIPBOARD + (ELSEWHERE if page else "") + f" {FIRST}", PAGE), ("", None)]
    assert _handed(heard) == [False]
    for _ in range(LEFT * 10):
        if len(_lines(desktop)) == 2:
            break
        time.sleep(0.1)
    assert sorted(_lines(desktop)) == [f"open {PAGE}", f"pbcopy [] {DEVICE_CODE}"]


def test_the_outcome_is_gh_s_login_state_not_its_wording(job, reach):
    made, heard = reach(**{"fake-said": "all done, in other words\n"}), _heard(job)
    assert _attend(job, made).state == "signed_in"
    assert _reports(heard) == [SIGNED_IN]


# ------------------------------------------------------------------ the failures ----


def test_a_code_never_approved_ends_the_flow_and_fails_the_machine_in_gh_s_words(job, reach):
    made, heard = reach(**{"fake-expire": "1"}), _heard(job)
    made_files = _files(made)
    said = _failed(job, made)
    assert said == f"alpha: the GitHub sign-in did not complete. {EXPIRED}. {FRESH}"
    assert _waits(heard)[-1] == ("", None) and _reports(heard) == []
    assert not (_gh(made) / "fake-token").exists() and not _marker(made).exists()
    assert _files(made) == made_files
    _nothing_left(made)


def test_a_wait_past_its_limit_ends_gh_and_says_the_code_expired(job, reach, monkeypatch):
    monkeypatch.setattr(signin, "WAIT", 3.0)
    made = reach(**{"fake-approve-after": "60"})
    began = time.monotonic()
    said = _failed(job, made)
    assert time.monotonic() - began < 20
    assert said == (
        "alpha: the GitHub sign-in did not complete. The code expired after fifteen minutes without an approval."
        f" {FRESH}"
    )
    assert _flow_calls(made)[0].startswith("timeout 3 bash -c ")
    assert not (_gh(made) / "fake-token").exists()
    _nothing_left(made)


def test_a_wait_the_machine_s_own_timeout_ends_first_is_said_as_the_code_s_expiry(job, reach, monkeypatch):
    """The far end's timeout and the run's own deadline are the same wait: where the machine's ends gh first, the
    child's status is timeout's 124, said as the run's deadline is."""
    held = signin.runner.hold

    async def sooner(job, target, command, env, *, deadline):
        return await held(job, target, ["timeout", "2", *command], env, deadline=deadline)

    monkeypatch.setattr(signin.runner, "hold", sooner)
    made = reach(**{"fake-approve-after": "60"})
    began = time.monotonic()
    said = _failed(job, made)
    assert time.monotonic() - began < 20
    assert said == (
        "alpha: the GitHub sign-in did not complete. The code expired after fifteen minutes without an approval."
        f" {FRESH}"
    )
    assert not (_gh(made) / "fake-token").exists()
    _nothing_left(made)


def test_a_gh_that_shows_no_code_fails_with_what_it_said_and_withholds_its_page(job, reach):
    made, heard, shown = reach(**{"fake-no-code": ""}), _heard(job), []
    said = _failed(job, made, shown)
    assert said == (
        "gh on alpha did not start the device flow: error connecting to api.github.com; check your internet connection"
        f" or {signin.WITHHELD}. {AGAIN}"
    )
    assert shown == [] and _waits(heard) == []
    _nothing_left(made)


def test_a_gh_that_hangs_is_ended_once_its_time_to_show_a_code_is_over(job, reach, monkeypatch):
    monkeypatch.setattr(signin, "START", 2.0)
    made = reach(**{"fake-hang": ""})
    made_files = _files(made)
    assert _failed(job, made) == f"gh on alpha did not start the device flow: no output in 2 seconds. {AGAIN}"
    _nothing_left(made)
    assert "TERM" in _gh_log(made)
    assert _files(made) == made_files


def test_a_gh_that_quits_after_naming_another_page_fails_without_quoting_it(job, reach):
    made, heard, shown = reach(**{"fake-page": FOREIGN_PAGE, "fake-quit": ""}), _heard(job), []
    said = _failed(job, made, shown)
    assert shown == [f"alpha: enter the code {DEVICE_CODE} at {PAGE} and authorise GitHub CLI there.{ELSEWHERE}{WAITS}"]
    assert said == (
        "alpha: the GitHub sign-in did not complete. Open this URL to continue in your web browser:"
        f" {signin.WITHHELD}. {FRESH}"
    )
    assert [where for where, text in _anywhere(job, heard).items() if FOREIGN_PAGE in text] == []


def test_a_login_github_refused_is_signed_in_again_by_the_device_flow(job, reach):
    """Today's github_projects_login_due: a login whose token GitHub refused (HTTP 401) is one to make again. The
    stand-in's check refuses every token while fake-refused is there, so the flow's end is a failure."""
    made, shown = reach(**{"fake-token": TOKENS["oauth"] + "\n", "fake-refused": ""}), []
    assert _failed(job, made, shown).startswith("alpha: the GitHub sign-in did not complete.")
    assert shown == [SHOWN] and _logins(made) == [" ".join(DEVICE_FLOW[1:])]
    _nothing_left(made)


def test_a_machine_the_device_flow_would_not_sign_in_gets_its_report_and_no_flow(job, reach):
    made, heard = reach(**{"fake-token": TOKENS["oauth"] + "\n"}), _heard(job)
    assert _attend(job, made) is None
    assert _reports(heard) == ["alpha: already signed in to GitHub as molecule through a device-flow login."]
    assert _flow_calls(made) == [] and _waits(heard) == []


def test_only_github_s_401_starts_the_device_flow_over_a_login_gh_holds():
    """GitHub's refusal is its 401 alone (layer 2's REFUSED): a 403, which a spent rate limit may give while the token
    lives, or gh's timeout, starts no flow, since a new token would be one more of GitHub's ten (review 236, A)."""
    want = github.Wanted(True, "auto", None, "", (), False, "alpha", "dev", "aw login alpha", "aw deploy alpha")
    checks = {
        ("error", "HTTP 401: Bad credentials (https://api.github.com/)"): True,
        ("error", "HTTP 403: API rate limit exceeded for user ID 1. (https://api.github.com/)"): False,
        ("timeout", ""): False,
    }
    for (state, error), flows in checks.items():
        assert signin.due(github.Found(True, account="molecule", state=state, error=error), want) is flows, state


def test_under_the_github_app_s_opt_in_due_never_holds_its_mint_signs_gh_in():
    """Review 525's M2 (card L29e): under the opt-in a device flow would sign gh in as the person, a login every later
    mint then keeps beside, so due holds for none of the states that start a flow with the opt-in off."""
    off = github.Wanted(True, "auto", None, "", (), False, "alpha", "dev", "aw login alpha", "aw deploy alpha")
    refused = {"account": "agent-warehouse-fake[bot]", "state": "error", "error": "HTTP 401: Bad credentials"}
    for found in (github.Found(True), github.Found(True, **refused)):
        for method in ("auto", "web"):
            want = dataclasses.replace(off, method=method)
            assert signin.due(found, want) and not signin.due(found, dataclasses.replace(want, app=True)), found


def test_a_login_gh_could_not_check_is_left_as_it_is_with_no_flow(job, reach):
    """Unlike today's github_projects_login_due, which signs in again over a login gh could not check with GitHub, F18's
    due leaves it: on a clean slate a login made by hand stays, and gh's step's report says the run leaves it."""
    made, heard = reach(**{"fake-token": TOKENS["oauth"] + "\n", "fake-unchecked": ""}), _heard(job)
    assert _attend(job, made) is None
    [said] = _reports(heard)
    assert said.startswith(
        "alpha: gh holds a login to GitHub as molecule by a login of your own, which it could not check with GitHub ("
    ), said
    assert said.endswith("), so this run leaves it as it is."), said
    assert _flow_calls(made) == [] and _waits(heard) == []


@pytest.mark.parametrize(
    ("gh", "over", "said"),
    [
        (
            {},
            {"github_auth": False},
            "alpha: not signed in to GitHub, and this project leaves gh alone there (github_auth: false).",
        ),
        ({"fake-old": ""}, {}, "alpha: gh could not report its login state (unknown flag: --json); "),
        (None, {}, "alpha: gh is not installed (dev_tools_install_gh), so there is nothing to sign in."),
        (
            {},
            {"github_auth_method": "token"},
            "alpha: not signed in to GitHub, so only public repositories are cloned and git push fails there."
            " github_auth_method is token, ",
        ),
    ],
    ids=["github_auth off", "gh too old", "gh absent", "method token"],
)
def test_a_machine_whose_gates_shut_the_flow_gets_its_report_and_no_flow(job, reach, monkeypatch, gh, over, said):
    """due's gates: the run manages gh, gh is there and reports its state, and the method takes the web. gh absent is
    what gh's step's look for it finds on a machine without it (the guard's failing gh stands first on its PATH)."""
    made, heard = reach(**(gh or {})), _heard(job)
    if gh is None:
        monkeypatch.setattr(github, "FIND", "echo absent")
    assert _attend(job, made, **over) is None
    [report] = _reports(heard)
    assert report.startswith(said), report
    assert _flow_calls(made) == [] and _waits(heard) == [] and _logins(made) == []


@pytest.mark.parametrize(
    ("over", "said"),
    [
        ({"login_desktop": "yes"}, "login_desktop is true or false"),
        ({"github_projects_clone_protocol": "git"}, "github_projects_clone_protocol is one of https, ssh"),
    ],
)
def test_the_settings_are_held_before_the_machine_is_read(job, reach, over, said):
    made = reach()
    assert _failed(job, made, **over) == said
    assert made.calls() == []


# ------------------------------------------------------------------ the desktop ----


@pytest.mark.parametrize("page", [None, FOREIGN_PAGE], ids=["genuine", "foreign"])
def test_the_page_opened_here_is_github_s_own_and_the_code_goes_to_the_clipboard(job, reach, desktop, page):
    made, shown = reach(**({} if page is None else {"fake-page": page})), []
    env = {name: value for name, value in os.environ.items() if name != "BROWSER"}
    ctx = _ctx(job, made, _settings(login_desktop=True), env=env)
    asyncio.run(signin.attend(ctx, fleet={}, run=_Run(job), show=shown.append))
    assert shown[0].startswith(f"alpha: enter the code {DEVICE_CODE} at {PAGE} and authorise GitHub CLI there{OPENS}.")
    assert (ELSEWHERE in shown[0]) is (page is not None)
    for _ in range(LEFT * 10):
        if len(_lines(desktop)) == 2:
            break
        time.sleep(0.1)
    assert sorted(_lines(desktop)) == [f"open {PAGE}", f"pbcopy [] {DEVICE_CODE}"]


def test_the_settings_read_are_its_rows():
    every = {row.name for row in registry.rows()}
    assert all(registry.row(name).name == name for name in signin.ROWS)
    named = {
        node.value
        for node in ast.walk(ast.parse(Path(signin.__file__).read_text()))
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in every
    }
    assert named == set(signin.ROWS)


def test_with_login_desktop_off_nothing_is_opened_or_copied(job, reach, desktop):
    made, shown = reach(), []
    env = {name: value for name, value in os.environ.items() if name != "BROWSER"}
    asyncio.run(signin.attend(_ctx(job, made, env=env), fleet={}, run=_Run(job), show=shown.append))
    assert shown == [SHOWN] and not desktop.exists()


# ------------------------------------------------------------------ the endings ----


@pytest.mark.parametrize("ending", ["ctrl-c", "the run's end"])
def test_the_flow_ended_by_the_run_leaves_nothing_of_it_on_the_machine(job, reach, ending):
    made, heard, shown = reach(**{"fake-approve-after": "60"}), _heard(job), []
    made_files = _files(made)
    cancelled = threading.Event()

    async def scenario():
        ctx = _ctx(job, made, cancelled=cancelled)
        task = asyncio.ensure_future(signin.attend(ctx, fleet={}, run=_Run(job), show=shown.append))
        for _ in range(LEFT * 10):
            if shown:
                break
            await asyncio.sleep(0.1)
        assert shown and left(made), "the flow never waited on the machine"
        if ending == "ctrl-c":
            cancelled.set()
        else:
            for child in children.live(job):
                os.kill(child.pid, signal.SIGKILL)
        try:
            return await asyncio.wait_for(task, LEFT)
        except step.Failed as failed:
            return str(failed)

    began = time.monotonic()
    ended = asyncio.run(scenario())
    assert time.monotonic() - began < 30
    if ending == "ctrl-c":
        assert isinstance(ended, signin.Signin) and ended.state == "cancelled", ended
    else:
        assert ended == f"alpha: the GitHub sign-in did not complete. {OPEN_PAGE_SAID} {FRESH}", ended
    assert _waits(heard)[-1] == ("", None)
    _nothing_left(made)
    assert "TERM" in _gh_log(made)
    assert _files(made) == made_files


# A run that holds the device flow and is then killed: it says "shown" once the code is shown, then waits.
KILLED_RUN = r"""
import asyncio, os, pickle, sys, threading, types
from pathlib import Path

lib, jobs_dir, given = sys.argv[1:]
sys.path.insert(0, lib)
from claude_vm.guest.layer2 import step
from claude_vm.guest.signin import github
from claude_vm.runs import job as jobs

made_target, identity, settings = pickle.loads(Path(given).read_bytes())
job = jobs.create(Path(jobs_dir), "login", "login alpha", None, ["alpha"], {"kind": "terminal"}, True)
ctx = step.Context(job, made_target, identity, settings, dict(os.environ), threading.Event(), become_exe="sudo")
run = types.SimpleNamespace(job=job, cancelled=ctx.cancelled, emit=job.emit)
asyncio.run(github.attend(ctx, fleet={}, run=run, show=lambda line: print("shown", flush=True)))
"""


def test_a_killed_run_leaves_nothing_of_the_flow_on_the_machine(job, reach, tmp_path):
    """A run killed outright ends nothing it holds, but the kernel closes the pipe it held: the stand-in ssh closes the
    command's input, and the wrapper's cat reads its end and ends gh's whole group (X26's g15)."""
    made = reach(**{"fake-approve-after": "60"})
    made_files = _files(made)
    given = tmp_path / "given.pickle"
    given.write_bytes(pickle.dumps((target(made), made.identity, _settings())))
    jobs_dir = paths.jobs_dir(paths.home(REPO))
    argv = [sys.executable, "-I", "-c", KILLED_RUN, str(REPO / "lib"), str(jobs_dir), str(given)]
    run = subprocess.Popen(argv, stdout=subprocess.PIPE, text=True, preexec_fn=_default_signals)
    try:
        assert run.stdout is not None
        assert run.stdout.readline().strip() == "shown"
        assert left(made), "the flow never waited on the machine"
        run.kill()
        run.wait(timeout=10)
        _nothing_left(made)
        assert "TERM" in _gh_log(made)
        assert _files(made) == made_files
    finally:
        run.kill()
        run.wait(timeout=10)
        run.stdout.close()


# ------------------------------------------------------------------ after the sign-in ----


@pytest.mark.parametrize(
    "release",
    [
        "2.106.0",
        # An older gh refuses --no-revoke and revokes nothing: only this case sees its logout still end the login.
        "2.105.0",
    ],
)
def test_signing_gh_out_ends_its_login_and_never_revokes_the_token(job, reach, release):
    """Live check F13: gh 2.106.0's own logout revokes the OAuth token it holds (X26 section 7), and the controller
    hands one token to every VM, so one VM's sign-out signed every gh out. The logout ends the login, and the token
    still passes GitHub's check after it, on a gh older than 2.106.0 too."""
    made = reach(**{"fake-release": release})
    _attend(job, made)
    ctx = _ctx(job, made)
    out = asyncio.run(ctx.run(list(github.LOGOUT), limits=github.QUICK))
    assert isinstance(out, signin.runner.Done) and out.status == 0, out
    assert not (_gh(made) / "fake-token").exists()
    (_gh(made) / "fake-token").write_text(DEVICE_TOKEN + "\n")
    read = asyncio.run(ctx.run(list(github.STATUS), limits=github.QUICK))
    assert isinstance(read, signin.runner.Done), read
    [held] = json.loads("\n".join(read.lines))["hosts"]["github.com"]
    assert held["state"] == "success", held


def test_a_private_repository_is_cloned_after_the_device_flow(job, reach, api):
    made, heard = reach(), _heard(job)
    settings = clone_settings(api("pub-one", "secret:private"), login_desktop=False)
    found = asyncio.run(signin.attend(_ctx(job, made, settings), fleet={}, run=_Run(job), show=lambda line: None))
    assert found is not None and found.state == "signed_in"
    ran = asyncio.run(step.run_steps(_ctx(job, made, settings), [GitHubAuth(), Clones(python="python3")]))
    assert ran.outcome == "succeeded", ran
    assert _there(made) == ["pub-one", "secret"]
    assert [token for token in CANNED if token in _anywhere(job, heard)["events"]] == []
