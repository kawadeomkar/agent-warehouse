"""Claude Code's sign-in on one machine (§16.10): `claude auth login` held as the run's ssh
child, as the machine's user, inside the wrapper that ends it with its channel; its pages read from what it prints, the
pasted code written to its standard input, its outcome its exit status and the probe's read of its login; and attend,
the person's part at this computer: the browser back over forward.py's forward, the paste, or the skip. Nothing is
written on the machine for a sign-in, and no pid is kept."""

from __future__ import annotations

import dataclasses
import re
import urllib.parse
import uuid
from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from claude_vm import text
from claude_vm.guest import bundle, states
from claude_vm.guest.layer2 import remote_control
from claude_vm.guest.layer2.step import Context, Failed
from claude_vm.guest.signin import forward, open_page, opener, pasted, wrapped
from claude_vm.schema import printer
from claude_vm.schema.words import Line
from claude_vm.secret import Secret, struck_all
from claude_vm.ssh import runner

if TYPE_CHECKING:
    import asyncio

    from claude_vm.runs.attached import Context as Run

# §16.10
ROWS = ("claude_code_login_args", "claude_code_login_timeout", "claude_code_login_approval_timeout")
RUN_SET = {"vm_name": None, "host_flag": ""}
PAGE_WRITER_PATH = "/usr/local/bin/aw-signin-page"
PAGE_WRITER = '#!/bin/sh\nprintf \'\\n%s\\n\' "$1" > "/proc/$PPID/fd/1"\n'
FIND = ("bash", "-lc", "command -v claude")
LOGIN = ("auth", "login")
PAGE_PATTERN = r"^https://(claude[.]com/cai|claude[.]ai)/oauth/authorize[?]"
URL = re.compile(r"https://[!-~]+\Z")
FOUND = re.compile(r"/[^\x00-\x1f\x7f]*\Z")
WORD = re.compile(r"[!-~]+\Z")
CALLBACK = re.compile(r"http://localhost:([1-9][0-9]{0,4})/callback\Z")
STATES = ("starting", "waiting", "signed_in", "cancelled", "failed")
SIGNED_IN, ENDED, TIMED_OUT = 0, 143, 124
QUICK = runner.Limits(seconds=30.0, silent=None)
MOST = 64 * 1024
PAGE_SECONDS = 30.0
FULL_SECONDS = 5.0
ATTEMPT_SECONDS = 1800.0
ASKED_SECONDS = 1.0
END_SECONDS = 5.0
SLICE = 0.5
GONE = "claude ended the sign-in before a code was given"
NOT_STARTED = "claude did not start the sign-in"
NOT_OFFERED = "a page claude printed is not Claude's sign-in page, and is not offered"
CODE = "Code:"
MATTER = "claude"
OPENS = " (the page opens in your browser, if this machine allows it)"
COMES_BACK = (
    "{name}: sign Claude Code in at {page}{opens}. Authorise there, and this run carries on by itself once your browser"
    " comes back, waiting up to {wait}; Ctrl-C ends the whole run."
)
WAITS = "Claude Code's sign-in waits for your browser to come back"
PASTE = (
    "{name}: sign Claude Code in at {page}{opens}. Authorise there, then paste the code the page shows at the prompt"
    " below. Enter alone skips this machine."
)
FELL_BACK = "{name}: the browser cannot come back here by itself, since {why}, so the code is pasted instead."
NOT_UP = "the forward of its port from this computer failed: {said}"
NOT_KEPT = "the forward of its port from this computer ended: {said}"
AGAIN = "{name}: claude asks for the whole code again: {said}"
NO_PASTE = "claude gave no page to paste a code from"
SKIPPED = (
    "{name}: no code was entered (Enter, or no terminal to ask at), so Claude Code is left signed out there. {login}"
    " signs it in later."
)
SIGNED = "{name}: Claude Code is signed in."
LATER = "{said} {login} signs it in later."


@dataclasses.dataclass(frozen=True)
class Signin:
    """One sign-in, never its code: its ID, the machine's identity and name, its state (one of STATES), the paste's
    page, the full page and its callback's port (each "" or None where claude gave none of Claude's), whether the whole
    code is asked again, and why it failed, plain and on one line."""

    id: str
    identity: str
    machine: str
    state: str
    page: str = ""
    full_page: str = ""
    port: int | None = None
    again: bool = False
    said: str = ""


@dataclasses.dataclass(frozen=True)
class Pages:
    """What claude printed of its pages: the paste's, the full one and its port, each held to PAGE_PATTERN, and every
    page refused."""

    page: str = ""
    full_page: str = ""
    port: int | None = None
    refused: tuple[str, ...] = ()


@dataclasses.dataclass(frozen=True)
class Bounds:
    """The rows' values: words after `claude auth login`, the seconds claude has to answer a code, and the seconds the
    browser has to come back."""

    words: tuple[str, ...]
    answer: int
    approval: int

    @property
    def deadline(self) -> float:
        """The held child's longest life, at both of its ends: the page, the person's time, then the browser's return
        or two answers."""
        return PAGE_SECONDS + FULL_SECONDS + max(ATTEMPT_SECONDS, self.approval) + 2 * self.answer


def bounds(settings: Mapping[str, object]) -> Bounds:
    """The rows of settings as a Bounds; Failed where one is not of its type."""
    words = settings.get(ROWS[0])
    if not isinstance(words, (list, tuple)) or not all(isinstance(word, str) and WORD.match(word) for word in words):
        raise Failed("claude_code_login_args is a list of words for claude auth login, such as --sso, with no space")
    return Bounds(tuple(str(word) for word in words), _seconds(settings, ROWS[1]), _seconds(settings, ROWS[2]))


def _seconds(settings: Mapping[str, object], name: str) -> int:
    seconds = settings.get(name)
    if isinstance(seconds, bool) or not isinstance(seconds, int) or seconds < 1:
        raise Failed(f"{name} is a whole number of seconds, 1 or more")
    return seconds


def command(claude: str, words: Sequence[str] = ()) -> list[str]:
    """`claude auth login` and words on a machine, claude its absolute path there: BROWSER the page writer, the rest
    under the sign-ins' wrapper."""
    if not isinstance(claude, str) or not FOUND.match(claude):
        raise runner.Refused("claude is the absolute path a machine's shell found it at")
    return ["env", f"BROWSER={PAGE_WRITER_PATH}", *wrapped("aw-claude-signin", [claude, *LOGIN, *words])]


def _port(full: str) -> int | None:
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(full).query)
    given = query.get("redirect_uri", [])
    found = CALLBACK.match(given[0]) if len(given) == 1 else None
    return int(found.group(1)) if found and int(found.group(1)) <= 65535 else None


def pages(lines: Sequence[str]) -> Pages:
    """The pages of lines, what claude printed: a page with a redirect_uri is the full one, the port its callback's;
    the first without one is the paste's. A page not held to PAGE_PATTERN, or a full one with no port, is refused."""
    page, full, port = "", "", None
    refused: list[str] = []
    for line in lines:
        found = line.strip()
        if not URL.match(found):
            continue
        if "redirect_uri" in urllib.parse.parse_qs(urllib.parse.urlsplit(found).query):
            held = _port(found) if re.match(PAGE_PATTERN, found) else None
            if held is None or full:
                refused.append(found)
            else:
                full, port = found, held
        elif page or not re.match(PAGE_PATTERN, found):
            refused.append(found)
        else:
            page = found
    return Pages(page, full, port, tuple(refused))


class Attempt:
    """One sign-in under way: its held child, what claude printed and said, and every Signin it went through (`seen`,
    the last its `signin`); `result` the child's end, once it has ended."""

    def __init__(self, ctx: Context, signin: Signin) -> None:
        self.ctx = ctx
        self.seen = [signin]
        self.held: runner.Held | None = None
        self.result: runner.Result | None = None
        self.bounds: Bounds | None = None
        self.said: list[str] = []
        self._codes: list[Secret] = []
        self._out = bytearray()
        self._again = False
        self._sent = False
        self._from = 0
        self._ending = False
        self._tasks: list[asyncio.Task[Any]] = []
        self._heard: asyncio.Event | None = None

    @property
    def signin(self) -> Signin:
        return self.seen[-1]

    def _to(
        self, state: str, *, said: str | None = None, again: bool | None = None, found: Pages | None = None
    ) -> Signin:
        now = self.signin
        shown = found or Pages(now.page, now.full_page, now.port)
        said = None if said is None else struck_all(said, self._codes)
        self.seen.append(
            dataclasses.replace(
                now,
                state=state,
                page=shown.page,
                full_page=shown.full_page,
                port=shown.port,
                again=now.again if again is None else again,
                said=now.said if said is None else said,
            )
        )
        return self.signin

    def lines(self) -> list[str]:
        """Each whole line claude printed so far, plain, every code sent struck."""
        whole = bytes(self._out).split(b"\n")[:-1]
        return [struck_all(text.plain_text(line.decode("utf-8", "replace")), self._codes) for line in whole]

    def ended(self) -> bool:
        assert self.held is not None
        return self.held.process.returncode is not None

    def _hold(self, held: runner.Held) -> None:
        import asyncio

        self.held = held
        heard = self._heard = asyncio.Event()
        self._tasks = [asyncio.ensure_future(self._read()), asyncio.ensure_future(self._errors())]
        self._tasks.append(asyncio.ensure_future(held.process.wait()))
        self._tasks[-1].add_done_callback(lambda _: heard.set())

    async def _read(self) -> None:
        assert self.held is not None and self._heard is not None
        while chunk := await self.held.read(runner.CHUNK):
            self._out += chunk[: max(MOST - len(self._out), 0)]
            self._heard.set()

    async def _errors(self) -> None:
        assert self.held is not None and self._heard is not None
        async for line in self.held.errors():
            self.said.append(struck_all(line, self._codes))
            self._heard.set()

    async def _until(self, done: Callable[[], object], seconds: float) -> bool:
        import asyncio

        assert self._heard is not None
        loop = asyncio.get_running_loop()
        ends = loop.time() + seconds
        while not done():
            left = ends - loop.time()
            if left <= 0 or self.ctx.cancelled.is_set():
                return False
            self._heard.clear()
            try:
                await asyncio.wait_for(self._heard.wait(), min(left, SLICE))
            except TimeoutError:
                pass
        return True

    def _why(self) -> str:
        said = " ".join(line for line in self.said[self._from :] if line.strip())
        return text.one_line(said, 300) if said else ""

    async def _stop(self) -> None:
        assert self.held is not None
        self._ending = True
        await self.held.close()
        await self._until(self.ended, END_SECONDS)
        await self.held.end()

    async def _settled(self, why: str = "", quoting: str = "") -> Signin:
        """The child, ended, read to its end: the state its end says; failed with why where one is given, or with what
        claude said after quoting."""
        import asyncio

        assert self.held is not None
        await self.held.end()
        try:
            await asyncio.wait_for(asyncio.shield(self._tasks[0]), END_SECONDS)
        except TimeoutError:
            self._tasks[0].cancel()
        ended = await self.held.result()
        self.result = dataclasses.replace(ended, said=struck_all(ended.said, self._codes))
        await asyncio.gather(*self._tasks[1:], return_exceptions=True)
        machine, status = self.signin.machine, getattr(self.result, "status", None)
        if why:
            return self._to("failed", said=why, again=False)
        claude_said = self._why() or f"claude exited {status}"
        if quoting:
            return self._to("failed", said=f"{quoting}: {claude_said}", again=False)
        if self._ending or self.ctx.cancelled.is_set() or status == ENDED:
            return self._to("cancelled", again=False)
        if (isinstance(self.result, runner.TimedOut) or status == TIMED_OUT) and self.bounds is not None:
            longest = f"{self.bounds.deadline:g} seconds"
            return self._to("failed", said=f"{machine}: the Claude sign-in ended at its longest, {longest}")
        if isinstance(self.result, runner.Unreachable):
            lost = runner_why(self.result)
            return self._to("failed", said=f"{machine}: the connection was lost during the Claude sign-in: {lost}")
        if not self._sent:
            return self._to("failed", said=f"{machine}: {GONE}: {claude_said}")
        if status != SIGNED_IN:
            return self._to("failed", said=f"{machine}: the Claude sign-in did not complete: {claude_said}")
        if not await stored(self.ctx):
            return self._to("failed", said=f"{machine}: claude said it signed in, but no login is stored there")
        return self._to("signed_in", again=False)


def runner_why(result: runner.Result) -> str:
    """What a child's end that was no answer of claude's said, plain and on one line."""
    said = getattr(result, "said", "") or getattr(result, "why", "")
    return text.one_line(said, 300) if said else type(result).__name__


async def stored(ctx: Context, python: str = bundle.PYTHON) -> bool:
    """Whether ctx's machine holds a login of Claude Code's, as the probe reads one (with python): its credentials
    file, the steps' account's, read as root where the run logs in as another."""
    asked = {"user": ctx.account, "claude": {"unit": remote_control.unit(ctx.settings)}}
    other = ctx.account != ctx.target.account
    found = await states.document(
        ctx.job, ctx.target, asked, env=ctx.env, limits=QUICK, python=python, become_exe=ctx.become_exe, root=other
    )
    user = found.get("user")
    part = user.get("claude") if isinstance(user, dict) else None
    return isinstance(part, dict) and part.get("login") is True


async def find(ctx: Context) -> tuple[str, str]:
    """Where the machine's shell finds claude, and why not where it does not."""
    result = await ctx.run(list(FIND), limits=QUICK)
    if isinstance(result, runner.Done) and result.status == 0 and result.lines:
        found = result.lines[-1].strip()
        if FOUND.match(found):
            return found, ""
    if isinstance(result, runner.Done) and result.status in (0, 1):
        return "", f"{ctx.machine}: Claude Code is not on {ctx.account}'s PATH, so there is nothing to sign in"
    return "", f"{ctx.machine} was not reached to find Claude Code: {runner_why(result)}"


async def start(ctx: Context) -> Attempt:
    """`claude auth login` started on ctx's machine and held, its pages read: an Attempt `waiting` with the paste's
    page, and the full page and its port where claude gave them; `failed` with why, or `cancelled` where the run
    stops, its child ended."""
    attempt = Attempt(ctx, Signin(uuid.uuid4().hex, str(ctx.target.identity), ctx.machine, "starting"))
    try:
        bound = attempt.bounds = bounds(ctx.settings)
    except Failed as failed:
        attempt._to("failed", said=f"{ctx.machine}: {failed}")
        return attempt
    claude, why = await find(ctx)
    if not claude or ctx.cancelled.is_set():
        attempt._to("failed" if why else "cancelled", said=why)
        return attempt
    words = command(claude, bound.words)
    attempt._hold(await runner.hold(ctx.job, ctx.target, words, dict(ctx.env), deadline=bound.deadline))

    def shown() -> bool:
        found = pages(attempt.lines())
        return attempt.ended() or bool(found.page or found.full_page)

    if not await attempt._until(shown, PAGE_SECONDS):
        if ctx.cancelled.is_set():
            await end(attempt)
            return attempt
        await attempt._stop()
        await attempt._settled(f"{ctx.machine}: claude gave no sign-in page within {PAGE_SECONDS:g} seconds")
        return attempt
    await attempt._until(lambda: attempt.ended() or pages(attempt.lines()).full_page, FULL_SECONDS)
    found = pages(attempt.lines())
    if ctx.cancelled.is_set():
        await end(attempt)
        return attempt
    if attempt.ended():
        await attempt._settled(quoting=f"{ctx.machine}: {GONE if found.page else NOT_STARTED}")
        return attempt
    if not (found.page or found.full_page):
        await attempt._stop()
        await attempt._settled(f"{ctx.machine}: claude gave no sign-in page of Claude's")
        return attempt
    refused = f"{ctx.machine}: {NOT_OFFERED}" if found.refused else ""
    attempt._to("waiting", found=found, said=refused)
    return attempt


async def complete(attempt: Attempt, code: Secret) -> Signin:
    """code, the pasted code, written as one line to the child's standard input, and its answer read: `signed_in`;
    `waiting` with again, the whole code asked once more; or `failed` or `cancelled`, the child ended. An attempt not
    `waiting` is returned as it is, nothing sent. code goes on the run's redaction list first, and is struck from all
    claude says."""
    if not isinstance(code, Secret):
        raise runner.Refused("a sign-in's code is a Secret")
    if attempt.signin.state != "waiting" or attempt.held is None or attempt.bounds is None:
        return attempt.signin
    attempt.ctx.job.redact(code)
    attempt._codes.append(code)
    if attempt.ended():
        return await attempt._settled()
    answer = attempt.bounds.answer
    before = attempt._from = len(attempt.said)
    try:
        await attempt.held.send(code)
    except runner.Ended:
        return await attempt._settled()
    attempt._sent = True
    if not await attempt._until(lambda: attempt.ended() or len(attempt.said) > before, answer):
        if attempt.ctx.cancelled.is_set():
            return await end(attempt)
        await attempt._stop()
        unanswered = f"claude did not answer the code within {answer} seconds"
        return await attempt._settled(f"{attempt.signin.machine}: {unanswered}")
    if not attempt.ended() and not await attempt._until(attempt.ended, ASKED_SECONDS):
        if attempt.ctx.cancelled.is_set():
            return await end(attempt)
        if attempt._again:
            await attempt._stop()
            machine = attempt.signin.machine
            return await attempt._settled(f"{machine}: the code was not whole twice: {attempt._why()}")
        attempt._again = True
        return attempt._to("waiting", again=True, said=text.one_line(attempt.said[-1], 300))
    return await attempt._settled()


async def outcome(attempt: Attempt, *, unless: Callable[[], object] | None = None) -> Signin:
    """The attempt once its child has ended by itself, the browser's return taken by claude's own callback, within
    claude_code_login_approval_timeout, or the run stopping: `signed_in`, `failed` or `cancelled`; past it, `failed`.
    Where unless holds first, the wait is given up and the attempt left `waiting`."""
    if attempt.signin.state != "waiting" or attempt.held is None or attempt.bounds is None:
        return attempt.signin
    approval = attempt.bounds.approval
    given_up = unless or (lambda: False)
    if not await attempt._until(lambda: attempt.ended() or given_up(), approval):
        if attempt.ctx.cancelled.is_set():
            return await end(attempt)
        await attempt._stop()
        machine = attempt.signin.machine
        gone = f"the browser did not come back within {approval} seconds, so Claude Code is left signed out there"
        return await attempt._settled(f"{machine}: {gone}")
    if not attempt.ended():
        return attempt.signin
    attempt._sent = True
    return await attempt._settled()


async def end(attempt: Attempt) -> Signin:
    """The child's standard input closed and its ssh ended (B3's end), which the wrapper turns into claude's end on the
    machine: `cancelled`. An attempt already over is returned as it is."""
    if attempt.signin.state not in ("starting", "waiting") or attempt.held is None:
        return attempt.signin
    await attempt._stop()
    return await attempt._settled()


def _named(ctx: Context) -> tuple[str, Line]:
    """The machine's name and the line that signs it in later, from the run's vm_name and host_flag."""
    name, host = ctx.settings.get("vm_name"), ctx.settings.get("host_flag", RUN_SET["host_flag"])
    if not isinstance(name, str) or not name or text.plain_text(name) != name or name.splitlines() != [name]:
        raise Failed("vm_name is the machine's name, one line of plain text")
    if not isinstance(host, str):
        raise Failed("host_flag is the host's flag of a line, a str")
    return name, Line("login", {"names": [name], "only": MATTER}, host_flag=host)


def _say(ctx: Context, said: str, login: Line | None) -> None:
    """said reported of ctx's machine, and NEXT STEPS's line for Claude: login's while it is left signed out, none once
    login is None."""
    # §16.10
    from claude_vm.engine import report

    left = ""
    if login is not None:
        left = printer.line(login.verb, dict(login.values), refused=False, host_flag=login.host_flag)
    report.say(ctx.job, ctx.machine, MATTER, said, left)


def _sentence(said: str) -> str:
    return said if said.endswith((".", "!", "?")) else said + "."


def _ended(attempt: Attempt, name: str, login: Line) -> Signin:
    """The attempt's end said: signed in, NEXT STEPS's line taken back; failed, why and the line kept; a run that stops
    says nothing here."""
    found = attempt.signin
    if found.state == "signed_in":
        _say(attempt.ctx, SIGNED.format(name=name), None)
    elif found.state == "failed":
        _say(attempt.ctx, printer.said(LATER, {"said": _sentence(found.said), "login": login}), login)
    return found


async def _skipped(attempt: Attempt, name: str, login: Line) -> Signin:
    found = await end(attempt)
    _say(attempt.ctx, printer.said(SKIPPED, {"name": name, "login": login}), login)
    return found


def _wait_said(seconds: int) -> str:
    return f"{seconds // 60} minutes" if seconds >= 120 else f"{seconds} seconds"


def _at_the_desk(ctx: Context, opens: bool) -> bool:
    """Whether a page may open on this computer: login_desktop on (opens), and the run not itself over SSH, where the
    browser would be another computer's."""
    return opens and not ctx.env.get("SSH_CONNECTION")


def _comes_back(ctx: Context, signin: Signin) -> bool:
    """Whether the browser, with a page allowed to open here, may come back by itself: a full page of Claude's with a
    port a forward takes, and a browser here to open it."""
    port = signin.port
    reachable = signin.full_page and port is not None and forward.LOWEST <= port <= 65535
    return bool(reachable and opener(signin.full_page, ctx.env))


async def _over_forward(attempt: Attempt, name: str, login: Line) -> str:
    """The browser brought back over the forward, the attempt's end said; why not, where it was not and the attempt
    still waits for a paste."""
    ctx, signin, bound = attempt.ctx, attempt.signin, attempt.bounds
    assert bound is not None and signin.port is not None
    held, failed = await forward.hold(ctx, signin.port, forward.SETTLE + bound.approval + END_SECONDS)
    if held is None:
        if failed is None:
            await end(attempt)
            return ""
        return NOT_UP.format(said=runner_why(failed))
    try:
        page = text.plain_text(signin.full_page)
        _say(ctx, COMES_BACK.format(name=name, page=page, opens=OPENS, wait=_wait_said(bound.approval)), login)
        ctx.emit("waiting", WAITS, page=page)
        try:
            open_page(ctx.job, signin.full_page, ctx.env)
            await outcome(attempt, unless=lambda: forward.ended(held))
        finally:
            ctx.emit("waiting", "")
    finally:
        ended = await forward.close(held)
    if attempt.signin.state == "waiting":
        return NOT_KEPT.format(said=runner_why(ended))
    _ended(attempt, name, login)
    return ""


async def _pasted(attempt: Attempt, run: Run, name: str, login: Line, *, opens: bool) -> Signin:
    """The code read hidden at run's terminal and given to complete, the whole code asked once more where claude asks;
    Enter alone, a blank code or no terminal is the skip."""
    import asyncio

    from claude_vm.runs import ask

    ctx, page = attempt.ctx, attempt.signin.page
    if not page:
        await attempt._stop()
        await attempt._settled(f"{ctx.machine}: {NO_PASTE}")
        return _ended(attempt, name, login)
    if ask.terminal() is not None:
        _say(ctx, PASTE.format(name=name, page=text.plain_text(page), opens=OPENS if opens else ""), login)
        if opens:
            open_page(ctx.job, page, ctx.env)
    while attempt.signin.state == "waiting":
        nothing = Secret("")
        try:
            given = await ask.ask(run, CODE, nothing, hidden=True, machine=ctx.machine)
        except asyncio.CancelledError:
            await end(attempt)
            raise
        code = None if given is nothing or not isinstance(given, Secret) else pasted(given)
        if code is None:
            return await _skipped(attempt, name, login)
        found = await complete(attempt, code)
        if found.state == "waiting" and found.again:
            _say(ctx, AGAIN.format(name=name, said=found.said), login)
        elif found.state == "waiting":
            await end(attempt)
    return _ended(attempt, name, login)


async def attend(attempt: Attempt, run: Run, *, attended: bool = False) -> Signin:
    """The waiting attempt signed in at this computer (§16.10): the browser back over forward.py's forward where it can
    come, else the code read hidden at run's terminal; Enter alone, a blank code, or no terminal and not attended (the
    agents' server's word that someone is at the screen), the skip. Each end said, NEXT STEPS's line kept while Claude
    is left signed out; the attempt's last Signin."""
    from claude_vm.runs import ask

    ctx = attempt.ctx
    if attempt.signin.state != "waiting" or attempt.held is None or attempt.bounds is None:
        return attempt.signin
    try:
        name, login = _named(ctx)
        opens = forward.opens(ctx.settings)
    except Failed as failed:
        await attempt._stop()
        return await attempt._settled(f"{ctx.machine}: {failed}")
    here = ask.terminal() is not None
    if not here and not attended:
        return await _skipped(attempt, name, login)
    desk = _at_the_desk(ctx, opens)
    if desk and _comes_back(ctx, attempt.signin):
        why = await _over_forward(attempt, name, login)
        if attempt.signin.state != "waiting":
            return attempt.signin
        _say(ctx, FELL_BACK.format(name=name, why=why), login)
    return await _pasted(attempt, run, name, login, opens=desk and here)
