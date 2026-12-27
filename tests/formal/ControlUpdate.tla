---------------------------- MODULE ControlUpdate ----------------------------
(***************************************************************************)
(* The control VM's update against the jobs it runs (§16.11): the updater's *)
(* drain and switch, the service's admission, start, cancel and settling of *)
(* a job, systemd's job socket and units, and the job's own side. Each      *)
(* action is one step of the code it names: one await of the service's     *)
(* event loop, one store transaction, one systemctl call, one blocking     *)
(* call of a job or of the updater. Each "code:" comment names a function  *)
(* and quotes lines of it the action stands for, and a "block:" comment    *)
(* quotes lines that follow one another there, in their order, so that no  *)
(* await or step comes between them unseen;                                *)
(* tests/unit/test_control_update_model.py fails once a quoted line is no  *)
(* longer there, or a block's lines no longer follow one another.          *)
(* tools/formal.py runs TLC on each property and tells each                *)
(* counterexample in these words; .claude/skills/verify-control-update     *)
(* says how to run it and read what it says.                               *)
(*                                                                         *)
(* What systemd does is assumed, not read from code:                       *)
(*  A1 A connection systemd accepted on the job socket (Accept=yes) gets   *)
(*     its own aw-job@ unit, whose start may begin after systemd answered  *)
(*     later calls, the socket's stop and a listing among them, where Lag. *)
(*  A2 A unit whose start has not begun lists as inactive, its start      *)
(*     pending in list-units' JOB column, in the one listing _jobs reads.  *)
(*  A3 The socket's stop resets each connection still in its queue, and    *)
(*     no unit it started and no connection it accepted.                   *)
(*  A4 The socket's path is there exactly while it listens (RemoveOnStop). *)
(*  A5 systemctl start of a unit succeeds; stop, switch, plan and restart  *)
(*     may fail, each as one step.                                         *)
(***************************************************************************)
EXTENDS Naturals, FiniteSets, TLC

CONSTANTS
    Jobs,   \* the jobs a person asks for, each asked once and cancelled at most once (model values)
    Lag     \* TRUE: A1's start that begins late

Open == {"admitted", "running", "cancelling"}
\* A unit list-units names in any ACTIVE state but inactive or failed (A2).
Listed == {"run", "grant", "work", "stopping"}
\* What _jobs counts: those, and a unit whose start is pending (A2).
Counted == Listed \cup {"queued"}
\* Units.start under way: from its first line until it returns or raises.
Starting == {"connect", "answer", "keeping", "granting", "redeem"}
\* Jobs.launch under way, from its first line, where Jobs._launching keeps a cancel for it, until Units.start begins.
Launching == {"launch", "read"}
\* How a job's exit record says it ended, where it wrote one.
Outcomes == {"unstarted", "bare", "cancelled", "worked"}
Draining == {"s_idle", "d_stop", "d_list", "d_idle"}
\* From the drain's last empty listing until the plan's units are reloaded (_applied).
Window == {"switch", "apply", "p_stop", "p_switch", "p_apply"}
Resting == {"idle", "done", "crashed"}

VARIABLES
    sock,           \* aw-job.socket: "listening" (its path there) or "stopped" (its path gone, A4)
    backlog,        \* the jobs whose connection the socket queued and systemd has not accepted
    job,            \* each job's record, its fields named below at Fresh
    svcUp,          \* aw-service runs
    upc,            \* where the updater's request is
    current,        \* the release names.CURRENT links to: old, new
    applied,        \* the release whose plan (units, tree) is applied
    restartedOn,    \* the release the product's units were restarted onto
    pending,        \* the PENDING mark stands in the releases' folder
    pendingBefore,  \* the mark stood as this update began (_pending: a crash's)
    late,           \* the wait's deadline (WAIT) has passed
    crashes,        \* how many times the updater died
    requests,       \* how many update requests were made
    last            \* the step just taken, for the trace alone (left out of View)

\* A job's record. Its unit and its own process: unit (none, queued, run, grant, work, stopping, ended), stopped
\* (Job.stopped done), began (Job.began), jend (how its exit record says it ended; "killed": none written), broke (its
\* connection met broken before its work began). Its connection: conn (none, open, closed), grantLine and cancelLine
\* (the service's lines written on it; a line written once the job ended reaches no one, and none is written on a
\* connection the service closed), answerLine and redeemedLine (the job's). The service's: row (the jobs row: none,
\* admitted, running, cancelling, closed by its record, lost, cancelled before its start began), locks (its job_locks
\* rows), spc (where launch and Units.start are), asked, held and until (Units' entries; held "file" is one read from
\* unit.json, never given a writer), file (unit.json written), cpc (where its cancel is), launchBy (a cancel
\* Jobs._launching keeps). What happened, for the properties: refusedBusy, admittedStopped, connectRefused,
\* cancelInLaunch, cancelInStart, stopSent.
Fresh == [unit |-> "none", stopped |-> FALSE, began |-> FALSE, jend |-> "", broke |-> FALSE,
          conn |-> "none", grantLine |-> FALSE, cancelLine |-> FALSE, answerLine |-> FALSE, redeemedLine |-> FALSE,
          row |-> "none", locks |-> FALSE, spc |-> "idle", asked |-> "absent", held |-> "none", file |-> FALSE,
          until |-> FALSE, cpc |-> "idle", launchBy |-> FALSE,
          refusedBusy |-> FALSE, admittedStopped |-> FALSE, connectRefused |-> FALSE,
          cancelInLaunch |-> FALSE, cancelInStart |-> FALSE, stopSent |-> FALSE]

Perms == Permutations(Jobs)
updv == <<svcUp, upc, current, applied, restartedOn, pending, pendingBefore, late, crashes, requests>>
vars == <<sock, backlog, job, updv, last>>
View == <<sock, backlog, job, updv>>

Init ==
    /\ sock = "listening" /\ backlog = {} /\ job = [j \in Jobs |-> Fresh]
    /\ svcUp = TRUE /\ upc = "idle" /\ current = "old" /\ applied = "old" /\ restartedOn = "old"
    /\ pending = FALSE /\ pendingBefore = FALSE /\ late = FALSE /\ crashes = 0 /\ requests = 0
    /\ last = <<"init">>

Listening == sock = "listening"
NoneListed == \A k \in Jobs: job[k].unit \notin Listed
NoneCounted == \A k \in Jobs: job[k].unit \notin Counted

\* systemctl stop --no-block of the job's unit: a process past its answer has its SIGTERM handler set and runs its
\* stop (Job.stop); one before it dies with no record. Job.run sets the handler a few lines after it sends its answer,
\* and a stop that lands between the two is taken here as one after the handler: not covered.
UnitStopped(r) ==
    [r EXCEPT !.unit = IF @ \in {"queued", "run"} THEN "ended" ELSE @,
              !.conn = IF r.unit \in {"queued", "run"} /\ @ = "open" THEN "closed" ELSE @,
              !.stopped = @ \/ r.unit \in {"grant", "work"},
              !.jend = IF r.unit = "run" THEN "killed" ELSE @,
              !.stopSent = TRUE]

\* The service's process gone: its tasks, Units' entries and the connections it held with it.
ServiceGone(r) ==
    [r EXCEPT !.spc = IF @ \in {"idle", "refused", "unstarted"} THEN @ ELSE "gone",
              !.asked = "absent", !.held = "none", !.until = FALSE, !.launchBy = FALSE,
              !.cpc = IF @ \in {"units", "found", "show"} THEN "done" ELSE @,
              !.conn = IF @ = "open" THEN "closed" ELSE @]

\* code: lib/claude_vm/control/service/starter.py Units.alive
\*   "held = self.held.get(job) or await asyncio.to_thread(_found, self.folder / job)"
\*   "if self.clock() < self.until.get(job, 0):"
\*   "if invocation == held.invocation and state not in ENDED:"
StarterAlive(r) == IF r.held # "none" \/ r.file THEN r.unit \in Listed ELSE r.until

(*************************** systemd and the job ****************************)

\* code: lib/claude_vm/control/job/units.py units
\*   "\"Accept=yes\\n\""
\*   "\"RemoveOnStop=yes\\n\\n\""
Accept(j) ==
    /\ Listening /\ j \in backlog
    /\ backlog' = backlog \ {j}
    /\ job' = [job EXCEPT ![j].unit = IF Lag THEN "queued" ELSE "run"]
    /\ last' = <<"accept", j>>
    /\ UNCHANGED <<sock, updv>>

UnitBegins(j) ==
    /\ job[j].unit = "queued"
    /\ job' = [job EXCEPT ![j].unit = "run"]
    /\ last' = <<"begins", j>>
    /\ UNCHANGED <<sock, backlog, updv>>

\* code: lib/claude_vm/control/job/main.py Job.run
\*   "self._named(*await asyncio.to_thread(received, self.connection, 1))"
\*   "socket.send_fds(self.connection, [answer], [result, self.events.handle])"
\*   "unstarted = isinstance(error, ConnectionError) and not self.began"
\*   "outcome, why = \"failed\", UNSTARTED_SAID if unstarted else one_line(f\"{type(error).__name__}: {error}\", None)"
JobAnswers(j) ==
    /\ job[j].unit = "run"
    /\ IF job[j].conn = "open"
       THEN /\ job' = [job EXCEPT ![j].unit = "grant", ![j].answerLine = TRUE]
            /\ last' = <<"answers", j>>
       ELSE /\ job' = [job EXCEPT ![j].unit = "stopping", ![j].jend = "unstarted", ![j].broke = TRUE]
            /\ last' = <<"answer_broken", j>>
    /\ UNCHANGED <<sock, backlog, updv>>

\* code: lib/claude_vm/control/job/main.py Job.run
\*   "loop.add_signal_handler(signal.SIGTERM, self.stop, \"SIGTERM\")"
\* code: lib/claude_vm/control/job/main.py Job._granted_run
\*   "handed = await self._unless_stopped(_line(reader))"
\*   "return \"cancelled\", f\"Stopped by {self.stopped.result()} before it began.\""
\*   "return \"failed\", UNSTARTED_SAID"
\*   "said = await self.keys.ask(\"grant.redeem\", {\"grant\": grant})"
\*   "writer.write(framed({\"redeemed\": redeemed}))"
\* code: lib/claude_vm/control/job/main.py Job._worked
\*   "self.began = True"
JobGranted(j) ==
    /\ job[j].unit = "grant"
    /\ \/ /\ job[j].stopped
          /\ job' = [job EXCEPT ![j].unit = "stopping", ![j].jend = "cancelled"]
          /\ last' = <<"stopped_before_began", j>>
       \/ /\ ~job[j].stopped /\ job[j].grantLine /\ job[j].conn = "open"
          /\ job' = [job EXCEPT ![j].unit = "work", ![j].redeemedLine = TRUE, ![j].began = TRUE]
          /\ last' = <<"redeems", j>>
       \/ /\ ~job[j].stopped /\ job[j].conn = "closed"
          /\ job' = [job EXCEPT ![j].unit = "stopping", ![j].jend = "unstarted", ![j].broke = TRUE]
          /\ last' = IF job[j].grantLine THEN <<"redeemed_broken", j>> ELSE <<"grant_broken", j>>
    /\ UNCHANGED <<sock, backlog, updv>>

\* code: lib/claude_vm/control/job/main.py Job._cancels
\*   "by = said.get(\"cancel\")"
\*   "self.stop(one_line(by, BY_MOST))"
\* code: lib/claude_vm/control/job/main.py Job._worked
\*   "await asyncio.wait({task, self.stopped}, return_when=asyncio.FIRST_COMPLETED)"
\*   "return \"cancelled\", f\"Stopped by {self.stopped.result()}.\""
JobWorks(j) ==
    /\ job[j].unit = "work"
    /\ \/ /\ job[j].cancelLine /\ ~job[j].stopped
          /\ job' = [job EXCEPT ![j].stopped = TRUE]
          /\ last' = <<"reads_cancel", j>>
       \/ /\ job[j].stopped
          /\ job' = [job EXCEPT ![j].unit = "stopping", ![j].jend = "cancelled"]
          /\ last' = <<"cancelled", j>>
       \/ /\ job' = [job EXCEPT ![j].unit = "stopping", ![j].jend = "worked"]
          /\ last' = <<"worked", j>>
    /\ UNCHANGED <<sock, backlog, updv>>

\* code: lib/claude_vm/control/job/main.py Job.run
\*   "await self._end(outcome, why)"
\*   "writer.close()"
JobEnds(j) ==
    /\ job[j].unit = "stopping"
    /\ job' = [job EXCEPT ![j].unit = "ended", ![j].conn = IF @ = "open" THEN "closed" ELSE @]
    /\ last' = <<"unit_ends", j>>
    /\ UNCHANGED <<sock, backlog, updv>>

(******************************* the service ********************************)

\* One store transaction; the socket's stop, another process's, commutes with the row's write.
\* code: lib/claude_vm/control/service/jobs.py _admit
\*   "if busy is not None and busy():"
\*   "return refused(api.BUSY)"
\*   "\"VALUES (?, ?, 'admitted', ?, ?, ?, ?, ?, ?)\","
\*   "\"INSERT INTO job_locks (job, resource, mode) VALUES (?, ?, ?)\","
\* code: lib/claude_vm/control/service/starter.py Units.busy
\*   "return not os.path.lexists(self.path)"
Ask(j) ==
    /\ svcUp /\ job[j].spc = "idle"
    /\ IF ~Listening
       THEN /\ job' = [job EXCEPT ![j].spc = "refused", ![j].refusedBusy = TRUE]
            /\ last' = <<"busy", j>>
       ELSE /\ job' = [job EXCEPT ![j].spc = "admitted", ![j].row = "admitted", ![j].locks = TRUE,
                                  ![j].admittedStopped = ~Listening]
            /\ last' = <<"admitted", j>>
    /\ UNCHANGED <<sock, backlog, updv>>

\* The admission's await returns into launch's first line, where Jobs._launching keeps any cancel from then on; a
\* cancel's own transaction and Units.cancel may come before it (a sign-in's code is put between the two).
\* code: lib/claude_vm/control/service/jobs.py Jobs._asked
\*   "return self.followed(await self.launch(job, method, own, agent=caller.agent), given, caller)"
\* code: lib/claude_vm/control/service/jobs.py Jobs.launch
\*   "self._launching[job] = None"
LaunchBegins(j) ==
    /\ svcUp /\ job[j].spc = "admitted"
    /\ job' = [job EXCEPT ![j].spc = "launch"]
    /\ last' = <<"launch_begins", j>>
    /\ UNCHANGED <<sock, backlog, updv>>

\* Every await of launch's before Units.start, each a point a cancel can come in at (spc "launch"), the row's read last:
\* block: lib/claude_vm/control/service/jobs.py Jobs.launch
\*   "handed = None if self.handed is None else await self.handed()"
\*   "asked = {\"method\": method, \"arguments\": given, **(approved or {}), **({AGENT: True} if agent else {})}"
\*   "asked |= {} if plan is None or plan.inputs is None else dict(await plan.inputs(given))"
\*   "asked |= {} if handed is None else dict(handed)"
\*   "inputs = json.dumps(asked, sort_keys=True, separators=(\",\", \":\"))"
\*   "await asyncio.to_thread(_made, folder, f\"{inputs}\\n\".encode())"
\*   "handing = None if plan is None else plan.handed"
\*   "if handing is not None:"
\*   "await handing(folder)"
\*   "hosts = () if plan is None or plan.reached is None else plan.reached(asked)"
\*   "if await self.state(job) == CANCELLING or self._launching.pop(job, None) is not None:"
StartRead(j) ==
    /\ svcUp /\ job[j].spc = "launch"
    /\ IF job[j].row = "cancelling"
       THEN /\ job' = [job EXCEPT ![j].spc = "unstarting"]
            /\ last' = <<"start_refused", j>>
       ELSE /\ job' = [job EXCEPT ![j].spc = "read"]
            /\ last' = <<"row_read", j>>
    /\ UNCHANGED <<sock, backlog, updv>>

\* The read returns, and no await comes between giving up the kept cancel and Units.start's asked:
\* block: lib/claude_vm/control/service/jobs.py Jobs.launch
\*   "if await self.state(job) == CANCELLING or self._launching.pop(job, None) is not None:"
\*   "return await self._unstarted(job)"
\*   "await self.starter.start(job, folder, method, given, hosts=hosts)"
\* block: lib/claude_vm/control/service/starter.py Units.start
\*   "self.asked[job] = None"
\*   "try:"
\*   "await self._start(job, folder, method, arguments, hosts)"
\* code: lib/claude_vm/control/service/starter.py Units._start
\*   "self.until[job] = self.clock() + self.pending"
StartBegins(j) ==
    /\ svcUp /\ job[j].spc = "read"
    /\ IF job[j].launchBy
       THEN /\ job' = [job EXCEPT ![j].spc = "unstarting"]
            /\ last' = <<"start_kept", j>>
       ELSE /\ job' = [job EXCEPT ![j].spc = "connect", ![j].asked = "none", ![j].until = TRUE]
            /\ last' = <<"start", j>>
    /\ UNCHANGED <<sock, backlog, updv>>

\* code: lib/claude_vm/control/service/jobs.py Jobs._unstarted
\*   "await self._closing(job, CANCELLED, frozenset())"
\* code: lib/claude_vm/control/service/jobs.py Jobs._closing
\*   "closed = await self.store.write(functools.partial(_close, self.audit, job, ended, self.clock(), made=made))"
Unstarted(j) ==
    /\ svcUp /\ job[j].spc = "unstarting"
    /\ job' = [job EXCEPT ![j].spc = "unstarted", ![j].row = "cancelled", ![j].locks = FALSE]
    /\ last' = <<"unstarted", j>>
    /\ UNCHANGED <<sock, backlog, updv>>

\* code: lib/claude_vm/control/service/starter.py _handshake
\*   "connection.connect(str(path))"
\*   "except (FileNotFoundError, ConnectionRefusedError):"
\*   "raise Refused(BUSY) from None"
\*   "socket.send_fds(connection, [job_main.framed({\"id\": job})], [where])"
\* code: lib/claude_vm/control/service/starter.py Units._start
\*   "except Refused:"
\*   "self.until.pop(job, None)"
\* code: lib/claude_vm/control/service/starter.py Units.start
\*   "by = self.asked.pop(job, None)"
\* code: lib/claude_vm/control/service/jobs.py Jobs.launch
\*   "self._watch(job)"
Connects(j) ==
    /\ svcUp /\ job[j].spc = "connect"
    /\ IF ~Listening
       THEN /\ job' = [job EXCEPT ![j].spc = "failed", ![j].until = FALSE, ![j].asked = "absent",
                                  ![j].connectRefused = TRUE]
            /\ UNCHANGED backlog
            /\ last' = <<"connect_refused", j>>
       ELSE /\ job' = [job EXCEPT ![j].spc = "answer", ![j].conn = "open"]
            /\ backlog' = backlog \cup {j}
            /\ last' = <<"connected", j>>
    /\ UNCHANGED <<sock, updv>>

\* code: lib/claude_vm/control/service/starter.py _handshake
\*   "said, handed = job_main.received(connection, job_main.HANDED)"
\*   "raise NotStarted(f\"The job's unit did not answer within {wait:g} s.\") from None"
\*   "raise NotStarted(\"The job's unit ended the connection before it answered.\")"
\* code: lib/claude_vm/control/job/main.py received
\*   "except ConnectionResetError:"
\* code: lib/claude_vm/control/service/starter.py Units._start
\*   "held = self.held[job] = _held(said, handed)"
Answered(j) ==
    /\ svcUp /\ job[j].spc = "answer"
    /\ \/ /\ job[j].answerLine
          /\ job' = [job EXCEPT ![j].spc = "keeping", ![j].held = "nowriter"]
          /\ last' = <<"answered", j>>
       \/ /\ ~job[j].answerLine
          /\ job' = [job EXCEPT ![j].spc = "failed", ![j].conn = "closed", ![j].asked = "absent"]
          /\ last' = IF job[j].conn = "closed" THEN <<"reset", j>> ELSE <<"unanswered", j>>
    /\ UNCHANGED <<sock, backlog, updv>>

\* code: lib/claude_vm/control/service/starter.py Units._start
\*   "await asyncio.to_thread(_kept, Path(folder), held)"
\* code: lib/claude_vm/control/service/starter.py _kept
\*   "handle = os.open(UNIT, flags, UNIT_MODE, dir_fd=where)"
Kept(j) ==
    /\ svcUp /\ job[j].spc = "keeping"
    /\ job' = [job EXCEPT ![j].spc = "granting", ![j].file = TRUE]
    /\ last' = <<"kept", j>>
    /\ UNCHANGED <<sock, backlog, updv>>

\* code: lib/claude_vm/control/service/starter.py Units._start
\*   "grant = await self._opened(job, held.unit, method, arguments, hosts)"
\*   "writer.write(job_main.framed({\"grant\": grant}))"
\*   "answered = self.held.get(job)"
\*   "await self.stop(answered.unit)"
Granting(j) ==
    /\ svcUp /\ job[j].spc = "granting"
    /\ IF job[j].conn = "open"
       THEN /\ job' = [job EXCEPT ![j].spc = "redeem", ![j].grantLine = TRUE]
            /\ last' = <<"granted", j>>
       ELSE /\ job' = [job EXCEPT ![j] = [UnitStopped(@) EXCEPT !.spc = "failed", !.asked = "absent"]]
            /\ last' = <<"grant_unsent", j>>
    /\ UNCHANGED <<sock, backlog, updv>>

\* code: lib/claude_vm/control/service/starter.py Units._start
\*   "redeemed = (await self._answer(reader)).get(\"redeemed\") is True"
\*   "raise NotStarted(\"The job did not redeem its grant.\")"
\*   "held.writer = writer"
\*   "writer.close()"
\* code: lib/claude_vm/control/service/starter.py Units._answer
\*   "said = await asyncio.wait_for(reader.readuntil(b\"\\n\"), self.wait)"
\* block: lib/claude_vm/control/service/starter.py Units.start
\*   "finally:"
\*   "by = self.asked.pop(job, None)"
\*   "if by is not None:"
\*   "await self._sent(self.held[job], by)"
\* code: lib/claude_vm/control/service/starter.py Units._sent
\*   "held.writer.write(job_main.framed({\"cancel\": one_line(by, job_main.BY_MOST)}))"
Redeemed(j) ==
    /\ svcUp /\ job[j].spc = "redeem"
    /\ \/ /\ job[j].redeemedLine
          /\ job' = [job EXCEPT ![j].spc = "started",
                                ![j].held = IF @ = "nowriter" THEN "writer" ELSE @,
                                ![j].asked = "absent",
                                ![j].cancelLine = @ \/ job[j].asked = "by"]
          /\ last' = IF job[j].asked = "by" THEN <<"started_sends_kept", j>> ELSE <<"started", j>>
       \/ /\ ~job[j].redeemedLine
          /\ job' = [job EXCEPT ![j] = [UnitStopped(@) EXCEPT !.spc = "failed", !.asked = "absent",
                                                              !.conn = "closed"]]
          /\ last' = <<"unredeemed", j>>
    /\ UNCHANGED <<sock, backlog, updv>>

\* code: lib/claude_vm/control/service/jobs.py Jobs.launch
\*   "await self.store.write(functools.partial(_started, job, method, handed, self.clock()))"
\* code: lib/claude_vm/control/service/jobs.py _running
\*   "connection.execute(\"UPDATE jobs SET state = 'running' WHERE id = ? AND state = 'admitted'\", (job,))"
Started(j) ==
    /\ svcUp /\ job[j].spc = "started"
    /\ job' = [job EXCEPT ![j].spc = "watched", ![j].row = IF @ = "admitted" THEN "running" ELSE @]
    /\ last' = <<"running", j>>
    /\ UNCHANGED <<sock, backlog, updv>>

\* code: lib/claude_vm/control/service/jobs.py Jobs.settle
\*   "if await self.starter.alive(job):"
\*   "ended = _outcome(record) or LOST"
\* code: lib/claude_vm/control/service/jobs.py Jobs.recover
\*   "ended = await self.settle(job)"
\* code: lib/claude_vm/control/service/jobs.py _close
\*   "connection.execute(\"DELETE FROM job_locks WHERE job = ?\", (job,))"
Settle(j) ==
    /\ svcUp /\ job[j].spc \in {"failed", "watched", "gone"} /\ job[j].row \in Open
    /\ ~StarterAlive(job[j])
    /\ job' = [job EXCEPT ![j].row = IF job[j].jend \in Outcomes THEN "closed" ELSE "lost",
                          ![j].locks = FALSE, ![j].held = "none", ![j].until = FALSE]
    /\ last' = <<"settled", j>>
    /\ UNCHANGED <<sock, backlog, updv>>

\* code: lib/claude_vm/control/service/starter.py PENDING
\*   "PENDING: Final = units.START + units.STOP"
PendingPassed(j) ==
    /\ job[j].until /\ job[j].spc = "failed"
    /\ job' = [job EXCEPT ![j].until = FALSE]
    /\ last' = <<"pending_passed", j>>
    /\ UNCHANGED <<sock, backlog, updv>>

\* code: lib/claude_vm/control/service/jobs.py _cancelling
\*   "connection.execute(f\"UPDATE jobs SET state = ? WHERE id = ? AND {_IN_OPEN}\", (CANCELLING, job, *OPEN))"
CancelAsked(j) ==
    /\ svcUp /\ job[j].cpc = "idle" /\ job[j].row \in Open
    /\ job' = [job EXCEPT ![j].row = "cancelling", ![j].cpc = "units"]
    /\ last' = <<"cancelling", j>>
    /\ UNCHANGED <<sock, backlog, updv>>

\* block: lib/claude_vm/control/service/jobs.py Jobs._cancel
\*   "if job in self._launching:"
\*   "self._launching[job] = self._launching[job] or by"
\*   "return {\"id\": job, \"state\": CANCELLING, \"sent\": True}"
\*   "return {\"id\": job, \"state\": CANCELLING, \"sent\": await cancel(job, by)}"
\* block: lib/claude_vm/control/service/starter.py Units.cancel
\*   "if job in self.asked:"
\*   "self.asked[job] = self.asked[job] or by"
\*   "return True"
\*   "held = self.held.get(job)"
\*   "if held is None:"
\* code: lib/claude_vm/control/service/starter.py Units.cancel
\*   "if held.writer is None or held.writer.is_closing():"
\*   "return await self._sent(held, by)"
CancelUnits(j) ==
    /\ svcUp /\ job[j].cpc = "units"
    /\ LET r == job[j]
           h == [r EXCEPT !.cancelInLaunch = r.spc \in {"admitted", "launch", "read"},
                          !.cancelInStart = r.spc \in Starting]
       IN CASE r.spc \in Launching ->
                 /\ job' = [job EXCEPT ![j] = [h EXCEPT !.launchBy = TRUE, !.cpc = "done"]]
                 /\ last' = <<"cancel_reserved", j>>
            [] r.asked # "absent" ->
                 /\ job' = [job EXCEPT ![j] = [h EXCEPT !.asked = "by", !.cpc = "done"]]
                 /\ last' = <<"cancel_kept", j>>
            [] r.asked = "absent" /\ r.held = "writer" ->
                 /\ job' = [job EXCEPT ![j] = [h EXCEPT !.cancelLine = TRUE, !.cpc = "done"]]
                 /\ last' = <<"cancel_sent", j>>
            [] r.asked = "absent" /\ r.held \in {"nowriter", "file"} ->
                 /\ job' = [job EXCEPT ![j] = [h EXCEPT !.cpc = "show"]]
                 /\ last' = <<"cancel_no_writer", j>>
            [] r.asked = "absent" /\ r.held = "none" /\ r.spc \notin Launching ->
                 /\ job' = [job EXCEPT ![j] = [h EXCEPT !.cpc = "found"]]
                 /\ last' = <<"cancel_finds", j>>
    /\ UNCHANGED <<sock, backlog, updv>>

\* The file is read in a thread and the entry stored after it, over whatever Units.start stored meanwhile.
\* block: lib/claude_vm/control/service/starter.py Units.cancel
\*   "if held is None:"
\*   "held = await asyncio.to_thread(_found, self.folder / job)"
\*   "if held is None:"
\*   "return False"
\*   "self.held[job] = held"
CancelFound(j) ==
    /\ svcUp /\ job[j].cpc = "found"
    /\ IF job[j].file
       THEN /\ job' = [job EXCEPT ![j].held = "file", ![j].cpc = "show"]
            /\ last' = <<"cancel_found", j>>
       ELSE /\ job' = [job EXCEPT ![j].cpc = "done"]
            /\ last' = <<"cancel_unfound", j>>
    /\ UNCHANGED <<sock, backlog, updv>>

\* code: lib/claude_vm/control/service/starter.py Units.cancel
\*   "state, invocation = await self.show(held.unit)"
\*   "return invocation == held.invocation and state not in ENDED and await self.stop(held.unit)"
CancelShown(j) ==
    /\ svcUp /\ job[j].cpc = "show"
    /\ IF job[j].unit \in Listed
       THEN /\ job' = [job EXCEPT ![j] = [UnitStopped(@) EXCEPT !.cpc = "done"]]
            /\ last' = <<"cancel_stops", j>>
       ELSE /\ job' = [job EXCEPT ![j].cpc = "done"]
            /\ last' = <<"cancel_too_late", j>>
    /\ UNCHANGED <<sock, backlog, updv>>

(******************************* the updater ********************************)

\* code: lib/claude_vm/control/updater/updater.py serve
\*   "with _held(place):"
\*   "_listening(place)"
\*   "waited = _idle(place, wait)"
Request ==
    /\ \/ upc = "idle" /\ requests = 0
       \/ upc = "crashed" /\ requests = 1
    /\ upc' = "s_idle" /\ sock' = "listening" /\ late' = FALSE /\ requests' = requests + 1
    /\ last' = <<"request">>
    /\ UNCHANGED <<backlog, job, svcUp, current, applied, restartedOn, pending, pendingBefore, crashes>>

\* code: lib/claude_vm/control/updater/updater.py _idle
\*   "while running := _jobs(place):"
\*   "_waits(place, running, (wait, deadline), seen, tail)"
\* code: lib/claude_vm/control/updater/updater.py _waits
\*   "raise Refused(f\"A job still runs after {WAIT:g} s of waiting: nothing was done.\")"
ServeIdle ==
    /\ upc = "s_idle"
    /\ \/ /\ NoneCounted
          /\ upc' = "mark"
          /\ last' = <<"serve_idle">>
       \/ /\ ~NoneCounted /\ late
          /\ upc' = "done"
          /\ last' = <<"serve_refused">>
    /\ UNCHANGED <<sock, backlog, job, svcUp, current, applied, restartedOn, pending, pendingBefore, late>>
    /\ UNCHANGED <<crashes, requests>>

\* code: lib/claude_vm/control/updater/updater.py update
\*   "pending, before = _pending(place), running[\"version\"]"
\*   "_marked(place, before, version)"
\*   "drained = _drained(place, wait)"
\* code: lib/claude_vm/control/updater/updater.py _drained
\*   "deadline, stopped, seen = time.monotonic() + (WAIT if wait else READ_WAIT), True, dict[str, float]()"
Mark ==
    /\ upc = "mark"
    /\ pendingBefore' = pending /\ pending' = TRUE /\ late' = FALSE /\ upc' = "d_stop"
    /\ last' = <<"mark">>
    /\ UNCHANGED <<sock, backlog, job, svcUp, current, applied, restartedOn, crashes, requests>>

\* code: lib/claude_vm/control/updater/updater.py _drained
\*   "_act(place, \"stop\", names.JOB_SOCKET_UNIT)"
DrainStop ==
    /\ upc = "d_stop"
    /\ sock' = "stopped" /\ backlog' = {}
    /\ job' = [k \in Jobs |-> IF k \in backlog THEN [job[k] EXCEPT !.conn = "closed"] ELSE job[k]]
    /\ upc' = "d_list"
    /\ last' = <<"drain_stop">>
    /\ UNCHANGED <<svcUp, current, applied, restartedOn, pending, pendingBefore, late, crashes, requests>>

\* code: lib/claude_vm/control/updater/updater.py _drained
\*   "while running := _jobs(place):"
\*   "_waits(place, running, (wait, deadline), seen)"
\*   "_act(place, \"start\", names.JOB_SOCKET_UNIT)"
\*   "if stopped and (told := _reopened(place, error)) is not None:"
\* code: lib/claude_vm/control/updater/updater.py _jobs
\*   "if len(words) >= 3 and _template(words[0]) == names.JOB_UNIT:"
\*   "if words[2] not in SETTLED or (len(words) >= 5 and words[4] in JOB_TYPES):"
\* code: lib/claude_vm/control/updater/updater.py update
\*   "if pending is None:"
\*   "if restoring or pending is not None:"
DrainList ==
    /\ upc = "d_list"
    /\ \/ /\ NoneCounted
          /\ upc' = IF pendingBefore THEN "p_stop" ELSE "switch"
          /\ UNCHANGED <<sock, pending>>
          /\ last' = <<"drain_empty">>
       \/ /\ ~NoneCounted /\ late
          /\ sock' = "listening" /\ pending' = pendingBefore /\ upc' = "done"
          /\ last' = <<"drain_refused">>
       \/ /\ ~NoneCounted /\ ~late
          /\ sock' = "listening" /\ upc' = "d_idle"
          /\ UNCHANGED pending
          /\ last' = <<"drain_waits">>
    /\ UNCHANGED <<backlog, job, svcUp, current, applied, restartedOn, pendingBefore, late, crashes, requests>>

\* code: lib/claude_vm/control/updater/updater.py _drained
\*   "if (waited := _idle(place, wait, deadline)) is not None:"
\*   "stopped = True"
DrainIdle ==
    /\ upc = "d_idle"
    /\ \/ /\ NoneCounted
          /\ upc' = "d_stop"
          /\ UNCHANGED pending
          /\ last' = <<"drain_idle">>
       \/ /\ ~NoneCounted /\ late
          /\ pending' = pendingBefore /\ upc' = "done"
          /\ last' = <<"drain_refused_open">>
    /\ UNCHANGED <<sock, backlog, job, svcUp, current, applied, restartedOn, pendingBefore, late, crashes, requests>>

\* code: lib/claude_vm/control/updater/updater.py update
\*   "switch(place, version)"
\*   "if (told := _reopened(place, error)) is not None:"
\* code: lib/claude_vm/control/updater/updater.py _reopened
\*   "unopened = _listening(place)"
Switch ==
    /\ upc = "switch"
    /\ \/ /\ current' = "new" /\ upc' = "apply" /\ UNCHANGED sock
          /\ last' = <<"switch">>
       \/ /\ sock' = "listening" /\ upc' = "done" /\ UNCHANGED current
          /\ last' = <<"switch_failed">>
    /\ UNCHANGED <<backlog, job, svcUp, applied, restartedOn, pending, pendingBefore, late, crashes, requests>>

\* code: lib/claude_vm/control/updater/updater.py update
\*   "_applied(place, folder, plan, forward)"
Apply ==
    /\ upc = "apply"
    /\ \/ /\ applied' = "new" /\ upc' = "restart" /\ UNCHANGED sock
          /\ last' = <<"apply">>
       \/ /\ sock' = "listening" /\ upc' = "done" /\ UNCHANGED applied
          /\ last' = <<"apply_failed">>
    /\ UNCHANGED <<backlog, job, svcUp, current, restartedOn, pending, pendingBefore, late, crashes, requests>>

\* aw-service runs from the release, so the switch's try-restart always restarts it: the asker of this request.
\* code: lib/claude_vm/control/updater/updater.py update
\*   "_restarted(place, plan)"
\* code: lib/claude_vm/control/updater/updater.py _restarted
\*   "_act(place, \"try-restart\", *stale)"
Restart ==
    /\ upc = "restart"
    /\ restartedOn' = "new"
    /\ job' = [k \in Jobs |-> ServiceGone(job[k])]
    /\ \/ /\ upc' = "unmark" /\ UNCHANGED sock
          /\ last' = <<"restarted">>
       \/ /\ upc' = "done" /\ sock' = "listening"
          /\ last' = <<"restart_failed">>
    /\ UNCHANGED <<backlog, svcUp, current, applied, pending, pendingBefore, late, crashes, requests>>

\* code: lib/claude_vm/control/updater/updater.py update
\*   "(place.releases / PENDING).unlink(missing_ok=True)"
Unmark ==
    /\ upc = "unmark"
    /\ pending' = FALSE /\ upc' = "listen"
    /\ last' = <<"unmark">>
    /\ UNCHANGED <<sock, backlog, job, svcUp, current, applied, restartedOn, pendingBefore, late, crashes, requests>>

\* code: lib/claude_vm/control/updater/updater.py update
\*   "unopened, said = _listening(place), f\"{version} runs.\""
\* code: lib/claude_vm/control/updater/updater.py main
\*   "_flushed(json.dumps(said) + \"\\n\")"
\* code: lib/claude_vm/control/updater/updater.py _flushed
\*   "except BrokenPipeError:"
Listen ==
    /\ upc = "listen"
    /\ sock' = "listening" /\ upc' = "done"
    /\ last' = <<"listening">>
    /\ UNCHANGED <<backlog, job, svcUp, current, applied, restartedOn, pending, pendingBefore, late, crashes, requests>>

\* An update a crash cut short (a mark stands) goes through _stopped_through: the service and both its sockets
\* stopped, the switch and the plan, then all started again; where a step fails, all are started and the mark kept.
\* code: lib/claude_vm/control/updater/updater.py _stopped_through
\*   "units = (names.API_SOCKET_UNIT, names.PAGE_SOCKET_UNIT, names.SERVICE_UNIT)"
\*   "_act(place, \"stop\", *units)"
PStop ==
    /\ upc = "p_stop"
    /\ \/ /\ svcUp' = FALSE /\ job' = [k \in Jobs |-> ServiceGone(job[k])] /\ upc' = "p_switch"
          /\ UNCHANGED sock
          /\ last' = <<"p_stop">>
       \/ /\ upc' = "done" /\ sock' = "listening" /\ UNCHANGED <<svcUp, job>>
          /\ last' = <<"p_stop_failed">>
    /\ UNCHANGED <<backlog, current, applied, restartedOn, pending, pendingBefore, late, crashes, requests>>

\* code: lib/claude_vm/control/updater/updater.py _stopped_through
\*   "switch(place, version)"
PSwitch ==
    /\ upc = "p_switch"
    /\ \/ /\ current' = "new" /\ upc' = "p_apply" /\ UNCHANGED <<sock, svcUp>>
          /\ last' = <<"p_switch">>
       \/ /\ svcUp' = TRUE /\ sock' = "listening" /\ upc' = "done" /\ UNCHANGED current
          /\ last' = <<"p_switch_failed">>
    /\ UNCHANGED <<backlog, job, applied, restartedOn, pending, pendingBefore, late, crashes, requests>>

\* code: lib/claude_vm/control/updater/updater.py _stopped_through
\*   "_applied(place, folder, plan, forward)"
PApply ==
    /\ upc = "p_apply"
    /\ \/ /\ applied' = "new" /\ upc' = "p_start" /\ UNCHANGED <<sock, svcUp>>
          /\ last' = <<"p_apply">>
       \/ /\ svcUp' = TRUE /\ sock' = "listening" /\ upc' = "done" /\ UNCHANGED applied
          /\ last' = <<"p_apply_failed">>
    /\ UNCHANGED <<backlog, job, current, restartedOn, pending, pendingBefore, late, crashes, requests>>

\* code: lib/claude_vm/control/updater/updater.py _stopped_through
\*   "_act(place, \"start\", *units)"
PStart ==
    /\ upc = "p_start"
    /\ svcUp' = TRUE /\ restartedOn' = "new" /\ upc' = "unmark"
    /\ last' = <<"p_start">>
    /\ UNCHANGED <<sock, backlog, job, current, applied, pending, pendingBefore, late, crashes, requests>>

\* The updater's process dies at any step (one crash at most); the next request finishes its mark.
UpdaterDies ==
    /\ crashes = 0 /\ upc \notin Resting
    /\ upc' = "crashed" /\ crashes' = 1
    /\ last' = <<"updater_dies", upc>>
    /\ UNCHANGED <<sock, backlog, job, svcUp, current, applied, restartedOn, pending, pendingBefore, late, requests>>

\* code: lib/claude_vm/control/updater/updater.py WAIT
\*   "WAIT = 3600.0"
Tick ==
    /\ upc \in Draining /\ ~late
    /\ late' = TRUE
    /\ last' = <<"wait_passes">>
    /\ UNCHANGED <<sock, backlog, job, svcUp, upc, current, applied, restartedOn, pending, pendingBefore, crashes>>
    /\ UNCHANGED requests

JobStep(j) == Accept(j) \/ UnitBegins(j) \/ JobAnswers(j) \/ JobGranted(j) \/ JobWorks(j) \/ JobEnds(j)
ServiceStep(j) ==
    \/ Ask(j) \/ LaunchBegins(j) \/ StartRead(j) \/ StartBegins(j) \/ Unstarted(j) \/ Connects(j)
    \/ Answered(j) \/ Kept(j) \/ Granting(j) \/ Redeemed(j)
    \/ Started(j) \/ Settle(j) \/ PendingPassed(j)
    \/ CancelAsked(j) \/ CancelUnits(j) \/ CancelFound(j) \/ CancelShown(j)
UpdaterStep ==
    \/ ServeIdle \/ Mark \/ DrainStop \/ DrainList \/ DrainIdle \/ Switch \/ Apply \/ Restart \/ Unmark \/ Listen
    \/ PStop \/ PSwitch \/ PApply \/ PStart

Next ==
    \/ \E j \in Jobs: JobStep(j) \/ ServiceStep(j)
    \/ Request \/ UpdaterStep \/ UpdaterDies \/ Tick

Spec ==
    /\ Init /\ [][Next]_vars
    /\ WF_vars(UpdaterStep) /\ WF_vars(Tick)
    /\ \A j \in Jobs: WF_vars(Settle(j)) /\ WF_vars(PendingPassed(j)) /\ WF_vars(Unstarted(j))

(******************************** properties ********************************)

\* 1. No job unit starts between the updater's last empty listing and its reload (X21).
NoStartAcrossSwitch == upc \in Window => NoneListed

\* 2. A start refused busy binds nothing: no start is admitted whose busy check found the job socket's path gone, and
\*    a start refused controller.busy leaves no row and no lock row.
BusyBindsNothing ==
    \A j \in Jobs: ~job[j].admittedStopped /\ (job[j].refusedBusy => job[j].row = "none" /\ ~job[j].locks)

\* 3. An admitted start whose connect is refused settles lost and frees its locks: Units.alive says no at once ...
RefusedConnectNotAlive == \A j \in Jobs: job[j].connectRefused /\ job[j].row \in Open => ~StarterAlive(job[j])
\*    ... and the job is closed lost, its lock rows gone.
RefusedConnectSettlesLost == \A j \in Jobs: job[j].connectRefused ~> (job[j].row = "lost" /\ ~job[j].locks)

\* 4. A cancel asked while a unit is starting reaches the job once it redeems: once Units.start has returned and
\*    Units.cancel has, a cancel that reached Units.cancel during the start is written on the job's connection, or the
\*    job's unit stopped ...
CancelReachesWhileStarting ==
    \A j \in Jobs: job[j].cancelInStart /\ job[j].spc \in {"started", "watched"} /\ job[j].cpc = "done"
                   => job[j].cancelLine \/ job[j].stopSent
\*    ... and so is one that reached it between the job's admission and Units.start, whose start never begins.
CancelReachesFromAdmission ==
    \A j \in Jobs: (job[j].cancelInLaunch \/ job[j].cancelInStart) /\ job[j].spc \in {"started", "watched"}
                   /\ job[j].cpc = "done"
                   => job[j].cancelLine \/ job[j].stopSent

\*    A job whose start is never begun is closed, cancelled or (the service gone first) lost, its lock rows freed.
UnstartedCloses == \A j \in Jobs: job[j].spc = "unstarting" ~> (job[j].row \notin Open /\ ~job[j].locks)

\* 5. Every return of the updater leaves the job socket listening (a crash is no return: the next request starts it).
SocketListeningAtReturn == upc = "done" => Listening

\* 6. An update's outcome stands when its asker is restarted: the switch restarts the service that asked, so its answer
\*    is lost, and what stands at rest is the release whole, or the PENDING mark that the next update finishes.
OutcomeStands == upc \in Resting => pending \/ (current = applied /\ applied = restartedOn)

\* 7. Every drain ends, either empty or given up at WAIT.
DrainEnds == [](upc \in Draining => <>(upc \notin Draining))

\* 8. A job whose connection broke before its work began says so (UNSTARTED_SAID, L43's finding 11), and only such a
\*    job: never a bare exception, and never "ask again" for a job whose work ran.
UnstartedSaysSo == \A j \in Jobs: job[j].jend \in Outcomes => (job[j].jend = "unstarted" <=> job[j].broke)

=============================================================================
