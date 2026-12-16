"""A verb at a controller's client (cli/dispatch.py hands it here where the fleet's record names a controller): a job's
verb asked as its method with a fresh request_id and followed to its end, exiting as the same run would at the
computer; cancel as job.cancel; logs <job> --follow as job.follow; any other verb refused in one sentence (§16.11)."""

from __future__ import annotations

import secrets
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import IO, TYPE_CHECKING, Final

from claude_vm.control.client import follow, state, transport
from claude_vm.schema import check, printer
from claude_vm.schema.words import EXITS, VERBS, Line, Verb

if TYPE_CHECKING:
    from claude_vm.cli.before import RunWords
    from claude_vm.fleet.paths import Home
    from claude_vm.fleet.record import FleetRecord

REQUEST_ID: Final = "request_id"
JOB: Final = VERBS["cancel"].words.field if VERBS["cancel"].words else ""
JOBS: Final = frozenset({"deploy", "destroy", "login", "release"})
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
DETACHED: Final = "Job {id} runs on the controller {controller}. Follow it: {follow}"
STOPPED: Final = "Stopped following job {id}: it goes on. Follow it again: {follow}"
LOST: Final = (
    "error: the connection to the controller ended while following job {id} ({why}): it goes on. Follow it again:"
    " {follow}"
)

Connect = Callable[[state.Controller, Path], transport.Session]


def client(
    where: Home,
    record: FleetRecord,
    verb: Verb,
    run: RunWords,
    values: Mapping[str, object],
    *,
    environ: Mapping[str, str],
) -> int:
    """The verb run at the client of the controller record names, as its state folder in where says to reach it."""
    from claude_vm.fleet import paths

    try:
        controller = state.switch(where, record)
    except state.Unenrolled as unenrolled:
        print(unenrolled, file=sys.stderr)
        return EXITS["refused"]
    assert controller is not None
    return asked(controller, paths.control_dir(environ), verb, run, values)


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
) -> int:
    """verb asked of controller, each line said on out or err: the exit status the same run has at a computer."""
    out, err = out or sys.stdout, err or sys.stderr
    command = Line(verb.name, host_flag="")
    plain = {name: value for name, value in values.items() if value is not None}
    fields = {option.field for option in check.options_of(verb)}
    plain.update({name: value for name, value in _own(run).items() if value and name in fields})
    job = plain.get(JOB)
    following = verb.name == "logs" and isinstance(job, str) and plain.get("follow") is True and not plain.get("save")
    if verb.name not in JOBS and not following and not (verb.name == "cancel" and isinstance(job, str)):
        print(printer.said(NOT_YET, {"command": command, "controller": controller.controller}), file=err)
        return EXITS["refused"]
    opened = connect or (lambda reached, folder: transport.connect(reached, folder))
    try:
        session = opened(controller, control_dir)
    except transport.Skewed as skewed:
        print(skewed, file=err)
        return EXITS["refused"]
    except transport.Lost as lost:
        print(_unreached(controller, lost), file=err)
        return EXITS["refused"]
    ended: follow.Followed | None = None
    try:
        if verb.name == "cancel" and isinstance(job, str):
            session.call(follow.CANCEL, {"id": job})
            return EXITS["done"]
        if not following:
            answer = session.call(verb.name, {**plain, REQUEST_ID: secrets.token_hex(16)})
            job = answer.get("id") if isinstance(answer, dict) else None
            if not isinstance(job, str):
                raise transport.Lost(f"{verb.name} was not answered with a job's ID")
            if run.detach:
                named = {"id": job, "controller": controller.controller, "follow": _again(job)}
                print(printer.said(DETACHED, named), file=out)
                return EXITS["done"]
        assert isinstance(job, str)
        ended = follow.follow(
            job,
            _drawn(out),
            lambda: opened(controller, control_dir),
            session,
            say=lambda line: print(line, file=err),
        )
    except transport.Answered as answered:
        print(_refusal(answered, command, controller, session), file=err)
        return EXITS["refused"]
    except transport.Lost as lost:
        print(_unreached(controller, lost), file=err)
        return EXITS["refused"]
    finally:
        session.close()
    if ended is None:
        return EXITS["failed"]
    if ended.stopped:
        print(printer.said(STOPPED, {"id": job, "follow": _again(job)}), file=err)
        return EXITS["cancelled"]
    if ended.lost:
        print(printer.said(LOST, {"id": job, "why": ended.lost, "follow": _again(job)}), file=err)
        return EXITS["failed"]
    return EXIT_OF.get(ended.state or "", EXITS["failed"])


def _own(run: RunWords) -> dict[str, object]:
    """The run's own words a verb's operation takes as its arguments: --set and -v."""
    return {"set": list(run.set), "verbosity": run.verbosity}


def _unreached(controller: state.Controller, lost: transport.Lost) -> str:
    return transport.UNREACHABLE.format(controller=controller.controller, address=controller.address, why=lost.why)


def _again(job: str) -> Line:
    return Line("logs", {JOB: job, "follow": True})


def _refusal(
    answered: transport.Answered, command: Line, controller: state.Controller, session: transport.Session
) -> str:
    if answered.code == "method.unknown":
        named = {"controller": controller.controller, "release": session.hello.release, "command": command}
        return printer.said(UNKNOWN, named)
    holder = answered.facts.get("holder")
    filled = {"command": command, "message": answered.message, "holder": holder}
    return printer.said(HELD if holder else REFUSED, filled)


def _drawn(out: IO[str]) -> Callable[[Mapping[str, object]], None]:
    """Each event of the job said as one line, as a run with -v says it (runs/live.py's streamed)."""
    from claude_vm.runs import job as jobs
    from claude_vm.runs import live

    def draw(event: Mapping[str, object]) -> None:
        when, kind, machine, text, data = (event.get(name) for name in ("time", "kind", "machine", "text", "data"))
        if not isinstance(kind, str) or not isinstance(text, str) or not isinstance(data, dict):
            return
        if machine is not None and not isinstance(machine, str):
            return
        moment = float(when) if isinstance(when, (int, float)) and not isinstance(when, bool) else 0.0
        said = live.streamed(jobs.Event(moment, kind, machine, text, {str(key): value for key, value in data.items()}))
        print(said, file=out, flush=True)

    return draw
