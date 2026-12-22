"""Claude Code's sign-in kept waiting on a machine (cards F16a and F26, the add-on's: L27's sign-in from any device;
§16.10): in a transient unit of systemd's where the helper runs as root, else on 2.x's pipe as the account, the code
handed over by UNIT_WRITER or WRITER, a plain command that takes it on its standard input alone. `start`, `complete`,
`watch` and `end` each return the attempt's `Held`, never its code, and hand `told` each state it enters. No workflow
of 3.0 calls this module."""

from __future__ import annotations

import dataclasses
import json
import math
import re
import urllib.parse
import uuid
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING

from claude_vm import desktop, text
from claude_vm.fleet import paths
from claude_vm.guest import bundle, remote
from claude_vm.guest.layer2.step import Failed, not_run
from claude_vm.guest.signin import claude
from claude_vm.secret import Secret, struck_all
from claude_vm.ssh import runner

if TYPE_CHECKING:
    import asyncio

    from claude_vm.guest.layer2.step import Context

# §16.10
FILES = {
    "out": paths.ON_A_MACHINE + "/claude-login.out",
    "pipe": paths.ON_A_MACHINE + "/claude-login.in",
    "pid": paths.ON_A_MACHINE + "/claude-login.pid",
    "run": paths.ON_A_MACHINE + "/claude-login.run",
    "status": paths.ON_A_MACHINE + "/claude-login.status",
    "browser": paths.ON_A_MACHINE + "/claude-login.browser",
    "page": paths.ON_A_MACHINE + "/claude-login.page",
}
# §16.10
WRITER = """import json, os, stat, sys
def read(path):
    try:
        handle = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        return json.loads(os.read(handle, 4096) or b"null") if stat.S_ISREG(os.fstat(handle).st_mode) else None
    except ValueError:
        return None
    finally:
        os.close(handle)
def write(run, status, pipe, out, ident, given):
    try:
        handle = os.open(pipe, os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        handle = None
    except OSError:
        return 5
    try:
        if handle is not None and not stat.S_ISFIFO(os.fstat(handle).st_mode):
            return 5
        record, ended = read(run), read(status)
        if not isinstance(record, dict) or record.get("id") != ident:
            return 3
        if handle is None:
            return 5
        if isinstance(ended, dict) and ended.get("id") == ident:
            return 4
        line = given.read(65536).split(b"\\n")[0].rstrip(b"\\r")
        if not line.strip():
            return 6
        try:
            offset = os.stat(out).st_size
        except OSError:
            offset = 0
        sys.stdout.write(f"{offset}\\n")
        sys.stdout.flush()
        os.write(handle, line + b"\\n")
        return 0
    finally:
        if handle is not None:
            os.close(handle)
if __name__ == "__main__":
    paths = (os.path.expanduser(path) for path in sys.argv[1:5])
    sys.exit(write(*paths, sys.argv[5], sys.stdin.buffer))
"""
# §16.10
UNIT_WRITER = """import errno, json, os, re, stat, subprocess, sys, time
def show(name):
    argv = ["/usr/bin/systemctl", "show", name, "--property=ActiveState,InvocationID,MainPID"]
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return {}
    return dict(line.partition("=")[::2] for line in done.stdout.splitlines())
def record(path):
    try:
        handle = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        return json.loads(os.read(handle, 4096) or b"null") if stat.S_ISREG(os.fstat(handle).st_mode) else None
    except ValueError:
        return None
    finally:
        os.close(handle)
def ours(folder, name, ident, invocation):
    seen, kept = show(name), record(folder + "/record")
    if not isinstance(kept, dict) or kept.get("id") != ident:
        return 4, seen
    if kept.get("invocation") != invocation or seen.get("InvocationID") not in ("", invocation):
        return 3, seen
    return (0 if seen.get("ActiveState") == "active" and seen.get("InvocationID") == invocation else 4), seen
def follow(said, answer, again):
    began, last, after = time.monotonic(), None, b""
    while True:
        chunk = os.read(said, 65536)
        if chunk:
            after, last = (after + chunk)[-65536:], time.monotonic()
            continue
        if os.fstat(said).st_nlink == 0:
            chunk = os.read(said, 65536)
            while chunk:
                after, chunk = (after + chunk)[-65536:], os.read(said, 65536)
            return after, True
        if time.monotonic() - (began if last is None else last) >= (answer if last is None else again):
            return after, False
        time.sleep(0.05)
def write(ident, invocation, answer, again, given, told):
    if not (re.fullmatch("[0-9a-f]{32}", ident) and re.fullmatch("[0-9a-f]{32}", invocation)):
        return 3
    folder, name = "/run/aw-signin/" + ident, "aw-signin-" + ident + ".service"
    try:
        said = os.open(folder + "/out", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return 4
    try:
        try:
            pipe = os.open(folder + "/in", os.O_WRONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return 4
        except OSError as error:
            return 4 if error.errno == errno.ENXIO else 5
        try:
            held = os.fstat(pipe)
            if not stat.S_ISFIFO(held.st_mode):
                return 5
            status, seen = ours(folder, name, ident, invocation)
            if status:
                return status
            try:
                reader = os.stat("/proc/%d/fd/0" % int(seen.get("MainPID") or 0))
            except (OSError, ValueError):
                return 5
            if (reader.st_dev, reader.st_ino) != (held.st_dev, held.st_ino):
                return 5
            line = given.read(65536).split(b"\\n")[0].rstrip(b"\\r")
            if not line.strip():
                return 6
            os.lseek(said, 0, os.SEEK_END)
            os.write(pipe, line + b"\\n")
        finally:
            os.close(pipe)
        after, ended = follow(said, answer, again)
    finally:
        os.close(said)
    for line in after.decode("utf-8", "replace").splitlines():
        told.write(line + "\\n")
    told.write(json.dumps({"ended": ended}) + "\\n")
    return 0
if __name__ == "__main__":
    ident, invocation, answer, again = sys.argv[1:5]
    sys.exit(write(ident, invocation, float(answer), float(again), sys.stdin.buffer, sys.stdout))
"""
WRITTEN, NOT_THIS, ENDED, NOT_A_PIPE, NO_LINE = 0, 3, 4, 5, 6
DONE, IN_THE_WAY, NO_UNIT, NO_ROOT = 0, 4, 7, -1
RETURNER = """import sys, urllib.error, urllib.request
port, seconds, address = sys.argv[1], float(sys.argv[2]), sys.stdin.readline().strip()
if not address.startswith("http://localhost:" + port + "/callback?"):
    sys.exit(3)
class Kept(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *given, **named):
        return None
try:
    urllib.request.build_opener(Kept, urllib.request.ProxyHandler({})).open(address, timeout=seconds).close()
except urllib.error.HTTPError:
    pass
except OSError as error:
    print(type(error).__name__)
    sys.exit(4)
"""
UNIT = "system"
SIGNED = "Login successful."
ADDRESS = re.compile(r"[!-~]+\Z")
STEP_SECONDS = 30.0
END_SECONDS = 20.0
WAITING = (
    "{machine}: another sign-in of this machine is still waiting for its code (claude, pid {pid}), {whence} then start"
    " the sign-in again."
)
RUNNING = "from a run still under way on this computer (pid {by}). Finish or stop that run,"
CANNOT = (
    "from a run this computer cannot ask about ({why}). If no run waits for it any more, end it on the machine with"
    " kill {pid} (it ends by itself {minutes} minutes after it started),"
)
ELSEWHERE = "the run on {host}: another computer, or this one before it last started"
NONE_RECORDED = "none was recorded that this computer can check"
NOT_ENDED = (
    "{machine}: another sign-in of this machine is still waiting for its code (claude, pid {pid}), and was not ended;"
    " start the sign-in again once it has ended."
)
NOT_THIS_ONE = "{machine}: this sign-in is no longer the one waiting there, so the code was not given"
NOT_A_PIPE_SAID = "{machine}: what is at the sign-in's pipe is not a pipe, so the code was not given"
NOT_GIVEN = "{machine}: the code could not be given to claude: {why}"
NO_CODE = "{machine}: no code was given, so the sign-in was ended"
NOT_KEPT = "{machine}: the sign-in could not be kept on the machine: {why}"
AS_ROOT_ALONE = "the helper's {verb} is {person}'s from {account} only as root, in a unit that runs as {person}"
OTHER_NOW = "the sign-in waiting there is not this one"
NO_ANSWER = "claude ended the sign-in with no answer: its time ran out, or it was ended"
NOT_WATCHED = "{machine}: the sign-in's outcome could not be read: {why}"
NOT_RETURNED = "{machine}: the browser's return could not be given to claude: {why}"
RETURN_SECONDS = 20.0
PIPED = "{machine}: the sign-in waits on the pipe, not in a unit, as {why}"
LEFT = "a login of Claude Code's made before this sign-in started is there, left as it is"


@dataclasses.dataclass(frozen=True)
class Held(claude.Signin):
    """A sign-in kept on its machine: unit, the transient unit it waits in, invocation, that unit's invocation ID, each
    "" where it waits on 2.x's pipe; began, when the unit was started by the machine's clock (0 where unknown), and
    login, the account's login file as it was just before (the helper's identity of it, () where there was none; None
    where unknown), against which an attempt read after its end is judged."""

    unit: str = ""
    invocation: str = ""
    began: float = 0.0
    login: tuple[int, ...] | None = None


def _told(told: Callable[[claude.Signin], object] | None, signin: claude.Signin) -> claude.Signin:
    if told is not None:
        told(signin)
    return signin


def _to(
    told: Callable[[claude.Signin], object] | None,
    signin: claude.Signin,
    state: str,
    *,
    said: str = "",
    again: bool = False,
    pages: claude.Pages | None = None,
) -> claude.Signin:
    """signin in state, its pages kept unless pages are given, told."""
    shown = pages or claude.Pages(signin.page, signin.full_page, signin.port)
    found = dataclasses.replace(
        signin, state=state, said=said, again=again, page=shown.page, full_page=shown.full_page, port=shown.port
    )
    return _told(told, found)


def refused(machine: str, pid: int, run: str, lasts: int) -> str:
    """Why a sign-in is refused where the attempt of pid, started by the run run records (desktop.controller_run's,
    as text), still waits: "" where that run is of this computer and gone (controller_run_state's rule)."""
    found = desktop.controller_run_state(run)
    if found["state"] == "gone":
        return ""
    if found["state"] == "running":
        whence = RUNNING.format(by=found["pid"])
    else:
        host = text.plain_text(str(found["host"]))
        why = ELSEWHERE.format(host=host) if found["state"] == "elsewhere" else NONE_RECORDED
        whence = CANNOT.format(why=why, pid=pid, minutes=lasts // 60)
    return WAITING.format(machine=machine, pid=pid, whence=whence)


async def _verb(
    ctx: Context, step: str, asked: Mapping[str, object], seconds: float, python: str, *, as_root: bool = False
) -> tuple[int | None, dict[str, object], str]:
    """The helper's signin-<step> run as the machine's account, or as root: DONE or IN_THE_WAY and its one document;
    NO_UNIT where no unit can be kept there, NO_ROOT where sudo did not run it, each with why; or why there is none,
    and as root alone where the steps' account is not the one logged in as (AS_ROOT_ALONE)."""
    limits = runner.Limits(seconds=seconds)
    verb = f"signin-{step}"
    if not as_root and ctx.account != ctx.target.account:
        return None, {}, AS_ROOT_ALONE.format(verb=verb, person=ctx.account, account=ctx.target.account)
    password = ctx.password if as_root else None
    answer = await remote.helper(
        ctx.job,
        ctx.target,
        verb,
        [],
        asked=dict(asked),
        as_root=as_root,
        password=password,
        become_exe=ctx.become_exe,
        limits=limits,
        env=ctx.env,
        python=python,
    )
    if isinstance(answer, remote.NotAnswered):
        return None, {}, answer.why
    if isinstance(answer, remote.NotRun) and as_root and answer.sudo:
        return NO_ROOT, {}, not_run(answer, ctx.target.account, password)
    if isinstance(answer, remote.NotRun):
        return None, {}, answer.said
    document = answer.lines[-1] if answer.lines else None
    if not isinstance(document, dict):
        return None, {}, f"the helper's {verb} answered with no document" + (f": {answer.said}" if answer.said else "")
    error = document.get("error")
    said = text.one_line(text.plain_text(error), 400) if isinstance(error, str) else ""
    if answer.status == NO_UNIT and as_root:
        return NO_UNIT, document, said or "no unit of systemd's can be kept there"
    if answer.status in (DONE, IN_THE_WAY) and not isinstance(document.get("error"), str):
        return answer.status, document, ""
    return None, {}, said or f"the helper's {verb} exited {answer.status}"


async def _end(
    ctx: Context, ident: str, python: str, invocation: str | None = None, login: tuple[int, ...] | None = None
) -> tuple[int | None, dict[str, object], str]:
    """The attempt ident ended by signin-end: in its unit, as root, where invocation names the unit's, the account's
    login file read against login where the unit had ended by itself; else on 2.x's pipe."""
    if invocation is None:
        return await _verb(ctx, "end", {"id": ident, "files": FILES}, END_SECONDS, python)
    asked = {"id": ident, "unit": UNIT, "invocation": invocation, "account": ctx.account}
    asked |= {"login": None if login is None else list(login)}
    return await _verb(ctx, "end", asked, END_SECONDS, python, as_root=True)


def _identity(found: object) -> tuple[int, ...] | None:
    """The helper's identity of a login file, as its answer gives it; None where it is not one."""
    if not isinstance(found, list):
        return None
    numbers = tuple(number for number in found if isinstance(number, int) and not isinstance(number, bool))
    return numbers if len(numbers) == len(found) and len(found) in (0, 4) else None


def _known(signin: claude.Signin) -> tuple[int, ...] | None:
    return signin.login if isinstance(signin, Held) else None


def _gone(told: Callable[[claude.Signin], object] | None, signin: claude.Signin, login: object) -> claude.Signin:
    """An attempt whose unit ended by itself before it was read, judged by the helper's reading of the account's login
    file: `signed_in` where it changed since the start, else `failed`, an unchanged one left as it is and said."""
    if login == "new":
        return _to(told, signin, "signed_in")
    left = f"; {LEFT}" if login == "old" else ""
    return _to(told, signin, "failed", said=f"{signin.machine}: {claude.GONE}{left}")


def _invocation(signin: claude.Signin) -> str | None:
    """signin's unit's invocation ID where it waits in a unit; None where on 2.x's pipe."""
    return signin.invocation if isinstance(signin, Held) and signin.unit else None


def _lines(document: Mapping[str, object], codes: tuple[Secret, ...] = ()) -> list[str]:
    """What claude printed, as the helper answered it: each line plain, every code struck."""
    found = document.get("lines")
    lines = [line for line in found if isinstance(line, str)] if isinstance(found, list) else []
    return [struck_all(text.plain_text(line), codes) for line in lines]


def _said(lines: list[str]) -> str:
    said = " ".join(line for line in lines if line.strip())
    return text.one_line(said, 300) if said else ""


def _lasts(bound: claude.Bounds) -> int:
    return math.ceil(bound.deadline)


async def start(
    ctx: Context,
    *,
    told: Callable[[claude.Signin], object] | None = None,
    python: str = bundle.PYTHON,
    record: Mapping[str, object] | None = None,
) -> claude.Signin:
    """`claude auth login` left waiting on ctx's machine past this run, recorded with record (this run's,
    desktop.controller_run, by default): in a unit as root, else on the pipe; `waiting` with its pages, or `failed`
    with why, an earlier attempt still waiting refused unless its run is gone (refused), when it is ended first."""
    held = Held(uuid.uuid4().hex, str(ctx.target.identity), ctx.machine, "starting")
    signin = _told(told, held)
    try:
        bound = claude.bounds(ctx.settings)
    except Failed as failed:
        return _to(told, signin, "failed", said=f"{ctx.machine}: {failed}")
    found, why = await claude.find(ctx)
    if not found:
        return _to(told, signin, "failed", said=why)
    run = dict(desktop.controller_run() if record is None else record)
    asked: dict[str, object] = {
        "id": signin.id,
        "unit": UNIT,
        "account": ctx.account,
        "claude": found,
        "words": list(bound.words),
        "record": run,
        "lasts": _lasts(bound),
        "page": claude.PAGE_SECONDS,
        "full": claude.FULL_SECONDS,
    }
    seconds = claude.PAGE_SECONDS + claude.FULL_SECONDS + STEP_SECONDS
    status, document, why = await _verb(ctx, "start", asked, seconds, python, as_root=True)
    declined = ctx.password is not None and ctx.password.refused
    root, unkept = status not in (NO_ROOT, NO_UNIT), why if status == NO_ROOT and declined else ""
    if not root:
        asked = {name: value for name, value in asked.items() if name not in ("unit", "account")} | {"files": FILES}
        status, document, why = await _verb(ctx, "start", asked, seconds, python)
    if status == IN_THE_WAY:
        found = document.get("other")
        other = found if isinstance(found, dict) else {}
        pid, said, ident, invocation = other.get("pid"), other.get("run"), other.get("id"), other.get("invocation")
        why = refused(ctx.machine, pid if isinstance(pid, int) else 0, str(said or ""), _lasts(bound))
        if why or not isinstance(ident, str) or not ident:
            return _to(told, signin, "failed", said=why or NOT_ENDED.format(machine=ctx.machine, pid=pid))
        await _end(ctx, ident, python, str(invocation or "") if root else None)
        status, document, why = await _verb(ctx, "start", asked, seconds, python, as_root=root)
        if status == IN_THE_WAY:
            return _to(told, signin, "failed", said=NOT_ENDED.format(machine=ctx.machine, pid=pid))
    if why:
        return _to(told, signin, "failed", said=NOT_KEPT.format(machine=ctx.machine, why=why))
    if root:
        unit, invocation = str(document.get("unit") or ""), str(document.get("invocation") or "")
        began, login = document.get("began"), _identity(document.get("login"))
        since = float(began) if isinstance(began, (int, float)) else 0.0
        signin = dataclasses.replace(held, unit=unit, invocation=invocation, began=since, login=login)
    lines = _lines(document)
    pages = claude.pages(lines)
    if document.get("ended") is True or (not root and document.get("ended") is not None):
        await _end(ctx, signin.id, python, _invocation(signin))
        quoting = claude.GONE if pages.page else claude.NOT_STARTED
        return _to(told, signin, "failed", said=f"{ctx.machine}: {quoting}: {_said(lines) or 'it exited'}")
    if not (pages.page or pages.full_page):
        await _end(ctx, signin.id, python, _invocation(signin))
        within = f"claude gave no sign-in page within {claude.PAGE_SECONDS:g} seconds"
        return _to(told, signin, "failed", said=f"{ctx.machine}: {within}")
    offered = f"{ctx.machine}: {claude.NOT_OFFERED}" if pages.refused else ""
    piped = PIPED.format(machine=ctx.machine, why=unkept) if unkept else ""
    said = "; ".join(part for part in (offered, piped) if part)
    return _to(told, signin, "waiting", said=said, pages=pages)


async def _settled(
    ctx: Context,
    signin: claude.Signin,
    status: object,
    said: str,
    told: Callable[[claude.Signin], object] | None,
    python: str,
) -> claude.Signin:
    """The attempt once claude has ended with status: `signed_in` where it exited 0 and the probe reads its login,
    `cancelled` where it was ended, else `failed` quoting what it said."""
    if status == claude.SIGNED_IN:
        if await claude.stored(ctx, python=python):
            return _to(told, signin, "signed_in")
        stored = "claude said it signed in, but no login is stored there"
        return _to(told, signin, "failed", said=f"{ctx.machine}: {stored}")
    if status == claude.ENDED:
        return _to(told, signin, "cancelled")
    quoted = said or f"claude exited {status}"
    incomplete = f"{ctx.machine}: the Claude sign-in did not complete: {quoted}"
    return _to(told, signin, "failed", said=incomplete)


async def complete(
    ctx: Context,
    signin: claude.Signin,
    code: Secret,
    *,
    told: Callable[[claude.Signin], object] | None = None,
    python: str = bundle.PYTHON,
) -> claude.Signin:
    """code, the pasted code, on the run's redaction list, handed by UNIT_WRITER or WRITER as one line to the attempt's
    pipe where it is still the one waiting and the pipe is one, and claude's answer read: `signed_in`, `waiting` with
    again, `failed` or `cancelled`, the attempt then ended. One not `waiting` is returned as it is, nothing sent."""
    if not isinstance(code, Secret):
        raise runner.Refused("a sign-in's code is a Secret")
    if signin.state != "waiting":
        return signin
    ctx.job.redact(code)
    codes = (code,)
    machine = signin.machine
    try:
        bound = claude.bounds(ctx.settings)
    except Failed as failed:
        return _to(told, signin, "failed", said=f"{machine}: {failed}")
    invocation = _invocation(signin)
    if invocation is not None:
        return await _unit_complete(ctx, signin, code, bound, told, python)
    words = [FILES[name] for name in ("run", "status", "pipe", "out")]
    result = await ctx.run([python, "-I", "-c", WRITER, *words, signin.id], limits=claude.QUICK, stdin=code)
    status = result.status if isinstance(result, runner.Done) else None
    offset = result.lines[-1].strip() if isinstance(result, runner.Done) and result.lines else ""
    if status == NOT_THIS:
        return _to(told, signin, "failed", said=NOT_THIS_ONE.format(machine=machine))
    if status == NOT_A_PIPE:
        await _verb(ctx, "end", {"id": signin.id, "files": FILES}, END_SECONDS, python)
        return _to(told, signin, "failed", said=NOT_A_PIPE_SAID.format(machine=machine))
    if status == NO_LINE:
        await _verb(ctx, "end", {"id": signin.id, "files": FILES}, END_SECONDS, python)
        return _to(told, signin, "cancelled", said=NO_CODE.format(machine=machine))
    if status == ENDED:
        offset = "0"
    elif status != WRITTEN or not offset.isdigit():
        why = struck_all(claude.runner_why(result), codes)
        await _verb(ctx, "end", {"id": signin.id, "files": FILES}, END_SECONDS, python)
        return _to(told, signin, "failed", said=NOT_GIVEN.format(machine=machine, why=why))
    asked = {
        "id": signin.id,
        "files": FILES,
        "offset": int(offset),
        "answer": bound.answer,
        "asked": claude.ASKED_SECONDS,
    }
    seconds = bound.answer + claude.ASKED_SECONDS + STEP_SECONDS
    answered, document, why = await _verb(ctx, "complete", asked, seconds, python)
    if answered == IN_THE_WAY:
        why = OTHER_NOW
    if why:
        await _verb(ctx, "end", {"id": signin.id, "files": FILES}, END_SECONDS, python)
        said = NOT_GIVEN.format(machine=machine, why=struck_all(why, codes))
        return _to(told, signin, "failed", said=said)
    lines, ended = _lines(document, codes), document.get("ended")
    if ended is None and lines and not signin.again:
        return _to(told, signin, "waiting", again=True, said=text.one_line(lines[-1], 300))
    await _verb(ctx, "end", {"id": signin.id, "files": FILES}, END_SECONDS, python)
    if ended is None and lines:
        return _to(told, signin, "failed", said=f"{machine}: the code was not whole twice: {_said(lines)}")
    if ended is None:
        unanswered = f"claude did not answer the code within {bound.answer} seconds"
        return _to(told, signin, "failed", said=f"{machine}: {unanswered}")
    if status == ENDED:
        said = f"{machine}: {claude.GONE}: {_said(lines) or 'it exited'}"
        return _to(told, signin, "failed", said=said)
    return await _settled(ctx, signin, ended, _said(lines), told, python)


async def end(
    ctx: Context,
    signin: claude.Signin,
    *,
    told: Callable[[claude.Signin], object] | None = None,
    python: str = bundle.PYTHON,
) -> claude.Signin:
    """The attempt ended on its machine, its unit stopped or its recorded pid ended, only while that is still its
    claude, and its files removed: `cancelled`; where claude had ended by itself, on the pipe what its end says, in a
    unit its account's login file read as `watch` reads it after the end. Another attempt's is never touched; an
    attempt already over is returned as it is."""
    if signin.state not in ("starting", "waiting"):
        return signin
    invocation = _invocation(signin)
    answered, document, why = await _end(ctx, signin.id, python, invocation, _known(signin))
    if why:
        return _to(told, signin, "failed", said=NOT_KEPT.format(machine=signin.machine, why=why))
    status = document.get("status")
    if answered == IN_THE_WAY or document.get("ended") is True:
        return _to(told, signin, "cancelled")
    if invocation is not None:
        return _gone(told, signin, document.get("login"))
    if status is None:
        return _to(told, signin, "cancelled")
    return await _settled(ctx, signin, status, _said(_lines(document)), told, python)


async def _judged(
    ctx: Context,
    signin: claude.Signin,
    lines: list[str],
    told: Callable[[claude.Signin], object] | None,
    python: str,
) -> claude.Signin:
    """The attempt once claude has ended in its unit, judged by its words alone, lines: `signed_in` where it said it
    signed in and the probe reads its login, else `failed` quoting it."""
    if any(SIGNED in line for line in lines):
        return await _settled(ctx, signin, claude.SIGNED_IN, "", told, python)
    incomplete = f"{ctx.machine}: the Claude sign-in did not complete: {_said(lines) or NO_ANSWER}"
    return _to(told, signin, "failed", said=incomplete)


async def _unit_complete(
    ctx: Context,
    signin: claude.Signin,
    code: Secret,
    bound: claude.Bounds,
    told: Callable[[claude.Signin], object] | None,
    python: str,
) -> claude.Signin:
    """complete for an attempt in its unit: UNIT_WRITER, as root, checks the unit's invocation and that the pipe is
    claude's input, opens claude's output before it writes, and reads claude's answer through it."""
    machine, codes, invocation = signin.machine, (code,), _invocation(signin) or ""
    words = [signin.id, invocation, str(bound.answer), str(claude.ASKED_SECONDS)]
    limits = runner.Limits(seconds=bound.answer + claude.ASKED_SECONDS + STEP_SECONDS, silent=None)
    try:
        result = await ctx.run([python, "-I", "-c", UNIT_WRITER, *words], as_root=True, limits=limits, stdin=code)
    except Failed as failed:
        return _to(told, signin, "failed", said=NOT_GIVEN.format(machine=machine, why=struck_all(str(failed), codes)))
    status = result.status if isinstance(result, runner.Done) else None
    lines = list(result.lines) if isinstance(result, runner.Done) else []
    if status == NOT_THIS:
        return _to(told, signin, "failed", said=NOT_THIS_ONE.format(machine=machine))
    if status == ENDED:
        return _to(told, signin, "failed", said=f"{machine}: {claude.GONE}")
    if status in (NOT_A_PIPE, NO_LINE):
        await _end(ctx, signin.id, python, invocation)
        if status == NO_LINE:
            return _to(told, signin, "cancelled", said=NO_CODE.format(machine=machine))
        return _to(told, signin, "failed", said=NOT_A_PIPE_SAID.format(machine=machine))
    try:
        last = json.loads(lines[-1]) if status == WRITTEN and lines else None
    except ValueError:
        last = None
    if not isinstance(last, dict):
        await _end(ctx, signin.id, python, invocation)
        why = struck_all(claude.runner_why(result), codes)
        return _to(told, signin, "failed", said=NOT_GIVEN.format(machine=machine, why=why))
    said = [struck_all(text.plain_text(line), codes) for line in lines[:-1]]
    if last.get("ended") is True:
        return await _judged(ctx, signin, said, told, python)
    if said and not signin.again:
        return _to(told, signin, "waiting", again=True, said=text.one_line(said[-1], 300))
    await _end(ctx, signin.id, python, invocation)
    if said:
        return _to(told, signin, "failed", said=f"{machine}: the code was not whole twice: {_said(said)}")
    unanswered = f"claude did not answer the code within {bound.answer} seconds"
    return _to(told, signin, "failed", said=f"{machine}: {unanswered}")


async def watch(
    ctx: Context,
    signin: claude.Signin,
    *,
    told: Callable[[claude.Signin], object] | None = None,
    python: str = bundle.PYTHON,
) -> claude.Signin:
    """The outcome of an attempt in its unit that no code is written to, the browser coming back over a forward:
    signin-watch, as root, holds claude's output open from before the return to the unit's end and reads claude's words
    through it. Asked before the page is offered; an attempt not `waiting` in a unit is returned as it is."""
    invocation = _invocation(signin)
    if signin.state != "waiting" or invocation is None:
        return signin
    try:
        lasts = _lasts(claude.bounds(ctx.settings))
    except Failed as failed:
        return _to(told, signin, "failed", said=f"{signin.machine}: {failed}")
    login = _known(signin)
    asked = {"id": signin.id, "unit": UNIT, "invocation": invocation, "seconds": lasts}
    asked |= {"account": ctx.account, "login": None if login is None else list(login)}
    answered, document, why = await _verb(ctx, "watch", asked, lasts + STEP_SECONDS, python, as_root=True)
    if answered == IN_THE_WAY:
        why = OTHER_NOW
    if why:
        await _end(ctx, signin.id, python, invocation)
        return _to(told, signin, "failed", said=NOT_WATCHED.format(machine=signin.machine, why=why))
    if document.get("watched") is not True:
        return _gone(told, signin, document.get("login"))
    if document.get("ended") is not True:
        return signin
    return await _judged(ctx, signin, _lines(document), told, python)


async def returned(
    ctx: Context,
    signin: claude.Signin,
    address: Secret,
    *,
    told: Callable[[claude.Signin], object] | None = None,
    python: str = bundle.PYTHON,
) -> claude.Signin:
    """address, where a client's browser came back to (card L21k), held to the attempt's own callback (callback) and
    sent by RETURNER from the machine to claude's callback on its loopback, the attempt's watch started first and
    awaited to claude's end. An attempt not waiting in its unit, or an address not its own, is returned as it is,
    nothing sent."""
    if not isinstance(address, Secret):
        raise runner.Refused("a browser's return is a Secret")
    if signin.state != "waiting" or _invocation(signin) is None or callback(signin, address) is None:
        return signin
    import asyncio

    ctx.job.redact(address)
    words = [str(signin.port), str(RETURN_SECONDS)]
    limits = runner.Limits(seconds=RETURN_SECONDS + STEP_SECONDS, silent=None)
    watching = asyncio.ensure_future(watch(ctx, signin, told=told, python=python))
    await asyncio.sleep(0)
    argv = [python, "-I", "-c", RETURNER, *words]
    try:
        result: runner.Result | Failed = await ctx.run(argv, limits=limits, stdin=address)
    except Failed as failed:
        result = failed
    except BaseException:
        await _unwatched(watching)
        raise
    if isinstance(result, runner.Done) and result.status == 0:
        return await watching
    await _unwatched(watching)
    if isinstance(result, Failed):
        why = struck_all(str(result), (address,))
        return _to(told, signin, "failed", said=NOT_RETURNED.format(machine=signin.machine, why=why))
    await _end(ctx, signin.id, python, _invocation(signin))
    last = result.lines[-1].strip() if isinstance(result, runner.Done) and result.lines else ""
    why = struck_all(text.one_line(last, 100) or claude.runner_why(result), (address,))
    return _to(told, signin, "failed", said=NOT_RETURNED.format(machine=signin.machine, why=why))


async def _unwatched(watching: asyncio.Future[claude.Signin]) -> None:
    """A watch returned's return did not need, cancelled and awaited, so that it tells nothing."""
    import asyncio

    watching.cancel()
    await asyncio.gather(watching, return_exceptions=True)


def returning(value: Secret) -> bool:
    """Whether value has the form of where a browser comes back to, http://localhost:<port>/callback?..., not a
    code's."""
    said = value.reveal() if isinstance(value, Secret) else ""
    return said.startswith("http://localhost:") and "/callback?" in said


def callback(signin: claude.Signin, address: Secret) -> Secret | None:
    """address, where the browser came back to, where it is the attempt signin's own callback: localhost at its port,
    /callback, a code and its full page's state, nothing else; None where not, so that nothing is sent to that port,
    any request to which ends the attempt (§16.10). The address holds the code, so it is a Secret both ways."""
    value = address.reveal() if isinstance(address, Secret) else ""
    if signin.state != "waiting" or signin.port is None or not ADDRESS.match(value):
        return None
    try:
        url = urllib.parse.urlsplit(value)
    except ValueError:
        return None
    if (url.scheme, url.netloc, url.path, url.fragment) != ("http", f"localhost:{signin.port}", "/callback", ""):
        return None
    query = urllib.parse.parse_qs(url.query, keep_blank_values=True)
    state = urllib.parse.parse_qs(urllib.parse.urlsplit(signin.full_page).query).get("state", [])
    code = query.get("code", [])
    whole = sorted(query) == ["code", "state"] and len(code) == 1 and bool(code[0])
    return address if whole and len(state) == 1 and query.get("state") == state else None
