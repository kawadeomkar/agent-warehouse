"""The sign-in stand-ins of the new engine's stand-in machines (tests/unit/aw_signins.py, card F38;
docs/architecture/engine/10-guest.md), each held on a stand-in machine through B3's hold or run through its runner.

Experiment X26 ran Claude Code 2.1.333 and gh 2.106.0 as children held over ssh with no terminal and found where
today's fakes pass what the real programs fail (its section 8). So a machine's claude never ends at its input's end,
only at SIGTERM, which it logs; prints the short page, then its prompt with no newline; with BROWSER set runs it with
its output discarded, so that the system layer's page writer reaches the channel through /proc/$PPID/fd/1 alone;
answers a code with no "#" on standard error and waits again; refuses a code with "Couldn't log in: ..." and exit 1; and
ends its attempt from its own callback on its port, never through its standard input, a callback of another attempt or
with no code refused as a code is. A machine's gh prints every line of its device flow on standard error, an empty line
first, and never reads its input, and its logout of a token with the gho_ prefix, which the device flow gives, prints
gh's revoke line and records it. Every other call is today's fake's, as it was.
"""

from __future__ import annotations

import asyncio
import http.client
import os
import re
import signal
import socket
import sys
import time
import urllib.parse
from pathlib import Path

import aw_signins
import pytest
from aw_machine import Machine, filed, machine, ssh_stand_in, target
from aw_signins import (
    ABSENT,
    APPROVED,
    CALLBACK_REFUSED,
    CLAUDE_RELEASE,
    CLIPBOARD,
    DEVICE_CODE,
    DEVICE_PAGE,
    DEVICE_TOKEN,
    EXPIRED,
    FIRST_COPY,
    LOGGED_IN,
    LOGGED_OUT,
    NOT_LOGGED_IN,
    NOT_THAT_ACCOUNT,
    NOT_WHOLE,
    OLD_RELEASE,
    OPEN_PAGE,
    OPENING,
    PROMPT,
    REFUSED,
    REVOKED,
    SIGNED_IN,
    SUCCESS_PAGE,
    TERM_STATUS,
    TWO_ACCOUNTS,
    VISIT,
)
from harness import REPO, _lines

from claude_vm.fleet import paths
from claude_vm.guest.signin import claude
from claude_vm.runs import job as jobs
from claude_vm.ssh import runner

LOGIN = ["claude", "auth", "login"]
DEVICE_FLOW = ["gh", "auth", "login", "--hostname", "github.com", "--git-protocol", "https", "--web", "--skip-ssh-key"]
LOGOUT = ["gh", "auth", "logout", "--hostname", "github.com"]
# X26's wrapper, word for word as F16 and F18 run it: the channel's end ends the whole group.
WRAPPER = ["bash", "-c", 'exec "$@" < <(exec 2>/dev/null; cat; kill -TERM 0)', "f38"]
# F16's page writer, the system layer's fixed file: the page it is handed, on its parent's own output.
PAGE_WRITER = '#!/bin/sh\nprintf \'\\n%s\\n\' "$1" > "/proc/$PPID/fd/1"\n'
# A BROWSER of the test's own: the page into a file of the machine's home, and words of its own on both streams.
RECORDER = (
    "#!/bin/sh\n"
    'printf \'%s\\n\' "$1" > "$HOME/browser-page.tmp" && mv "$HOME/browser-page.tmp" "$HOME/browser-page"\n'
    'echo "the browser\'s own output"\n'
    'echo "the browser\'s own error" >&2\n'
)
# The recorder, its standard input named first: claude's /dev/null, never the channel.
STDIN_REPORTER = '#!/bin/sh\nreadlink "/proc/$$/fd/0" > "$HOME/browser-stdin"\n' + RECORDER.removeprefix("#!/bin/sh\n")
# The recorder marked as it starts and a second late, so that its page comes after an attempt that ends at once: claude
# never waits for BROWSER, and on macOS's runner it ended before the recorder had written (card F44).
LATE_RECORDER = '#!/bin/sh\n: > "$HOME/browser-ran"\nsleep 1\n' + RECORDER.removeprefix("#!/bin/sh\n")
SHORT = re.compile(r"https://claude\.ai/oauth/authorize\?z-([A-Za-z0-9_-]{43})\Z")
CODE = "f38-canary-code"
WAIT = 20


@pytest.fixture
def job(home: Path):
    """A job of this process's own, as a run that holds the runner's children has; dropped after the test."""
    made = jobs.create(
        paths.jobs_dir(paths.home(REPO)), "deploy", "deploy alpha", None, ["alpha"], {"kind": "terminal"}, True
    )
    yield made
    jobs.drop(made)


@pytest.fixture
def alpha(tmp_path: Path, engine_guard) -> Machine:
    """A stand-in machine, its key filed, reached through the stand-in ssh first on this test's PATH."""
    root = tmp_path / "machines"
    made = machine(root, "alpha")
    filed(made)
    engine_guard.first_on_path(ssh_stand_in(root, [made]))
    return made


def _claude(made: Machine) -> Path:
    return made.home / ".claude" / "fake"


def _gh(made: Machine) -> Path:
    return made.home / ".config" / "gh"


def _log(folder: Path) -> list[str]:
    log = folder / "calls.log"
    return _lines(log)


def _knob(folder: Path, name: str, text: str = "") -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(text)


def _browser(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "browser"
    path.write_text(text)
    path.chmod(0o755)
    return path


def _with_browser(browser: Path) -> list[str]:
    return ["env", f"BROWSER={browser}", *LOGIN]


def _run(job: jobs.Job, made: Machine, command: list[str], stdin: bytes | None = None) -> runner.Result:
    return asyncio.run(runner.run(job, target(made), command, stdin, runner.LIMITS, dict(os.environ)))


async def _hold(job: jobs.Job, made: Machine, command: list[str]) -> runner.Held:
    return await runner.hold(job, target(made), command, dict(os.environ))


async def _prompted(held: runner.Held) -> bytes:
    """Standard output as it comes, up to claude's prompt, which ends it with no newline."""
    seen = b""
    while not seen.endswith(PROMPT.encode()):
        block = await asyncio.wait_for(held.read(4096), WAIT)
        assert block, seen
        seen += block
    return seen


async def _drained(held: runner.Held) -> bytes:
    """The rest of standard output, to its end: claude's prompt leaves a line with no end, which lines() would cut."""
    seen = b""
    while block := await asyncio.wait_for(held.read(4096), WAIT):
        seen += block
    return seen


def _whole(job: jobs.Job, made: Machine, command: list[str], stdin: bytes = b"") -> tuple[int, str, str]:
    """command held with stdin written and its input then closed: its status, its whole output, what it said."""

    async def go():
        held = await _hold(job, made, command)
        try:
            if stdin:
                await held.write(stdin)
            await held.close()
            shown = await _drained(held)
            return shown, await _result(held)
        finally:
            await held.end()

    shown, result = asyncio.run(go())
    assert isinstance(result, runner.Done) and result.lines == (), result
    return result.status, shown.decode(), result.said


def _recorded(made: Machine) -> str:
    """The page LATE_RECORDER wrote, waited for up to WAIT seconds; else a failure that says whether it ran."""
    page, ran = made.home / "browser-page", made.home / "browser-ran"
    for _ in range(WAIT * 10):
        if page.exists():
            return page.read_text()
        time.sleep(0.1)
    pytest.fail(f"no page in {WAIT} s: BROWSER {'ran' if ran.exists() else 'never ran'}, claude {_log(_claude(made))}")


async def _result(held: runner.Held) -> runner.Result:
    return await asyncio.wait_for(held.result(), WAIT)


async def _until(condition, what: str) -> None:
    for _ in range(WAIT * 10):
        if condition():
            return
        await asyncio.sleep(0.1)
    pytest.fail(f"never {what}")


async def _still_running(held: runner.Held, seconds: float = 1.0) -> bool:
    try:
        await asyncio.wait_for(asyncio.shield(held.process.wait()), seconds)
    except TimeoutError:
        return True
    return False


def _page_pattern() -> re.Pattern[str]:
    return re.compile(claude.PAGE_PATTERN)


def _shown(shown: bytes | str) -> tuple[str, str]:
    """The short page's challenge, held to what Claude Code 2.1.333 prints before its prompt, and what followed it."""
    text = shown.decode() if isinstance(shown, bytes) else shown
    head, prompt, rest = text.partition(PROMPT)
    assert prompt, text
    opening, visit, short, tail = head.split("\n")
    assert (opening, visit, tail) == (OPENING, VISIT, ""), text
    found = SHORT.fullmatch(short)
    assert found and _page_pattern().match(short), short
    return found.group(1), rest


def _full(page: str, challenge: str) -> tuple[int, str]:
    """The full page's port and state, held to what Claude Code 2.1.333's carries."""
    assert _page_pattern().match(page), page
    url = urllib.parse.urlsplit(page)
    query = urllib.parse.parse_qs(url.query)
    assert (url.scheme, url.netloc, url.path) == ("https", "claude.com", "/cai/oauth/authorize"), page
    assert query["code"] == ["true"] and query["response_type"] == ["code"], page
    assert query["code_challenge"] == [challenge] and query["code_challenge_method"] == ["S256"], page
    redirect = re.fullmatch(r"http://localhost:([0-9]{1,5})/callback\Z", query["redirect_uri"][0])
    assert redirect and 0 < int(redirect.group(1)) < 65536, page
    (state,) = query["state"]
    assert re.fullmatch(r"[A-Za-z0-9_-]{43}\Z", state), page
    return int(redirect.group(1)), state


def _get(port: int, path: str) -> int | tuple[int, str | None]:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=WAIT)
    try:
        connection.request("GET", path)
        answer = connection.getresponse()
        return answer.status if answer.status != 302 else (answer.status, answer.getheader("Location"))
    finally:
        connection.close()


def _nowhere(made: Machine, text: str) -> None:
    for path in made.directory.rglob("*"):
        if path.is_file() and not path.is_symlink():
            assert text.encode() not in path.read_bytes(), path


# ------------------------------------------------------------------------------------------------- claude ----


def test_claude_prints_the_short_page_then_its_prompt_with_no_newline_and_signs_in_with_a_whole_code(job, alpha):
    async def go():
        held = await _hold(job, alpha, LOGIN)
        try:
            shown = await _prompted(held)
            await held.send(f"{CODE}#the-attempt-s-state")
            return shown + await _drained(held), await _result(held)
        finally:
            await held.end()

    shown, result = asyncio.run(go())
    _, rest = _shown(shown)
    assert rest == SIGNED_IN + "\n" and result == runner.Done(0, (), ""), (rest, result)
    assert (alpha.home / ".claude" / ".credentials.json").exists()
    assert _log(_claude(alpha)) == ["auth login", "accepted"]
    _nowhere(alpha, CODE)


def test_claude_never_ends_at_its_input_s_end(job, alpha):
    async def go():
        held = await _hold(job, alpha, LOGIN)
        try:
            await _prompted(held)
            await held.close()
            await _until(lambda: "eof" in _log(_claude(alpha)), "read its input's end")
            return await _still_running(held)
        finally:
            await held.end()

    assert asyncio.run(go()) is True
    assert _log(_claude(alpha))[:2] == ["auth login", "eof"]


def test_claude_ends_itself_its_deadline_after_its_input_s_end_and_not_before(job, alpha):
    """fake-deadline's seconds in place of the 900 that keep a stand-in a failed test left from staying on a lane."""
    bound = 5.0
    _knob(_claude(alpha), "fake-deadline", f"{bound}\n")

    async def go():
        held = await _hold(job, alpha, LOGIN)
        try:
            await _prompted(held)
            await held.close()
            closed = time.monotonic()
            await _until(lambda: "eof" in _log(_claude(alpha)), "read its input's end")
            running = await _still_running(held, bound - 1.0)
            await _drained(held)
            return running, time.monotonic() - closed, await _result(held)
        finally:
            await held.end()

    running, took, result = asyncio.run(go())
    assert running is True and bound <= took < bound + 3.0, (running, took)
    assert result == runner.Done(1, (), ""), result
    assert _log(_claude(alpha)) == ["auth login", "eof", "deadline"]


def test_claude_ends_with_143_at_a_sigterm_of_its_own(job, alpha):
    async def go():
        held = await _hold(job, alpha, ["sh", "-c", 'echo $$ > "$HOME/claude.pid"; exec claude auth login'])
        try:
            await _prompted(held)
            os.kill(int((alpha.home / "claude.pid").read_text()), signal.SIGTERM)
            await _drained(held)
            return await _result(held)
        finally:
            await held.end()

    assert asyncio.run(go()) == runner.Done(TERM_STATUS, (), "")
    assert _log(_claude(alpha)) == ["auth login", "TERM"]


@pytest.mark.parametrize(("command", "folder"), [(LOGIN, _claude), (DEVICE_FLOW, _gh)], ids=["claude", "gh"])
def test_x26_s_wrapper_ends_the_stand_in_by_sigterm_which_it_logs(job, alpha, command, folder):
    """The pair F16 and F18 run: the stand-in alone stays at its input's end; wrapped, that end is its SIGTERM."""
    _knob(_gh(alpha), "fake-approve-after", "600")

    async def go():
        held = await _hold(job, alpha, [*WRAPPER, *command])
        try:
            await _until(lambda: _log(folder(alpha)) != [], "started")
            await held.close()
            await asyncio.wait_for(held.process.wait(), WAIT)
            await _until(lambda: "TERM" in _log(folder(alpha)), "logged its SIGTERM")
        finally:
            await held.end()

    asyncio.run(go())
    assert _log(folder(alpha))[-1] == "TERM"


def test_claude_s_listener_binds_its_port_with_no_lookup_of_the_address_s_name(tmp_path, monkeypatch):
    """http.server's bind asks socket.getfqdn for its address, which on macOS's runner waits seconds on a reverse lookup
    of 127.0.0.1, and claude ran BROWSER after it, past WAIT, in every test of it there (card F42): the listener asks
    none, as Claude Code's own does not."""

    def asked(name: str = "") -> str:
        raise AssertionError(f"the listener looked up {name!r}")

    monkeypatch.setattr(socket, "getfqdn", asked)
    listener = aw_signins._Listener(tmp_path, tmp_path / "calls.log", "attempt")
    try:
        host, port = listener.server_address[:2]
        assert host == "127.0.0.1" and port > 0
        assert (listener.server_name, listener.server_port) == (host, port)
    finally:
        listener.server_close()


def test_claude_runs_browser_with_the_full_page_and_its_output_discarded(job, alpha, tmp_path):
    browser = _browser(tmp_path, RECORDER)

    async def go():
        held = await _hold(job, alpha, _with_browser(browser))
        try:
            shown = await _prompted(held)
            await _until((alpha.home / "browser-page").exists, "ran BROWSER")
            await held.send(f"{CODE}#state")
            return shown + await _drained(held), await _result(held)
        finally:
            await held.end()

    shown, result = asyncio.run(go())
    challenge, rest = _shown(shown)
    _full((alpha.home / "browser-page").read_text().strip(), challenge)
    assert rest == SIGNED_IN + "\n" and result == runner.Done(0, (), ""), (rest, result)


@pytest.mark.skipif(sys.platform != "linux", reason="the browser names its standard input through Linux's /proc")
def test_claude_runs_browser_with_its_standard_input_on_dev_null(job, alpha, tmp_path):
    browser = _browser(tmp_path, STDIN_REPORTER)

    async def go():
        held = await _hold(job, alpha, _with_browser(browser))
        try:
            await _prompted(held)
            await _until((alpha.home / "browser-page").exists, "ran BROWSER")
            await held.send(f"{CODE}#state")
            await _drained(held)
            return await _result(held)
        finally:
            await held.end()

    assert asyncio.run(go()) == runner.Done(0, (), "")
    assert (alpha.home / "browser-stdin").read_text() == "/dev/null\n"


@pytest.mark.skipif(sys.platform != "linux", reason="the page writer reaches its parent's output through Linux's /proc")
def test_the_page_writer_hands_the_full_page_to_the_channel_through_claude_s_own_output(job, alpha, tmp_path):
    browser = _browser(tmp_path, PAGE_WRITER)

    async def go():
        held = await _hold(job, alpha, _with_browser(browser))
        seen = []

        async def read():
            async for line in held.lines():
                seen.append(line)
                if line.startswith("https://claude.com/"):
                    return

        try:
            await asyncio.wait_for(read(), WAIT)
        except TimeoutError:
            pytest.fail(f"no full page on claude's output: {seen}, {_log(_claude(alpha))}")
        finally:
            await held.end()
        return seen

    opening, visit, short, prompt, full = asyncio.run(go())
    assert (opening, visit, prompt) == (OPENING, VISIT, PROMPT)
    _full(full, SHORT.fullmatch(short).group(1))


@pytest.mark.parametrize("release", [CLAUDE_RELEASE, OLD_RELEASE])
def test_a_code_with_no_hash_is_answered_on_standard_error_and_claude_waits_again(job, alpha, release):
    if release == OLD_RELEASE:
        _knob(_claude(alpha), f"fake-{OLD_RELEASE}")

    async def go():
        held = await _hold(job, alpha, LOGIN)
        try:
            shown = await _prompted(held)
            for line in ("no-hash-here", "#state", "code#"):
                await held.send(line)
            await _until(lambda: _log(_claude(alpha)).count("invalid") == 3, "answered three codes")
            running = await _still_running(held)
            await held.send(f"{CODE}#state")
            return running, shown + await _drained(held), await _result(held)
        finally:
            await held.end()

    running, shown, result = asyncio.run(go())
    assert running is True and _shown(shown)[1] == SIGNED_IN + "\n"
    assert result == runner.Done(0, (), "\n".join([NOT_WHOLE[release]] * 3)), result
    assert _log(_claude(alpha)) == ["auth login", "invalid", "invalid", "invalid", "accepted"]


@pytest.mark.parametrize("release", [CLAUDE_RELEASE, OLD_RELEASE])
def test_a_refused_code_is_said_in_its_release_s_words_and_ends_with_1(job, alpha, release):
    _knob(_claude(alpha), "fake-reject")
    if release == OLD_RELEASE:
        _knob(_claude(alpha), f"fake-{OLD_RELEASE}")
    status, shown, said = _whole(job, alpha, LOGIN, f"{CODE}#state\n".encode())
    assert (status, _shown(shown)[1], said) == (1, "", REFUSED[release])
    assert not (alpha.home / ".claude" / ".credentials.json").exists()
    assert _log(_claude(alpha)) == ["auth login", "rejected"]
    _nowhere(alpha, CODE)


async def _callback(job: jobs.Job, made: Machine, browser: Path, *paths: str) -> tuple[list, bool, str, runner.Result]:
    """claude held with browser, its callback asked each of paths, its state put for {state}: the answers, whether it
    still ran before the last, all it printed and its result."""
    held = await _hold(job, made, _with_browser(browser))
    try:
        shown = await _prompted(held)
        await _until((made.home / "browser-page").exists, "ran BROWSER")
        port, state = _full((made.home / "browser-page").read_text().strip(), _shown(shown)[0])
        answers = []
        for path in paths[:-1]:
            answers.append(await asyncio.to_thread(_get, port, path.format(state=state)))
        running = await _still_running(held)
        answers.append(await asyncio.to_thread(_get, port, paths[-1].format(state=state)))
        return answers, running, (shown + await _drained(held)).decode(), await _result(held)
    finally:
        await held.end()


def test_the_callback_on_its_port_ends_the_attempt_with_nothing_pasted(job, alpha, tmp_path):
    browser = _browser(tmp_path, RECORDER)
    paths = (f"/other?code={CODE}&state={{state}}", f"/callback?code={CODE}&state={{state}}")
    answers, running, shown, result = asyncio.run(_callback(job, alpha, browser, *paths))
    assert answers == [404, (302, SUCCESS_PAGE)] and running is True, answers
    assert _shown(shown)[1] == SIGNED_IN + "\n" and result == runner.Done(0, (), ""), (shown, result)
    assert (alpha.home / ".claude" / ".credentials.json").exists()
    assert _log(_claude(alpha)) == ["auth login", "callback", "accepted"]
    _nowhere(alpha, CODE)


@pytest.mark.parametrize(
    "path", [f"/callback?code={CODE}&state=another-attempt", "/callback?state={state}"], ids=["state", "no-code"]
)
def test_a_callback_of_another_attempt_or_with_no_code_is_couldn_t_log_in_and_exit_1(job, alpha, tmp_path, path):
    """The strict side, the stand-in's choice: X26 sent no such callback, so what 2.1.333 does with one is not known."""
    browser = _browser(tmp_path, RECORDER)
    answers, _, shown, result = asyncio.run(_callback(job, alpha, browser, path))
    assert answers == [400] and _shown(shown)[1] == "", (answers, shown)
    assert result == runner.Done(1, (), CALLBACK_REFUSED[CLAUDE_RELEASE]), result
    assert not (alpha.home / ".claude" / ".credentials.json").exists()
    assert _log(_claude(alpha)) == ["auth login", "callback", "refused"]


def test_a_callback_whose_code_is_refused_is_couldn_t_log_in_and_exit_1(job, alpha, tmp_path):
    browser = _browser(tmp_path, RECORDER)
    _knob(_claude(alpha), "fake-reject")
    answers, _, shown, result = asyncio.run(_callback(job, alpha, browser, f"/callback?code={CODE}&state={{state}}"))
    assert answers == [400] and _shown(shown)[1] == "", (answers, shown)
    assert result == runner.Done(1, (), CALLBACK_REFUSED[CLAUDE_RELEASE]), result
    assert not (alpha.home / ".claude" / ".credentials.json").exists()
    assert _log(_claude(alpha)) == ["auth login", "callback", "rejected"]


def test_claude_s_other_attempts_are_today_s_fake_s_state_files(job, alpha, tmp_path):
    """No page, an error in its place; an attempt gone after its prompt; an answer of its own; a foreign page."""
    folder = _claude(alpha)
    _knob(folder, "fake-no-page", "API Error: 500\n")
    assert _whole(job, alpha, LOGIN) == (1, "", "API Error: 500")
    (folder / "fake-no-page").unlink()
    _knob(folder, "fake-gone")
    status, shown, said = _whole(job, alpha, LOGIN)
    assert (status, _shown(shown)[1], said) == (1, "", "")
    (folder / "fake-gone").unlink()
    _knob(folder, "fake-refusal", "Your account is on hold.\n")
    status, shown, said = _whole(job, alpha, LOGIN, f"{CODE}#state\n".encode())
    assert (status, _shown(shown)[1], said) == (1, "", "Your account is on hold.")
    (folder / "fake-refusal").unlink()
    _knob(folder, "fake-foreign-page")
    browser = _browser(tmp_path, LATE_RECORDER)
    assert _whole(job, alpha, _with_browser(browser), f"{CODE}#state\n".encode())[0] == 0
    assert _recorded(alpha).startswith("https://evil.example/cai/oauth/authorize?")
    assert _log(folder) == [*["auth login"] * 2, "gone", "auth login", "refused", "auth login", "accepted"]


def test_claude_on_a_machine_without_claude_code_is_bash_s_line_and_127_whatever_it_is_asked(job, alpha):
    _knob(_claude(alpha), "fake-absent")
    assert _whole(job, alpha, LOGIN) == (127, "", ABSENT)
    assert _run(job, alpha, ["claude", "--version"]) == runner.Done(127, (), ABSENT)
    assert _run(job, alpha, ["claude", "auth", "status"]) == runner.Done(127, (), ABSENT)
    assert _log(_claude(alpha)) == ["auth login", "--version", "auth status"]


def test_claude_s_version_is_its_release_s(job, alpha):
    assert _run(job, alpha, ["claude", "--version"]) == runner.Done(0, (f"{CLAUDE_RELEASE} (Claude Code)",), "")
    _knob(_claude(alpha), f"fake-{OLD_RELEASE}")
    assert _run(job, alpha, ["claude", "--version"]) == runner.Done(0, (f"{OLD_RELEASE} (Claude Code)",), "")
    assert _log(_claude(alpha)) == ["--version", "--version"]


def test_claude_s_other_calls_are_today_s_fake_s(job, alpha):
    signed_out = _run(job, alpha, ["claude", "auth", "status"])
    assert signed_out.status == 1 and '"loggedIn": false' in signed_out.lines[0], signed_out
    assert _whole(job, alpha, LOGIN, f"{CODE}#state\n".encode())[0] == 0
    signed_in = _run(job, alpha, ["claude", "auth", "status"])
    assert signed_in.status == 0 and '"loggedIn": true' in signed_in.lines[0], signed_in
    assert _run(job, alpha, ["claude", "auth", "logout"]).status == 0
    assert not (alpha.home / ".claude" / ".credentials.json").exists()
    assert _log(_claude(alpha)) == ["auth status", "auth login", "accepted", "auth status", "auth logout"]


# ----------------------------------------------------------------------------------------------------- gh ----


def _device_flow_said(page: str = DEVICE_PAGE) -> list[str]:
    return [*CLIPBOARD, FIRST_COPY.format(code=DEVICE_CODE), OPEN_PAGE.format(page=page)]


def _approved(login: str = "molecule") -> list[str]:
    return [*(line.format(protocol="https") for line in APPROVED), LOGGED_IN.format(login=login)]


def test_gh_prints_every_device_flow_line_on_standard_error_and_never_reads_its_input(job, alpha):
    _knob(_gh(alpha), "fake-approve-after", "0.5")

    async def go():
        held = await _hold(job, alpha, DEVICE_FLOW)
        try:
            await held.close()
            return await _result(held)
        finally:
            await held.end()

    result = asyncio.run(go())
    assert result == runner.Done(0, (), "\n".join([*_device_flow_said(), *_approved()])), result
    assert (_gh(alpha) / "fake-token").read_text() == DEVICE_TOKEN + "\n"
    assert _log(_gh(alpha)) == [" ".join(DEVICE_FLOW[1:])]


def test_gh_s_device_flow_begins_with_an_empty_line(job, alpha):
    """Seen on its standard error put on its output: B3's runner gives what a child said stripped."""
    _knob(_gh(alpha), "fake-approve-after", "0")
    status, shown, said = _whole(job, alpha, ["sh", "-c", f"{' '.join(DEVICE_FLOW)} 2>&1"])
    assert (status, said) == (0, "") and shown.startswith(f"\n{CLIPBOARD[0]}\n"), (status, shown, said)


def test_gh_does_not_end_with_its_channel(job, alpha):
    _knob(_gh(alpha), "fake-approve-after", "600")

    async def go():
        held = await _hold(job, alpha, DEVICE_FLOW)
        try:
            await held.close()
            await _until(lambda: _log(_gh(alpha)) != [], "started")
            running = await _still_running(held)
        finally:
            await held.end()
        return running

    assert asyncio.run(go()) is True
    assert _log(_gh(alpha))[0] == " ".join(DEVICE_FLOW[1:])
    assert not (_gh(alpha) / "fake-token").exists()


@pytest.mark.parametrize(
    ("knobs", "status", "said"),
    [
        ({"fake-no-code": ""}, 1, aw_signins.NO_CODE.strip().split("\n")),
        ({"fake-no-code": "HTTP 503\n"}, 1, ["HTTP 503"]),
        ({"fake-quit": ""}, 1, _device_flow_said()),
        ({"fake-expire": "0"}, 1, [*_device_flow_said(), EXPIRED]),
        ({"fake-page": "https://example.com/elsewhere\n", "fake-approve-after": "0"}, 0, None),
        ({"fake-said": "✓ Logged in as someone else\n", "fake-approve-after": "0"}, 0, None),
        ({"fake-login": "octo", "fake-approve-after": "0"}, 0, [*_device_flow_said(), *_approved("octo")]),
    ],
    ids=["no-code", "no-code-said", "quit", "expire", "page", "said", "login"],
)
def test_gh_s_device_flow_takes_today_s_fake_s_state_files(job, alpha, knobs, status, said):
    for name, text in knobs.items():
        _knob(_gh(alpha), name, text)
    if "fake-page" in knobs:
        said = [*_device_flow_said("https://example.com/elsewhere"), *_approved()]
    if "fake-said" in knobs:
        said = [*_device_flow_said(), *_approved()[:-1], "✓ Logged in as someone else"]
    result = _run(job, alpha, DEVICE_FLOW)
    assert result == runner.Done(status, (), "\n".join(said)), result


def test_gh_s_logout_of_a_device_flow_login_prints_the_revoke_and_records_it(job, alpha):
    folder = _gh(alpha)
    _knob(folder, "fake-token", DEVICE_TOKEN + "\n")
    expected = "\n".join([REVOKED.format(login="molecule"), LOGGED_OUT.format(login="molecule")])
    assert _run(job, alpha, LOGOUT) == runner.Done(0, (), expected)
    assert _log(folder) == [" ".join(LOGOUT[1:]), "revoked github.com molecule"]
    assert not (folder / "fake-token").exists()
    # Signed out already: gh's words, exit 1.
    assert _run(job, alpha, LOGOUT) == runner.Done(1, (), NOT_LOGGED_IN)
    assert _log(folder)[-1] == " ".join(LOGOUT[1:])


def test_gh_s_logout_revokes_only_a_stored_token_with_the_gho_prefix_and_refuses_another_account(job, alpha):
    folder = _gh(alpha)
    _knob(folder, "fake-token", "ghp_given0000000000\n")
    _knob(folder, "fake-source", "GH_TOKEN")
    octo = runner.Done(1, (), NOT_THAT_ACCOUNT.format(login="octo"))
    assert _run(job, alpha, [*LOGOUT, "--user", "octo"]) == octo
    assert (folder / "fake-token").exists() and (folder / "fake-source").exists()
    molecule = runner.Done(0, (), LOGGED_OUT.format(login="molecule"))
    assert _run(job, alpha, [*LOGOUT, "--user", "molecule"]) == molecule
    assert not (folder / "fake-token").exists() and not (folder / "fake-source").exists()
    assert not any(line.startswith("revoked") for line in _log(folder))
    _knob(folder, "fake-token", DEVICE_TOKEN + "\n")
    _knob(folder, "fake-two-accounts")
    assert _run(job, alpha, LOGOUT) == runner.Done(1, (), TWO_ACCOUNTS)
    assert (folder / "fake-token").exists()


def test_gh_s_other_calls_are_today_s_fake_s_its_own_path_kept(job, alpha):
    folder = _gh(alpha)
    assert _run(job, alpha, ["gh", "auth", "status", "--hostname", "github.com", "--json", "hosts"]).lines == (
        '{"hosts":{}}',
    )
    given = ["gh", "auth", "login", "--hostname", "github.com", "--git-protocol", "https", "--with-token"]
    assert _run(job, alpha, [*given, "--insecure-storage"], b"ghp_given0000000000\n").status == 0
    assert (folder / "fake-token").read_text() == "ghp_given0000000000\n"
    assert _run(job, alpha, ["gh", "auth", "setup-git", "--hostname", "github.com"]).status == 0
    helpers = (alpha.home / ".gitconfig").read_text()
    assert f"!{alpha.bin / 'gh'} auth git-credential" in helpers, helpers


def test_today_s_fake_prints_its_page_on_a_line_of_its_own_so_the_keeper_names_it(tmp_path: Path) -> None:
    """Card L92 (X5's 9, its last point): tests/molecule/fake_claude.sh, a machine's claude in X5's trial, prints the
    paste's page on a line of its own after VISIT's words, as Claude Code 2.1.333 does (X26, _shown's form), so the
    keeper's reading of claude's lines (claude.pages, of keeper._lines) gives the page the client's prompt names: X5's
    named none, its fake printing the page on VISIT's line."""
    import subprocess

    from claude_vm.guest.signin import keeper

    fake = REPO / "tests" / "molecule" / "fake_claude.sh"
    environ = {"HOME": str(tmp_path), "PATH": os.environ.get("PATH", "/usr/bin:/bin"), "GIT_CONFIG_NOSYSTEM": "1"}
    argv = ["sh", str(fake), "auth", "login"]
    done = subprocess.run(argv, input="", capture_output=True, text=True, env=environ, timeout=60, check=False)
    head = done.stdout.partition(PROMPT)[0].split("\n")
    page = claude.pages(keeper._lines({"lines": done.stdout.splitlines()})).page
    assert head[:2] == [OPENING, VISIT] and page == head[2], done.stdout
    assert re.match(claude.PAGE_PATTERN, page) and claude.URL.match(page), page
