"""A verb at a controller's client (cli/dispatch.py hands it here where the fleet's record names a controller): a job's
verb asked as its method, followed to its end, drawn as at a computer (control/job/drawn.py), a deploy's listed machines
adopted here first (client/adopting.py), a destroy's saves collected (client/saves.py); cancel as job.cancel; logs <job>
--follow as job.follow; status, control, settings, vault, host, login, mcp and the logs' list as their modules ask them;
code run here (client/code.py); any other verb refused. An agents' server asks as its agent device, never code."""

from __future__ import annotations

import functools
import re
import secrets
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import IO, TYPE_CHECKING, Final, cast

from claude_vm.control.client import control, follow, state, transport
from claude_vm.control.job import drawn
from claude_vm.schema import check, printer
from claude_vm.schema.words import EXITS, NOT_YET_READ, VERBS, Line, Verb

if TYPE_CHECKING:
    from claude_vm.cli.before import RunWords
    from claude_vm.fleet.paths import Home
    from claude_vm.fleet.record import FleetRecord

REQUEST_ID: Final = "request_id"
JOB_OWN: Final = "job."
DECLARING: Final = frozenset({"deploy", "destroy"})
JOB: Final = VERBS["cancel"].words.field if VERBS["cancel"].words else ""
JOBS: Final = frozenset({"deploy", "destroy"})
READS: Final = frozenset({"status"})
DEPLOY: Final = "deploy"
# §16.11
OFFERED: Final = "offered"
OFFER_CAN: Final = "can"
OFFER_LEFT: Final = "left"
OFFER_MADE: Final = "made"
CONTROL: Final = "control"
MCP: Final = "mcp"
CODE: Final = "code"
CANCEL: Final = "cancel"
LOGS: Final = "logs"
AGENTS_CODE: Final = (
    "error: code is refused to an agents' server at a client of the controller {controller}: it opens a person's"
    " editor with the editor device enrolled at this computer, which an agent device is not. Nothing was run"
)
UNNAMED: Final = (
    "error: a job to stop is named at a client of the controller {controller}, which runs more than one: {logs} lists"
    " them. Nothing was asked of it"
)
EXIT_OF: Final = {
    "succeeded": EXITS["done"],
    "failed": EXITS["failed"],
    "cancelled": EXITS["cancelled"],
    "declined": EXITS["refused"],
    "lost": EXITS["failed"],
}
NOT_YET: Final = "error: {command} is not built yet at a client of the controller {controller}: nothing was asked of it"
UNKNOWN: Final = "error: the controller {controller}, release {release}, does not run {command}: nothing was run"
REFUSED: Final = "error: the controller refused {command}: {message}"
HELD: Final = "error: the controller refused {command}: {message} (job {holder} holds it)"
UNTYPED: Final = (
    "error: a destroy at a controller needs the names typed: run it at a terminal, or add --confirm=<names>, as {line}"
    " does: nothing was asked of the controller {controller}"
)
TEMPLATE_BUILT: Final = (
    "error: the controller refused {command}: job {holder}, the golden image's build on {host}, holds that host's base"
    " template while it may build it again; it ends by itself, and {command} runs once it has"
)
UNREAD_NAMED: Final = (
    "error: the controller refused {command}: {names} {be} not among the VMs its newest status read of {host} found:"
    f" {NOT_YET_READ}"
)
ELSEWHERE_NAMED: Final = (
    "error: the controller refused {command}: {names} {be} not among the VMs of {host}, the host it runs against, but"
    " its status reads found {them} on another host: name that host with --host"
)
LISTED_NAMED: Final = "error: the controller refused {command}: {listed}"
TEMPLATE_HELD: Final = (
    "error: the controller refused {command}: job {holder}, a run of {kind}, holds the base template of {host}; ask"
    " again once it has ended: {follow}"
)
DETACHED: Final = "Job {id} runs on the controller {controller}. Follow it: {follow}"
STOPPED: Final = "Stopped following job {id}: it goes on. Follow it again: {follow}"
UNASKED: Final = "Stopped before {command} was asked of the controller: nothing was asked of it"
AWAITS: Final = (
    "error: {command} waits for a person's approval {approval} on the controller {controller}: a person approves it at"
    " {link} or at a terminal, and an agent cannot. Whether it is approved, and its job once it is: {read}"
)
TOOL_READS: Final = "the agents' server's approval_read tool, with approval_id {approval}"
UNKNOWN_JOB: Final = (
    "error: the connection to the controller ended after {command} was asked of it ({why}): it may run there, and its"
    " job is not known here"
)
UNKNOWN_SKEWED: Final = (
    "error: {command} was asked of the controller before its release changed, and may run there; its job is not known"
    " here"
)
CANCEL_LOST: Final = (
    "error: the connection to the controller ended while the stop of job {id} was asked ({why}): whether it was asked"
    " is not known here. Follow it: {follow}"
)
UNKNOWN_STOPPED: Final = "Stopped: {command} was asked of the controller and may run there; its job is not known here"
UNSAID: Final = "Stopped: what {command} asked of the controller is not known here"
# §16.11
ASK_AGAIN: Final = "Nothing ran: ask for it again: {command}"
CANCELLED: Final = "Stopping job {id} on the controller."
UNSENT: Final = "Job {id} is set to stop on the controller, but no stop has reached its run yet."
AGAIN: Final = "Job {id} goes on on the controller. Follow it again: {follow}"
LOST: Final = (
    "error: the connection to the controller ended while following job {id} ({why}): it goes on. Follow it again:"
    " {follow}"
)
APPROVAL: Final = re.compile(r"[0-9a-f]{32}")
WAIT_STOPPED: Final = "stopped"
LOST_WAIT: Final = "lost"
SPENT_CODE: Final = "approval.spent"
SPENT: Final = (
    "error: approval {approval} was given, but the controller {controller} began switching to another release as its"
    " job started: nothing was started, and the approval is spent; ask again"
)
UNWAITED: Final = (
    "Stopped waiting: approval {approval} still waits on the controller {controller}'s page, and its job starts there"
    " once a person approves it: {list} lists it then"
)
WAIT_LOST: Final = (
    "error: the connection to the controller ended while approval {approval} waited ({why}): its job starts there once"
    " a person approves it: {list} lists it then"
)

Connect = Callable[[state.Controller, Path], transport.Session]
Repair = Callable[[Mapping[str, str]], int | str]


def client(
    where: Home,
    record: FleetRecord,
    verb: Verb,
    run: RunWords,
    values: Mapping[str, object],
    *,
    environ: Mapping[str, str],
) -> int:
    """The verb run at the client of the controller record names, as its state folder in where says to reach it, a
    bootstrap key a hand-over left there removed first; control's --join, --rebuild, --retire and rekey run here, on
    this computer (retire_run.py, card L25c), and control with no option but the bootstrap's (MAKING) where the record
    still hands adopted machines over (handing_adopted); logs and cancel of a run of this computer's own here (own_job),
    and a deploy --detach that adopts here started detached (card L44d)."""
    from claude_vm.fleet import paths

    if verb.name == CONTROL and values.get(control.JOIN) is True:
        return control.joined(state.folder(where), record.controller, values=values)
    if verb.name == CONTROL and values.get("rebuild") not in (None, ""):
        from claude_vm.control import bootstrap

        return bootstrap.control(run, **values)
    control.unbootstrapped(state.folder(where), record.controller, sys.stderr)
    if verb.name in (LOGS, CANCEL) and own_job(where, values.get(JOB)):
        from claude_vm.runs import listing, stop

        job = cast("str", values.get(JOB))
        if verb.name == CANCEL:
            return stop.cancel(run, job=job)
        return listing.logs(run, job=job, follow=values.get("follow") is True, save=values.get("save") is True)
    if verb.name == CONTROL and (values.get("retire") is True or values.get("give_up") is True):
        from claude_vm.control import retire_run

        return retire_run.control(run, where, values, environ)
    if verb.name == CONTROL and values.get(control.WORD) == control.REKEY:
        from claude_vm.control import retire_run

        return retire_run.rekey(run, where, environ)
    if verb.name == CONTROL and handing_adopted(record) and all(name in control.MAKING for name in _named(values)):
        from claude_vm.control import bootstrap

        return bootstrap.adopted_again(run, where, record, environ)
    try:
        controller = state.switch(where, record, environ.get(state.AGENT_DEVICE))
    except state.Unenrolled as unenrolled:
        print(unenrolled, file=sys.stderr)
        return EXITS["refused"]
    assert controller is not None
    if verb.name == DEPLOY:
        from claude_vm.control.client import adopting

        whole = adopting.refused(where, controller, values, environ)
        if whole is not None:
            return whole
    unsent = None if agents_device(controller) else relisted(where, record, verb, values, environ)
    if unsent is not None:
        return unsent
    if verb.name == CONTROL and values.get(control.WORD) == control.TAKE:
        from claude_vm.control.client import taken

        return taken.word(controller, paths.control_dir(environ), where, environ)
    if verb.name == CODE and agents_device(controller):
        print(AGENTS_CODE.format(controller=record.controller), file=sys.stderr)
        return EXITS["refused"]
    if verb.name == CODE:
        from claude_vm.control.client import code

        return code.word(where, controller, paths.control_dir(environ), run, values, environ)
    browse = None if agents_device(controller) else control.browse
    if verb.name == DEPLOY:
        from claude_vm.control.client import adopting, repair

        offer = (
            None
            if agents_device(controller)
            else functools.partial(repair.offer, where, controller, paths.control_dir(environ), run, environ)
        )
        if run.detach and not run.detached_run and adopting.adopts(where, controller, values):
            from claude_vm.cli import dispatch
            from claude_vm.runs import detached, listing

            return detached.start(dispatch.started(listing.PROGRAM_ROOT), verb.name, run, values, environ)
        here = adopting.run(where, record, controller, run, values, environ)
        if here is not None:
            status, rest, job = here
            if rest is None:
                return status
            there = asked(controller, paths.control_dir(environ), verb, run, rest, browse=browse, repair=offer)
            worse = _worse(status, there)
            adopting.ended(job, rest.get("names"), there, worse, status)
            return worse
        return asked(controller, paths.control_dir(environ), verb, run, values, browse=browse, repair=offer)
    owing = handing_adopted(record) and not agents_device(controller)
    listed = record.handing_over.machines if owing and record.handing_over is not None else ()
    status = asked(controller, paths.control_dir(environ), verb, run, values, browse=browse, listed=listed)
    if verb.name == CONTROL and values.get(control.WORD) == control.REVIEWED and status == EXITS["done"]:
        if owing:
            from claude_vm.control import bootstrap

            return bootstrap.adopted_again(run, where, record, environ)
    if verb.name == LOGS and values.get(JOB) is None:
        from claude_vm.control.client import logs

        logs.own(where)
    return status


def own_job(where: Home, job: object) -> bool:
    """Whether job names a run of this computer's own (a deploy's adoption, a release: card L44d), which logs and
    cancel read here, never at the controller."""
    from claude_vm.fleet import paths
    from claude_vm.runs import job as jobs

    if not isinstance(job, str):
        return False
    try:
        return jobs.find(paths.jobs_dir(where), job) is not None
    except OSError:
        return False


def relisted(
    where: Home, record: FleetRecord, verb: Verb, values: Mapping[str, object], environ: Mapping[str, str]
) -> int | None:
    """Before verb at the controller, where its words name a machine (vm_name) and it is no read (--check, READS),
    the fleet's machines.yml sent where it differs from what the controller took (bootstrap._relisted; card L44c,
    review 703's M1, M3, L7): None to go on; the exit status where it was not sent, its why said."""
    from claude_vm.control import bootstrap
    from claude_vm.text import one_line

    words = verb.words
    if words is None or words.pattern != "vm_name" or values.get("check") is True or verb.name in READS:
        return None
    given = values.get(words.field)
    named = [given] if isinstance(given, str) else list(given) if isinstance(given, (list, tuple)) else []
    if not any(isinstance(each, str) and each for each in named):
        return None
    try:
        sent = bootstrap._relisted(where, record.controller, environ)
    except bootstrap.Refused as refused:
        print(f"error: {one_line(str(refused), None)}", file=sys.stderr)
        return EXITS["failed"]
    if sent:
        print(sent, file=sys.stderr)
    return None


def _sleeping(stopping: threading.Event) -> Callable[[float], None]:
    """An approval's wait between its reads that ends as a Ctrl-C once stopping is set."""

    def sleep(seconds: float) -> None:
        if stopping.wait(seconds):
            raise KeyboardInterrupt

    return sleep


def _worse(here: int, there: int) -> int:
    """The worse of a deploy's two exit statuses, its adoption here and its job at the controller (J6's order)."""
    for meaning in ("cancelled", "failed", "refused", "machine_refused", "left_out"):
        if EXITS[meaning] in (here, there):
            return EXITS[meaning]
    return EXITS["done"]


def handing_adopted(record: FleetRecord) -> bool:
    """Whether record names its controller and still hands machines over to it: adopted machines a first run left
    (card L20f) or a rebuild listed to prove again, which control run again hands over at this computer (review 663's
    H1), and control reviewed once it ends a rebuild's review (card L99a)."""
    over = record.handing_over
    return over is not None and over.controller == record.controller and bool(over.machines)


def _named(values: Mapping[str, object]) -> list[str]:
    """The options values gives: a run again goes to the adopted hand-over with none but the bootstrap's."""
    return [name for name, value in values.items() if value not in (None, False, "")]


def sent(verb: Verb, run: RunWords, values: Mapping[str, object], *, offered: bool = False) -> dict[str, object]:
    """The values a verb is asked of a controller with: each set, but the habits' own (printer.HABITS_OWN: default_vm,
    which no operation takes, its no names left for the controller's job to read as the computer's handler does), with
    OFFERED where offered, and the run's own options the verb takes."""
    plain = {name: value for name, value in values.items() if value is not None and name not in printer.HABITS_OWN}
    plain |= {OFFERED: OFFER_CAN} if offered else {}
    fields = {option.field for option in check.options_of(verb)}
    plain.update({name: value for name, value in _own(run).items() if value and name in fields})
    return plain


def asked(
    controller: state.Controller,
    control_dir: Path,
    verb: Verb,
    run: RunWords,
    values: Mapping[str, object],
    *,
    connect: Connect | None = None,
    out: IO[str] | None = None,
    err: IO[str] | None = None,
    browse: control.Browse | None = None,
    repair: Repair | None = None,
    stopping: threading.Event | None = None,
    listed: Sequence[str] = (),
) -> int:
    """verb asked of controller, each line said on out or err: the exit status the same run has at a computer. A
    request that waits for an approval says it, its page opened by browse, and is followed once approved, its wait
    ended as a Ctrl-C's once stopping is set (a detached run's cancel). Given repair (a computer's deploy, card L82),
    it is asked as one that can be offered its template's repair (OFFER_CAN): one offered (verbs.REPAIR) runs repair
    and is asked again with its answer, or ends with its exit status."""
    out, err = out or sys.stdout, err or sys.stderr
    command = Line(verb.name, host_flag="")
    plain = sent(verb, run, values, offered=repair is not None)
    if verb.name == "status":
        from claude_vm.control.client import status

        return status.asked(controller, control_dir, plain, connect=connect, out=out, err=err)
    if verb.name == CONTROL:
        return control.asked(
            controller, control_dir, plain, connect=connect, out=out, err=err, browse=browse, listed=listed
        )
    if verb.name == MCP:
        from claude_vm.control.client import agents

        return agents.asked(controller, control_dir, run, plain, connect=connect, out=out, err=err, browse=browse)
    if verb.name == "vault":
        from claude_vm.control.client import vault

        return vault.asked(controller, control_dir, plain, connect=connect, out=out, err=err)
    if verb.name == "host":
        from claude_vm.control.client import hosts

        return hosts.asked(controller, control_dir, plain, connect=connect, out=out, err=err)
    if verb.name == "login":
        from claude_vm.control.client import login

        agent = agents_device(controller)
        return login.asked(
            controller, control_dir, plain, connect=connect, out=out, err=err, agent=agent, detach=bool(run.detach)
        )
    job = plain.get(JOB)
    following = verb.name == "logs" and isinstance(job, str) and plain.get("follow") is True and not plain.get("save")
    if verb.name == "logs" and not following:
        from claude_vm.control.client import logs

        return logs.asked(controller, control_dir, plain, run, connect=connect, out=out, err=err)
    if verb.name == "settings":
        from claude_vm.control.client import settings

        return settings.asked(controller, control_dir, plain, run, connect=connect, out=out, err=err, browse=browse)
    if verb.name == CANCEL and not isinstance(job, str):
        logs = Line("logs", {}, host_flag="")
        print(printer.said(UNNAMED, {"controller": controller.controller, "logs": logs}), file=err)
        return EXITS["refused"]
    if verb.name not in JOBS and not following and verb.name != CANCEL:
        print(printer.said(NOT_YET, {"command": command, "controller": controller.controller}), file=err)
        return EXITS["refused"]
    names = plain.get("names")
    if verb.name == "destroy" and plain.get("confirm") is None and names and not agents_device(controller):
        typed = _typed(controller, [str(name) for name in cast("list[object]", names)], plain, err)
        if isinstance(typed, int):
            return typed
        plain = {**plain, "confirm": typed}
    made: list[transport.Session] = []

    def reopen() -> transport.Session:
        made.append((connect or transport.connect)(controller, control_dir))
        return made[-1]

    try:
        session = reopen()
    except (KeyboardInterrupt, transport.Skewed, transport.Lost) as cause:
        return _unasked(cause, command, controller, err)
    ended: follow.Followed | None = None
    drawer = Drawer(out, err, run.verbosity, declaring=verb.name in DECLARING)
    saved: list[Mapping[str, object]] = []

    def draw(event: Mapping[str, object]) -> None:
        if verb.name == "destroy" and event.get("kind") == drawn.SAVED:
            saved.append(event)
        drawer.draw(event)

    try:
        if verb.name == "cancel" and isinstance(job, str):
            return _stop(session, job, controller, out, err)
        cancel = False
        if not following:
            try:
                try:
                    job, session, cancel = _start(
                        verb.name, {**plain, REQUEST_ID: secrets.token_hex(16)}, session, reopen
                    )
                except transport.Answered as answered:
                    again = _repaired(answered, repair, plain)
                    if isinstance(again, int):
                        return again
                    plain = again
                    job, session, cancel = _start(
                        verb.name, {**plain, REQUEST_ID: secrets.token_hex(16)}, session, reopen
                    )
            except transport.Answered as answered:
                approval = answered.facts.get(control.APPROVAL)
                if (
                    answered.code != control.REQUIRED
                    or not isinstance(approval, str)
                    or not APPROVAL.fullmatch(approval)
                    or agents_device(controller)
                ):
                    raise
                print(control.waits(approval, answered.facts.get("link"), controller.controller, browse), file=err)
                if stopping is None:
                    job, session = _approved(approval, made[-1], reopen)
                else:
                    job, session = _approved(approval, made[-1], reopen, sleep=_sleeping(stopping))
            if run.detach or run.detached_run:
                stopped = _stop(session, job, controller, err, err) if cancel else None
                named = {"id": job, "controller": controller.controller, "follow": _again(job)}
                print(printer.said(DETACHED, named), file=out)
                if stopped is None:
                    return EXITS["done"]
                return EXITS["cancelled"] if stopped == EXITS["done"] else stopped
        assert isinstance(job, str)
        drawer.named = job
        ended = follow.follow(job, draw, reopen, session, cancel=cancel, say=lambda line: print(line, file=err))
    except Unasked as unasked:
        return _unasked(unasked.cause, command, controller, err)
    except Unapproved as unapproved:
        return _unapproved(unapproved, controller, err)
    except Unknown as unknown:
        if unknown.skewed:
            print(unknown.why, file=err)
            print(printer.said(UNKNOWN_SKEWED, {"command": command}), file=err)
            return EXITS["failed"]
        if unknown.why:
            print(printer.said(UNKNOWN_JOB, {"command": command, "why": unknown.why}), file=err)
            return EXITS["failed"]
        print(printer.said(UNKNOWN_STOPPED, {"command": command}), file=err)
        return EXITS["cancelled"]
    except KeyboardInterrupt:
        print(printer.said(UNSAID, {"command": command}), file=err)
        return EXITS["cancelled"]
    except transport.Answered as answered:
        print(awaits(answered, command, controller) or refusal(answered, command, controller, session), file=err)
        return EXITS["refused"]
    except transport.Lost as lost:
        print(printer.said(UNKNOWN_JOB, {"command": command, "why": lost.why}), file=err)
        return EXITS["failed"]
    finally:
        drawer.close()
        for each in made:
            if ended is not None and ended.stopped:
                each.end()
            else:
                each.close()
    assert ended is not None
    if ended.stopped:
        print(printer.said(STOPPED, {"id": job, "follow": _again(job)}), file=err)
        return EXITS["cancelled"]
    if ended.skewed:
        print(ended.skewed, file=err)
        print(printer.said(AGAIN, {"id": job, "follow": _again(job)}), file=err)
        return EXITS["refused"]
    if ended.lost:
        print(printer.said(LOST, {"id": job, "why": ended.lost, "follow": _again(job)}), file=err)
        return EXITS["failed"]
    if saved:
        collected(controller, control_dir, saved, err)
    if drawer.unstarted and ended.state == "failed":
        print(printer.said(ASK_AGAIN, {"command": command}), file=err)
    if drawer.exit is not None and ended.state in EXIT_OF and ended.state != "lost":
        return drawer.exit
    return EXIT_OF[ended.state] if ended.state in EXIT_OF else EXITS["failed"]


def collected(controller: state.Controller, control_dir: Path, saved: list[Mapping[str, object]], err: IO[str]) -> None:
    """Each save a destroy's job said, collected into this computer's destroy_sessions_dir (control/client/saves.py); a
    Ctrl-C stops it, those not yet collected left waiting."""
    from claude_vm.control.client import saves

    try:
        root = saves.root()
    except ValueError as error:
        print(f"error: {error}: the saves wait on the controller", file=err)
        return
    try:
        saves.after(controller, control_dir, saved, root, err=err)
    except KeyboardInterrupt:
        print(saves.STOPPED, file=err)


def _repaired(answered: transport.Answered, repair: Repair | None, plain: dict[str, object]) -> dict[str, object] | int:
    """What a deploy answered is asked again with: plain without OFFERED where the controller does not take it (an
    earlier release's), with repair's answer where answered offers the template's repair (verbs.REPAIR); the exit
    status repair ends the run with; answered raised again otherwise."""
    from claude_vm.control.job import verbs

    if answered.code == f"{DEPLOY}:unknown" and plain.get(OFFERED) == OFFER_CAN:
        return {name: value for name, value in plain.items() if name != OFFERED}
    if answered.code != f"{DEPLOY}.{verbs.REPAIR}" or repair is None:
        raise answered
    ran = repair(answered.facts)
    return ran if isinstance(ran, int) else {**plain, OFFERED: ran}


class Unknown(Exception):
    """A start asked of the controller whose job is not known here: why the connection ended (skewed: the sentence of
    a reopen that met another schema), or empty where a second Ctrl-C stopped the asking."""

    def __init__(self, why: str, *, skewed: bool = False) -> None:
        super().__init__(why)
        self.why = why
        self.skewed = skewed


class Unasked(Exception):
    """A start no write of which reached ssh: what ended it (a Ctrl-C, Skewed or Lost), said as at the first connect."""

    def __init__(self, cause: BaseException) -> None:
        super().__init__(str(cause))
        self.cause = cause


def _start(
    method: str,
    params: Mapping[str, object],
    session: transport.Session,
    reopen: Callable[[], transport.Session],
    tries: int = follow.TRIES,
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[str, transport.Session, bool]:
    """method asked on session, and again with the same request_id on a new one where the connection ended or a Ctrl-C
    came before its answer (the service answers a repeat with the same job): the job's ID, the session it was answered
    on, and whether a first Ctrl-C was pressed. Unasked while no write has reached ssh; once one has, Unknown once
    TRIES reopens fail, at a reopen of another schema, or at a second Ctrl-C."""
    current: transport.Session | None = session
    interrupts, left, pause, written = 0, tries, 0.0, False
    while True:
        try:
            if pause:
                pause, waited = 0.0, pause
                sleep(waited)
            if current is None:
                current = reopen()
            sent = current.send(method, params)
            written = True
            answer = current.answer(sent)
            job = answer.get("id") if isinstance(answer, dict) else None
            if not isinstance(job, str):
                raise transport.Lost(f"{method} was not answered with a job's ID")
            return job, current, interrupts > 0
        except KeyboardInterrupt as interrupt:
            if current is not None:
                current.end()
            current = None
            if not written:
                raise Unasked(interrupt) from None
            interrupts += 1
            if interrupts > 1:
                raise Unknown("") from None
        except transport.Skewed as skewed:
            if not written:
                raise Unasked(skewed) from None
            raise Unknown(str(skewed), skewed=True) from None
        except transport.Lost as lost:
            if current is not None:
                current.end()
            current = None
            if left <= 0:
                raise (Unknown(lost.why) if written else Unasked(lost)) from None
            pause = follow.BACKOFF * 2 ** (tries - left)
            left -= 1


class Unapproved(Exception):
    """An approval a start waits for that gave no job: expired or another's (approval.unknown), refused, spent, or
    left by a Ctrl-C or a connection that did not come back (why)."""

    def __init__(self, approval: str, code: str, why: str = "") -> None:
        super().__init__(approval)
        self.approval = approval
        self.code = code
        self.why = why


def _approved(
    approval: str,
    session: transport.Session,
    reopen: Callable[[], transport.Session],
    tries: int = follow.TRIES,
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[str, transport.Session]:
    """The job approval admits once a person gives it, read with approval.read every POLL seconds, and the session it
    was read on; Unapproved where it expires, is refused or spent, at a Ctrl-C, or once TRIES reopens in a row fail."""
    current: transport.Session | None = session
    left = tries
    while True:
        try:
            sleep(control.POLL)
            current = current or reopen()
            answer = current.call(control.READ, {control.APPROVAL: approval})
        except KeyboardInterrupt:
            raise Unapproved(approval, WAIT_STOPPED) from None
        except transport.Answered as answered:
            raise Unapproved(approval, answered.code) from None
        except transport.Skewed as skewed:
            raise Unapproved(approval, LOST_WAIT, str(skewed)) from None
        except transport.Lost as lost:
            if current is not None:
                current.end()
            current = None
            if left <= 0:
                raise Unapproved(approval, LOST_WAIT, lost.why) from None
            left -= 1
            continue
        left = tries
        if isinstance(answer, dict) and answer.get("state") == control.REFUSED_STATE:
            raise Unapproved(approval, control.REFUSAL)
        if not isinstance(answer, dict) or answer.get("state") != control.APPROVED:
            continue
        job = answer.get("job_id")
        if answer.get("refused") is not None or not isinstance(job, str):
            raise Unapproved(approval, str(answer.get("refused") or SPENT_CODE))
        return job, current


def _unapproved(unapproved: Unapproved, controller: state.Controller, err: IO[str]) -> int:
    """Said where a start's approval gave no job: its exit status."""
    named = {"approval": unapproved.approval, "controller": controller.controller, "list": Line("logs", host_flag="")}
    if unapproved.code == WAIT_STOPPED:
        print(printer.said(UNWAITED, named), file=err)
        return EXITS["cancelled"]
    if unapproved.code == LOST_WAIT:
        print(printer.said(WAIT_LOST, {**named, "why": unapproved.why}), file=err)
        return EXITS["failed"]
    if unapproved.code == control.UNKNOWN_APPROVAL:
        print(control.EXPIRED.format(**named), file=err)
        return EXITS["refused"]
    if unapproved.code == control.REFUSAL:
        print(control.REFUSED_APPROVAL.format(**named), file=err)
        return EXITS["refused"]
    print(SPENT.format(**named), file=err)
    return EXITS["refused"]


def _own(run: RunWords) -> dict[str, object]:
    """The run's own words a verb's operation takes as its arguments: --set and -v."""
    return {"set": list(run.set), "verbosity": run.verbosity}


def _unasked(cause: BaseException, command: Line, controller: state.Controller, err: IO[str]) -> int:
    """Said where nothing reached the controller: a Ctrl-C, another schema, or a connection that never opened."""
    if isinstance(cause, transport.Skewed):
        print(cause, file=err)
        return EXITS["refused"]
    if isinstance(cause, transport.Lost):
        print(_unreached(controller, cause), file=err)
        return EXITS["refused"]
    print(printer.said(UNASKED, {"command": command}), file=err)
    return EXITS["cancelled"]


def _stop(session: transport.Session, job: str, controller: state.Controller, out: IO[str], err: IO[str]) -> int:
    """job.cancel asked of job, said on out: whether the stop reached its run; a drop said as such, with the follow."""
    try:
        answer = session.call(follow.CANCEL, {"id": job})
    except transport.Lost as lost:
        print(printer.said(CANCEL_LOST, {"id": job, "why": lost.why, "follow": _again(job)}), file=err)
        return EXITS["failed"]
    except transport.Answered as answered:
        print(refusal(answered, Line("cancel", {JOB: job}), controller, session), file=err)
        return EXITS["refused"]
    sent = isinstance(answer, dict) and answer.get("sent") is True
    print(printer.said(CANCELLED if sent else UNSENT, {"id": job}), file=out)
    return EXITS["done"]


def _unreached(controller: state.Controller, lost: transport.Lost) -> str:
    return transport.unreachable(controller, lost.why)


def _again(job: str) -> Line:
    return Line("logs", {JOB: job, "follow": True})


def _typed(controller: state.Controller, names: list[str], plain: Mapping[str, object], err: IO[str]) -> str | int:
    """A person's destroy at a controller, which takes the names as typed (approvals' confirm): asked at the terminal,
    as a computer's destroy_confirm "names" asks, and held to names; with no terminal, refused before any call, saying
    --confirm (card L88/L21, found live at L43's sitting)."""
    from claude_vm.engine import destroy
    from claude_vm.runs import ask

    if ask.terminal() is None:
        line = Line("destroy", {"names": names, "confirm": ",".join(names)}, host_flag="")
        print(printer.said(UNTYPED, {"line": line, "controller": controller.controller}), file=err)
        return EXITS["refused"]
    host = plain.get("host")
    print(destroy.question(names, host if isinstance(host, str) else "", "names"), end=" ", file=err, flush=True)
    answer = sys.stdin.readline()
    why = destroy.answered(answer, names, "names")
    if why is not None:
        print(destroy.DECLINED + why, file=err)
        return EXITS["refused"]
    return answer.strip()


def agents_device(controller: state.Controller) -> bool:
    """Whether controller is an agents' server's agent device's (state.switch's controller/agents/<device>/)."""
    return controller.folder.parent.name == state.AGENTS


def awaits(answered: transport.Answered, command: Line, controller: state.Controller) -> str:
    """Where an agent device's command waits for a person's approval, the one line that says it, with no page opened
    and no wait: the approval's ID, its link and the tool that reads it; "" for any other refusal or asker."""
    from claude_vm.text import one_line

    approval = answered.facts.get(control.APPROVAL)
    if answered.code != control.REQUIRED or not (isinstance(approval, str) and APPROVAL.fullmatch(approval)):
        return ""
    if not agents_device(controller):
        return ""
    named = {"command": command, "approval": approval, "controller": controller.controller}
    read = TOOL_READS.format(approval=approval)
    return printer.said(AWAITS, {**named, "link": one_line(answered.facts.get("link"), 200), "read": read})


def refusal(
    answered: transport.Answered, command: Line, controller: state.Controller, session: transport.Session
) -> str:
    """The one line a refusal of command is said in, the controller's words in it each one line of plain text; a
    method the controller does not know said as its release not running the verb."""
    from claude_vm.text import one_line

    if answered.code == "method.unknown":
        named = {"controller": controller.controller, "release": session.hello.release, "command": command}
        return printer.said(UNKNOWN, named)
    from claude_vm.control import names
    from claude_vm.control.job import images

    holder, resource, kind = (answered.facts.get(name) for name in ("holder", "resource", "kind"))
    message = one_line(transport.told(answered), 400)
    filled = {"command": command, "message": message, "holder": one_line(holder, 64) if holder else holder}
    named = _placed_said(answered, command)
    if named is not None:
        return named
    head, _, host = str(resource or "").partition(":")
    if holder and host and images.TEMPLATE.format(host=host) == resource and head:
        if kind == names.BUILD_IMAGES:
            return printer.said(TEMPLATE_BUILT, {**filled, "host": one_line(host, 64)})
        known = one_line(str(kind), 64) if kind else "another kind"
        held = {"host": one_line(host, 64), "kind": known, "follow": _again(one_line(str(holder), 64))}
        return printer.said(TEMPLATE_HELD, {**filled, **held})
    return printer.said(HELD if holder else REFUSED, filled)


def _placed_said(answered: transport.Answered, command: Line) -> str | None:
    """A destroy's names refused at the ask (card L88, review 728's M1) said with the names and the host its facts
    give; None for any other refusal."""
    from claude_vm.control.service import approvals
    from claude_vm.engine import fleet
    from claude_vm.text import one_line

    names, host = answered.facts.get("names"), answered.facts.get("host")
    given = [one_line(each, 64) for each in names.split(", ")] if isinstance(names, str) and names else []
    if not given:
        return None
    if answered.code == approvals.LISTED_NAMED:
        return printer.said(LISTED_NAMED, {"command": command, "listed": fleet.listed_destroy(given)})
    sentence = {approvals.NOT_READ: UNREAD_NAMED, approvals.ELSEWHERE: ELSEWHERE_NAMED}.get(answered.code)
    if sentence is None or not isinstance(host, str):
        return None
    one = len(given) == 1
    filled: dict[str, object] = {"names": ", ".join(given), "be": "is" if one else "are"}
    filled["them"] = "it" if one else "them"
    filled.update({"command": command, "host": one_line(host, 64)})
    return printer.said(sentence, filled)


class _Replayed:
    """A job's run as the client's view reads it (runs/live.py's Live): its folder a name no other view has, its record
    when its run began, and its listener, handed each of the run's events as the client draws it."""

    def __init__(self, job: str, started: float) -> None:
        self.id, self.folder, self.started = job, f"/{job}.controller", started
        self.listeners: list[Callable[[object], None]] = []

    def read(self) -> dict[str, object]:
        return {"started": self.started}

    def listen(self, listener: Callable[[object], None]) -> None:
        self.listeners.append(listener)


class Drawer:
    """A followed job's events drawn on out and err: once the job declares its run, by runs/live.py's view as at the
    computer; each line the run said on its stream; its exit status kept from its end, after which nothing is drawn;
    before, or for a job that declares none, each event as a run with -v says it (runs/live.py's streamed), but the
    job's own (JOB_OWN) for a verb that declares its run (declaring)."""

    def __init__(
        self,
        out: IO[str],
        err: IO[str],
        verbosity: int = 0,
        clock: Callable[[], float] = time.monotonic,
        *,
        declaring: bool = False,
    ) -> None:
        self.out, self.err, self.verbosity, self.clock, self.declaring = out, err, verbosity, clock, declaring
        self.named = ""
        self.view: object | None = None
        self.job: _Replayed | None = None
        self.exit: int | None = None
        self.unstarted = False

    def draw(self, event: Mapping[str, object]) -> None:
        from claude_vm.runs import job as jobs
        from claude_vm.runs import live
        from claude_vm.text import one_line

        when, kind, machine, text, data = (event.get(name) for name in ("time", "kind", "machine", "text", "data"))
        if not isinstance(kind, str) or not isinstance(text, str) or not isinstance(data, dict):
            return
        if machine is not None and not isinstance(machine, str):
            return
        moment = float(when) if isinstance(when, (int, float)) and not isinstance(when, bool) else 0.0
        given = {str(key): value for key, value in data.items()}
        if self.exit is not None:
            return
        if kind == "end" and machine is None and given.get("code") == drawn.UNSTARTED:
            self.unstarted = True
        if kind == drawn.DECLARED and self.view is None:
            self._declared(moment, given)
            return
        if self.declaring and kind.startswith(JOB_OWN):
            return
        if kind == drawn.SAID and given.get("stream") in drawn.STREAMS:
            stream = self.out if given["stream"] == drawn.STREAMS[0] else self._errors()
            print(text, file=stream, flush=True)
            return
        if kind == "end" and machine is None and type(given.get("exit")) is int and self.exit is None:
            self.exit = int(given["exit"])  # type: ignore[arg-type]
            if self.job is None:
                return
        if self.job is None:
            named = None if machine is None else one_line(machine, None)
            clean = {one_line(key, None): value for key, value in given.items()}
            said = live.streamed(jobs.Event(moment, one_line(kind, None), named, text, clean))
            print(said, file=self.out, flush=True)
            return
        if kind not in jobs.KINDS:
            return
        for listener in self.job.listeners:
            listener(jobs.Event(moment, kind, machine, text, given))

    def close(self) -> None:
        """The view's region gone where the follow ended before the run did."""
        from claude_vm.runs import live

        if isinstance(self.view, live.Live) and not self.view.ended:
            self.view.close()

    def _declared(self, moment: float, given: Mapping[str, object]) -> None:
        from claude_vm.runs import job as jobs
        from claude_vm.runs import live

        drawing = drawn.read(given)
        if drawing is None:
            return
        self.job = _Replayed(self.named, moment if drawing.started is None else drawing.started)
        self.view = live.Live(
            cast("jobs.Job", self.job),
            drawing.declared,
            self.out,
            verbosity=self.verbosity,
            title=drawing.title,
            host=drawing.host,
            check=drawing.check,
            clock=self.clock,
        )

    def _errors(self) -> IO[str]:
        import sys

        from claude_vm.runs import live

        if isinstance(self.view, live.Live) and self.view.mode == live.LIVE:
            return sys.stderr
        return self.err
