"""Claude Code's sign-in kept waiting on a machine by today's keeper (card F16a, the add-on's: L27's sign-in from any
device; docs/architecture/engine/10-guest.md §16.10): the helper's signin-* verbs run as the machine's account, the code
handed to the attempt's pipe by WRITER, a plain command that takes it on its standard input alone. `start`, `complete`
and `end` each return the attempt's `claude.Signin`, never its code, and hand `told` each state it enters. No workflow
of 3.0 calls this module."""

from __future__ import annotations

import dataclasses
import math
import uuid
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING

from claude_vm import desktop, text
from claude_vm.fleet import paths
from claude_vm.guest import bundle, remote
from claude_vm.guest.layer2.step import Failed
from claude_vm.guest.signin import claude
from claude_vm.secret import Secret, struck_all
from claude_vm.ssh import runner

if TYPE_CHECKING:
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
WRITTEN, NOT_THIS, ENDED, NOT_A_PIPE, NO_LINE = 0, 3, 4, 5, 6
DONE, IN_THE_WAY = 0, 4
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
OTHER_NOW = "the sign-in waiting there is not this one"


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
    ctx: Context, step: str, asked: Mapping[str, object], seconds: float, python: str
) -> tuple[int | None, dict[str, object], str]:
    """The helper's signin-<step> run as the machine's account: DONE or IN_THE_WAY and its one document, or why
    there is none."""
    limits = runner.Limits(seconds=seconds)
    verb = f"signin-{step}"
    answer = await remote.helper(
        ctx.job, ctx.target, verb, [], asked=dict(asked), as_root=False, limits=limits, env=ctx.env, python=python
    )
    if isinstance(answer, remote.NotAnswered):
        return None, {}, answer.why
    if isinstance(answer, remote.NotRun):
        return None, {}, answer.said
    document = answer.lines[-1] if answer.lines else None
    if not isinstance(document, dict):
        return None, {}, f"the helper's {verb} answered with no document" + (f": {answer.said}" if answer.said else "")
    if answer.status in (DONE, IN_THE_WAY) and not isinstance(document.get("error"), str):
        return answer.status, document, ""
    error = document.get("error")
    return None, {}, str(error) if isinstance(error, str) else f"the helper's {verb} exited {answer.status}"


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
    desktop.controller_run, by default): `waiting` with its pages, or `failed` with why, an earlier attempt still
    waiting refused unless its run is gone (refused), when it is ended first."""
    signin = _told(told, claude.Signin(uuid.uuid4().hex, str(ctx.target.identity), ctx.machine, "starting"))
    try:
        bound = claude.bounds(ctx.settings)
    except Failed as failed:
        return _to(told, signin, "failed", said=f"{ctx.machine}: {failed}")
    found, why = await claude.find(ctx)
    if not found:
        return _to(told, signin, "failed", said=why)
    run = dict(desktop.controller_run() if record is None else record)
    asked = {
        "id": signin.id,
        "files": FILES,
        "claude": found,
        "words": list(bound.words),
        "record": run,
        "lasts": _lasts(bound),
        "page": claude.PAGE_SECONDS,
        "full": claude.FULL_SECONDS,
    }
    seconds = claude.PAGE_SECONDS + claude.FULL_SECONDS + STEP_SECONDS
    status, document, why = await _verb(ctx, "start", asked, seconds, python)
    if status == IN_THE_WAY:
        found = document.get("other")
        other = found if isinstance(found, dict) else {}
        pid, said, ident = other.get("pid"), other.get("run"), other.get("id")
        why = refused(ctx.machine, pid if isinstance(pid, int) else 0, str(said or ""), _lasts(bound))
        if why or not isinstance(ident, str) or not ident:
            return _to(told, signin, "failed", said=why or NOT_ENDED.format(machine=ctx.machine, pid=pid))
        await _verb(ctx, "end", {"id": ident, "files": FILES}, END_SECONDS, python)
        status, document, why = await _verb(ctx, "start", asked, seconds, python)
        if status == IN_THE_WAY:
            return _to(told, signin, "failed", said=NOT_ENDED.format(machine=ctx.machine, pid=pid))
    if why:
        return _to(told, signin, "failed", said=NOT_KEPT.format(machine=ctx.machine, why=why))
    lines = _lines(document)
    pages = claude.pages(lines)
    if document.get("ended") is not None:
        await _verb(ctx, "end", {"id": signin.id, "files": FILES}, END_SECONDS, python)
        quoting = claude.GONE if pages.page else claude.NOT_STARTED
        return _to(told, signin, "failed", said=f"{ctx.machine}: {quoting}: {_said(lines) or 'it exited'}")
    if not (pages.page or pages.full_page):
        await _verb(ctx, "end", {"id": signin.id, "files": FILES}, END_SECONDS, python)
        within = f"claude gave no sign-in page within {claude.PAGE_SECONDS:g} seconds"
        return _to(told, signin, "failed", said=f"{ctx.machine}: {within}")
    said = f"{ctx.machine}: {claude.NOT_OFFERED}" if pages.refused else ""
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
    """code, the pasted code, on the run's redaction list, handed by WRITER as one line to the attempt's pipe where it
    is still the one waiting and the pipe is one, and claude's answer read: `signed_in`, `waiting` with again, `failed`
    or `cancelled`, its files then removed. An attempt not `waiting` is returned as it is, nothing sent."""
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
    """The attempt ended on its machine by its recorded pid, only while that is still its claude, and its files
    removed: `cancelled`; where claude had ended by itself, what its end says. Another attempt's is never touched; an
    attempt already over is returned as it is."""
    if signin.state not in ("starting", "waiting"):
        return signin
    answered, document, why = await _verb(ctx, "end", {"id": signin.id, "files": FILES}, END_SECONDS, python)
    if why:
        return _to(told, signin, "failed", said=NOT_KEPT.format(machine=signin.machine, why=why))
    status = document.get("status")
    if answered == IN_THE_WAY or document.get("ended") is True or status is None:
        return _to(told, signin, "cancelled")
    return await _settled(ctx, signin, status, _said(_lines(document)), told, python)
