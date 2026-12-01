"""GitHub's device flow on one machine, today's roles/github_projects/tasks/device_flow.yml (docs/architecture/
engine.md §16.10): gh auth login --web held as an ssh child under X26's wrapper, its one-time code read from its output
on either stream and shown on this run's terminal alone, GitHub's own page opened here under login_desktop, the wait
for gh to end, gh's state read again, and the login recorded as this product's by its own marker."""

from __future__ import annotations

import dataclasses
import re
import shutil
import sys
from collections.abc import AsyncIterator, Callable
from typing import TYPE_CHECKING

from claude_vm import text
from claude_vm.fleet import registry
from claude_vm.guest import states
from claude_vm.guest.layer2 import claude_settings, github
from claude_vm.guest.layer2.step import Context, Failed
from claude_vm.guest.signin import open_page, wrapped
from claude_vm.runs import children
from claude_vm.secret import Secret
from claude_vm.ssh import runner

if TYPE_CHECKING:
    import asyncio

# §16.10
ROWS = ("github_projects_clone_protocol", "login_desktop")
PROTOCOLS = registry.row("github_projects_clone_protocol").choices
PAGE = "https://github.com/login/device"
CODE = re.compile(r"(?<![A-Za-z0-9-])[A-Z0-9]{4}-[A-Z0-9]{4}(?![A-Za-z0-9-])")
PAGES = re.compile(r"https?://[^ \t\n]+")
WITHHELD = "<a page that is not GitHub's own>"
START = 30.0
PAGE_SECONDS = 1.0
WAIT = 930.0
TIMED_OUT = 124
POLL = 0.2
HELD = runner.Limits(seconds=WAIT, silent=None)
CLIPBOARDS = (("pbcopy",), ("wl-copy",), ("xclip", "-selection", "clipboard"))
CLIPBOARD_SECONDS = 5.0
DEVICE_MARKER = states.GITHUB_DEVICE_MARKER.removeprefix("~/")
MARKER_MODE = "0600"
STATES = ("signed_in", "cancelled")


@dataclasses.dataclass(frozen=True)
class Signin:
    """One device flow of a machine (its identity): its state, one of STATES, GitHub's own page, the one-time code gh
    gave (a Secret: on the run's redaction list, shown and never logged), and the account it signed in, once it has."""

    machine: str
    state: str
    page: str = PAGE
    code: Secret | None = dataclasses.field(default=None, repr=False)
    account: str = ""


def _held(ctx: Context) -> tuple[str, bool]:
    protocol, opens = ctx.settings.get("github_projects_clone_protocol"), ctx.settings.get("login_desktop")
    if protocol not in PROTOCOLS:
        raise Failed(f"github_projects_clone_protocol is one of {', '.join(PROTOCOLS)}")
    if not isinstance(opens, bool):
        raise Failed("login_desktop is true or false")
    return str(protocol), opens


def due(found: github.Found, want: github.Wanted) -> bool:
    """Whether the device flow is what signs gh in, today's github_projects_login_due: the run manages gh, the method
    takes the web (web, or auto with no token), gh reports its state, and holds no login but one GitHub refused."""
    web = want.method == "web" or (want.method == "auto" and want.token is None)
    return want.auth and found.gh and found.status == 0 and web and (not found.held or found.refused)


def command(want: github.Wanted, protocol: str) -> list[str]:
    """gh's device flow as today's github_projects_login_args runs it, the scopes set joined as gh takes them."""
    words = ["gh", "auth", "login", "--hostname", github.HOST, "--git-protocol", protocol, "--web", "--skip-ssh-key"]
    return words + (["--scopes", ",".join(want.scopes)] if want.scopes else [])


def withheld(line: str) -> str:
    """line with every page in it that is not GitHub's own device page put as WITHHELD, whole."""
    return PAGES.sub(lambda found: found.group(0) if found.group(0) == PAGE else WITHHELD, line)


def _stop(said: str) -> str:
    return said if said.endswith((".", "!", "?")) else said + "."


def shown(want: github.Wanted, code: str, *, opens: bool, foreign: bool) -> str:
    """The one line that shows the code and the page, today's "Say the code and the page"."""
    how = " (the page opens in your browser and the code is on your clipboard, if this machine allows it)"
    elsewhere = (
        " gh on the machine named another page, not GitHub's own, so it is neither shown nor opened here: authorise"
        " only if this machine is one you just created or know to be yours."
    )
    return (
        f"{want.name}: enter the code {code} at {PAGE} and authorise GitHub CLI there{how if opens else ''}."
        f"{elsewhere if foreign else ''} This run waits for that: the wait ends by itself when the code expires, after"
        " fifteen minutes, and Ctrl-C ends the whole run."
    )


def waits(want: github.Wanted) -> str:
    """What the run's waiting event says: the page, never the code."""
    return f"{want.name}: GitHub's device flow waits for the code this run's terminal shows to be entered at {PAGE}."


def _say(ctx: Context, said: str, left: str) -> None:
    # §16.10
    from claude_vm.engine import report

    report.say(ctx.job, ctx.machine, "github", said, left)


def _on_stderr(line: str) -> None:
    print(line, file=sys.stderr, flush=True)


async def _pump(lines: AsyncIterator[str], queue: asyncio.Queue[str | None]) -> None:
    try:
        async for line in lines:
            queue.put_nowait(line)
    finally:
        queue.put_nowait(None)


async def _copy(ctx: Context, code: Secret) -> None:
    import asyncio

    path = ctx.env.get("PATH")
    argv = next((list(each) for each in CLIPBOARDS if shutil.which(each[0], path=path)), None)
    if argv is None:
        return
    argv[0] = shutil.which(argv[0], path=path) or argv[0]
    devnull, pipe = asyncio.subprocess.DEVNULL, asyncio.subprocess.PIPE
    try:
        process = await children.start(
            ctx.job, argv, children.GROUP, dict(ctx.env), pipe, devnull, devnull, children.PROGRAM
        )
    except OSError:
        return
    try:
        await asyncio.wait_for(process.communicate(code.reveal().encode()), CLIPBOARD_SECONDS)
    except (TimeoutError, OSError):
        if process.returncode is None:
            process.kill()
            await process.wait()


class _Flow:
    """One held gh: its lines as they come, on both streams, kept struck of the code once it is read."""

    def __init__(self, held: runner.Held) -> None:
        import asyncio

        self.held = held
        self.queue: asyncio.Queue[str | None] = asyncio.Queue()
        self.output = asyncio.ensure_future(_pump(held.lines(), self.queue))
        self.errors = asyncio.ensure_future(_pump(held.errors(), self.queue))
        self.ended = 0
        self.code: Secret | None = None
        self.said: list[str] = []

    def _take(self, line: str | None) -> None:
        if line is None:
            self.ended += 1
            return
        if self.code is None and (found := CODE.search(line)):
            self.code = Secret(found.group(0))
        self.said.append(self.code.struck(line) if self.code is not None else line)

    async def _until(self, ctx: Context, done: Callable[[], bool], seconds: float) -> None:
        import asyncio

        loop = asyncio.get_running_loop()
        until = loop.time() + seconds
        while not done() and self.ended < 2 and not ctx.cancelled.is_set() and loop.time() < until:
            try:
                self._take(await asyncio.wait_for(self.queue.get(), min(POLL, max(until - loop.time(), 0.0))))
            except TimeoutError:
                continue

    async def code_read(self, ctx: Context) -> Secret | None:
        """The code, once a line holds it, and the page gh names after it, read for PAGE_SECONDS at most; None where
        both streams end first, START passes, or the run stops."""
        await self._until(ctx, lambda: self.code is not None, START)
        if self.code is not None:
            await self._until(ctx, lambda: any(PAGES.search(line) for line in self.said), PAGE_SECONDS)
        return self.code

    async def ended_by(self, ctx: Context) -> tuple[runner.Result, bool]:
        """How the child ended: by itself, at its deadline, or ended here once the run stops; and whether it was."""
        import asyncio

        stopped = False
        while not self.output.done():
            if ctx.cancelled.is_set() and not stopped:
                stopped = True
                await self.held.end()
            await asyncio.wait({self.output}, timeout=POLL)
        result = await self.held.result()
        await self.errors
        while not self.queue.empty():
            self._take(self.queue.get_nowait())
        return result, stopped

    async def close(self) -> None:
        for reader in (self.output, self.errors):
            reader.cancel()
        await self.held.end()


def _lines(flow: _Flow) -> list[str]:
    return [said for line in flow.said if (said := text.one_line(withheld(line), 300).strip())]


def _foreign(flow: _Flow) -> bool:
    return any(WITHHELD in withheld(line) for line in flow.said)


async def _started(ctx: Context, want: github.Wanted, protocol: str) -> _Flow:
    words = wrapped(ctx.command(command(want, protocol)))
    held = await runner.hold(ctx.job, ctx.target, words, dict(ctx.env), deadline=WAIT, limits=HELD)
    return _Flow(held)


def _unapproved(want: github.Wanted, flow: _Flow, result: runner.Result) -> str:
    if isinstance(result, runner.TimedOut) or (isinstance(result, runner.Done) and result.status == TIMED_OUT):
        why = "The code expired after fifteen minutes without an approval."
    elif lines := _lines(flow):
        why = _stop(lines[-1])
    else:
        why = "gh gave no reason."
    return f"{want.name}: the GitHub sign-in did not complete. {why} {want.login_command} gives a fresh code."


async def attend(ctx: Context, *, show: Callable[[str], None] | None = None) -> Signin | None:
    """One device flow on ctx's machine where due() holds, else its report alone and None: see the module's docstring.
    show takes the one line that holds the code (standard error by default). Signin's state is signed_in, or cancelled
    where the run stopped; Failed where the settings are not held, gh starts no flow or the code was not approved."""
    protocol, opens = _held(ctx)
    want = github.wanted(ctx)
    found = await github.read(ctx)
    if not due(found, want):
        _say(ctx, *github.reported(found, want, ""))
        return None
    if ctx.cancelled.is_set():
        return Signin(ctx.machine, "cancelled")
    flow = await _started(ctx, want, protocol)
    waiting, code, result, stopped = False, None, None, False
    try:
        code = await flow.code_read(ctx)
        if code is None:
            await flow.held.end()
            await flow.ended_by(ctx)
            if ctx.cancelled.is_set():
                return Signin(ctx.machine, "cancelled")
            why = "; ".join(_lines(flow)) or f"no output in {START:.0f} seconds"
            raise Failed(
                f"gh on {want.name} did not start the device flow: {_stop(why)} {want.login_command} tries again."
            )
        ctx.job.redact(code)
        (show or _on_stderr)(shown(want, code.reveal(), opens=opens, foreign=_foreign(flow)))
        ctx.emit("waiting", waits(want), page=PAGE)
        waiting = True
        if opens:
            open_page(ctx.job, PAGE, ctx.env)
            await _copy(ctx, code)
        result, stopped = await flow.ended_by(ctx)
    finally:
        await flow.close()
        if waiting:
            ctx.emit("waiting", "")
    if stopped:
        return Signin(ctx.machine, "cancelled", code=code)
    assert code is not None and result is not None
    found = await github.read(ctx)
    if not found.signed_in:
        raise Failed(code.struck(_unapproved(want, flow, result)))
    if github.DIGEST.fullmatch(found.stored):
        await claude_settings.write_file(ctx, DEVICE_MARKER, MARKER_MODE, f"{found.stored}\n")
    _say(ctx, *github.reported(found, want, "", login_done=True))
    return Signin(ctx.machine, "signed_in", code=code, account=found.account)
