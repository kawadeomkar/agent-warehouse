"""Claude Code's sign-in, lib/claude_vm/guest/signin/claude.py (docs/architecture/engine.md §16.10).

Every machine is F30's stand-in (tests/unit/aw_machine.py), reached through B3's runner and the stand-in ssh, which runs
a command as sshd does, in a session of its own that its ssh's end does not end (F39); its claude is F38's stand-in
(tests/unit/aw_signins.py), which behaves as Claude Code 2.1.333 does held over ssh with no terminal: it never ends at
its input's end, runs BROWSER with its output on /dev/null, says its words on standard error and takes its own
callback. The page writer layer 1 installs is written into each machine's folder, its text the module's, and the
module's path to it pointed there.

It carries test_claude_login.py's cases that are the problem's own, which stays as it is: a code signs the machine in
and leaves nothing; a code without "#" asked for again once, the same attempt taking the whole code; a refusal and
claude's other answers quoted, plain, on one line; an error in place of the page; a code given after the attempt ended;
a machine without Claude Code; no code, a skip, ending the attempt; the code never in an argument, the environment, a
file, an event or a log; a page that is not Claude's never offered. Its own: the short page and the full page read, the
port from the full page alone and the paste alone with no full page; the whole code asked again under both releases'
words; the run's child ended at a Ctrl-C, at the run's end and with the run killed, nothing of the sign-in left on the
machine (the wrapper's doing, since the stand-in claude does not end by itself); the browser's return through claude's
own callback; nothing written on the machine for a sign-in; the wrapper word for word in the command; the page writer's
text, layer 1's and no sign-in's. And review 219's: the browser's wait bounded by claude_code_login_approval_timeout and
the answer's by claude_code_login_timeout, the child by its deadline at both ends, claude_code_login_args put after
`auth login`, every row held to its type before anything runs, and the code on the run's redaction list and struck from
all a claude that quotes it says. The full page reaches claude's output only through Linux's /proc, so the tests that
need it are skipped elsewhere.
"""

from __future__ import annotations

import ast
import asyncio
import http.client
import json
import math
import os
import re
import shlex
import signal
import subprocess
import sys
import threading
import urllib.parse
from pathlib import Path

import harness
import pytest
import yaml
from aw_machine import CONTROL, Machine, filed, known_hosts, left, machine, ssh_stand_in, target, unbounded
from harness import REPO
from test_processes import _until

from claude_vm.fleet import paths, registry
from claude_vm.guest import signin as signins
from claude_vm.guest.layer2 import step
from claude_vm.guest.signin import claude
from claude_vm.runs import job as jobs
from claude_vm.secret import Secret
from claude_vm.ssh import runner

SOURCE = Path(claude.__file__)
SHORT = re.compile(r"https://claude\.ai/oauth/authorize\?z-[A-Za-z0-9_-]{43}\Z")
NOT_WHOLE = {
    "2.1.333": "That doesn't look like the full code. Copy all of it, including the # in the middle.",
    "2.1.296": "Invalid code. Please make sure the full code was copied.",
}
REFUSED = {
    "2.1.333": "Couldn't log in: That code wasn't accepted. It may be incomplete, expired, already used, or from an"
    " earlier sign-in attempt. Sign in again to get a new code.",
    "2.1.296": "Login failed: Request failed with status code 400",
}
CANARY = "f16-canary-code"
ESCAPES = "\x1b]52;c;b3duZWQ=\x07\x1b]0;retitled\x07\x1b[31m"
ON_HOLD = "Your account has been placed on hold. Contact support."
LEFT = 20
LINUX = pytest.mark.skipif(
    sys.platform != "linux", reason="the page writer reaches its parent's output through Linux's /proc"
)


@pytest.fixture
def job(home: Path):
    """A job of this process's own, as a run that holds the runner's children has; dropped after the test."""
    made = jobs.create(
        paths.jobs_dir(paths.home(REPO)), "login", "login alpha", None, ["alpha"], {"kind": "terminal"}, True
    )
    yield made
    jobs.drop(made)


@pytest.fixture
def alpha(tmp_path: Path, engine_guard, monkeypatch) -> Machine:
    """A stand-in machine, its key filed, reached through the stand-in ssh first on this test's PATH, with the page
    writer layer 1 installs in its folder; a second's wait for the full page."""
    root = tmp_path / "machines"
    made = machine(root, "alpha")
    filed(made)
    engine_guard.first_on_path(ssh_stand_in(root, [made]))
    monkeypatch.setattr(claude, "PAGE_WRITER_PATH", str(_writer(made)))
    monkeypatch.setattr(claude, "FULL_SECONDS", 1.0)
    return made


def _writer(made: Machine) -> Path:
    writer = made.directory / "aw-signin-page"
    writer.write_text(claude.PAGE_WRITER)
    writer.chmod(0o755)
    return writer


def _settings(**given: object) -> dict[str, object]:
    """The sign-in's rows at their defaults, but those given."""
    return {**{name: registry.row(name).default for name in claude.ROWS}, **given}


def _ctx(job, made: Machine, cancelled=None, settings=None) -> step.Context:
    flag = cancelled if cancelled is not None else threading.Event()
    given = _settings() if settings is None else settings
    return step.Context(job, target(made), made.identity, given, dict(os.environ), flag)


def _state(made: Machine) -> Path:
    state = made.home / ".claude" / "fake"
    state.mkdir(parents=True, exist_ok=True)
    return state


def _calls(made: Machine) -> list[str]:
    log = _state(made) / "calls.log"
    return log.read_text().splitlines() if log.exists() else []


def _credentials(made: Machine) -> Path:
    return made.home / ".claude" / ".credentials.json"


def _states(attempt: claude.Attempt) -> list[str]:
    return [signin.state for signin in attempt.seen]


def _gone(made: Machine) -> None:
    _until(lambda: left(made) == [], "nothing of the sign-in left on the machine", timeout=LEFT)


def _sign_in(job, made: Machine, *codes: str, cancelled=None, settings=None) -> claude.Attempt:
    """One attempt on made: started, each code given in turn while it waits, then ended where it still waits."""

    async def go() -> claude.Attempt:
        attempt = await claude.start(_ctx(job, made, cancelled, settings))
        try:
            for code in codes:
                await claude.complete(attempt, Secret(code))
        finally:
            await claude.end(attempt)
        return attempt

    return asyncio.run(go())


# ------------------------------------------------------------------ the pages ----


@LINUX
def test_the_short_page_and_the_full_page_are_read_the_port_from_the_full_one(job, alpha) -> None:
    attempt = _sign_in(job, alpha)
    waiting = attempt.seen[1]
    assert (waiting.state, waiting.identity, waiting.said) == ("waiting", alpha.identity, ""), waiting
    assert SHORT.fullmatch(waiting.page), waiting.page
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(waiting.full_page).query)
    assert waiting.full_page.startswith("https://claude.com/cai/oauth/authorize?code=true&"), waiting.full_page
    assert query["redirect_uri"] == [f"http://localhost:{waiting.port}/callback"], query
    assert waiting.port is not None and 0 < waiting.port < 65536
    _gone(alpha)


@pytest.mark.parametrize(
    ("redirect", "port"),
    [
        ("http://localhost:54545/callback", 54545),
        ("http://localhost:65535/callback", 65535),
        ("http://localhost:65536/callback", None),
        ("http://localhost:0/callback", None),
        ("http://localhost:054/callback", None),
        ("http://evil.example:5454/callback", None),
        ("http://localhost:5454/callback\n", None),
        ("http://localhost:5454/elsewhere", None),
    ],
)
def test_the_port_is_one_to_65535_from_a_full_page_s_callback_alone(redirect, port) -> None:
    full = "https://claude.com/cai/oauth/authorize?code=true&redirect_uri=" + urllib.parse.quote(redirect, safe="")
    found = claude.pages(["If the browser didn't open, visit:", "https://claude.ai/oauth/authorize?z-abc", full])
    assert found.page == "https://claude.ai/oauth/authorize?z-abc"
    assert (found.full_page, found.port) == ((full, port) if port else ("", None)), found
    # The paste's page carries no port, whatever it holds: one without a redirect_uri is never read for one.
    short = "https://claude.ai/oauth/authorize?z-abc&localhost%3A5454"
    alone = claude.pages([short])
    assert (alone.page, alone.full_page, alone.port) == (short, "", None)


@pytest.mark.parametrize(
    "page",
    [
        "https://evil.example/oauth/authorize?z-abc",
        "http://claude.ai/oauth/authorize?z-abc",
        "https://claude.ai.evil.example/oauth/authorize?z-abc",
        "https://claude.ai/oauth/authorize?z-abc with words",
    ],
)
def test_a_page_that_is_not_claude_s_is_never_offered(page) -> None:
    found = claude.pages([page, "https://claude.ai/oauth/authorize?z-ok"])
    assert (found.page, found.full_page, found.port) == ("https://claude.ai/oauth/authorize?z-ok", "", None)
    assert claude.pages([page]).page == ""


@LINUX
def test_a_full_page_that_is_not_claude_s_leaves_the_paste_alone(job, alpha) -> None:
    (_state(alpha) / "fake-foreign-page").write_text("")
    attempt = _sign_in(job, alpha)
    waiting = attempt.seen[1]
    assert (waiting.state, waiting.full_page, waiting.port) == ("waiting", "", None), waiting
    assert SHORT.fullmatch(waiting.page)
    assert waiting.said == f"{alpha.identity}: {claude.NOT_OFFERED}"
    assert "evil" not in json.dumps([vars(signin) for signin in attempt.seen])


def test_with_no_full_page_the_paste_alone_is_offered(job, alpha, monkeypatch) -> None:
    monkeypatch.setattr(claude, "PAGE_WRITER_PATH", str(alpha.directory / "no-page-writer"))
    attempt = _sign_in(job, alpha, "accepted#state")
    assert _states(attempt) == ["starting", "waiting", "signed_in"], attempt.seen
    assert (attempt.seen[1].full_page, attempt.seen[1].port) == ("", None)
    assert SHORT.fullmatch(attempt.seen[1].page)
    assert any(call.startswith("BROWSER not run") for call in _calls(alpha)), _calls(alpha)


def test_the_page_pattern_is_the_role_s() -> None:
    role = yaml.safe_load((REPO / "roles" / "claude_code" / "vars" / "main.yml").read_text())
    assert claude.PAGE_PATTERN == role["claude_code_login_page_pattern"]


# ------------------------------------------------------------------ the code ----


def test_a_code_signs_the_machine_in_and_leaves_nothing(job, alpha) -> None:
    attempt = _sign_in(job, alpha, "accepted#state")
    assert _states(attempt) == ["starting", "waiting", "signed_in"], attempt.seen
    assert attempt.result == runner.Done(0, (), ""), attempt.result
    assert _credentials(alpha).exists()
    assert "accepted" in _calls(alpha) and "TERM" not in _calls(alpha), _calls(alpha)
    _gone(alpha)


@pytest.mark.parametrize("release", sorted(NOT_WHOLE))
def test_a_code_without_its_hash_is_asked_for_again_once_and_the_whole_code_taken(job, alpha, release) -> None:
    if release != "2.1.333":
        (_state(alpha) / f"fake-{release}").write_text("")
    attempt = _sign_in(job, alpha, "part-of-it", "whole#code")
    assert _states(attempt) == ["starting", "waiting", "waiting", "signed_in"], attempt.seen
    assert (attempt.seen[2].again, attempt.seen[2].said) == (True, NOT_WHOLE[release]), attempt.seen[2]
    # The same attempt: one claude, which said the code was not whole, read on, and took the whole code.
    calls = _calls(alpha)
    assert calls.count("auth login") == 1 and "TERM" not in calls, calls
    assert calls.index("invalid") < calls.index("accepted"), calls
    _gone(alpha)


@pytest.mark.parametrize("release", sorted(NOT_WHOLE))
def test_a_code_not_whole_twice_ends_the_attempt(job, alpha, release) -> None:
    if release != "2.1.333":
        (_state(alpha) / f"fake-{release}").write_text("")
    attempt = _sign_in(job, alpha, "part-of-it", "still-part")
    assert _states(attempt) == ["starting", "waiting", "waiting", "failed"], attempt.seen
    assert attempt.signin.said == f"{alpha.identity}: the code was not whole twice: {NOT_WHOLE[release]}"
    assert _calls(alpha).count("invalid") == 2 and "TERM" in _calls(alpha), _calls(alpha)
    assert not _credentials(alpha).exists()
    _gone(alpha)


@pytest.mark.parametrize("release", sorted(REFUSED))
def test_a_refused_code_is_quoted_and_fails(job, alpha, release) -> None:
    (_state(alpha) / "fake-reject").write_text("")
    if release != "2.1.333":
        (_state(alpha) / f"fake-{release}").write_text("")
    attempt = _sign_in(job, alpha, "refused#code")
    assert _states(attempt) == ["starting", "waiting", "failed"], attempt.seen
    assert attempt.signin.said == f"{alpha.identity}: the Claude sign-in did not complete: {REFUSED[release]}"
    assert isinstance(attempt.result, runner.Done) and attempt.result.status == 1, attempt.result
    _gone(alpha)


@pytest.mark.parametrize(
    ("refusal", "said"),
    [
        (f"\n{ON_HOLD}\n", ON_HOLD),
        (f"{ESCAPES}Login failed: this sign-in is not allowed\x1b[0m\n", "Login failed: this sign-in is not allowed"),
    ],
    ids=["on-hold", "escapes"],
)
def test_claude_s_other_answers_are_quoted_plain_on_one_line(job, alpha, refusal, said) -> None:
    (_state(alpha) / "fake-refusal").write_text(refusal)
    attempt = _sign_in(job, alpha, "any#code")
    assert attempt.signin.state == "failed"
    assert attempt.signin.said == f"{alpha.identity}: the Claude sign-in did not complete: {said}"
    assert not re.search(r"[\x00-\x1f\x7f]", attempt.signin.said), attempt.signin.said


def test_an_error_in_place_of_the_page_is_said_and_nothing_is_offered(job, alpha) -> None:
    (_state(alpha) / "fake-no-page").write_text(
        f"Opening browser to sign in…\n{ESCAPES}Error: managed settings forbid this sign-in.\n"
    )
    attempt = _sign_in(job, alpha, "never#sent")
    assert _states(attempt) == ["starting", "failed"], attempt.seen
    said = "Opening browser to sign in… Error: managed settings forbid this sign-in."
    assert attempt.signin.said == f"{alpha.identity}: {claude.NOT_STARTED}: {said}"
    assert (attempt.signin.page, attempt.signin.port) == ("", None)


def test_a_code_given_after_the_attempt_ended_is_said_to_be_too_late(job, alpha) -> None:
    (_state(alpha) / "fake-gone").write_text("")

    async def go() -> claude.Attempt:
        attempt = await claude.start(_ctx(job, alpha))
        try:
            await asyncio.to_thread(_until, lambda: attempt.held.process.returncode is not None, "claude gone")
            await claude.complete(attempt, Secret("late#code"))
        finally:
            await claude.end(attempt)
        return attempt

    attempt = asyncio.run(go())
    assert attempt.signin.state == "failed", attempt.seen
    assert attempt.signin.said == f"{alpha.identity}: {claude.GONE}: claude exited 1"
    assert _calls(alpha)[-1] == "gone", _calls(alpha)


def test_a_machine_without_claude_code_is_told_so_and_nothing_is_held(job, alpha) -> None:
    # The account's login shell finds no claude: its PATH, set by its profile, holds none.
    (alpha.home / ".profile").write_text("PATH=/usr/bin:/bin\n")
    attempt = _sign_in(job, alpha, "never#sent")
    assert _states(attempt) == ["starting", "failed"]
    assert attempt.signin.said == f"{alpha.identity}: Claude Code is not on dev's PATH, so there is nothing to sign in"
    assert attempt.held is None
    assert [shlex.split(unbounded(call["argv"][-1])) for call in alpha.calls()] == [list(claude.FIND)]


def test_a_sign_in_claude_called_good_with_no_login_stored_fails(job, alpha, monkeypatch) -> None:
    (alpha.bin / "claude").unlink()
    harness._executable(
        alpha.bin / "claude",
        "#!/bin/sh\n"
        "printf '%s\\n%s\\n%s' \"If the browser didn't open, visit:\" 'https://claude.ai/oauth/authorize?z-abc'"
        " 'Paste code here if prompted > '\n"
        "read -r line\necho 'Login successful.'\n",
    )
    attempt = _sign_in(job, alpha, "a#code")
    assert _states(attempt) == ["starting", "waiting", "failed"], attempt.seen
    assert attempt.result == runner.Done(0, (), "")
    assert attempt.signin.said == f"{alpha.identity}: claude said it signed in, but no login is stored there"


@LINUX
def test_the_browser_s_return_signs_the_machine_in_with_nothing_pasted(job, alpha) -> None:
    async def go() -> claude.Attempt:
        attempt = await claude.start(_ctx(job, alpha))
        try:
            port, full = attempt.signin.port, attempt.signin.full_page
            state = urllib.parse.parse_qs(urllib.parse.urlsplit(full).query)["state"][0]
            answer = await asyncio.to_thread(_callback, port, f"/callback?code=browser-code&state={state}")
            assert answer == 302, answer
            await claude.outcome(attempt)
        finally:
            await claude.end(attempt)
        return attempt

    attempt = asyncio.run(go())
    assert _states(attempt) == ["starting", "waiting", "signed_in"], attempt.seen
    assert _credentials(alpha).exists() and "TERM" not in _calls(alpha), _calls(alpha)
    _gone(alpha)


def _callback(port: int, path: str) -> int:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        connection.request("GET", path)
        return connection.getresponse().status
    finally:
        connection.close()


def test_a_code_reaches_no_argument_environment_file_event_or_log(job, alpha, home) -> None:
    heard: list[jobs.Event] = []
    job.listen(heard.append)
    seen: list[str] = []

    async def go() -> claude.Attempt:
        attempt = await claude.start(_ctx(job, alpha))
        try:
            await claude.complete(attempt, Secret(CANARY))
            assert attempt.signin.again, attempt.seen
            # While claude waits for the whole code, the first is in no process's arguments or environment.
            seen.extend(_processes_saying(CANARY))
            await claude.complete(attempt, Secret(f"{CANARY}#whole"))
        finally:
            await claude.end(attempt)
        return attempt

    attempt = asyncio.run(go())
    assert attempt.signin.state == "signed_in", attempt.seen
    assert seen == []
    assert not [event for event in heard if CANARY in json.dumps([event.text, event.data], default=str)]
    assert CANARY not in json.dumps([vars(signin) for signin in attempt.seen])
    assert CANARY not in repr(attempt.result)
    found = [path for folder in (alpha.directory, home) for path in _files_saying(folder, CANARY)]
    assert found == []


def _processes_saying(word: str) -> list[str]:
    if sys.platform != "linux":
        return []
    said = []
    for proc in Path("/proc").iterdir():
        for part in ("cmdline", "environ"):
            try:
                if word.encode() in (proc / part).read_bytes():
                    said.append(f"{proc.name}/{part}")
            except OSError:
                continue
    return said


def _files_saying(folder: Path, word: str) -> list[Path]:
    return [path for path in folder.rglob("*") if path.is_file() and word.encode() in path.read_bytes()]


# ------------------------------------------------------------------ the end ----


def _snapshot(made: Machine) -> dict[str, bytes]:
    """Every file of made's folder, by its path there, but the stand-ins' own logs: the stand-in ssh's, claude's and
    systemctl's, which the probe's read of Remote Control's unit calls."""
    kept = {}
    for path in made.directory.rglob("*"):
        name = path.relative_to(made.directory).as_posix()
        logs = name in ("calls.log", "home/systemctl.log") or name.startswith("home/.claude/fake/")
        if path.is_file() and not path.is_symlink() and not logs:
            kept[name] = path.read_bytes()
    return kept


def test_a_skip_ends_the_attempt_writes_nothing_and_leaves_nothing(job, alpha) -> None:
    before = _snapshot(alpha)
    attempt = _sign_in(job, alpha)
    assert _states(attempt) == ["starting", "waiting", "cancelled"], attempt.seen
    # Ended by the wrapper, at its input's end: claude's SIGTERM, which the stand-in logs. The far end's `timeout` leads
    # the group the wrapper's signal reaches and passes claude's 143 on; a shell that waited on a command inside that
    # group (dash, which does not exec a lone command) would be ended with it, and ssh exit 255.
    assert attempt.result in (runner.Done(claude.ENDED, (), ""), runner.Unreachable("", ())), attempt.result
    assert "TERM" in _calls(alpha) and "eof" not in _calls(alpha), _calls(alpha)
    _gone(alpha)
    assert _snapshot(alpha) == before


def test_a_sign_in_writes_nothing_on_the_machine_but_claude_s_own_login(job, alpha) -> None:
    before = _snapshot(alpha)
    _sign_in(job, alpha, "accepted#state")
    after = _snapshot(alpha)
    assert set(after) - set(before) == {"home/.claude/.credentials.json"}
    assert {name: text for name, text in after.items() if name in before} == before


def test_a_stop_of_the_run_ends_a_waiting_attempt(job, alpha) -> None:
    cancelled = threading.Event()

    async def go() -> claude.Attempt:
        attempt = await claude.start(_ctx(job, alpha, cancelled))
        try:
            cancelled.set()
            await claude.outcome(attempt)
        finally:
            await claude.end(attempt)
        return attempt

    attempt = asyncio.run(go())
    assert _states(attempt) == ["starting", "waiting", "cancelled"], attempt.seen
    _gone(alpha)


# An attached run, in a child process as a verb makes one, whose body starts the sign-in on a machine, says its state,
# and then returns at once ("end") or waits to be ended from outside: argv is the lib folder, the jobs folder, the
# machine's identity, address, account, control directory and known-hosts file, the page writer and the ending.
SIGNIN_RUN = r"""
import asyncio, dataclasses, os, sys
from pathlib import Path

lib, jobs_dir, identity, address, account, control, known, writer, ending = sys.argv[1:]
sys.path.insert(0, lib)
from claude_vm.fleet import registry
from claude_vm.guest.layer2 import step
from claude_vm.guest.signin import claude
from claude_vm.runs import attached
from claude_vm.runs import job as jobs
from claude_vm.ssh import runner

attached.STOP_GRACE = 2
claude.PAGE_WRITER_PATH = writer
claude.FULL_SECONDS = 1.0
job = jobs.create(Path(jobs_dir), "login", "login alpha", None, ["alpha"], {"kind": "terminal"}, True)
made = runner.machine(identity, address, account, control, known_hosts=known)
target = dataclasses.replace(made, routed_as="direct", routed_from=runner.decided_from(made))


async def body(ctx):
    settings = {name: registry.row(name).default for name in claude.ROWS}
    attempt = await claude.start(step.Context(ctx.job, target, identity, settings, dict(os.environ), ctx.cancelled))
    print(attempt.signin.state, flush=True)
    if ending != "end":
        await asyncio.sleep(600)
    return 0


sys.exit(attached.run(job, body))
"""


@pytest.mark.parametrize("ending", ["ctrl-c", "end", "killed"])
def test_the_run_s_child_ends_with_the_run_leaving_nothing_on_the_machine(job, alpha, ending) -> None:
    """The stand-in claude, as Claude Code 2.1.333, never ends at its input's end: only the wrapper's SIGTERM, which
    it logs, ends it, at a Ctrl-C, at the run's end (its body returned, the attempt still waiting) and with the run
    killed outright, whose pipe the kernel closes."""
    argv = [
        sys.executable,
        "-I",
        "-c",
        SIGNIN_RUN,
        str(REPO / "lib"),
        str(paths.jobs_dir(paths.home(REPO))),
        alpha.identity,
        alpha.address,
        alpha.account,
        str(CONTROL),
        str(known_hosts(alpha)),
        claude.PAGE_WRITER_PATH,
        ending,
    ]
    run = subprocess.Popen(
        argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True, preexec_fn=harness._default_signals
    )
    try:
        assert run.stdout is not None
        assert run.stdout.readline().strip() == "waiting"
        if ending == "ctrl-c":
            assert left(alpha) != []
            os.kill(run.pid, signal.SIGINT)
            assert run.wait(60) == 130
        elif ending == "killed":
            assert left(alpha) != []
            run.kill()
            run.wait(10)
        else:
            assert run.wait(60) == 0
        _gone(alpha)
        assert "TERM" in _calls(alpha) and "deadline" not in _calls(alpha), _calls(alpha)
    finally:
        run.kill()
        run.wait(10)


# ------------------------------------------------------------------ the rules ----


def test_the_wrapper_is_in_the_command_word_for_word(job, alpha) -> None:
    assert signins.WRAPPER == ("bash", "-c", 'exec "$@" < <(exec 2>/dev/null; cat; kill -TERM 0)')
    assert claude.command("/home/dev/.local/bin/claude", ["--sso"]) == [
        "env",
        f"BROWSER={claude.PAGE_WRITER_PATH}",
        "bash",
        "-c",
        'exec "$@" < <(exec 2>/dev/null; cat; kill -TERM 0)',
        "aw-claude-signin",
        "/home/dev/.local/bin/claude",
        "auth",
        "login",
        "--sso",
    ]
    wrapped = signins.wrapped("aw-claude-signin", ["/c", "auth", "login"])
    assert claude.command("/c") == ["env", f"BROWSER={claude.PAGE_WRITER_PATH}", *wrapped]
    assert not {"WRAPPER", "NAME"} & set(vars(claude)), "the sign-ins' one wrapper is signin/__init__.py's"
    # As the stand-in ssh took it, under its deadline, `timeout` first, at the path the machine's shell found.
    _sign_in(job, alpha)
    held = [shlex.split(call["argv"][-1]) for call in alpha.calls()][1]
    deadline = claude.bounds(_settings()).deadline
    assert deadline == claude.PAGE_SECONDS + claude.FULL_SECONDS + claude.ATTEMPT_SECONDS + 2 * 120
    assert held == ["timeout", str(math.ceil(deadline)), *claude.command(str(alpha.bin / "claude"))], held
    for given in ("~/.local/bin/claude", "claude", "", "/bin/claude\nx"):
        with pytest.raises(runner.Refused):
            claude.command(given)


def test_the_page_writer_is_its_two_lines_installed_by_layer_1_and_no_sign_in() -> None:
    assert claude.PAGE_WRITER == '#!/bin/sh\nprintf \'\\n%s\\n\' "$1" > "/proc/$PPID/fd/1"\n'
    assert claude.PAGE_WRITER_PATH == "/usr/local/bin/aw-signin-page"
    play = yaml.safe_load((REPO / "playbooks" / "system.yml").read_text())[0]
    # The play's other copy, card F22's cloud-init drop-in (tests/unit/test_aw_layer1_play.py), writes no program.
    tasks = [task for task in play["tasks"] if "aw-signin-page" in str(task.get("ansible.builtin.copy"))]
    written = {"dest": claude.PAGE_WRITER_PATH, "content": claude.PAGE_WRITER, "owner": "root", "group": "root"}
    assert [task["ansible.builtin.copy"] for task in tasks] == [{**written, "mode": "0755"}]
    assert tasks[0]["tags"] == ["common"]
    # No sign-in writes it: the module names its text only where it is defined, and no file of the engine but the
    # module and the play names its path.
    source = SOURCE.read_text()
    assert source.count("PAGE_WRITER =") == 1 and source.count("PAGE_WRITER)") == 0
    named = [
        path
        for path in harness.repo_files(untracked=True)
        if path.suffix in (".py", ".yml", ".sh") and "aw-signin-page" in path.read_text(errors="replace")
    ]
    assert sorted(path.relative_to(REPO).as_posix() for path in named) == [
        "lib/claude_vm/guest/signin/claude.py",
        "playbooks/system.yml",
        "tests/unit/test_aw_layer1_play.py",
        "tests/unit/test_aw_signin_claude.py",
    ]


def test_the_code_is_sent_by_the_runner_alone_and_never_revealed_here() -> None:
    source = SOURCE.read_text()
    assert ".reveal(" not in source
    assert source.count(".send(code)") == 1


# ------------------------------------------------------------------ review 219 ----


def test_the_browser_s_wait_ends_at_the_approval_timeout_and_fails_in_today_s_words(job, alpha) -> None:
    """The stand-in claude, as 2.1.333, never ends by itself: past claude_code_login_approval_timeout the attempt is
    ended, nothing left on the machine, and failed as today's role says it."""
    settings = _settings(claude_code_login_approval_timeout=2)

    async def go() -> claude.Attempt:
        attempt = await claude.start(_ctx(job, alpha, settings=settings))
        try:
            await asyncio.wait_for(claude.outcome(attempt), 30)
        finally:
            await claude.end(attempt)
        return attempt

    attempt = asyncio.run(go())
    assert _states(attempt) == ["starting", "waiting", "failed"], attempt.seen
    gone = "the browser did not come back within 2 seconds, so Claude Code is left signed out there"
    assert attempt.signin.said == f"{alpha.identity}: {gone}"
    assert "TERM" in _calls(alpha) and not _credentials(alpha).exists(), _calls(alpha)
    _gone(alpha)


def test_the_held_child_ends_at_its_deadline_at_both_ends(job, alpha, monkeypatch) -> None:
    """hold's deadline is the page's wait, the person's, and two answers: at it the local ssh is ended, the far end's
    `timeout` with it, the attempt failed, saying so, and nothing of the sign-in left on the machine."""
    monkeypatch.setattr(claude, "PAGE_SECONDS", 3.5)
    monkeypatch.setattr(claude, "ATTEMPT_SECONDS", 1.0)
    settings = _settings(claude_code_login_timeout=1, claude_code_login_approval_timeout=1)
    assert claude.bounds(settings).deadline == 7.5

    async def go() -> claude.Attempt:
        attempt = await claude.start(_ctx(job, alpha, settings=settings))
        try:
            assert attempt.signin.state == "waiting", attempt.seen
            await asyncio.to_thread(_until, attempt.ended, "the held child ended at its deadline", timeout=30)
            await claude.complete(attempt, Secret("late#code"))
        finally:
            await claude.end(attempt)
        return attempt

    attempt = asyncio.run(go())
    assert _states(attempt) == ["starting", "waiting", "failed"], attempt.seen
    assert attempt.signin.said == f"{alpha.identity}: the Claude sign-in ended at its longest, 7.5 seconds"
    assert isinstance(attempt.result, runner.TimedOut), attempt.result
    assert shlex.split(alpha.calls()[1]["argv"][-1])[:2] == ["timeout", "8"]
    _gone(alpha)


def test_claude_s_answer_is_bounded_by_the_login_timeout(job, alpha) -> None:
    _claude(alpha, PAGED + "read -r line\nexec sleep 600\n")
    attempt = _sign_in(job, alpha, "never#answered", settings=_settings(claude_code_login_timeout=1))
    assert _states(attempt) == ["starting", "waiting", "failed"], attempt.seen
    assert attempt.signin.said == f"{alpha.identity}: claude did not answer the code within 1 seconds"
    _gone(alpha)


def test_the_login_args_follow_auth_login(job, alpha) -> None:
    _sign_in(job, alpha, settings=_settings(claude_code_login_args=["--sso", "--email=dev@example.com"]))
    assert "auth login --sso --email=dev@example.com" in _calls(alpha), _calls(alpha)
    held = shlex.split(unbounded(alpha.calls()[1]["argv"][-1]))
    assert held[-4:] == ["auth", "login", "--sso", "--email=dev@example.com"], held
    _gone(alpha)


@pytest.mark.parametrize(
    ("given", "said"),
    [
        ({"claude_code_login_args": "--sso"}, "claude_code_login_args is a list of words"),
        ({"claude_code_login_args": ["--sso", "two words"]}, "claude_code_login_args is a list of words"),
        ({"claude_code_login_args": ["--sso\n"]}, "claude_code_login_args is a list of words"),
        ({"claude_code_login_args": [""]}, "claude_code_login_args is a list of words"),
        ({"claude_code_login_args": [1]}, "claude_code_login_args is a list of words"),
        ({"claude_code_login_timeout": 0}, "claude_code_login_timeout is a whole number of seconds, 1 or more"),
        ({"claude_code_login_timeout": True}, "claude_code_login_timeout is a whole number of seconds, 1 or more"),
        ({"claude_code_login_timeout": "120"}, "claude_code_login_timeout is a whole number of seconds, 1 or more"),
        ({"claude_code_login_approval_timeout": None}, "claude_code_login_approval_timeout is a whole number"),
        ({"claude_code_login_approval_timeout": 1.5}, "claude_code_login_approval_timeout is a whole number"),
    ],
)
def test_rows_not_of_their_type_fail_the_attempt_before_anything_runs(job, alpha, given, said) -> None:
    attempt = _sign_in(job, alpha, "never#sent", settings=_settings(**given))
    assert _states(attempt) == ["starting", "failed"], attempt.seen
    assert attempt.signin.said.startswith(f"{alpha.identity}: {said}"), attempt.signin.said
    assert attempt.held is None and alpha.calls() == []


def test_the_settings_read_are_its_rows() -> None:
    every = {row.name for row in registry.rows()}
    assert all(registry.row(name).name == name for name in claude.ROWS)
    assert [registry.row(name).default for name in claude.ROWS] == [(), 120, 300]
    named = {
        node.value
        for node in ast.walk(ast.parse(SOURCE.read_text()))
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in every
    }
    assert named == set(claude.ROWS)


PAGED = (
    "printf '%s\\n%s\\n%s' \"If the browser didn't open, visit:\" 'https://claude.ai/oauth/authorize?z-abc'"
    " 'Paste code here if prompted > '\n"
)
ECHOES = (
    PAGED + "read -r line\n"
    'echo "That doesn\'t look like the full code: $line" >&2\n'
    "read -r line\n"
    'echo "Couldn\'t log in: the code $line was not accepted" >&2\n'
    "printf 'the code %s\\n' \"$line\"\n"
    "exit 1\n"
)


def _claude(made: Machine, body: str) -> None:
    (made.bin / "claude").unlink()
    harness._executable(made.bin / "claude", "#!/bin/sh\n" + body)


def test_a_code_claude_quotes_is_redacted_and_struck_from_all_it_says(job, home, alpha) -> None:
    """A claude, or a reply it relays, that quotes the pasted line: the code is on the run's redaction list before it
    is sent, and struck from every line, the result and every Signin's said."""
    _claude(alpha, ECHOES)
    heard: list[jobs.Event] = []
    job.listen(heard.append)
    first, whole = Secret(CANARY), Secret(f"{CANARY}#whole")

    async def go() -> claude.Attempt:
        attempt = await claude.start(_ctx(job, alpha))
        try:
            await claude.complete(attempt, first)
            assert attempt.signin.again and any(secret is first for secret in job.redacted), attempt.seen
            await claude.complete(attempt, whole)
        finally:
            await claude.end(attempt)
        return attempt

    attempt = asyncio.run(go())
    assert _states(attempt) == ["starting", "waiting", "waiting", "failed"], attempt.seen
    assert [secret for secret in job.redacted if secret is first or secret is whole] == [first, whole]
    assert attempt.seen[2].said == f"That doesn't look like the full code: {_mark()}", attempt.seen[2]
    assert attempt.signin.said.endswith(f"Couldn't log in: the code {_mark()} was not accepted"), attempt.signin.said
    told = [*attempt.said, *attempt.lines(), repr(attempt.result), json.dumps([vars(s) for s in attempt.seen])]
    assert not [line for line in told if CANARY in line], told
    assert not [event for event in heard if CANARY in json.dumps([event.text, event.data], default=str)]
    assert [path for folder in (alpha.directory, home) for path in _files_saying(folder, CANARY)] == []


def _mark() -> str:
    return Secret("x").struck("x")
