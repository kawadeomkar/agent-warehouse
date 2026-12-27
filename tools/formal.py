"""Model-check the control VM's update against the jobs it runs: TLC over tests/formal/ControlUpdate.tla, with
systemd's late start (the model's A1) and without, each counterexample told as steps of the code. The invariants run
together over two jobs, each property over time alone over one. .claude/skills/verify-control-update says when to run
it and how to read what it says.

    tools/formal.py [PROPERTY...]          each property, or these, under both settings of A1
    tools/formal.py --breaks [BREAK...]    each planted break, or these: a copy of the model changed as a change to
                                           the code would change it, which must fail its property
    tools/formal.py --raw ...              TLC's own output beside each result

Java and TLC are fetched once into this checkout's folder outside it (tools/env-run --data), each held to its SHA256
below; a fetch that fails is tried twice more. Linux alone, since the Java pinned is Linux's: a lane or a container.
Exit 0 where each result is the one expected (a pass, or a failure KNOWN names, its counterexample taking the finding's
steps), 1 where one is not, 2 where TLC checked nothing (a modelling error), 3 where the tools could not be had, and 4
for a command line it does not take.
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn

TOP = Path(__file__).resolve().parents[1]
MODEL = TOP / "tests" / "formal" / "ControlUpdate.tla"
JOBS = ("j1", "j2")
LIVE_JOBS = ("j1",)

# The exit statuses but 0 and 1 (a result not the one expected).
UNCHECKED, UNFETCHED, UNASKED = 2, 3, 4
FETCH_TRIES = 3

# The last release whose files stay as published: v1.8.0's were published again on 2026-12-26, its jar's digest changed.
TLA_VERSION = "1.7.4"
TLA_URL = f"https://github.com/tlaplus/tlaplus/releases/download/v{TLA_VERSION}/tla2tools.jar"
TLA_SHA256 = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"
JAVA_VERSION = "21.0.13.1+2"
JAVA_URL = "https://github.com/adoptium/temurin21-binaries/releases/download/jdk-21.0.13.1%2B2/{}"
JAVA = {
    "x86_64": (
        "OpenJDK21U-jre_x64_linux_hotspot_21.0.13.1_2.tar.gz",
        "18f44fab9065217f3ba61d0eef8a7b5f3c3713aa7293001b0d4ac10ede3850f0",
    ),
    "aarch64": (
        "OpenJDK21U-jre_aarch64_linux_hotspot_21.0.13.1_2.tar.gz",
        "52bc58323d9266538a6361a3cf8365fc1186dd9510d7f33f623681c4aabb7e72",
    ),
}


@dataclass(frozen=True)
class Property:
    said: str
    harm: str
    temporal: bool = False


PROPERTIES = {
    "NoStartAcrossSwitch": Property(
        "No job unit starts between the updater's last empty listing and its reload.",
        "a job started there runs the release being left, then the new release's ExecStopPost after its stop (X21).",
    ),
    "BusyBindsNothing": Property(
        "A start refused busy binds nothing: none is admitted with the job socket's path gone, and a refused one"
        " leaves no row and no lock row.",
        "a start admitted across the switch holds its locks and ends lost, or a refused one holds locks no one frees.",
    ),
    "RefusedConnectNotAlive": Property(
        "An admitted start whose connect is refused is not alive: Units.alive says so at once.",
        "its lock rows stay held for the start's pending seconds, refusing every job that needs them.",
    ),
    "RefusedConnectSettlesLost": Property(
        "An admitted start whose connect is refused settles lost and frees its locks.",
        "its row stays open and its locks held, and every job that needs them is refused.",
        temporal=True,
    ),
    "CancelReachesWhileStarting": Property(
        "A cancel asked while Units.start runs reaches the job once it redeems (L43's O2).",
        "the person is told the job is cancelling while it does its work to the end.",
    ),
    "CancelReachesFromAdmission": Property(
        "A cancel asked between a job's admission and Units.start reaches the job, or its start never begins.",
        'the person is told the job is cancelling, "sent": false, while it does its work to the end.',
    ),
    "UnstartedCloses": Property(
        "A job whose start is never begun is closed, its lock rows freed.",
        "a job cancelled before its start stays open, its locks held, and every job that needs them is refused.",
        temporal=True,
    ),
    "SocketListeningAtReturn": Property(
        "Every return of the updater leaves the job socket listening.",
        "every job asked after it is refused busy until something starts the socket.",
    ),
    "OutcomeStands": Property(
        "An update's outcome stands when its asker is restarted: at rest the release is whole, or the PENDING mark"
        " stands for the next update to finish.",
        "a release half applied that health does not show and no update finishes.",
    ),
    "DrainEnds": Property(
        "Every drain ends, either empty or given up at WAIT.",
        "the update, and every job asked while the socket is stopped, waits forever.",
        temporal=True,
    ),
    "UnstartedSaysSo": Property(
        "A job whose connection broke before its work began says so (UNSTARTED_SAID), and only such a job.",
        "a bare BrokenPipeError for a job that never ran, with no word to ask again (L43's finding 11).",
    ),
}


@dataclass(frozen=True)
class Known:
    """A finding the code is known to fail with: what it is, and the steps (SAID's tags) its counterexample takes in
    this order. A failure of the same property whose counterexample does not take them is another, not this one."""

    said: str
    marks: tuple[str, ...]


KNOWN: dict[tuple[str, bool], Known] = {}


@dataclass(frozen=True)
class Break:
    name: str
    code: str
    prop: str
    lag: bool
    edits: tuple[tuple[str, str], ...]


BREAKS = (
    Break(
        "list-before-stop",
        "updater._drained lists the jobs (_jobs) before it stops the job socket, not after",
        "NoStartAcrossSwitch",
        False,
        (
            (
                "pending' = TRUE /\\ late' = FALSE /\\ upc' = \"d_stop\"",
                "pending' = TRUE /\\ late' = FALSE /\\ upc' = \"d_list\"",
            ),
            (
                '/\\ upc\' = "d_list"\n    /\\ last\' = <<"drain_stop">>',
                '/\\ upc\' = IF pendingBefore THEN "p_stop" ELSE "switch"\n    /\\ last\' = <<"drain_stop">>',
            ),
            (
                '/\\ upc\' = IF pendingBefore THEN "p_stop" ELSE "switch"\n          /\\ UNCHANGED <<sock, pending>>',
                '/\\ upc\' = "d_stop"\n          /\\ UNCHANGED <<sock, pending>>',
            ),
        ),
    ),
    Break(
        "queued-uncounted",
        "updater._jobs no longer counts a unit listed inactive with its start pending (JOB_TYPES), as before F1's fix",
        "NoStartAcrossSwitch",
        True,
        (('Counted == Listed \\cup {"queued"}', "Counted == Listed"),),
    ),
    Break(
        "admit-unbusy",
        "jobs._admit no longer asks busy() before it writes the row",
        "BusyBindsNothing",
        False,
        (
            (
                '/\\ IF ~Listening\n       THEN /\\ job\' = [job EXCEPT ![j].spc = "refused"',
                '/\\ IF FALSE\n       THEN /\\ job\' = [job EXCEPT ![j].spc = "refused"',
            ),
        ),
    ),
    Break(
        "refused-unopened",
        "updater._drained's refusal at WAIT after a listing no longer calls _reopened",
        "SocketListeningAtReturn",
        False,
        (
            (
                '/\\ sock\' = "listening" /\\ pending\' = pendingBefore /\\ upc\' = "done"\n'
                '          /\\ last\' = <<"drain_refused">>',
                "/\\ UNCHANGED sock /\\ pending' = pendingBefore /\\ upc' = \"done\"\n"
                '          /\\ last\' = <<"drain_refused">>',
            ),
        ),
    ),
    Break(
        "until-kept",
        "Units._start no longer pops until[job] where the connect is refused",
        "RefusedConnectNotAlive",
        False,
        (
            (
                'THEN /\\ job\' = [job EXCEPT ![j].spc = "failed", ![j].until = FALSE, ![j].asked = "absent",',
                'THEN /\\ job\' = [job EXCEPT ![j].spc = "failed", ![j].asked = "absent",',
            ),
        ),
    ),
    Break(
        "unwatched",
        "Jobs.launch no longer watches a job whose start raised (_watch)",
        "RefusedConnectSettlesLost",
        False,
        (
            (
                'THEN /\\ job\' = [job EXCEPT ![j].spc = "failed", ![j].until = FALSE, ![j].asked = "absent",',
                'THEN /\\ job\' = [job EXCEPT ![j].spc = "unwatched", ![j].until = FALSE, ![j].asked = "absent",',
            ),
        ),
    ),
    Break(
        "o2-reverted",
        "O2's fix reverted (83a4e30fa): no Units.asked, so a cancel during a start goes the held and unit.json way",
        "CancelReachesWhileStarting",
        False,
        (
            (
                '/\\ job\' = [job EXCEPT ![j].spc = "connect", ![j].asked = "none", ![j].until = TRUE]\n'
                '            /\\ last\' = <<"start", j>>',
                '/\\ job\' = [job EXCEPT ![j].spc = "connect", ![j].until = TRUE]\n'
                '            /\\ last\' = <<"start_unasked", j>>',
            ),
        ),
    ),
    Break(
        "cancel-unread",
        "Jobs.launch no longer reads the row before Units.start, so a cancel before launch began goes unseen (F2)",
        "CancelReachesFromAdmission",
        False,
        (('/\\ IF job[j].row = "cancelling"\n', "/\\ IF FALSE\n"),),
    ),
    Break(
        "unreserved",
        "Jobs._cancel no longer keeps a cancel for a launch under way (_launching), so it asks Units.cancel (F2)",
        "CancelReachesFromAdmission",
        False,
        (('Launching == {"launch", "read"}', "Launching == {}"),),
    ),
    Break(
        "unstarted-locked",
        "Jobs._unstarted closes the row but leaves its lock rows",
        "UnstartedCloses",
        False,
        (('![j].row = "cancelled", ![j].locks = FALSE]', '![j].row = "cancelled", ![j].locks = TRUE]'),),
    ),
    Break(
        "unmarked-early",
        "update removes the PENDING mark once the plan is applied, before _restarted",
        "OutcomeStands",
        False,
        (
            (
                '/\\ \\/ /\\ applied\' = "new" /\\ upc\' = "restart" /\\ UNCHANGED sock',
                '/\\ \\/ /\\ applied\' = "new" /\\ upc\' = "restart" /\\ UNCHANGED sock /\\ pending\' = FALSE',
            ),
            (
                '/\\ sock\' = "listening" /\\ upc\' = "done" /\\ UNCHANGED applied\n'
                '          /\\ last\' = <<"apply_failed">>',
                '/\\ sock\' = "listening" /\\ upc\' = "done" /\\ UNCHANGED <<applied, pending>>\n'
                '          /\\ last\' = <<"apply_failed">>',
            ),
            (
                "/\\ UNCHANGED <<backlog, job, svcUp, current, restartedOn, pending, pendingBefore, late, crashes,"
                " requests>>",
                "/\\ UNCHANGED <<backlog, job, svcUp, current, restartedOn, pendingBefore, late, crashes, requests>>",
            ),
        ),
    ),
    Break(
        "drain-unbounded",
        "updater._idle no longer gives up at WAIT while the drain waits with the socket started",
        "DrainEnds",
        False,
        (
            (
                "\\/ /\\ ~NoneCounted /\\ late\n          /\\ pending' = pendingBefore /\\ upc' = \"done\"",
                "\\/ /\\ FALSE\n          /\\ pending' = pendingBefore /\\ upc' = \"done\"",
            ),
        ),
    ),
    Break(
        "finding-11-reverted",
        "finding 11's fix reverted (71602b373): a connection broken before the job began ends on the bare exception",
        "UnstartedSaysSo",
        False,
        (
            (
                'ELSE /\\ job\' = [job EXCEPT ![j].unit = "stopping", ![j].jend = "unstarted", ![j].broke = TRUE]\n'
                '            /\\ last\' = <<"answer_broken", j>>',
                'ELSE /\\ job\' = [job EXCEPT ![j].unit = "stopping", ![j].jend = "bare", ![j].broke = TRUE]\n'
                '            /\\ last\' = <<"broken_bare", j>>',
            ),
            (
                '/\\ job\' = [job EXCEPT ![j].unit = "stopping", ![j].jend = "unstarted", ![j].broke = TRUE]\n'
                '          /\\ last\' = IF job[j].grantLine THEN <<"redeemed_broken", j>> ELSE <<"grant_broken", j>>',
                '/\\ job\' = [job EXCEPT ![j].unit = "stopping", ![j].jend = "bare", ![j].broke = TRUE]\n'
                '          /\\ last\' = <<"broken_bare", j>>',
            ),
        ),
    ),
)

SAID = {
    "init": "Nothing runs yet: the job socket listens, the old release runs, no job is asked.",
    "accept": "systemd accepts {j}'s connection on aw-job.socket and makes its aw-job@ unit{lag}.",
    "begins": "{j}'s aw-job@ unit begins: the start systemd queued at the accept runs only now (A1).",
    "answers": "{j}'s job (Job.run) reads its ID and folder, writes its record and sends its answer: unit and"
    " invocation.",
    "answer_broken": "{j}'s job (Job.run) finds its connection closed as it sends its answer: it ends failed,"
    " UNSTARTED_SAID.",
    "stopped_before_began": '{j}\'s job, stopped before it began (Job._granted_run), ends "cancelled before it began".',
    "redeems": '{j}\'s job redeems its grant at the key holder, writes {{"redeemed": true}} and begins its work'
    " (Job._worked: began).",
    "redeemed_broken": "{j}'s job reads its grant but its connection is closed: it ends failed, UNSTARTED_SAID.",
    "broken_bare": "{j}'s job finds its connection closed before its work began and ends failed on the bare exception,"
    " with no word to ask again (finding 11's fix reverted).",
    "grant_broken": "{j}'s job (Job._granted_run) reads its connection's end before any grant: it ends failed,"
    " UNSTARTED_SAID.",
    "reads_cancel": "{j}'s job reads a cancel line (Job._cancels) and stops (Job.stop).",
    "cancelled": "{j}'s job ends its work (Job._ladder) and ends cancelled.",
    "worked": "{j}'s job does its work to its end, and its record says how the work ended.",
    "unit_ends": "{j}'s unit exits.",
    "busy": "Jobs._admit refuses {j}'s start controller.busy: the job socket's path is gone (Units.busy).",
    "admitted": "Jobs._admit writes {j}'s row 'admitted' with its lock rows.",
    "launch_begins": "Jobs.launch begins for {j}: _launching[{j}] keeps any cancel from now on, and it makes its inputs"
    " and folder.",
    "row_read": "Jobs.launch reads {j}'s row, not cancelling.",
    "start": "Jobs.launch finds no cancel kept for {j}, and Units.start begins: asked[{j}] = None, until[{j}] = now +"
    " PENDING.",
    "start_refused": "Jobs.launch reads {j}'s row, cancelling: Units.start is never called (_unstarted).",
    "start_kept": "Jobs.launch finds a cancel _launching kept for {j}: Units.start is never called (_unstarted).",
    "unstarted": "Jobs._unstarted closes {j} cancelled, its lock rows with it: no unit ran, so it made nothing.",
    "start_unasked": "Units.start begins for {j}: until[{j}] = now + PENDING, and no Units.asked (O2's fix reverted).",
    "connect_refused": "_handshake's connect for {j} is refused, the socket's path gone: Refused(BUSY), until[{j}]"
    " popped, launch watches the job.",
    "connected": "_handshake connects for {j} and sends its ID and folder; the connection waits in the socket's queue.",
    "answered": "_handshake reads {j}'s answer, and Units._start stores held[{j}].",
    "reset": "_handshake's connection for {j} was reset by the socket's stop: NotStarted, the start raises.",
    "unanswered": "_handshake gives up on {j}'s answer (starter.WAIT, 10 s) and closes the connection: NotStarted.",
    "kept": "Units._start writes {j}'s unit.json (_kept).",
    "granted": "Units._start opens {j}'s grant at the key holder and writes it on the connection.",
    "grant_unsent": "Units._start cannot write {j}'s grant, its connection closed: it stops the unit and the start"
    " raises.",
    "started_sends_kept": "Units._start reads {j}'s redeemed and sets held.writer; Units.start writes the cancel it"
    " kept (_sent).",
    "started": "Units._start reads {j}'s redeemed and sets held.writer: Units.start returns, nothing kept to send.",
    "unredeemed": "Units._start gets no redeemed from {j} (_answer: WAIT, or the connection's end): it stops the unit,"
    " NotStarted.",
    "running": "launch writes {j}'s row running (_started) and watches the job.",
    "settled": "Jobs.settle: Units.alive says {j}'s unit is gone, so its row is closed as its record says (lost where"
    " it wrote none) and its lock rows deleted.",
    "pending_passed": "{j}'s pending seconds (starter.PENDING, 65 s) pass.",
    "cancelling": "job.cancel for {j}: _cancelling sets its row cancelling.",
    "cancel_reserved": 'Jobs._cancel finds {j} in _launching: the cancel is kept there, "sent": true.',
    "cancel_kept": "Units.cancel finds {j} in asked: the cancel is kept for Units.start to send.",
    "cancel_sent": "Units.cancel writes the cancel on {j}'s connection (_sent).",
    "cancel_no_writer": "Units.cancel finds held[{j}] with no writer, so it asks systemd for the unit's state.",
    "cancel_finds": "Units.cancel finds {j} in neither asked nor held, so it reads unit.json in a thread (_found).",
    "cancel_found": "Units.cancel's _found read {j}'s unit.json, and it stores that as held[{j}], over what"
    " Units.start stored.",
    "cancel_unfound": 'Units.cancel\'s _found found no unit.json for {j}: it returns False, "sent": false, and nothing'
    " reaches the job.",
    "cancel_stops": "Units.cancel sees {j}'s unit still runs its invocation and stops it.",
    "cancel_too_late": "Units.cancel sees {j}'s unit has ended: nothing to stop.",
    "request": "The service asks the updater to update (serve): under its lock the updater starts the job socket"
    " (_listening) and waits for running jobs (_idle).",
    "serve_idle": "serve's _idle finds no job unit running.",
    "serve_refused": "serve's _idle gives up at WAIT, a job still running: nothing was done.",
    "mark": "update writes the PENDING mark (_marked), and _drained begins.",
    "drain_stop": "_drained stops aw-job.socket: its path goes, and each connection still in its queue is reset (A3).",
    "drain_empty": "_drained's listing (_jobs) finds no job unit running or pending: the last empty listing.",
    "drain_refused": "_drained's listing finds a job running at WAIT: refused, _reopened starts the socket, and the"
    " mark goes where it is this run's.",
    "drain_waits": "_drained's listing finds a job running, so it starts the socket again and waits (_idle).",
    "drain_idle": "_drained's _idle finds no job running, so it stops the socket again for another listing.",
    "drain_refused_open": "_drained's _idle gives up at WAIT, the socket started: refused, and the mark goes where it"
    " is this run's.",
    "switch": "update switches names.CURRENT to the new release (switch).",
    "switch_failed": "The switch fails: _reopened starts the socket, and the mark stays.",
    "apply": "update applies the new release's plan, its units written and reloaded (_applied).",
    "apply_failed": "The plan fails: _reopened starts the socket, and the mark stays.",
    "restarted": "_restarted try-restarts the product's units: aw-service, the asker, restarts, and its connections"
    " and Units' entries go with it.",
    "restart_failed": "_restarted's try-restart fails once aw-service restarted: _reopened starts the socket, and the"
    " mark stays.",
    "unmark": "update removes the PENDING mark.",
    "listening": "update starts the job socket (_listening) and answers; its asker gone, _flushed takes the broken"
    " pipe.",
    "p_stop": "_stopped_through stops aw-service and both its sockets.",
    "p_stop_failed": "_stopped_through's stop fails: all are started again, the crash's mark kept.",
    "p_switch": "_stopped_through switches names.CURRENT to the new release.",
    "p_switch_failed": "_stopped_through's switch fails: all are started again, the crash's mark kept.",
    "p_apply": "_stopped_through applies the new release's plan (_applied).",
    "p_apply_failed": "_stopped_through's plan fails: all are started again, the crash's mark kept.",
    "p_start": "_stopped_through starts aw-service and its sockets again and restarts the rest.",
    "updater_dies": "The updater's process dies, at {arg}.",
    "wait_passes": "The updater's WAIT (3600 s) passes.",
}

STATE = re.compile(r"^(?:State (\d+)|Back to state (\d+)): ?(.*)\Z")
LAST = re.compile(r"^/\\ last = <<(.*)>>\Z")
PART = re.compile(r'"([^"]*)"|(\w+)')
DISTINCT = re.compile(r"([\d,]+) distinct states found")
# TLC 1.7's words for a property over time name none: such a property is checked alone, so it is the one checked.
VIOLATED = re.compile(
    r"^Error: (?:Invariant (\w+) is|Temporal property (\w+) was|(Temporal properties were)) violated", re.M
)
PASSED = "Model checking completed. No error has been found."


@dataclass
class Result:
    passed: bool
    states: str
    seconds: float
    steps: list[str]
    output: str
    tags: list[str]


def fail(said: str, status: int) -> NoReturn:
    """Stop with said on standard error and status, one of UNCHECKED, UNFETCHED and UNASKED."""
    print(said, file=sys.stderr)
    raise SystemExit(status)


def data() -> Path:
    """This checkout's folder outside it, as tools/env-run names it, and its folder for TLA+'s tools."""
    out = subprocess.run([str(TOP / "tools" / "env-run"), "--data"], check=True, capture_output=True, text=True)
    return Path(out.stdout.strip()) / "tla"


def digest(path: Path) -> str:
    seen = hashlib.sha256()
    with path.open("rb") as each:
        for block in iter(lambda: each.read(1 << 20), b""):
            seen.update(block)
    return seen.hexdigest()


def fetched(url: str, sha256: str, into: Path) -> Path:
    """into, the file at url held to sha256: fetched where it is missing or differs, up to FETCH_TRIES times, refused
    where it differs; a part fetched is never left behind."""
    if into.is_file() and digest(into) == sha256:
        return into
    into.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(1, FETCH_TRIES + 1):
        file = tempfile.NamedTemporaryFile(dir=into.parent, prefix=".part-", delete=False)
        part = Path(file.name)
        try:
            with file, urllib.request.urlopen(url, timeout=120) as answer:
                shutil.copyfileobj(answer, file)
        except BaseException as error:
            part.unlink(missing_ok=True)
            if not isinstance(error, (OSError, http.client.HTTPException)):
                raise
            if attempt == FETCH_TRIES:
                fail(f"error: could not fetch {url} in {FETCH_TRIES} tries ({error}): nothing was checked", UNFETCHED)
            print(f"warning: fetching {url} failed ({error}): trying again", file=sys.stderr, flush=True)
            time.sleep(5 * attempt)
            continue
        got = digest(part)
        if got != sha256:
            part.unlink()
            fail(
                f"error: {url} has SHA256 {got}, not {sha256} as tools/formal.py pins it: nothing was checked",
                UNFETCHED,
            )
        os.replace(part, into)
        return into
    raise AssertionError("unreachable")


def tools() -> tuple[Path, Path]:
    """Java and tla2tools.jar, each at its pin, fetched once: the files fetched kept in downloads/ (which CI caches),
    each held to its SHA256 again where it is used, and Java unpacked beside it."""
    if sys.platform != "linux" or platform.machine() not in JAVA:
        fail(
            f"error: tools/formal.py runs on Linux, x86_64 or aarch64, where its Java is pinned: run it on a lane"
            f" or in a container (this is {sys.platform} {platform.machine()})",
            UNFETCHED,
        )
    home = data()
    downloads = home / "downloads"
    jar = fetched(TLA_URL, TLA_SHA256, downloads / f"tla2tools-{TLA_VERSION}.jar")
    name, sha256 = JAVA[platform.machine()]
    java = home / f"jre-{JAVA_VERSION}-{platform.machine()}"
    if not (java / "bin" / "java").is_file():
        archive = fetched(JAVA_URL.format(name), sha256, downloads / name)
        with tempfile.TemporaryDirectory(dir=home) as unpacked:
            with tarfile.open(archive) as tar:
                tar.extractall(unpacked, filter="tar")
            found = next(Path(unpacked).glob("*/bin/java")).parents[1]
            shutil.rmtree(java, ignore_errors=True)
            os.replace(found, java)
    return java / "bin" / "java", jar


def config(props: list[str], lag: bool) -> str:
    """TLC's configuration: invariants together, over two jobs taken as alike (SYMMETRY), the step just taken left out
    of a state's identity (VIEW); a property over time alone, over one job, with neither."""
    temporal = PROPERTIES[props[0]].temporal
    jobs = ", ".join(LIVE_JOBS if temporal else JOBS)
    lines = ["SPECIFICATION Spec", "CONSTANTS", f"    Jobs = {{{jobs}}}", f"    Lag = {'TRUE' if lag else 'FALSE'}"]
    lines += [f"PROPERTY {props[0]}"] if temporal else ["VIEW View", "SYMMETRY Perms", "INVARIANT " + " ".join(props)]
    return "\n".join(lines) + "\n"


def checked(java: Path, jar: Path, model: str, props: list[str], lag: bool) -> tuple[str | None, Result]:
    """One TLC run of model against props, with A1 where lag: the property it found failing, or None, and the result;
    exit 2 where TLC checked nothing."""
    with tempfile.TemporaryDirectory(prefix="formal-") as work:
        folder = Path(work)
        (folder / "ControlUpdate.tla").write_text(model)
        (folder / "ControlUpdate.cfg").write_text(config(props, lag))
        command = [
            str(java),
            "-XX:+UseParallelGC",
            "-XX:MaxRAMPercentage=60",
            "-cp",
            str(jar),
            "tlc2.TLC",
            "-workers",
            "auto",
            "-deadlock",
            "-cleanup",
            "-metadir",
            str(folder / "states"),
            "-config",
            "ControlUpdate.cfg",
            "ControlUpdate.tla",
        ]
        begun = time.monotonic()
        done = subprocess.run(command, cwd=folder, capture_output=True, text=True)
        seconds = time.monotonic() - begun
    output = done.stdout + done.stderr
    states = (DISTINCT.findall(output) or ["?"])[-1]
    if PASSED in output:
        return None, Result(True, states, seconds, [], output, [])
    violated = VIOLATED.search(output)
    alone = props[0] if violated and violated.group(3) and len(props) == 1 else None
    failed = violated and (violated.group(1) or violated.group(2) or alone)
    if failed and failed in props:
        steps, tags = told(output, lag)
        return failed, Result(False, states, seconds, steps, output, tags)
    print(output[-6000:], file=sys.stderr)
    fail(
        f"error: TLC checked nothing for {', '.join(props)} (exit {done.returncode}): its output is above; a model"
        " that does not parse or a property TLC cannot evaluate is a modelling error, never a finding",
        UNCHECKED,
    )


def results(java: Path, jar: Path, model: str, props: list[str], lag: bool) -> dict[str, Result]:
    """Each of props checked: a failure KNOWN names alone, the other invariants together until none fails (each that
    fails taken out, so one failure hides no other), each property over time alone."""
    found: dict[str, Result] = {}
    invariants = [prop for prop in props if not PROPERTIES[prop].temporal]
    together = [prop for prop in invariants if (prop, lag) not in KNOWN]
    for prop in invariants:
        if prop not in together:
            found[prop] = checked(java, jar, model, [prop], lag)[1]
    while together:
        failed, result = checked(java, jar, model, together, lag)
        if failed is None:
            found |= dict.fromkeys(together, result)
            break
        found[failed] = result
        together.remove(failed)
    for prop in props:
        if PROPERTIES[prop].temporal:
            found[prop] = checked(java, jar, model, [prop], lag)[1]
    return found


def told(output: str, lag: bool) -> tuple[list[str], list[str]]:
    """Each step of TLC's counterexample in output, in the code's words, and each step's tag in SAID."""
    steps: list[str] = []
    tags: list[str] = []
    number = 0
    for line in output.splitlines():
        state = STATE.match(line)
        if state and state.group(2):
            steps.append(f"    ... and from here it goes back to step {state.group(2)}, round and round, forever.")
            continue
        if state and "Stuttering" in state.group(3):
            steps.append("    ... and from here nothing more happens: each step left waits, forever.")
            continue
        if state:
            number = int(state.group(1))
            continue
        last = LAST.match(line)
        if last and number:
            words = [quoted or bare for quoted, bare in PART.findall(last.group(1))]
            name, arg = words[0], (words[1] if len(words) > 1 else "")
            tags.append(name)
            text = SAID.get(name, f"(a step the runner does not name: {name})")
            late = " (its start queued, not begun: A1)" if name == "accept" and lag else ""
            steps.append(f"{number:5}. " + text.format(j=arg, arg=arg, lag=late))
            number = 0
    return steps, tags


def marked(tags: list[str], marks: tuple[str, ...]) -> bool:
    """Whether a counterexample's tags take marks' steps, in their order, others between them or not."""
    taken = iter(tags)
    return all(mark in taken for mark in marks)


def report(prop: str, lag: bool, result: Result, expected: Known | None, raw: bool) -> bool:
    """Print one result, and its counterexample where it failed; whether it is the one expected: a pass where KNOWN
    names nothing, a failure where it names a finding whose steps the counterexample takes."""
    setting = "A1 on " if lag else "A1 off"
    verdict = "PASS" if result.passed else "FAIL"
    jobs = len(LIVE_JOBS if PROPERTIES[prop].temporal else JOBS)
    print(
        f"{verdict} {prop:28} {setting}  {jobs} job(s) {result.states:>12} states {result.seconds:6.1f} s", flush=True
    )
    known = expected is not None and not result.passed and marked(result.tags, expected.marks)
    if result.passed and expected is not None:
        print(f"  KNOWN says it fails ({expected.said}): the finding is gone, so take it out of KNOWN and say so")
    if not result.passed:
        if known and expected is not None:
            print(f"  Known:    {expected.said}")
        elif expected is not None:
            print(
                f"  Not KNOWN's finding: {expected.said} takes the steps {', '.join(expected.marks)}, in this order,"
                " and this counterexample does not"
            )
        print(f"  Property: {PROPERTIES[prop].said}")
        print(f"  Harm:     {PROPERTIES[prop].harm}")
        print(
            "  Counterexample, the fewest steps TLC found:"
            if not PROPERTIES[prop].temporal
            else "  Counterexample, a behaviour that never gets there:"
        )
        print("\n".join(result.steps))
        print()
    if raw:
        print(result.output)
    return result.passed if expected is None else known


def broken(model: str, each: Break) -> str:
    for old, new in each.edits:
        if model.count(old) != 1:
            fail(
                f"error: break {each.name}'s edit no longer matches the model once ({model.count(old)} times):"
                f" bring it in step with tests/formal/ControlUpdate.tla\n  {old!r}",
                UNCHECKED,
            )
        model = model.replace(old, new)
    return model


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        fail(f"{self.prog}: error: {message}", UNASKED)


def main(argv: list[str] | None = None) -> int:
    parser = Parser(prog="tools/formal.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("names", nargs="*", help="properties, or with --breaks planted breaks; none: each")
    parser.add_argument("--breaks", action="store_true", help="run the planted breaks, each of which must fail")
    parser.add_argument("--raw", action="store_true", help="print TLC's own output too")
    asked = parser.parse_args(argv)
    model = MODEL.read_text()
    java, jar = tools()
    print(f"TLC {TLA_VERSION} on Java {JAVA_VERSION}: {MODEL.relative_to(TOP)}", flush=True)
    if asked.breaks:
        chosen = [each for each in BREAKS if not asked.names or each.name in asked.names]
        if asked.names and len(chosen) != len(set(asked.names)):
            fail(f"error: the breaks are {', '.join(each.name for each in BREAKS)}", UNASKED)
        missed = 0
        for each in chosen:
            result = checked(java, jar, broken(model, each), [each.prop], each.lag)[1]
            caught = not result.passed
            missed += not caught
            print(f"{'CAUGHT' if caught else 'MISSED':6} {each.name:20} {each.prop}: {each.code}", flush=True)
            if caught and asked.raw:
                print("\n".join(result.steps) + "\n")
        return 1 if missed else 0
    names = asked.names or list(PROPERTIES)
    unknown = [name for name in names if name not in PROPERTIES]
    if unknown:
        fail(f"error: no property {', '.join(unknown)}; the properties are {', '.join(PROPERTIES)}", UNASKED)
    unexpected = 0
    for lag in (False, True):
        found = results(java, jar, model, names, lag)
        for prop in names:
            unexpected += not report(prop, lag, found[prop], KNOWN.get((prop, lag)), asked.raw)
    print("Each result is the one expected." if not unexpected else f"{unexpected} result(s) not the one expected.")
    return 1 if unexpected else 0


if __name__ == "__main__":
    sys.exit(main())
