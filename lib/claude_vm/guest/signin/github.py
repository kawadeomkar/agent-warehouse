"""GitHub's device flow on one machine (§16.10): the fleet's device-flow logins counted against GitHub's ten, an
eleventh asked about first, gh auth login --web held as an ssh child under X26's wrapper, its one-time code read from
either stream and shown only at an attached run's terminal (above its live region and on the region's line of the
wait), GitHub's own page opened and the code copied here under login_desktop, the wait for gh to end, gh's state read
again, and the login recorded as this product's by its own marker."""

from __future__ import annotations

import dataclasses
import posixpath
import re
import shutil
import sys
from collections.abc import AsyncIterator, Callable, Collection, Mapping
from typing import TYPE_CHECKING

from claude_vm import sessions, text
from claude_vm.fleet import registry
from claude_vm.guest import states
from claude_vm.guest.layer2 import github
from claude_vm.guest.layer2.step import Context, Failed
from claude_vm.guest.signin import open_page
from claude_vm.runs import children
from claude_vm.schema import printer
from claude_vm.schema.words import Line
from claude_vm.secret import Secret
from claude_vm.ssh import runner
from claude_vm.status.lines import APP_ACCOUNT

if TYPE_CHECKING:
    import asyncio

    from claude_vm.runs.attached import Context as Run
    from claude_vm.runs.job import Job

# §16.10
ROWS = ("github_projects_clone_protocol", "login_desktop", "vm_projects_dir", "editor_files_dir")
PROTOCOLS = registry.row("github_projects_clone_protocol").choices
PAGE = "https://github.com/login/device"
DOING = "enter {code} at github.com/login/device"
CODE = re.compile(r"(?<![A-Za-z0-9-])[A-Z0-9]{4}-[A-Z0-9]{4}(?![A-Za-z0-9-])")
PAGES = re.compile(r"https?://[^ \t\n]+")
WITHHELD = "<a page that is not GitHub's own>"
START = 30.0
PAGE_SECONDS = 1.0
WAIT = 930.0
TIMED_OUT = 124
POLL = 0.2
NAME = "aw-signin"
CLIPBOARDS = (("pbcopy",), ("wl-copy",), ("xclip", "-selection", "clipboard"))
CLIPBOARD_SECONDS = 5.0
DEVICE_MARKER = states.GITHUB_DEVICE_MARKER.removeprefix("~/")
FLOW_MARK = states.GITHUB_FLOW_MARK.removeprefix("~/")
ELSEWHERE = (
    " gh on the machine named another page, not GitHub's own, so it is neither shown nor opened here: authorise only if"
    " this machine is one you just created or know to be yours."
)
WHERE = {
    "terminal": "the code this run's terminal shows",
    "shown": "the code this run gave",
    "clipboard": "the code put on this computer's clipboard",
}
TEN = 10
COUNT_MARKER = "./" + states.GITHUB_MARKER.removeprefix("~/")
DOCUMENTED = (
    "GitHub documents, and no run here has observed, that it keeps ten such tokens for one user, one application and"
    " one set of scopes, revokes the oldest when an eleventh is made, and makes at most ten in an hour."
)
YES, NO = "y", "n"
UNCHECKED = "unchecked"
SIGNED_IN, OWN, TOO_OLD = "signed-in", "own", "too-old"
# §16.4
GO = "github-go"
COUNTING = "github-counting-"
FLOWING = "github-flow"
GO_MINUTES = 15
GOING = """cd || exit 2
now=$(date +%s)
going() {
  if [ -f "$1" ] && [ ! -L "$1" ] && t=$(date -r "$1" +%s 2>/dev/null) && [ $((now - t)) -lt "$2" ]; then
    printf '%s\\n' "$1"
  fi
}
while [ "$#" -ge 2 ]; do
  case $1 in
    *-) for f in "$1"*; do going "$f" "$2"; done ;;
    *) going "$1" "$2" ;;
  esac
  shift 2
done
"""
MARK = """set -eu
f="$HOME/$1"
if [ -L "$f" ] || { [ -e "$f" ] && [ ! -f "$f" ]; }; then echo refused; exit 0; fi
umask 077
mkdir -p -- "$(dirname -- "$f")"
tmp=$(mktemp "$f.XXXXXX")
trap 'rm -f -- "$tmp"' EXIT
printf '%s\\n' "$2" > "$tmp"
mv -f -- "$tmp" "$f"
trap - EXIT
echo marked
"""
UNMARK = 'f="$HOME/$1"; if [ -f "$f" ] && [ ! -L "$f" ] && [ "$(head -n 1 -- "$f")" = "$2" ]; then rm -f -- "$f"; fi'
UNMARKING = (
    "bash",
    "-c",
    'm=$1 i=$2; shift 2; exec "$@" < <(exec 2>/dev/null; cat; f="$HOME/$m";'
    ' [ -L "$f" ] || [ "$(head -n 1 -- "$f")" != "$i" ] || rm -f -- "$f"; kill -TERM 0)',
)
PENDING = "pending"
UNREACHED = "unreached"
TWO_WAYS = "{login} at a terminal, which asks first; or one token for every machine, {vault}, then {configure}"
WEB_WAYS = (
    "{login} at a terminal, which asks first; or one token for every machine, {vault}, {auto} (web never uses a stored"
    " token), then {configure}"
)


@dataclasses.dataclass(frozen=True)
class Signin:
    """One device flow of a machine (its identity): its state, signed_in or cancelled, GitHub's own page, the one-time
    code gh gave (a Secret: on the run's redaction list, never logged), and the account it signed in, once it has."""

    machine: str
    state: str
    page: str = PAGE
    code: Secret | None = dataclasses.field(default=None, repr=False)
    account: str = ""


@dataclasses.dataclass(frozen=True)
class Count:
    """The device-flow logins (gh's of kind oauth) this run read on the fleet's running machines, how many machines it
    read, the running ones it could not read, by name, each a login, how many it left out as stopped, of the unread
    those whose gh holds a login it could not check, by name, those with no Target, by name with why, the signed-out
    ones with a sign-in under way (attend's FLOW_MARK, or aw code's mark of its count, its go or its terminal's flow
    mark: GOING's), each a login, and why the fleet could not all be counted ("" if it could): it asks before a flow."""

    logins: int = 0
    read: int = 0
    unread: tuple[str, ...] = ()
    stopped: int = 0
    unchecked: tuple[str, ...] = ()
    unreached: tuple[tuple[str, str], ...] = ()
    pending: tuple[str, ...] = ()
    uncounted: str = ""

    @property
    def number(self) -> int:
        """The number a device flow started now makes of GitHub's ten."""
        return self.logins + len(self.unread) + len(self.pending) + 1


def go_file(settings: Mapping[str, object], home: str = ".") -> str:
    """The go aw code leaves for its window's Claude terminal (GO, in the helpers of code's own directory), from
    vm_projects_dir and editor_files_dir as sessions.py names the folders, under home (".": the machine's own)."""
    projects = sessions.projects_dir(settings.get("vm_projects_dir"), home)
    return f"{sessions.just_code_dir(projects, settings.get('editor_files_dir') or '')}/helpers/{GO}"


async def _going(job: Job, target: runner.Target, env: Mapping[str, str], go: str) -> str | None:
    helpers = posixpath.dirname(go)
    marks = ["./" + FLOW_MARK, str(int(WAIT))]
    for name, seconds in ((GO, GO_MINUTES * 60), (COUNTING, GO_MINUTES * 60), (FLOWING, int(WAIT))) if go else ():
        marks += [posixpath.join(helpers, name), str(seconds)]
    result = await runner.run(job, target, ["sh", "-c", GOING, "sh", *marks], None, github.QUICK, env)
    if isinstance(result, runner.Unreachable | runner.Silent | runner.TimedOut):
        return UNREACHED
    if not isinstance(result, runner.Done) or result.status not in (0, 1):
        return None
    return PENDING if any(line.strip() for line in result.lines) else "none"


async def held(job: Job, target: runner.Target, env: Mapping[str, str]) -> str | None:
    """gh's login on target as aw code's terminal reads it, the probe's document alone: SIGNED_IN where GitHub checked
    it, OWN where it is not the App's bot and GitHub refused it or did not answer, TOO_OLD where gh could not report its
    state, "none" where it holds none or the App's refused, None where gh is not there or could not be read."""
    asked = {"user": target.account, "github": {"marker": COUNT_MARKER}}
    found = await states.document(job, target, asked, env=env, limits=github.QUICK)
    user = found.get("user")
    part = user.get("github") if isinstance(user, dict) else None
    status = part.get("status") if isinstance(part, dict) else None
    if not isinstance(part, dict) or part.get("found") is not True or not isinstance(status, dict):
        return None
    if status.get("rc") != 0:
        return TOO_OLD
    active = github.active(tuple(str(status.get("stdout") or "").splitlines()))
    if active.get("state") == "success":
        return SIGNED_IN
    return "none" if not active or APP_ACCOUNT.fullmatch(str(active.get("login") or "")) else OWN


async def _kind(
    job: Job, target: runner.Target, env: Mapping[str, str], go: str = "", marks: bool = True
) -> str | None:
    # test: tests/unit/test_aw_signin_github_count.py::test_a_flow_that_ends_mid_count_is_counted_once_as_its_login
    going = await _going(job, target, env, go) if marks else "none"
    # test: tests/unit/test_aw_signin_github_count.py::test_a_machine_whose_marks_are_not_reached_is_unread_at_once
    if going == UNREACHED:
        return None
    asked = {"user": target.account, "github": {"marker": COUNT_MARKER}}
    found = await states.document(job, target, asked, env=env, limits=github.QUICK)
    user = found.get("user")
    part = user.get("github") if isinstance(user, dict) else None
    if not isinstance(part, dict) or "found" not in part:
        return None
    status = part.get("status")
    if part["found"] and not (isinstance(status, dict) and status.get("rc") == 0):
        return None
    if part.get("kind") or not isinstance(status, dict):
        return str(part.get("kind") or "none")
    active = github.active(tuple(str(status.get("stdout") or "").splitlines()))
    held = github.Found(True, state=str(active.get("state") or ""), error=str(active.get("error") or ""))
    if held.held and not held.signed_in and not held.refused:
        return UNCHECKED
    return going


async def count(
    job: Job,
    fleet: Mapping[str, runner.Target | str | None],
    *,
    env: Mapping[str, str],
    own: Collection[str] = (),
    go: str = "",
    uncounted: str = "",
) -> Count:
    """The device-flow logins on fleet but own's (each name's Target, why it has none, or None: stopped), gh's kind as
    the probe reads it (guest/states.py) on every machine at once, its token never leaving it; a running machine it
    could not read, or whose gh holds a login it could not check, unread; a signed-out one with a sign-in under way,
    pending: attend's FLOW_MARK or the terminal's mark of a flow under WAIT's seconds old by its own clock, or aw code's
    go or a run's mark of its count (COUNTING, its ID) under GO_MINUTES in go_file's folder; uncounted, the Count's."""
    import asyncio

    if not isinstance(fleet, Mapping) or not all(
        isinstance(name, str)
        and (each is None or isinstance(each, runner.Target) or (isinstance(each, str) and each.strip()))
        for name, each in fleet.items()
    ):
        raise runner.Refused(
            "the fleet counted is each machine's name and its Target, the reason a running machine has none, or None"
            " where it is stopped"
        )
    others = {name: each for name, each in fleet.items() if name not in own}
    reached = {name: each for name, each in others.items() if isinstance(each, runner.Target)}
    unreached = tuple(sorted((name, each) for name, each in others.items() if isinstance(each, str)))
    gathered = await asyncio.gather(*(_kind(job, each, env, go) for each in reached.values()))
    kinds = dict(zip(reached, gathered, strict=True))
    unread = tuple(sorted([*(name for name, kind in kinds.items() if kind in (None, UNCHECKED)), *dict(unreached)]))
    unchecked = tuple(sorted(name for name, kind in kinds.items() if kind == UNCHECKED))
    pending = tuple(sorted(name for name, kind in kinds.items() if kind == PENDING))
    oauth = sum(1 for kind in kinds.values() if kind == "oauth")
    running = len(reached) + len(unreached)
    stopped = len(others) - running
    return Count(oauth, running - len(unread), unread, stopped, unchecked, unreached, pending, uncounted)


def _many(number: int, what: str) -> str:
    return f"{number} {what}{'' if number == 1 else 's'}"


def counted(found: Count) -> str:
    """What every device-flow block says of the count: the sign-in's number of GitHub's ten, what the count read and
    left out (a reason several share said once, after their names), GitHub's documented rule, and at the tenth and past
    it what GitHub does next."""
    logins = _many(found.logins, "device-flow login") if found.logins else "no device-flow login"
    where = "with no other running machine of the fleet read"
    if found.read:
        where = f"on the {_many(found.read, 'other running machine')} of the fleet it could read"
    why = dict(found.unreached)
    plain = [name for name in found.unread if name not in found.unchecked and name not in why]
    left = [f"not {', '.join(plain)}, which it could not read"] if plain else []
    if found.unchecked:
        left.append(f"not {', '.join(found.unchecked)}, where gh holds a login it could not check with GitHub")
    if found.pending:
        left.append(f"not {', '.join(found.pending)}, where a GitHub sign-in may be under way")
    shared: dict[str, list[str]] = {}
    for name, reason in found.unreached:
        shared.setdefault(text.one_line(reason, 200).rstrip("."), []).append(name)
    left += [f"not {', '.join(names)}: {reason}" for reason, names in shared.items()]
    unread = f" ({'; '.join(left)}; each counted as a login)" if left else ""
    stopped = f"the {_many(found.stopped, 'stopped machine')}" if found.stopped else "stopped machines"
    said = (
        f"This is GitHub CLI sign-in {found.number} of the ten GitHub keeps: this run counted {logins} {where}{unread},"
        f" every account's and every set of scopes' alike, with {stopped} and your own computers left out. {DOCUMENTED}"
    )
    said = f"{said} {found.uncounted}" if found.uncounted else said
    will = "will" if certain(found) else "may"
    if found.number == TEN or (found.uncounted and found.number < TEN):
        return f"{said} The next sign-in {will} end one of these logins."
    if found.number > TEN:
        return (
            f"{said} So GitHub {will} end the oldest of the others, with nothing said on its machine, whose gh then"
            " reads as signed out."
        )
    return said


def certain(found: Count) -> bool:
    """Whether the logins read alone make a flow started now end another by GitHub's rule: nothing unread, or ten read
    past it."""
    return not (found.unread or found.pending) or found.logins >= TEN


def question(want: github.Wanted, found: Count) -> str:
    """The question asked before a device flow past GitHub's ten: no is its default, Enter's answer."""
    return f"{want.name}: {counted(found)}\nStart GitHub CLI sign-in {found.number} on {want.name} anyway?"


def next_steps(want: github.Wanted) -> str:
    """NEXT STEPS for a machine whose eleventh sign-in was not started: the two ways on, the token's with the method
    set to auto where it is web, which never uses a stored token."""
    filled = {
        "login": want.login_command,
        "vault": Line("vault", {"name": github.SECRET}),
        "auto": printer.line("settings", {"name": github.METHOD, "value": "auto"}, refused=False),
        "configure": want.configure_command,
    }
    return printer.said(WEB_WAYS if want.method == "web" else TWO_WAYS, filled)


def not_started(want: github.Wanted, found: Count, why: str) -> str:
    """The report of a sign-in past ten not started, for why: the logins the count's line says, where it read any, and
    the machines it could not read, each counted as one, which GitHub may end where they hold one."""
    supposed = [f"a login on the {_many(len(found.unread), 'machine')} it could not read"] if found.unread else []
    if found.pending:
        supposed.append(f"the login of a sign-in under way on {', '.join(found.pending)}")
    either = ", or ".join(supposed)
    if not found.logins:
        ended = f"may end {either}"
    else:
        logins = f"one of the {_many(found.logins, 'device-flow login')} this run counted on the fleet's other machines"
        ended = f"{'would' if certain(found) else 'may'} end {logins}{', or ' + either if either else ''}"
    return f"{want.name}: GitHub CLI sign-in {found.number} was not started, since {why}: GitHub {ended}. {DOCUMENTED}"


async def _past_ten(ctx: Context, want: github.Wanted, found: Count, run: Run) -> bool:
    from claude_vm.runs import ask

    asked = ask.terminal() is not None
    choices = (ask.Choice(YES, "yes"), ask.Choice(NO, "no"))
    if await ask.ask(run, question(want, found), NO, choices, machine=ctx.machine) == YES:
        return True
    why = "you answered no" if asked else "there was no terminal to ask at"
    _say(ctx, not_started(want, found, why), next_steps(want))
    return False


def _held(ctx: Context) -> tuple[str, bool]:
    protocol, opens = ctx.settings.get("github_projects_clone_protocol"), ctx.settings.get("login_desktop")
    if protocol not in PROTOCOLS:
        raise Failed(f"github_projects_clone_protocol is one of {', '.join(PROTOCOLS)}")
    if not isinstance(opens, bool):
        raise Failed("login_desktop is true or false")
    return str(protocol), opens


def due(found: github.Found, want: github.Wanted) -> bool:
    """Whether the device flow is what signs gh in: the run manages gh, the method takes the web (web, or auto with no
    token set), the GitHub App's opt-in is off (its mint signs gh in), gh reports its state, and holds no login but one
    GitHub refused. It leaves a login gh could not check with GitHub (§16.10)."""
    web = want.method == "web" or (want.method == "auto" and want.token is None and not want.withheld)
    return want.auth and not want.app and found.gh and found.status == 0 and web and (not found.held or found.refused)


def command(want: github.Wanted, protocol: str) -> list[str]:
    """gh's device flow, the scopes set joined as gh takes them."""
    words = ["gh", "auth", "login", "--hostname", github.HOST, "--git-protocol", protocol, "--web", "--skip-ssh-key"]
    return words + (["--scopes", ",".join(want.scopes)] if want.scopes else [])


def withheld(line: str) -> str:
    """line with every page in it that is not GitHub's own device page put as WITHHELD, whole."""
    return PAGES.sub(lambda found: found.group(0) if found.group(0) == PAGE else WITHHELD, line)


def _stop(said: str) -> str:
    return said if said.endswith((".", "!", "?")) else said + "."


def shown(want: github.Wanted, code: str, found: Count, *, opens: bool, foreign: bool) -> str:
    """The one line that shows the code and the page, and the count."""
    how = " (the page opens in your browser and the code is on your clipboard, if this machine allows it)"
    return (
        f"{want.name}: enter the code {code} at {PAGE} and authorise GitHub CLI there{how if opens else ''}."
        f"{ELSEWHERE if foreign else ''} This run waits for that: the wait ends by itself when the code expires, after"
        f" fifteen minutes, and Ctrl-C ends the whole run. {counted(found)}"
    )


def waits(want: github.Wanted, where: str, found: Count, *, foreign: bool = False) -> str:
    """What the run's waiting event says: the page and where the code went (a key of WHERE, or "" for nowhere), never
    the code; ELSEWHERE too where gh named another page and no line that shows the code said so; and the count."""
    warned = ELSEWHERE if foreign and where not in ("terminal", "shown") else ""
    if where in WHERE:
        return (
            f"{want.name}: GitHub's device flow waits for {WHERE[where]} to be entered at {PAGE}.{warned}"
            f" {counted(found)}"
        )
    return (
        f"{want.name}: GitHub's device flow needs a terminal: this run shows its code only at one and copies it only"
        f" under login_desktop, so it waits for a code no one was given, at {PAGE}.{warned} {want.login_command} at a"
        f" terminal gives a fresh code. {counted(found)}"
    )


def _say(ctx: Context, said: str, left: str) -> None:
    # §16.10
    from claude_vm.engine import report

    report.say(ctx.job, ctx.machine, "github", said, left)


def at_terminal(job: Job) -> bool:
    """Whether the code may go on this run's standard error: the job attached, its standard input a terminal whose
    foreground this process is (runs/ask.py's terminal), and its standard error a terminal."""
    from claude_vm.runs import ask

    try:
        on_terminal = sys.stderr.isatty()
    except (AttributeError, ValueError, OSError):
        return False
    return on_terminal and job.read().get("attached") is True and ask.terminal() is not None


def _on_stderr(line: str) -> None:
    print(line, file=sys.stderr, flush=True)


def _at_terminal(ctx: Context, line: str, code: Secret) -> None:
    """The line with the code at the run's terminal: above its live region whole, and the code on the region's line
    of the wait, by the terminal's seam (runs/live.py's hand); on standard error where no region is drawn."""
    from claude_vm.runs import live

    if not live.hand(ctx.job, ctx.machine, line, DOING.format(code=code.reveal())):
        _on_stderr(line)


async def _pump(lines: AsyncIterator[str], queue: asyncio.Queue[str | None]) -> None:
    try:
        async for line in lines:
            queue.put_nowait(line)
    finally:
        queue.put_nowait(None)


async def _copy(ctx: Context, code: Secret) -> bool:
    import asyncio

    path = ctx.env.get("PATH")
    argv = next((list(each) for each in CLIPBOARDS if shutil.which(each[0], path=path)), None)
    if argv is None:
        return False
    argv[0] = shutil.which(argv[0], path=path) or argv[0]
    devnull, pipe = asyncio.subprocess.DEVNULL, asyncio.subprocess.PIPE
    try:
        process = await children.start(
            ctx.job, argv, children.GROUP, dict(ctx.env), pipe, devnull, devnull, children.PROGRAM
        )
    except OSError:
        return False
    try:
        await asyncio.wait_for(process.communicate(code.reveal().encode()), CLIPBOARD_SECONDS)
    except (TimeoutError, OSError):
        if process.returncode is None:
            process.kill()
            await process.wait()
        return False
    return process.returncode == 0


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
    await _mark(ctx)
    words = [*UNMARKING, NAME, FLOW_MARK, ctx.job.id, *ctx.command(command(want, protocol))]
    held = await runner.hold(ctx.job, ctx.target, words, dict(ctx.env), deadline=WAIT)
    return _Flow(held)


def _unapproved(want: github.Wanted, flow: _Flow, result: runner.Result) -> str:
    if isinstance(result, runner.TimedOut) or (isinstance(result, runner.Done) and result.status == TIMED_OUT):
        why = "The code expired after fifteen minutes without an approval."
    elif lines := _lines(flow):
        why = _stop(lines[-1])
    else:
        why = "gh gave no reason."
    return f"{want.name}: the GitHub sign-in did not complete. {why} {want.login_command} gives a fresh code."


async def attend(
    ctx: Context,
    *,
    fleet: Mapping[str, runner.Target | str | None],
    run: Run,
    show: Callable[[str], None] | None = None,
    uncounted: str = "",
) -> Signin | None:
    """One device flow on ctx's machine where due() holds and, past GitHub's ten counted on fleet (count's, ctx's own
    machine left out by its key and its name) or where uncounted says why fleet is not whole, run's terminal says yes,
    FLOW_MARK on it from before the count until the flow ends; else its report alone and None. show takes the code's
    line (default: standard error at a terminal). Signin's state is signed_in, or cancelled where the run stopped;
    Failed where the settings are not held, gh starts no flow or the code was not approved."""
    protocol, opens = _held(ctx)
    want = github.wanted(ctx)
    found = await github.read(ctx)
    if not due(found, want):
        _say(ctx, *github.reported(found, want, ""))
        return None
    if ctx.cancelled.is_set():
        return Signin(ctx.machine, "cancelled")
    await _mark(ctx)
    try:
        return await _marked(ctx, want, protocol, opens, fleet=fleet, run=run, show=show, uncounted=uncounted)
    finally:
        await _unmarked(ctx)


async def _mark(ctx: Context, path: str = FLOW_MARK, line: str = "") -> None:
    """A mark (FLOW_MARK, with the run's ID) written on ctx's machine, again where it is, 0600: refused before the write
    where it is a link or no file."""
    result = await ctx.run(["sh", "-c", MARK, "sh", path, line or ctx.job.id], limits=github.QUICK)
    if not (isinstance(result, runner.Done) and result.status == 0 and result.lines[-1:] == ("marked",)):
        why = "it is a link or no file" if isinstance(result, runner.Done) and result.status == 0 else "it failed"
        raise Failed(f"~/{path} could not be written on the machine: {why}")


async def _unmarked(ctx: Context) -> None:
    """FLOW_MARK removed from ctx's machine where it is the run's own; else it reads as under way until WAIT's seconds
    pass."""
    try:
        await ctx.run(["sh", "-c", UNMARK, "sh", FLOW_MARK, ctx.job.id], limits=github.QUICK)
    except Failed:
        pass


async def _marked(
    ctx: Context,
    want: github.Wanted,
    protocol: str,
    opens: bool,
    *,
    fleet: Mapping[str, runner.Target | str | None],
    run: Run,
    show: Callable[[str], None] | None,
    uncounted: str = "",
) -> Signin | None:
    """attend's count and its flow, while FLOW_MARK on ctx's machine says to every other count that one is under way."""
    go = go_file(ctx.settings)
    logins = await count(ctx.job, fleet, env=ctx.env, own=(ctx.machine, want.name), go=go, uncounted=uncounted)
    if (logins.number > TEN or logins.uncounted) and not await _past_ten(ctx, want, logins, run):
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
        where = "shown" if show is not None else "terminal" if at_terminal(ctx.job) else ""
        foreign = _foreign(flow)
        if where:
            line = shown(want, code.reveal(), logins, opens=opens, foreign=foreign)
            if show is not None:
                show(line)
            else:
                _at_terminal(ctx, line, code)
        if opens:
            open_page(ctx.job, PAGE, ctx.env)
            if await _copy(ctx, code) and not where:
                where = "clipboard"
        ctx.emit("waiting", waits(want, where, logins, foreign=foreign), page=PAGE, handed=where == "shown")
        waiting = True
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
        await _mark(ctx, DEVICE_MARKER, found.stored)
    _say(ctx, *github.reported(found, want, "", login_done=True))
    return Signin(ctx.machine, "signed_in", code=code, account=found.account)
