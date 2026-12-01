"""GitHub's device flow, lib/claude_vm/guest/signin/github.py's attend (docs/architecture/engine.md §16.10).

Every machine is F30's stand-in (tests/unit/aw_machine.py), reached through B3's runner and the stand-in ssh, which runs
a command as sshd does (F39); its gh is F38's (tests/unit/aw_signins.py), which prints its device flow as gh 2.106.0
does, all of it on standard error, and never reads its input nor ends with its channel. It carries
test_github_auth.py's device-flow cases, which stays as it is and still holds today's role: the code and GitHub's own
page shown, the approval found by gh's state and not its words, an expired code, a gh that shows no code or hangs, one
that quits after naming another page, never quoted, the scopes set, the desktop's steps off, and its two opened_*
runs with recorders first on PATH. Its own: X26's wrapper in the command word for word, the code read from standard
error, the code shown and in no event, record or text log, the login marked as the product's by its own marker, the
flow ended at Ctrl-C, at the run's end and with the run killed with nothing of it left on the machine, gh's sign-out
recording its revoke, and a private repository cloned after the sign-in.
"""

from __future__ import annotations

import asyncio
import hashlib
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
from aw_signins import DEVICE_CODE, DEVICE_TOKEN, EXPIRED, REVOKED
from harness import REPO, _default_signals
from test_aw_clones import _settings as clone_settings
from test_aw_clones import _there
from test_github_auth import CANNED, FOREIGN_PAGE, TOKENS, USERNAME

from claude_vm.fleet import paths
from claude_vm.guest import signin as signins
from claude_vm.guest.layer2 import github, step
from claude_vm.guest.layer2.clones import Clones
from claude_vm.guest.layer2.github import GitHubAuth
from claude_vm.guest.signin import github as signin
from claude_vm.runs import children, textlog
from claude_vm.runs import job as jobs

PAGE = "https://github.com/login/device"
DEVICE_FLOW = ["gh", "auth", "login", "--hostname", "github.com", "--git-protocol", "https", "--web", "--skip-ssh-key"]
# X26's wrapper as its result gives it, word for word (section 1).
X26 = 'exec "$@" < <(exec 2>/dev/null; cat; kill -TERM 0)'
WAITS = (
    " This run waits for that: the wait ends by itself when the code expires, after fifteen minutes, and Ctrl-C ends"
    " the whole run."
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
LEFT = 15
api = test_aw_clones.api
RECORDER = '#!/bin/sh\nprintf \'%s %s\\n\' "${0##*/}" "$*" >> "$(dirname "$0")/desktop.log"\n'
CLIP_RECORDER = '#!/bin/sh\nprintf \'%s %s\\n\' "${0##*/}" "$(cat)" >> "$(dirname "$0")/desktop.log"\n'


@pytest.fixture
def job(home: Path):
    """A job of this process's own, as a run that holds the runner's children has; dropped after the test."""
    made = jobs.create(
        paths.jobs_dir(paths.home(REPO)), "login", "login alpha", None, ["alpha"], {"kind": "terminal"}, True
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
    return asyncio.run(signin.attend(_ctx(job, made, _settings(**over)), show=said.append))


def _failed(job, made, shown: list[str] | None = None, **over) -> str:
    with pytest.raises(step.Failed) as failed:
        _attend(job, made, shown, **over)
    return str(failed.value)


def _heard(job: jobs.Job) -> list[jobs.Event]:
    heard: list[jobs.Event] = []
    job.listen(heard.append)
    return heard


def _waits(heard: list[jobs.Event]) -> list[tuple[str, object]]:
    return [(event.text, event.data.get("page")) for event in heard if event.kind == "waiting"]


def _reports(heard: list[jobs.Event]) -> list[str]:
    return [event.text for event in heard if event.kind == "report"]


def _gh(made: Machine) -> Path:
    return made.home / ".config" / "gh"


def _gh_log(made: Machine) -> list[str]:
    log = _gh(made) / "calls.log"
    return log.read_text().splitlines() if log.exists() else []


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


# ------------------------------------------------------------------ the flow ----


def test_an_approved_code_signs_gh_in_and_the_product_marks_the_login_as_its_own(job, reach):
    made, heard, shown = reach(), _heard(job), []
    made_files = _files(made)
    found = _attend(job, made, shown)
    assert found is not None and (found.state, found.account, found.page) == ("signed_in", USERNAME, PAGE)
    assert found.code is not None and found.code.reveal() == DEVICE_CODE and DEVICE_CODE not in repr(found)
    assert shown == [SHOWN]
    waits = f"alpha: GitHub's device flow waits for the code this run's terminal shows to be entered at {PAGE}."
    assert _waits(heard) == [(waits, PAGE), ("", None)]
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


def test_the_command_is_x26_s_wrapper_word_for_word_under_today_s_wait(job, reach):
    made = reach()
    assert signins.WRAPPER == ("bash", "-c", X26)
    _attend(job, made)
    words = ["timeout", "930", "bash", "-c", X26, "aw-signin", *DEVICE_FLOW]
    assert _flow_calls(made) == [shlex.join(words)]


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
    places = _anywhere(job, heard, logs)
    assert any(SIGNED_IN in said for where, said in places.items() if where.startswith(str(logs))), places
    assert [where for where, said in places.items() if DEVICE_CODE in said] == []
    assert [f"{token} in {where}" for where, said in places.items() for token in CANNED if token in said] == []
    assert job.redacted[-1].reveal() == DEVICE_CODE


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

    async def sooner(job, target, command, env, *, deadline, limits):
        return await held(job, target, ["timeout", "2", *command], env, deadline=deadline, limits=limits)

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
    asyncio.run(signin.attend(_ctx(job, made, _settings(login_desktop=True), env=env), show=shown.append))
    assert shown[0].startswith(f"alpha: enter the code {DEVICE_CODE} at {PAGE} and authorise GitHub CLI there{OPENS}.")
    assert (ELSEWHERE in shown[0]) is (page is not None)
    for _ in range(LEFT * 10):
        if desktop.exists() and len(desktop.read_text().splitlines()) == 2:
            break
        time.sleep(0.1)
    assert sorted(desktop.read_text().splitlines()) == [f"open {PAGE}", f"pbcopy {DEVICE_CODE}"]


def test_with_login_desktop_off_nothing_is_opened_or_copied(job, reach, desktop):
    made, shown = reach(), []
    env = {name: value for name, value in os.environ.items() if name != "BROWSER"}
    asyncio.run(signin.attend(_ctx(job, made, env=env), show=shown.append))
    assert shown == [SHOWN] and not desktop.exists()


# ------------------------------------------------------------------ the endings ----


@pytest.mark.parametrize("ending", ["ctrl-c", "the run's end"])
def test_the_flow_ended_by_the_run_leaves_nothing_of_it_on_the_machine(job, reach, ending):
    made, heard, shown = reach(**{"fake-approve-after": "60"}), _heard(job), []
    made_files = _files(made)
    cancelled = threading.Event()

    async def scenario():
        task = asyncio.ensure_future(signin.attend(_ctx(job, made, cancelled=cancelled), show=shown.append))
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
import asyncio, os, pickle, sys, threading
from pathlib import Path

lib, jobs_dir, given = sys.argv[1:]
sys.path.insert(0, lib)
from claude_vm.guest.layer2 import step
from claude_vm.guest.signin import github
from claude_vm.runs import job as jobs

made_target, identity, settings = pickle.loads(Path(given).read_bytes())
job = jobs.create(Path(jobs_dir), "login", "login alpha", None, ["alpha"], {"kind": "terminal"}, True)
ctx = step.Context(job, made_target, identity, settings, dict(os.environ), threading.Event(), become_exe="sudo")
asyncio.run(github.attend(ctx, show=lambda line: print("shown", flush=True)))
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


# ------------------------------------------------------------------ after the sign-in ----


def test_signing_gh_out_of_the_device_flow_s_login_revokes_its_token_and_records_it(job, reach):
    """gh 2.106.0's own logout revokes the login's OAuth token (X26 section 7), which the base keeps, and the owner
    chose: the stand-in records the revoke, so a change to that behaviour is seen."""
    made = reach()
    _attend(job, made)
    ctx = _ctx(job, made)
    out = asyncio.run(ctx.run(list(github.LOGOUT), limits=github.QUICK))
    assert isinstance(out, signin.runner.Done) and out.status == 0, out
    assert REVOKED.format(login=USERNAME) in out.said
    assert f"revoked github.com {USERNAME}" in _gh_log(made)


def test_a_private_repository_is_cloned_after_the_device_flow(job, reach, api):
    made, heard = reach(), _heard(job)
    settings = clone_settings(api("pub-one", "secret:private"), login_desktop=False)
    found = asyncio.run(signin.attend(_ctx(job, made, settings), show=lambda line: None))
    assert found is not None and found.state == "signed_in"
    ran = asyncio.run(step.run_steps(_ctx(job, made, settings), [GitHubAuth(), Clones(python="python3")]))
    assert ran.outcome == "succeeded", ran
    assert _there(made) == ["pub-one", "secret"]
    assert [token for token in CANNED if token in _anywhere(job, heard)["events"]] == []
