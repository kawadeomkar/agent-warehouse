"""Model-check the controller's protocols with TLC, each counterexample told as steps of the code: the control VM's
update against the jobs it runs (tests/formal/ControlUpdate.tla, with systemd's late start, its A1, and without; the
invariants together over two jobs, each property over time alone over one), and who may change the fleet's machines
through the hand-over, the take, the export, the retire, the take-over and the re-key (tests/formal/FleetOwnership.tla,
the invariants together with the control VM able to stop, each property over time alone). The skills
.claude/skills/verify-control-update and verify-fleet-ownership say when to run each and how to read what it says.

    tools/formal.py [NAME...]              each property of each model, or these, under its settings
    tools/formal.py --breaks [BREAK...]    each planted break, or these: a copy of a model changed as a change to the
                                           code would change it, which must fail its property
    tools/formal.py --raw ...              TLC's own output beside each result
    tools/formal.py --covers               the path of each file the models' code: and block: comments quote, one a
                                           line, TLC and Java unfetched: the files CI's formal job also runs for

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
from dataclasses import dataclass, field
from pathlib import Path
from typing import NoReturn

TOP = Path(__file__).resolve().parents[1]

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
    """One property: its sentence, the harm where it fails, whether it is over time, and the values of its model's
    switch (A1's Lag, the control VM's Stops) it is checked under."""

    said: str
    harm: str
    temporal: bool = False
    settings: tuple[bool, ...] = (False, True)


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
    """A finding the code is known to fail with: what it is, the steps (SAID's tags) its counterexample takes in this
    order (or those of one of its other paths, also), and the model's edits that close it as a fix would, under which
    --breaks checks its property alone and each planted break of it, so a break's own failure shows. A failure of the
    same property whose counterexample takes none of them is another, not this one."""

    said: str
    marks: tuple[str, ...]
    closed: tuple[tuple[str, str], ...] = ()
    also: tuple[tuple[str, ...], ...] = ()


KNOWN: dict[tuple[str, bool], Known] = {}


@dataclass(frozen=True)
class Break:
    name: str
    code: str
    prop: str
    setting: bool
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

# The fleet's ownership (tests/formal/FleetOwnership.tla): its invariants checked with the control VM able to stop.
HELD = (True,)

OWNERSHIP_PROPERTIES = {
    "OneParty": Property(
        "At most one of this computer and the controller can change a VM or the adopted machine at any moment.",
        "both write one machine: a deploy of this computer's and a job of the controller's undo each other, or one"
        " takes the other's key off it.",
        settings=HELD,
    ),
    "AtRest": Property(
        "Whenever no run is under way (none runs or is owed, and the record stands in no hand-over or retire), this"
        " computer or the controller may change each machine.",
        "a machine neither may change: no command reaches it, and only an edit of the mark or the record by hand frees"
        " it.",
        settings=HELD,
    ),
    "HandOverOneWriter": Property(
        "Through the hand-over, each machine stays one that this computer or the controller may change.",
        "a hand-over stopped there leaves a machine no one may change.",
        settings=HELD,
    ),
    "UntakenFailsByName": Property(
        "A hand-over or aw control take that leaves a VM handed and not taken ends failed, naming it.",
        "the run ends 0 failed while the VM still holds the person's key and this computer its vault, and nothing says"
        " so (finding 32).",
        settings=HELD,
    ),
    "SyncSaysUnfleeted": Property(
        "Once the record names the controller, the export aw control sync collects is one a take-over accepts, or sync"
        " says it is not.",
        "the person keeps an export a take-over refuses, believing the fleet can be taken back from it (finding 29).",
        settings=HELD,
    ),
    "ExportFollowsRecord": Property(
        "Once the controller's record names it, an export is begun, unless the controller is told it is retired or is"
        " removed first.",
        "until the next period, a day, no export exists that a take-over accepts (finding 29).",
        temporal=True,
        settings=(False,),
    ),
    "TakeOverOnlySilent": Property(
        "A take-over goes past rebuilt.unbooted only while the control VM is stopped and kept from starting at boot.",
        "the control VM answers while this computer takes the fleet back: both hold it.",
        settings=HELD,
    ),
    "TakeOverFailsWhole": Property(
        "A take-over that fails leaves the old holder whole: the record and the pool's mark still name the"
        " controller, or this computer holds the fleet's vault.",
        "a fleet held by neither: the record names no controller, and no vault opens its secrets here.",
        settings=HELD,
    ),
    "NoLateJobWrite": Property(
        "A job admitted before the retire's hold writes nothing after the retire's proof while that hold stands (a"
        " lift ends the proof: the retire run again proves again).",
        "a job writes after this computer proved its login: the retire takes back machines it never checked.",
        settings=HELD,
    ),
    "LiftNotBetweenStillAndRecord": Property(
        "No lift lands between held.still() and the retire's record.",
        "the record is written while the controller no longer holds: a job admitted then writes as this computer"
        " takes the fleet back.",
        settings=HELD,
    ),
    "NoCredentialLeftOnVMs": Property(
        "A retire that ends done leaves on no VM a credential the retired controller delivered: the fleet key's line,"
        " aw-reader or the gh login.",
        "a removed controller's credential still opens the VM, and the client's next configure signs the gh login out"
        " as its own (finding 35).",
        settings=HELD,
    ),
    "NoCredentialLeftOnMachine": Property(
        "A retire that ends done leaves on the adopted machine no credential the retired controller delivered: the"
        " fleet key's line, aw-reader or the gh login.",
        "the adopted machine keeps a gh login a controller that is gone delivered (round 9).",
        settings=HELD,
    ),
    "SecretsOpened": Property(
        "The fleet's secrets are always opened by this computer's vault or the controller's store.",
        "the fleet's secrets lost: nothing opens the token, the host keys or the sign-ins.",
        settings=HELD,
    ),
    "CrashResumes": Property(
        "A run of this computer's stopped between any two steps is finished by running the same command again.",
        "a run that can neither finish nor begin again leaves the fleet half handed, taken or retired.",
        temporal=True,
        settings=(False,),
    ),
    "TakeOverResumes": Property(
        "A take-over stopped once the control VM is kept down, with its export at hand, is finished by running it"
        " again.",
        "the fleet half taken back, the control VM kept down, and no command that goes on.",
        temporal=True,
        settings=HELD,
    ),
}

OWNERSHIP_KNOWN: dict[tuple[str, bool], Known] = {
    ("CrashResumes", False): Known(
        "a hand-over stopped after its record, in its take, is finished by aw control take, which aw status names"
        " (UNTAKEN_TODO), not by aw control again, which goes to the controller once the record names it"
        " (remote.client); and a take stopped while this computer's retire holds the controller, or a take or a"
        " retire stopped while a give-up left a re-key owed, is not finished by running it again: jobs._admit"
        " refuses the take while held (_held_admits) and every job but the export while a re-key is owed, the"
        " retire's hand-back among them, until aw control rekey or a give-up lifts it; by design, each refusal and"
        " stop now names the command that finishes the run (control.UNFINISHED_TAKE, taken.HELD_LIFTS and"
        " REKEY_LIFTS, retire.REKEY_OWED)",
        ("record_named", "stop_control"),
        (
            (
                'Runs(c) == CASE c = "control" -> rec.ctl = "none" /\\ ~rec.gone',
                'Runs(c) == CASE c = "control" -> (rec.ctl = "none" /\\ ~rec.gone) \\/ (rec.ctl = "C" /\\ imported)',
            ),
            (
                'CASE c = "control" -> IF ~rec.handing THEN "c_import"',
                'CASE c = "control" -> IF rec.ctl = "C" THEN "k_take" ELSE IF ~rec.handing THEN "c_import"',
            ),
            (
                '(~Insist \\/ owed = "none" \\/ owed = c) /\\ Runs(c)',
                '(~Insist \\/ owed = "none" \\/ owed = c \\/ (c = "rekey" /\\ Unheld)) /\\ Runs(c)',
            ),
            (
                '/\\ WF_vars(owed # "none" /\\ Run(owed))',
                '/\\ WF_vars(owed # "none" /\\ Run(owed))\n    /\\ SF_vars(Unheld /\\ Run("rekey"))',
            ),
            (
                "Owing == released\n",
                "Owing == released\n"
                'Unheld == owed \\in {"control", "take", "retire"}'
                ' /\\ (rekeying \\/ (hold /\\ owed # "retire"))\n',
            ),
        ),
        (("stop_take", "take_refused"), ("stop_retire", "handback_refused"), ("stop_retire", "hold_refused")),
    ),
}

OWNERSHIP_BREAKS = (
    Break(
        "finding-1-reverted",
        "Formal #3's finding 1's fix reverted: retire._before goes on to the proofs after the second hand-back's"
        " import, holding and draining no more, so a job a lift let in runs on through the proof and the record",
        "NoLateJobWrite",
        True,
        (
            (
                '/\\ Goes(IF rj.held THEN "r_hold" ELSE "r_keyed", <<"handback_imported">>)',
                '/\\ Goes(IF rj.held THEN "r_proved" ELSE "r_keyed", <<"handback_imported">>)',
            ),
        ),
    ),
    Break(
        "finding-2-reverted",
        "Formal #3's finding 2's fix reverted: retire_machines._taken no longer calls gh_dropped, so the adopted"
        " machine keeps the gh login a controller delivered (round 9)",
        "NoCredentialLeftOnMachine",
        True,
        (("          /\\ gh' = [gh EXCEPT ![Adopted] = FALSE]\n", "          /\\ UNCHANGED gh\n"),),
    ),
    Break(
        "finding-29-reverted",
        "finding 29's fix reverted (3bade5426): no backup.again, and aw control sync says nothing of an export made"
        " before the hand-over's record",
        "ExportFollowsRecord",
        False,
        (
            ('ExportAgain ==\n    /\\ up /\\ crec = "C" /\\ ~begun /\\ ~due', "ExportAgain ==\n    /\\ FALSE"),
            ('LET said == exp = "unfleeted"', "LET said == FALSE"),
            (
                'Ends(IF exp = "unfleeted" THEN <<"sync_unfleeted">> ELSE <<"sync">>)',
                'Ends(IF exp = "unfleeted" THEN <<"sync_unsaid">> ELSE <<"sync">>)',
            ),
        ),
    ),
    Break(
        "sync-unsaid",
        "aw control sync no longer opens the export it collects (saves._export's restore.fleet_of), so it never says"
        " EXPORT_UNFLEETED: the other half of finding 29's fix",
        "SyncSaysUnfleeted",
        True,
        (
            ('LET said == exp = "unfleeted"', "LET said == FALSE"),
            (
                'Ends(IF exp = "unfleeted" THEN <<"sync_unfleeted">> ELSE <<"sync">>)',
                'Ends(IF exp = "unfleeted" THEN <<"sync_unsaid">> ELSE <<"sync">>)',
            ),
        ),
    ),
    Break(
        "finding-32-reverted",
        "finding 32's fix reverted (9a4a459dd): the hand-over's take no longer reads _untaken, so a VM left untaken"
        " ends the run done",
        "UntakenFailsByName",
        True,
        (
            (
                'THEN IF handed \\subseteq taken THEN Ends(<<"goes_on_retaken">>) ELSE Failed(handed \\ taken,'
                ' <<"untaken">>)',
                'THEN IF handed \\subseteq taken THEN Ends(<<"goes_on_retaken">>) ELSE Ends(<<"untaken_unfailed">>)',
            ),
        ),
    ),
    Break(
        "finding-35-reverted",
        "finding 35's fix reverted (996aa3b2e): machines.unkeyed no longer calls _gh_dropped",
        "NoCredentialLeftOnVMs",
        True,
        (
            (
                "          /\\ gh' = [gh EXCEPT ![v] = FALSE]\n",
                "          /\\ UNCHANGED gh\n",
            ),
            ('/\\ last\' = <<"unkeyed", v>>', '/\\ last\' = <<"unkeyed_gh_kept", v>>'),
        ),
    ),
    Break(
        "drain-skipped",
        "hold.held returns once the hold is in, without polling retire.drained until no job is open",
        "NoLateJobWrite",
        True,
        (
            (
                '/\\ \\/ /\\ up /\\ hold /\\ job.st \\notin {"admitted", "running"}\n'
                "          /\\ rj' = [rj EXCEPT !.held = TRUE]\n"
                '          /\\ Goes(IF rj.exported /\\ ~moved THEN "r_proved" ELSE "r_rekey", <<"drained">>)',
                "/\\ \\/ /\\ up /\\ hold\n"
                "          /\\ rj' = [rj EXCEPT !.held = TRUE]\n"
                '          /\\ Goes(IF rj.exported /\\ ~moved THEN "r_proved" ELSE "r_rekey", <<"drain_skipped">>)',
            ),
        ),
    ),
    Break(
        "lift-unowed",
        "retiring._lifted no longer refuses REKEYING where a re-key is owed (owing)",
        "LiftNotBetweenStillAndRecord",
        True,
        (("/\\ up /\\ hold /\\ lifts = 0 /\\ ~Owing", "/\\ up /\\ hold /\\ lifts = 0"),),
    ),
    Break(
        "take-over-unread",
        "rebuilt.standing and rebuilt.unbooted no longer read that the control VM is stopped",
        "TakeOverOnlySilent",
        True,
        (
            (
                'IF ~up THEN Goes("t_unbooted", <<"standing">>)',
                'IF TRUE THEN Goes("t_unbooted", <<"standing_unread">>)',
            ),
            (
                '/\\ IF ~up\n       THEN /\\ onboot\' = FALSE /\\ Goes("t_taking", <<"unbooted">>)',
                '/\\ IF TRUE\n       THEN /\\ onboot\' = FALSE /\\ Goes("t_taking", <<"unbooted_unread">>)',
            ),
        ),
    ),
    Break(
        "recorded-before-taken-in",
        "take_over.taken writes the record (retire._recorded) before it takes the export in (taken_in)",
        "TakeOverFailsWhole",
        True,
        (
            (
                'Goes(IF rj.exported THEN "t_recorded" ELSE "t_taken_in", <<"taking">>)',
                'Goes("t_recorded", <<"taking">>)',
            ),
            (
                'Goes(IF rj.marked THEN "t_tokens" ELSE "t_unmarked", <<"take_over_recorded">>)',
                'Goes(IF ~rj.exported THEN "t_taken_in" ELSE IF rj.marked THEN "t_tokens" ELSE "t_unmarked",'
                ' <<"take_over_recorded">>)',
            ),
            (
                'Goes("t_recorded", <<"taken_in">>)',
                'Goes(IF rj.marked THEN "t_tokens" ELSE "t_unmarked", <<"taken_in">>)',
            ),
        ),
    ),
    Break(
        "handback-unwritten",
        "the retire's hand-back writes no vault here (handback.imported's sealed.write left out)",
        "SecretsOpened",
        True,
        (
            (
                "/\\ vault' = TRUE /\\ same' = FALSE /\\ moved' = FALSE",
                "/\\ vault' = vault /\\ same' = FALSE /\\ moved' = FALSE",
            ),
            ('<<"handback_imported">>', '<<"handback_unwritten">>'),
        ),
    ),
    Break(
        "import-unnamed",
        "handover.imported keeps the export's record as it came, not _named: the controller's record names no"
        " controller",
        "HandOverOneWriter",
        True,
        (('THEN /\\ store\' = "held" /\\ crec\' = "C"', "THEN /\\ store' = \"held\" /\\ crec' = crec"),),
    ),
    Break(
        "admit-unheld",
        "jobs._admit no longer asks _held_admits: a job is admitted while the controller holds for a retire",
        "OneParty",
        True,
        (
            (
                '/\\ up /\\ job.st = "none" /\\ ~rekeying /\\ ~hold /\\ ~retired /\\ store = "held"',
                '/\\ up /\\ job.st = "none" /\\ ~rekeying /\\ ~retired /\\ store = "held"',
            ),
        ),
    ),
    Break(
        "retire-leaves-the-mark",
        "the retire's unmarked no longer calls admin.unnamed: the pool's mark still names the controller",
        "AtRest",
        True,
        (
            (
                "/\\ mark' = \"none\" /\\ rj' = [rj EXCEPT !.marked = TRUE]",
                "/\\ mark' = mark /\\ rj' = [rj EXCEPT !.marked = TRUE]",
            ),
        ),
    ),
    Break(
        "retire-past-the-record-refused",
        "retire.planned refuses where the record names no controller, as for a fleet no controller ever held: a retire"
        " stopped after its record cannot go on",
        "CrashResumes",
        False,
        (('[] c = "retire" -> rec.ctl = "C" \\/ rj.on', '[] c = "retire" -> rec.ctl = "C"'),),
    ),
    Break(
        "take-over-past-the-record-refused",
        "take_over.planned refuses where the record names no controller, TAKING kept or not: a take-over stopped after"
        " its record cannot go on",
        "TakeOverResumes",
        True,
        (
            (
                '[] c = "takeover" -> Stops /\\ (rec.ctl = "C" \\/ rj.taking)',
                '[] c = "takeover" -> Stops /\\ rec.ctl = "C"',
            ),
        ),
    ),
)

OWNERSHIP_SAID = {
    "init": "Nothing is handed over yet: this computer holds the fleet, its vault and the person's key on each machine;"
    " the control VM runs, its store empty, its export's row due (backup.due: the saves keys were kept at the"
    " hand-over's recovery-key step).",
    "run_control": "The person runs aw control: the hand-over's last step (bootstrap._half.last), going on from what"
    " the record and bootstrap.json keep (rehanded where the record hands over).",
    "run_take": "The person runs aw control take (taken.word).",
    "run_sync": "The person runs aw control sync (saves.sync).",
    "run_retire": "The person runs aw control --retire (retire.retired), going on from what the record and retire.json"
    " keep.",
    "run_giveup": "The person runs aw control --retire --give-up (retire.given_up).",
    "run_rekey": "The person runs aw control rekey (retire.rekeyed).",
    "run_takeover": "The person runs aw init --import --take-over on the newest export collected, and types the control"
    " VM's ID (take_over.py).",
    "stop_control": "This computer's aw control stops here (a crash, a Ctrl-C): what it wrote stays, and it is owed.",
    "stop_take": "This computer's aw control take stops here (a crash, a Ctrl-C): what it wrote stays, and it is owed.",
    "stop_sync": "This computer's aw control sync stops here (a crash, a Ctrl-C): what it wrote stays, and it is owed.",
    "stop_retire": "This computer's aw control --retire stops here (a crash, a Ctrl-C): what it wrote stays, and it is"
    " owed.",
    "stop_giveup": "This computer's aw control --retire --give-up stops here (a crash, a Ctrl-C): what it"
    " wrote stays, and it is owed.",
    "stop_rekey": "This computer's aw control rekey stops here (a crash, a Ctrl-C): what it wrote stays, and it is"
    " owed.",
    "stop_takeover": "This computer's aw init --import --take-over stops here (a crash, a Ctrl-C): what it"
    " wrote stays, and it is owed.",
    "import": "IMPORT: the controller imports this computer's export (handover.imported): the secrets put in its store,"
    " its fleet's record written naming it (_named), its fleet folder put in place.",
    "import_down": "IMPORT finds the control VM silent: the run fails, nothing handed.",
    "imported": "bootstrap.json keeps imported, and imported_vault, the vault's digest (_imported).",
    "handing": "vms_handed writes this computer's record handing over to the controller (_marked).",
    "hand": "machines.handed hands {arg}: the fleet key's line and aw-reader put on it, then bootstrap.json keeps it"
    " handed (_handed).",
    "adopted_handed": "adopted.handed hands the machine machines.yml lists: its marker names the controller, the fleet"
    " key's line and aw-reader put on it.",
    "pools_named": "adopted.handed's pool hook (pools_named): the pool's mark names the controller.",
    "record_named": "_half.last writes this computer's record naming the controller, no hand-over under way (_marked),"
    " and the take begins (took).",
    "took": "taken.take takes {arg}: its job proves the fleet key and takes every other key's line off (keylines.only),"
    " and bootstrap.json keeps it taken.",
    "take_lost": "taken.take's call for {arg} is lost (A3): {arg} is left, its line says so.",
    "take_refused": "taken.take's job for {arg} does not land: the control VM is silent, held, re-keying or retired, or"
    " the fleet key's line is not there to prove: {arg} is left.",
    "goes_on": "aw control take ends failed, naming the VMs it left and aw control take to run again (goes_on).",
    "untaken": "The hand-over's take leaves VMs handed and not taken: _untaken names them in NEXT STEPS, and the run"
    " ends failed.",
    "goes_on_retaken": "The take left a VM this run, but bootstrap.json keeps every VM handed as taken: the hand-over"
    " ends done, the vault kept.",
    "untaken_unfailed": "The take leaves VMs handed and not taken, and the hand-over ends done, 0 failed, naming none"
    " (finding 32's fix reverted: no _untaken).",
    "unvaulted": "Every VM handed is taken: the vault is removed (unvaulted), its digest the one imported, and the run"
    " ends done.",
    "vault_changed": "Every VM handed is taken, but the vault is not the one the controller imported (a hand-back wrote"
    " it since): it is kept (VAULT_CHANGED), and the run ends done.",
    "export_fleeted": "The scheduled export runs on the controller: Backups.inputs reads its fleet folder, whose record"
    " names the controller, so a take-over accepts it (restore.fleet_of).",
    "export_unfleeted": "The scheduled export runs on the controller: Backups.inputs reads its fleet folder, which"
    " holds no record naming the controller, so a take-over refuses it (UNFLEETED).",
    "period": "The export's period, a day, passes: its row is due again.",
    "export_again": "main._exported's backup.again finds the controller's record (Opened._handed) newer than any export"
    " begun: the export's row is due now.",
    "sync": "aw control sync collects the newest export into control_export_dir: it names the controller, or none was"
    " new; the run ends done.",
    "sync_unfleeted": "aw control sync collects the newest export, which holds no record naming the controller: it says"
    " so (EXPORT_UNFLEETED) and when the next is due.",
    "sync_unsaid": "aw control sync collects the newest export, which holds no record naming the controller, and says"
    " nothing of it (finding 29's fix reverted).",
    "sync_unlisted": "aw control sync finds the control VM silent: it fails, nothing collected.",
    "job_admitted": "The controller admits a deploy of {arg} (jobs._admit): no hold, no re-key, not retired.",
    "job_gated": "The deploy of {arg} reads the fleet at its start (engine/fleet.py's _marked): the mark and the"
    " controller's record name the controller, so it goes on.",
    "job_refused": "The deploy of {arg} reads the fleet at its start: the mark does not name the controller"
    " (mark.at_control), so it is refused, changing nothing.",
    "job_writes": "The deploy of {arg} writes over the fleet key, the gh login among what it delivers (GitHubAuth._rest"
    " writes its marker).",
    "job_unreached": "The deploy of {arg} finds the fleet key's line gone: it reaches nothing and ends.",
    "lift": "Another of the controller's devices lifts its hold (retiring.lift), a person approving it: _unowed takes"
    " out the re-key's row and every release, and lifted_hold the hold unless the controller was told it is retired.",
    "ctrl_stops": "The control VM stops (a crash, or a person stops it): its open job ends with it.",
    "ctrl_boots": "The control VM's host boots, and with onboot set the control VM starts again (A2).",
    "rekey_kept": "The retire keeps REKEY true and TAKING false in retire.json (_imported) before it asks for the"
    " hand-back.",
    "handed_back": "The retire asks for the hand-back (held.handed_back): jobs._admit records the release of the"
    " store's identity and holds the controller for this computer.",
    "handback_lost": "The retire's hand-back is lost (A3): the run fails.",
    "handback_refused": "The retire's hand-back is refused (the control VM silent, re-keying or retired): the run"
    " fails.",
    "handback_imported": "The hand-back is imported here: this computer's vault written (handback.imported's"
    " sealed.write), and retire.json keeps EXPORTED.",
    "handback_unwritten": "The hand-back is imported, but no vault is written here (the break), and retire.json keeps"
    " EXPORTED.",
    "keyed": "The retire's step 6 (retire._keyed): the controller's job puts the person's key back on each VM it"
    " reaches, KEYED admitted from the holder's bridge.",
    "hold": "The retire asks retire.hold (hold.held): the controller holds for this computer, and admits no job from"
    " now on.",
    "hold_refused": "retire.hold is refused (the control VM silent, or re-keying): the run fails.",
    "drained": "retire.drained answers no job open (hold.held): retire.json keeps HELD; where the store was re-keyed"
    " since the hand-back the retire imported (_changed), the hand-back is asked and imported again, and the hold"
    " asked and drained again.",
    "drain_skipped": "The retire goes on once the hold is in, without polling retire.drained for the jobs open (the"
    " break); retire.json keeps HELD.",
    "drain_left": "retire.drained still answers a job open at the drain's most: the run fails (LEFT).",
    "drain_unheld": "retire.drained answers unheld, or the control VM is silent: the run fails.",
    "proved": "The retire proves this computer's login on each VM and machine after the hold (_proved).",
    "still": "held.still(): retire.drained answers that the controller still holds for this computer.",
    "still_lost": "held.still()'s answer is lost (A3): MAYBE, and the run fails.",
    "still_lifted": "held.still() finds the hold lifted: LIFTED, and the run fails.",
    "still_down": "held.still() finds the control VM silent: the run fails.",
    "recorded": "_recorded writes this computer's record: no controller, the retire's list of every VM and machine, the"
    " controller kept as retired.",
    "unmarked": "unmarked: the pool's mark names no controller (admin.unnamed), and retire.json keeps MARKED.",
    "unkeyed": "Step 8 on {arg} (machines.unkeyed): the fleet key's line, aw-reader and the gh login the controller"
    " delivered taken out (_reader_dropped, _gh_dropped); it leaves the retire's list.",
    "unkeyed_gh_kept": "Step 8 on {arg} (machines.unkeyed): the fleet key's line and aw-reader taken out, the gh login"
    " left (finding 35's fix reverted: no _gh_dropped); it leaves the retire's list.",
    "finished": "Step 8 on the adopted machine {arg} (retire_machines.finished): its marker swapped, the fleet key's"
    " line, aw-reader and the gh login the controller delivered taken out (_taken, gh_dropped); it leaves the"
    " retire's list.",
    "unreached": "Step 8 does not reach {arg} (A3): it stays on the retire's list.",
    "told": "The retire tells the controller it is retired (held.told): RETIRED, and retire.json keeps TOLD.",
    "told_kept": "retire.json keeps TOLD, or WORD, already: the tell is not asked again.",
    "untold": "The tell does not land (the control VM silent, or the call lost: A3): UNTOLD said, and the retire goes"
    " on.",
    "untold_taken_over": "The tell does not land after a take-over: UNTOLD_TAKEN_OVER said, retire.json keeps WORD.",
    "retire_left": "VMs or machines stay on the retire's list: LEFT, the run fails, and run again it goes on from"
    " there.",
    "tokens": "The controller's Proxmox tokens are removed (admin.tokens), and retire.json keeps TOKENS.",
    "removed": "The control VM is removed (admin.removed), its store with it.",
    "standalone": "The retire ends: this computer stands alone (over.standalone), DONE, and retire.json is taken out.",
    "given_up": "The give-up asks retire.given_up: no re-key owed, so _unowed takes out the hold and every release.",
    "given_up_owed": "The give-up asks retire.given_up with retire.json's REKEY: a re-key is owed, so the controller"
    " stays held for it (held_for_rekey).",
    "given_up_refused": "retire.given_up is refused (the control VM silent, or told it is retired): the run fails.",
    "retire_unlinked": "The give-up takes out retire.json, the retire to begin afresh, and the run ends done.",
    "rekeyed": "aw control rekey re-keys the store (Store.rekey, one write): a new identity, which the release recorded"
    " no longer names.",
    "unrekeyed": "aw control rekey finds the control VM silent: it fails, nothing re-keyed.",
    "rekey_lifted": "aw control rekey asks retire.given_up, no re-key owed now: _unowed takes out the hold, the"
    " re-key's row and every release; retire.json is taken out, and the run ends done.",
    "rekey_ungiven": "aw control rekey's retire.given_up does not land (lost, refused or silent): REKEYED_UNGIVEN,"
    " retire.json keeps REKEY false, and the run ends done, the controller still held.",
    "answers": "The take-over asks the control VM (rebuilt.answering), and it answers: ANSWERS, refused, nothing"
    " changed.",
    "silent": "The take-over hears nothing from the control VM (it is stopped, or the call is lost: A3), so it goes"
    " on.",
    "standing": "rebuilt.standing reads the control VM stopped.",
    "standing_runs": "rebuilt.standing reads the control VM running: refused, and the run fails.",
    "standing_unread": "rebuilt.standing goes on without reading the control VM's state (the break).",
    "unbooted": "rebuilt.unbooted reads it stopped again, and writes onboot 0 (outside.configure).",
    "unbooted_runs": "rebuilt.unbooted reads it running: refused, and the run fails.",
    "unbooted_unread": "rebuilt.unbooted writes onboot 0 without reading the control VM's state (the break).",
    "taking": "The take-over keeps TAKING true in retire.json.",
    "taken_in": "The take-over takes the export in (taken_in, restore.fleet_of): this computer's vault written from it,"
    " and retire.json keeps EXPORTED.",
    "no_export": "The take-over finds no export collected: the run fails.",
    "unfleeted": "The take-over's export holds no record naming the controller: UNFLEETED, refused, and the run fails.",
    "take_over_recorded": "The take-over writes this computer's record: no controller, the retire's list"
    " (retire._recorded).",
    "take_over_rekeyed": "The take-over puts this computer's key on each VM through cloud-init's keys (made.rekeyed),"
    " and ends done: aw control --retire run again finishes step 8.",
}


@dataclass(frozen=True)
class Model:
    """One model of tests/formal/: its module's name, the boolean constant its properties are checked under and the
    words for its two values, its properties, the findings it is known to fail with, its planted breaks, its steps'
    words, its other constants for the invariants and for a property over time, and the words for those bounds."""

    name: str
    switch: str
    switched: tuple[str, str]
    properties: dict[str, Property]
    known: dict[tuple[str, bool], Known]
    breaks: tuple[Break, ...]
    said: dict[str, str]
    constants: tuple[str, ...]
    live: tuple[str, ...]
    bounds: tuple[str, str]

    @property
    def path(self) -> Path:
        return TOP / "tests" / "formal" / f"{self.name}.tla"


MODELS = (
    Model(
        "ControlUpdate",
        "Lag",
        ("A1 off  ", "A1 on   "),
        PROPERTIES,
        KNOWN,
        BREAKS,
        SAID,
        ("Jobs = {j1, j2}",),
        ("Jobs = {j1}",),
        ("2 job(s)   ", "1 job(s)   "),
    ),
    Model(
        "FleetOwnership",
        "Stops",
        ("stays up", "may stop"),
        OWNERSHIP_PROPERTIES,
        OWNERSHIP_KNOWN,
        OWNERSHIP_BREAKS,
        OWNERSHIP_SAID,
        ("VMs = {v1, v2}", "Adopted = m1", "Insist = FALSE"),
        ("VMs = {v1}", "Adopted = m1", "Insist = TRUE"),
        ("2 VMs 1 mach", "1 VM 1 mach "),
    ),
)

CODE = re.compile(r"^\\\* (code|block): (\S+) (\S+)\Z")
QUOTE = re.compile(r'^\\\*   "(.*)"\Z')
DEFINED = re.compile(r"^([A-Z]\w*)(?:\([^)]*\))? ==")


@dataclass
class Anchor:
    """One code: or block: comment of a model: the file it names, from the checkout's top, the function, and its
    quoted lines."""

    path: str
    name: str
    block: bool = False
    quotes: list[str] = field(default_factory=list)


def anchors(model: Path) -> dict[str, list[Anchor]]:
    """Each definition of model that follows code: comments, with what they name and quote: what the quote tests hold
    to the code (tests/unit/formal_kit.py) and --covers prints the files of."""
    found: dict[str, list[Anchor]] = {}
    waiting: list[Anchor] = []
    for line in model.read_text().splitlines():
        if code := CODE.match(line):
            waiting.append(Anchor(code.group(2), code.group(3), code.group(1) == "block"))
        elif (quote := QUOTE.match(line)) and waiting:
            waiting[-1].quotes.append(re.sub(r"\\(.)", r"\1", quote.group(1)))
        elif defined := DEFINED.match(line):
            if waiting:
                found[defined.group(1)] = waiting
            waiting = []
    return found


def covered() -> list[str]:
    """The path of each file a model of MODELS quotes, each once, sorted."""
    return sorted({each.path for model in MODELS for found in anchors(model.path).values() for each in found})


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


def config(model: Model, props: list[str], setting: bool) -> str:
    """TLC's configuration for model: invariants together, the like model values taken as alike (SYMMETRY) and the
    step just taken left out of a state's identity (VIEW); a property over time alone, with neither."""
    temporal = model.properties[props[0]].temporal
    constants = model.live if temporal else model.constants
    lines = ["SPECIFICATION Spec", "CONSTANTS", *(f"    {each}" for each in constants)]
    lines += [f"    {model.switch} = {'TRUE' if setting else 'FALSE'}"]
    lines += [f"PROPERTY {props[0]}"] if temporal else ["VIEW View", "SYMMETRY Perms", "INVARIANT " + " ".join(props)]
    return "\n".join(lines) + "\n"


def checked(
    java: Path, jar: Path, model: Model, text: str, props: list[str], setting: bool
) -> tuple[str | None, Result]:
    """One TLC run of text, model's module, against props under setting: the property it found failing, or None, and
    the result; exit 2 where TLC checked nothing."""
    with tempfile.TemporaryDirectory(prefix="formal-") as work:
        folder = Path(work)
        (folder / f"{model.name}.tla").write_text(text)
        (folder / f"{model.name}.cfg").write_text(config(model, props, setting))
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
            f"{model.name}.cfg",
            f"{model.name}.tla",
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
        steps, tags = told(output, model.said, setting)
        return failed, Result(False, states, seconds, steps, output, tags)
    print(output[-6000:], file=sys.stderr)
    fail(
        f"error: TLC checked nothing for {', '.join(props)} (exit {done.returncode}): its output is above; a model"
        " that does not parse or a property TLC cannot evaluate is a modelling error, never a finding",
        UNCHECKED,
    )


def results(java: Path, jar: Path, model: Model, text: str, props: list[str], setting: bool) -> dict[str, Result]:
    """Each of props checked: a failure KNOWN names alone, the other invariants together until none fails (each that
    fails taken out, so one failure hides no other), each property over time alone."""
    found: dict[str, Result] = {}
    invariants = [prop for prop in props if not model.properties[prop].temporal]
    together = [prop for prop in invariants if (prop, setting) not in model.known]
    for prop in invariants:
        if prop not in together:
            found[prop] = checked(java, jar, model, text, [prop], setting)[1]
    while together:
        failed, result = checked(java, jar, model, text, together, setting)
        if failed is None:
            found |= dict.fromkeys(together, result)
            break
        found[failed] = result
        together.remove(failed)
    for prop in props:
        if model.properties[prop].temporal:
            found[prop] = checked(java, jar, model, text, [prop], setting)[1]
    return found


def told(output: str, said: dict[str, str], lag: bool) -> tuple[list[str], list[str]]:
    """Each step of TLC's counterexample in output, in the code's words said gives, and each step's tag."""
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
            text = said.get(name, f"(a step the runner does not name: {name})")
            late = " (its start queued, not begun: A1)" if name == "accept" and lag else ""
            steps.append(f"{number:5}. " + text.format(j=arg, arg=arg, lag=late))
            number = 0
    return steps, tags


def marked(tags: list[str], marks: tuple[str, ...]) -> bool:
    """Whether a counterexample's tags take marks' steps, in their order, others between them or not."""
    taken = iter(tags)
    return all(mark in taken for mark in marks)


def report(model: Model, prop: str, setting: bool, result: Result, raw: bool) -> bool:
    """Print one result, and its counterexample where it failed; whether it is the one expected: a pass where KNOWN
    names nothing, a failure where it names a finding whose steps the counterexample takes."""
    expected = model.known.get((prop, setting))
    verdict = "PASS" if result.passed else "FAIL"
    temporal = model.properties[prop].temporal
    bounds = model.bounds[temporal]
    print(
        f"{verdict} {prop:30} {model.switched[setting]}  {bounds} {result.states:>12} states {result.seconds:6.1f} s",
        flush=True,
    )
    paths = () if expected is None else (expected.marks, *expected.also)
    known = not result.passed and any(marked(result.tags, each) for each in paths)
    if result.passed and expected is not None:
        print(f"  KNOWN says it fails ({expected.said}): the finding is gone, so take it out of KNOWN and say so")
    if not result.passed:
        if known and expected is not None:
            print(f"  Known:    {expected.said}")
        elif expected is not None:
            print(
                f"  Not KNOWN's finding: {expected.said} takes the steps {', '.join(expected.marks)}, in this order,"
                f"{' or those of another of its paths' if expected.also else ''}, and this counterexample does not"
            )
        print(f"  Property: {model.properties[prop].said}")
        print(f"  Harm:     {model.properties[prop].harm}")
        print(
            "  Counterexample, the fewest steps TLC found:"
            if not temporal
            else "  Counterexample, a behaviour that never gets there:"
        )
        print("\n".join(result.steps))
        print()
    if raw:
        print(result.output)
    return result.passed if expected is None else known


def edited(model: Model, text: str, whose: str, edits: tuple[tuple[str, str], ...]) -> str:
    """text with edits made in their order, each matching once; exit 2 naming whose where one does not."""
    for old, new in edits:
        if text.count(old) != 1:
            fail(
                f"error: {whose}'s edit no longer matches the model once ({text.count(old)} times):"
                f" bring it in step with {model.path.relative_to(TOP)}\n  {old!r}",
                UNCHECKED,
            )
        text = text.replace(old, new)
    return text


def closing(model: Model, prop: str, setting: bool) -> tuple[tuple[str, str], ...]:
    """The edits that close the path of the finding prop is known to fail with under setting; none where it has none."""
    known = model.known.get((prop, setting))
    return () if known is None else known.closed


def broken(model: Model, text: str, each: Break) -> str:
    """text with each's property's known finding closed (closing), then each's own edits made."""
    text = edited(model, text, f"the known finding of {each.prop}", closing(model, each.prop, each.setting))
    return edited(model, text, f"break {each.name}", each.edits)


def opened(model: Model) -> str:
    """model's text, its heading printed."""
    print(f"TLC {TLA_VERSION} on Java {JAVA_VERSION}: {model.path.relative_to(TOP)}", flush=True)
    return model.path.read_text()


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        fail(f"{self.prog}: error: {message}", UNASKED)


def main(argv: list[str] | None = None) -> int:
    parser = Parser(prog="tools/formal.py", description=__doc__.split("\n\n")[0])
    parser.add_argument("names", nargs="*", help="properties, or with --breaks planted breaks; none: each")
    parser.add_argument("--breaks", action="store_true", help="run the planted breaks, each of which must fail")
    parser.add_argument("--raw", action="store_true", help="print TLC's own output too")
    parser.add_argument("--covers", action="store_true", help="print the path of each file the models quote")
    asked = parser.parse_args(argv)
    if asked.covers:
        if asked.names or asked.breaks or asked.raw:
            parser.error("--covers takes no names, --breaks or --raw")
        print("\n".join(covered()))
        return 0
    if asked.breaks:
        every = [each.name for model in MODELS for each in model.breaks]
        unknown = sorted(set(asked.names) - set(every))
        if unknown:
            fail(f"error: no break {', '.join(unknown)}; the breaks are {', '.join(every)}", UNASKED)
    else:
        every = [prop for model in MODELS for prop in model.properties]
        unknown = sorted(set(asked.names) - set(every))
        if unknown:
            fail(f"error: no property {', '.join(unknown)}; the properties are {', '.join(every)}", UNASKED)
    java, jar = tools()
    missed = unexpected = 0
    for model in MODELS:
        if asked.breaks:
            chosen = [each for each in model.breaks if not asked.names or each.name in asked.names]
            text = opened(model) if chosen else ""
            shut: dict[tuple[tuple[tuple[str, str], ...], bool], set[str]] = {}
            named = {(each.prop, each.setting) for each in chosen}
            for (prop, setting), known in model.known.items():
                if known.closed and (not asked.names or (prop, setting) in named):
                    shut.setdefault((known.closed, setting), set()).add(prop)
            for (edits, setting), props in shut.items():
                closed = edited(model, text, f"the known finding of {min(props)}", edits)
                found = results(java, jar, model, closed, sorted(props), setting)
                for prop in sorted(props):
                    missed += not found[prop].passed
                    held = "CLOSED" if found[prop].passed else "OPEN"
                    print(f"{held:6} {prop:26} holds with its known finding's path closed in the model", flush=True)
                    if not found[prop].passed:
                        print("\n".join(found[prop].steps) + "\n")
            for each in chosen:
                result = checked(java, jar, model, broken(model, text, each), [each.prop], each.setting)[1]
                caught = not result.passed
                missed += not caught
                print(f"{'CAUGHT' if caught else 'MISSED':6} {each.name:26} {each.prop}: {each.code}", flush=True)
                if caught and asked.raw:
                    print("\n".join(result.steps) + "\n")
            continue
        names = [prop for prop in model.properties if not asked.names or prop in asked.names]
        text = opened(model) if names else ""
        for setting in (False, True):
            props = [prop for prop in names if setting in model.properties[prop].settings]
            if not props:
                continue
            found = results(java, jar, model, text, props, setting)
            for prop in props:
                unexpected += not report(model, prop, setting, found[prop], asked.raw)
    if asked.breaks:
        return 1 if missed else 0
    print("Each result is the one expected." if not unexpected else f"{unexpected} result(s) not the one expected.")
    return 1 if unexpected else 0


if __name__ == "__main__":
    sys.exit(main())
