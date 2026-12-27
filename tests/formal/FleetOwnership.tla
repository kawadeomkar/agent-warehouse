---------------------------- MODULE FleetOwnership ----------------------------
(***************************************************************************)
(* Who may change the fleet's machines (§16.11): this computer, or the     *)
(* control VM it handed the fleet to. The state they share is the pool's   *)
(* mark (fleet/mark.py), the adopted machine's marker, this computer's     *)
(* fleet record (fleet/record.py), the controller's own record, its store  *)
(* and its hold, and the keys and logins on each machine. The parties:     *)
(* this computer's runs (the hand-over's last step, aw control take, aw    *)
(* control synced, the retire, its give-up, aw control rekey, aw init        *)
(* --import --take-over), the controller's service (its scheduler, its     *)
(* admission, the hold), one job it runs, and the world (the control VM    *)
(* stops and boots, a message is lost, a run of this computer's stops).    *)
(* Each action is one step of the code it names. Each "code:" comment     *)
(* names a function and quotes lines of it the action stands for, and a    *)
(* "block:" comment quotes lines that follow one another there, in their   *)
(* order; tests/unit/test_fleet_ownership_model.py fails once a quoted     *)
(* line is no longer there. tools/formal.py runs TLC on each property and  *)
(* tells each counterexample in these words;                               *)
(* .claude/skills/verify-fleet-ownership says how to run it and read it.   *)
(*                                                                         *)
(* Assumed, not read from code:                                            *)
(*  A1 One Proxmox host and pool: the pool's mark is one value. The        *)
(*     adopted machine's marker is the mark on it.                         *)
(*  A2 The control VM, once stopped, starts again only at its host's boot  *)
(*     and only where onboot is set, and its host answers no API call      *)
(*     while it boots: no boot falls between rebuilt.unbooted's read and   *)
(*     its write. A person never starts it by hand during a take-over.     *)
(*  A3 One message may be lost: the take-over's hello, the retire's        *)
(*     hand-back, a still(), the tell, one VM's take, or one machine's     *)
(*     step 8. A call to a control VM that is stopped fails.               *)
(*  A4 The controller's one job is a deploy of one machine: it reads the   *)
(*     fleet once, at its start (engine/fleet.py's _marked), then writes   *)
(*     over the fleet key, the gh login among what it delivers.            *)
(*  A5 The export's period may never come: only a row the code makes due   *)
(*     is taken to run.                                                    *)
(*  A6 One machine's part of a loop (the hand of one VM, its take, step 8  *)
(*     on one machine) is one step: a run again does each of its acts      *)
(*     again, each changing nothing where it was done.                     *)
(*  A7 Steps that change none of this state are left out: the hand-over's  *)
(*     HAND, the bootstrap key forgotten, the saves, the tailnet.          *)
(*  A8 This computer runs one command at a time: control and init take    *)
(*     the fleet's lock (§4.16). The one lift comes from another of the   *)
(*     controller's devices (aw control --lift there, a person approving).*)
(***************************************************************************)
EXTENDS Naturals, FiniteSets, TLC

CONSTANTS
    VMs,      \* the pool's VMs (model values)
    Adopted,  \* the machine machines.yml lists (a model value)
    Stops,    \* TRUE: the control VM may stop once (a crash, or a person's stop), which the take-over needs
    Insist    \* TRUE: a stopped run's command is run again before any other (the properties over time); FALSE: any
              \* command may follow a stop (the invariants)

Mach == VMs \cup {Adopted}
Commands == {"control", "take", "sync", "retire", "giveup", "rekey", "takeover"}
\* The step a person's run of each command begins with, for the counterexample's words.
Begun == [control |-> <<"run_control">>, take |-> <<"run_take">>, sync |-> <<"run_sync">>, retire |-> <<"run_retire">>,
          giveup |-> <<"run_giveup">>, rekey |-> <<"run_rekey">>, takeover |-> <<"run_takeover">>]
\* The step a stop of each command's run is, for the counterexample's words.
Stopped == [control |-> <<"stop_control">>, take |-> <<"stop_take">>, sync |-> <<"stop_sync">>,
            retire |-> <<"stop_retire">>, giveup |-> <<"stop_giveup">>, rekey |-> <<"stop_rekey">>,
            takeover |-> <<"stop_takeover">>]
NoRetire == [on |-> FALSE, rekey |-> FALSE, exported |-> FALSE, held |-> FALSE, marked |-> FALSE, told |-> FALSE,
             word |-> FALSE, tokens |-> FALSE, removed |-> FALSE, taking |-> FALSE]
\* The take-over's steps once rebuilt.unbooted has written onboot 0.
Taking == {"t_taking", "t_taken_in", "t_recorded", "t_unmarked", "t_tokens", "t_rekeyed"}

VARIABLES
    mark,       \* the pool's mark: "none" or "C" (fleet/mark.py's named, unnamed)
    marker,     \* the adopted machine's marker: "none" or "C"
    rec,        \* this computer's fleet.json: its controller, a hand-over under way, the retire's list, C kept retired
    crec,       \* the controller's own fleet.json: "none" until its import writes it naming "C"
    imported,   \* bootstrap.json's imported: the controller imported this computer's export
    handed,     \* bootstrap.json's handed: the VMs handed over
    taken,      \* bootstrap.json's taken: the VMs the take settled
    pkey,       \* the person's key line on each machine
    fkey,       \* the fleet key's line on each machine: the controller's
    reader,     \* the read job's account on each machine (aw-reader): the controller's
    gh,         \* the gh login the controller delivered to each machine
    ctoken,     \* the controller's own Proxmox token
    vault,      \* this computer's vault, holding the fleet's secrets
    same,       \* the vault is the one the controller imported (bootstrap.json's imported_vault)
    store,      \* the controller's store: "empty", "held" (the fleet's secrets in it) or "gone"
    up,         \* the control VM runs
    onboot,     \* the control VM starts at its host's boot
    hold,       \* the store's HOLD names this computer
    released,   \* RELEASED: a hand-back's release that names the store's identity
    rekeying,   \* REKEY: held for the re-key a release owes
    retired,    \* RETIRED: told it is retired
    moved,      \* the store was re-keyed since the hand-back the retire imported (retire.py's _changed)
    job,        \* the controller's one job: its state and the machine it names
    exp,        \* the newest export waiting on the controller: "none", "unfleeted" or "fleeted"
    due,        \* the export's row is due
    begun,      \* an export began since the controller's record named it
    synced,     \* every export aw control sync collected that names no controller, it said so of
    here,       \* the newest export collected on this computer, the one a take-over names
    rj,         \* retire.json
    proved,     \* the retire proved the VMs after its hold
    late,       \* a job wrote after the retire's proof
    pc,         \* this computer's step
    cmd,        \* the command this computer runs
    tk,         \* the machines this run's loop has been through
    left,       \* the VMs the take left in this run
    ends,       \* each property a run's end must keep: TRUE while every end so far kept it (Kept)
    owed,       \* the command a stop left, to run again
    stops,      \* this computer's runs stopped so far
    losses,     \* messages lost so far
    lifts,      \* lifts asked so far
    downs,      \* the control VM's stops so far
    last        \* the step just taken, for the counterexample's words

fleetv == <<mark, marker, rec, crec>>
bootv == <<imported, handed, taken>>
keysv == <<pkey, fkey, reader, gh, ctoken>>
herev == <<vault, same, here, synced>>
storev == <<store, hold, released, rekeying, retired, moved>>
vmv == <<up, onboot>>
exportv == <<exp, due, begun>>
retirev == <<rj, proved, late>>
budgetv == <<stops, losses, lifts, downs>>
runv == <<pc, cmd, tk, left, ends, owed>>
vars == <<fleetv, bootv, keysv, herev, storev, vmv, exportv, retirev, budgetv, runv, job, last>>

(***************************************************************************)
(* The gates. This computer may change a machine where fleet/mark.py's     *)
(* may_change passes (the pool's mark names no controller; on the adopted  *)
(* machine, its marker) and its vault opens the token and the host keys;  *)
(* on the adopted machine, by the person's key too. The controller may     *)
(* where mark.at_control passes (the mark and its own record both name     *)
(* it), its store holds the secrets, it was not told it is retired, and it *)
(* holds a way in: its token, or the fleet key's line.                     *)
(***************************************************************************)
\* code: lib/claude_vm/fleet/mark.py may_change
\*   "if mark.controller != NONE:"
\*   "return None"
GateHere(m) == IF m = Adopted THEN marker = "none" ELSE mark = "none"
\* code: lib/claude_vm/fleet/mark.py at_control
\*   "if mark.controller == record.controller:"
\*   "return None if mark.controller in (NONE, own) else may_change(mark, record)"
GateThere(m) == (IF m = Adopted THEN marker ELSE mark) = crec
HereMay(m) == GateHere(m) /\ vault /\ (m \in VMs \/ pkey[m])
ThereMay(m) == GateThere(m) /\ store = "held" /\ ~retired /\ (fkey[m] \/ (m \in VMs /\ ctoken))
\* What the controller can change now: a job admitted now (_admit refuses one while held, re-keying or retired), or
\* its one job past its gate, whatever the mark says since.
ThereCan(m) ==
    /\ up /\ store = "held"
    /\ \/ ThereMay(m) /\ ~hold /\ ~rekeying
       \/ job.st = "running" /\ job.on = m /\ fkey[m]
\* A re-key owed (retiring.owing): a release recorded that names the store's identity, or the key holder's word that
\* it released it; never the REKEY row alone, which a lift deletes once nothing is owed.
\* code: lib/claude_vm/control/service/retiring.py owing
\*   "if found.rekey:"
\*   "return release is not None and release[1] in (None, found.identity)"
Owing == released

Fresh(c) == CASE c = "control" -> IF ~rec.handing THEN "c_import" ELSE IF VMs \subseteq handed THEN "c_adopted"
                                  ELSE "c_hand"
              [] c = "take" -> "k_take"
              [] c = "sync" -> "s_collect"
              [] c = "retire" -> IF rec.ctl = "C"
                                 THEN IF rj.held THEN "r_hold" ELSE IF rj.exported THEN "r_keyed" ELSE "r_rekey"
                                 ELSE IF rj.marked THEN "r_step8" ELSE "r_unmarked"
              [] c = "giveup" -> "g_asked"
              [] c = "rekey" -> "e_rekey"
              [] c = "takeover" -> "t_answers"

\* Which command may begin: retire.planned goes on from the record's controller, its retire's list or retire.json's
\* closing; the give-up wherever the record names the controller, retire.json kept or not; take_over.planned past the
\* record only where retire.json keeps TAKING.
\* code: lib/claude_vm/control/retire.py planned
\*   "if found.controller != records.NONE:"
\*   "retire = found.retiring"
\*   "closing = _closing(home, found)"
\* code: lib/claude_vm/control/retire.py _giving_up
\*   "if found.controller != records.NONE:"
\*   "return found.controller"
\* code: lib/claude_vm/control/take_over.py planned
\*   "if gone is None or gone not in keyed or not retire._kept(home, gone).get(TAKING):"
Runs(c) == CASE c = "control" -> rec.ctl = "none" /\ ~rec.gone
             [] c = "take" -> rec.ctl = "C" /\ imported
             [] c = "sync" -> store # "gone"
             [] c = "retire" -> rec.ctl = "C" \/ rj.on
             [] c = "giveup" -> rec.ctl = "C"
             [] c = "rekey" -> rec.ctl = "C"
             [] c = "takeover" -> Stops /\ (rec.ctl = "C" \/ rj.taking)

Init ==
    /\ mark = "none" /\ marker = "none"
    /\ rec = [ctl |-> "none", handing |-> FALSE, retiring |-> {}, gone |-> FALSE]
    /\ crec = "none"
    /\ imported = FALSE /\ handed = {} /\ taken = {}
    /\ pkey = [m \in Mach |-> TRUE] /\ fkey = [m \in Mach |-> FALSE] /\ reader = [m \in Mach |-> FALSE]
    /\ gh = [m \in Mach |-> FALSE] /\ ctoken = TRUE
    /\ vault = TRUE /\ same = TRUE /\ store = "empty"
    /\ up = TRUE /\ onboot = TRUE
    /\ hold = FALSE /\ released = FALSE /\ rekeying = FALSE /\ retired = FALSE /\ moved = FALSE
    /\ job = [st |-> "none", on |-> Adopted]
    /\ exp = "none" /\ due = TRUE /\ begun = FALSE
    /\ synced = TRUE
    /\ here = "none"
    /\ rj = NoRetire /\ proved = FALSE /\ late = FALSE
    /\ pc = "idle" /\ cmd = "none" /\ tk = {} /\ left = {}
    /\ ends = [untaken |-> TRUE, takeover |-> TRUE, vms |-> TRUE, machine |-> TRUE]
    /\ owed = "none"
    /\ stops = 0 /\ losses = 0 /\ lifts = 0 /\ downs = 0
    /\ last = <<"init">>

\* What a run's end must keep, read in the state it ends in (e: "done" or "failed"; named: the VMs it names): each
\* stays TRUE in ends while every end kept it, and the properties below read ends.
Kept(e, named) ==
    [untaken |-> ends.untaken /\ (cmd \in {"control", "take"} /\ imported
                                    => /\ e = "done" => handed \subseteq taken
                                       /\ e = "failed" => handed \ taken \subseteq named),
     takeover |-> ends.takeover /\ (cmd = "takeover" /\ e = "failed" => (rec.ctl = "C" /\ mark = "C") \/ vault),
     vms |-> ends.vms /\ (cmd = "retire" /\ e = "done" => \A v \in VMs : ~fkey[v] /\ ~reader[v] /\ ~gh[v]),
     machine |-> ends.machine /\ (cmd = "retire" /\ e = "done" => ~fkey[Adopted] /\ ~reader[Adopted] /\ ~gh[Adopted])]
\* A run's end: failed, naming what it names; done, the stop it was run again for finished.
Failed(named, step) ==
    /\ pc' = "idle" /\ cmd' = "none" /\ tk' = {} /\ left' = {}
    /\ ends' = Kept("failed", named) /\ UNCHANGED owed
    /\ last' = step
Ends(step) ==
    /\ pc' = "idle" /\ cmd' = "none" /\ tk' = {} /\ left' = {}
    /\ ends' = Kept("done", {}) /\ owed' = IF owed = cmd THEN "none" ELSE owed
    /\ last' = step
Goes(to, step) == pc' = to /\ last' = step /\ UNCHANGED <<cmd, tk, left, ends, owed>>
\* A message lost (A3), at most once.
Lose == losses = 0 /\ losses' = 1

(***************************************************************************)
(* This computer: a person runs a command; a run stopped is run again.     *)
(***************************************************************************)
Run(c) ==
    /\ pc = "idle" /\ (~Insist \/ owed = "none" \/ owed = c) /\ Runs(c)
    /\ pc' = Fresh(c) /\ cmd' = c /\ tk' = {} /\ left' = {}
    /\ last' = Begun[c]
    /\ UNCHANGED <<fleetv, bootv, keysv, herev, storev, vmv, exportv, retirev, budgetv, ends, owed, job>>

Stop ==
    /\ pc # "idle" /\ stops = 0
    /\ stops' = 1 /\ owed' = cmd
    /\ pc' = "idle" /\ cmd' = "none" /\ tk' = {} /\ left' = {}
    /\ last' = Stopped[cmd]
    /\ UNCHANGED <<fleetv, bootv, keysv, herev, storev, vmv, exportv, retirev, losses, lifts, downs, ends, job>>

(***************************************************************************)
(* The hand-over's last step (aw control, once the controller answers).    *)
(***************************************************************************)
\* code: lib/claude_vm/control/bootstrap.py _half.last
\*   "imported_said = \"\" if restoring is not None or before else await imported(at, controller)"
\* code: lib/claude_vm/control/handover.py imported
\*   "record.write(where, _named(staged, controller))"
\*   "for entry, value in sorted(carried.items()):"
\*   "paths.fleet_dir(where).rename(paths.fleet_dir(home))"
Import ==
    /\ pc = "c_import"
    /\ IF up
       THEN /\ store' = "held" /\ crec' = "C"
            /\ Goes("c_imported", <<"import">>)
       ELSE /\ Failed({}, <<"import_down">>) /\ UNCHANGED <<store, crec>>
    /\ UNCHANGED <<mark, marker, rec, bootv, keysv, herev, hold, released, rekeying, retired, moved, vmv, exportv,
                   retirev, budgetv, job>>

\* code: lib/claude_vm/control/bootstrap.py _half.imported
\*   "await asyncio.to_thread(_imported, folder, request[\"digest\"])"
\* code: lib/claude_vm/control/bootstrap.py _imported
\*   "written = {**said, \"imported\": digest, \"imported_vault\": said.get(\"export_vault\", \"\")}"
Imported ==
    /\ pc = "c_imported"
    /\ imported' = TRUE
    /\ Goes("c_handing", <<"imported">>)
    /\ UNCHANGED <<fleetv, handed, taken, keysv, herev, storev, vmv, exportv, retirev, budgetv, job>>

\* code: lib/claude_vm/control/bootstrap.py _half.vms_handed
\*   "await asyncio.to_thread(_marked, home, controller, False, left, f\"{key.type} {key.data}\", probe)"
Handing ==
    /\ pc = "c_handing"
    /\ rec' = [rec EXCEPT !.handing = TRUE]
    /\ Goes(IF VMs \subseteq handed THEN "c_adopted" ELSE "c_hand", <<"handing">>)
    /\ UNCHANGED <<mark, marker, crec, bootv, keysv, herev, storev, vmv, exportv, retirev, budgetv, job>>

\* code: lib/claude_vm/control/machines.py handed
\*   "said, identity = await _one(ctx, host, route, admin, name, key, (fleet_id, controller), reader=reader)"
\*   "await asyncio.to_thread(done, name, identity)"
\* code: lib/claude_vm/control/bootstrap.py _handed
\*   "handed = [*said.get(\"handed\", []), identity]"
Hand(v) ==
    /\ pc = "c_hand" /\ v \in VMs \ handed
    /\ fkey' = [fkey EXCEPT ![v] = TRUE] /\ reader' = [reader EXCEPT ![v] = TRUE]
    /\ handed' = handed \cup {v}
    /\ Goes(IF VMs \subseteq handed' THEN "c_adopted" ELSE "c_hand", <<"hand", v>>)
    /\ UNCHANGED <<fleetv, imported, taken, pkey, gh, ctoken, herev, storev, vmv, exportv, retirev, budgetv, job>>

\* code: lib/claude_vm/control/adopted.py handed
\*   "home, plan.fleet, controller, reach, read, marker.token(read), checking=checking"
\* code: lib/claude_vm/control/bootstrap.py adopted_over
\*   "ended = await adopted.handed(home, plan, key, relayed, overs, say=say, pool=hook, lock=lock, reader=reader)"
AdoptedHanded ==
    /\ pc = "c_adopted"
    /\ marker' = "C"
    /\ fkey' = [fkey EXCEPT ![Adopted] = TRUE] /\ reader' = [reader EXCEPT ![Adopted] = TRUE]
    /\ Goes("c_named", <<"adopted_handed">>)
    /\ UNCHANGED <<mark, rec, crec, bootv, pkey, gh, ctoken, herev, storev, vmv, exportv, retirev, budgetv, job>>

\* code: lib/claude_vm/control/adopted.py handed
\*   "if pool is not None:"
\*   "await pool()"
\* code: lib/claude_vm/control/bootstrap.py _half.last
\*   "await pool_marked(admin, each, controller, True)"
PoolsNamed ==
    /\ pc = "c_named"
    /\ mark' = "C"
    /\ Goes("c_marked", <<"pools_named">>)
    /\ UNCHANGED <<marker, rec, crec, bootv, keysv, herev, storev, vmv, exportv, retirev, budgetv, job>>

\* code: lib/claude_vm/control/bootstrap.py _half.last
\*   "await asyncio.to_thread(_marked, home, controller, True)"
\*   "taken_said = \"\" if restoring is not None else await took(controller)"
RecordNamed ==
    /\ pc = "c_marked"
    /\ rec' = [rec EXCEPT !.ctl = "C", !.handing = FALSE]
    /\ Goes("k_take", <<"record_named">>)
    /\ UNCHANGED <<mark, marker, crec, bootv, keysv, herev, storev, vmv, exportv, retirev, budgetv, job>>

(***************************************************************************)
(* The take: the hand-over's end, and aw control take. Each VM handed is  *)
(* taken (again where taken), then the vault removed once every one is.   *)
(***************************************************************************)
\* The take job admitted (none while held, re-keying or retired) and the fleet key's line there to prove.
Lands(v) == up /\ ~hold /\ ~rekeying /\ ~retired /\ fkey[v]

\* code: lib/claude_vm/control/client/taken.py take
\*   "end = _one(controller, control_dir, machine, connect, err)"
\*   "_kept_as(controller.folder, end.field, machine)"
\*   "left.append(shown)"
\* code: lib/claude_vm/control/job/take.py Take.__call__
\*   "found = await keylines.only(step.job, step.target, key, person=person, **on)"
\* code: lib/claude_vm/control/service/jobs.py _admit
\*   "if not _held_admits(method, caller, connection):"
TakeOne(v) ==
    /\ pc = "k_take" /\ v \in handed \ tk
    /\ tk' = tk \cup {v}
    /\ \/ /\ Lands(v)
          /\ pkey' = [pkey EXCEPT ![v] = FALSE] /\ taken' = taken \cup {v}
          /\ last' = <<"took", v>> /\ UNCHANGED <<left, losses>>
       \/ /\ Lands(v) /\ Lose
          /\ left' = left \cup {v} /\ last' = <<"take_lost", v>> /\ UNCHANGED <<pkey, taken>>
       \/ /\ ~Lands(v)
          /\ left' = left \cup {v} /\ last' = <<"take_refused", v>> /\ UNCHANGED <<pkey, taken, losses>>
    /\ UNCHANGED <<pc, cmd, ends, owed>>
    /\ UNCHANGED <<fleetv, imported, handed, fkey, reader, gh, ctoken, herev, storev, vmv, exportv, retirev, stops,
                   lifts, downs, job>>

\* code: lib/claude_vm/control/client/taken.py take
\*   "return False, [*lines, goes_on(left)]"
\* code: lib/claude_vm/control/bootstrap.py _half.took
\*   "if await _untaken(ctx, client.folder):"
\*   "adopted_ends.append(EXITS[\"failed\"])"
\* code: lib/claude_vm/control/client/taken.py untaken
\*   "return tuple(named(kept, each) for each in handed if each not in settled) if kept.get(\"imported\") else ()"
\* code: lib/claude_vm/control/client/taken.py word
\*   "return EXITS[\"done\" if every else \"failed\"]"
TakeLeft ==
    /\ pc = "k_take" /\ handed \subseteq tk /\ left # {}
    /\ IF cmd = "control"
       THEN IF handed \subseteq taken THEN Ends(<<"goes_on_retaken">>) ELSE Failed(handed \ taken, <<"untaken">>)
       ELSE Failed(left, <<"goes_on">>)
    /\ UNCHANGED <<fleetv, bootv, keysv, herev, storev, vmv, exportv, retirev, budgetv, job>>

\* code: lib/claude_vm/control/client/taken.py take
\*   "return True, [*lines, unvaulted(home, kept, environ)]"
\* code: lib/claude_vm/control/client/taken.py unvaulted
\*   "if vault.exists() and sealed.digest(home) != kept.get(\"imported_vault\"):"
\*   "vault.unlink(missing_ok=True)"
Unvaulted ==
    /\ pc = "k_take" /\ handed \subseteq tk /\ left = {}
    /\ vault' = (vault /\ ~same)
    /\ Ends(IF vault /\ ~same THEN <<"vault_changed">> ELSE <<"unvaulted">>)
    /\ UNCHANGED <<fleetv, bootv, keysv, same, here, synced, storev, vmv, exportv, retirev, budgetv, job>>

(***************************************************************************)
(* The export: the controller's scheduler, and aw control sync.            *)
(***************************************************************************)
\* code: lib/claude_vm/control/service/backup.py Backups.inputs
\*   "return {layer.FOLDER: {} if self.folder is None else dict(await self.folder())}"
\* code: lib/claude_vm/control/service/jobs.py _held_admits
\*   "if held is None or method == names.EXPORT_BACKUP:"
ExportRuns ==
    /\ up /\ due /\ store # "gone" /\ ~retired
    /\ exp' = IF crec = "C" THEN "fleeted" ELSE "unfleeted"
    /\ due' = FALSE /\ begun' = (begun \/ crec = "C")
    /\ last' = IF crec = "C" THEN <<"export_fleeted">> ELSE <<"export_unfleeted">>
    /\ UNCHANGED <<fleetv, bootv, keysv, herev, storev, vmv, retirev, budgetv, runv, job>>

\* code: lib/claude_vm/control/service/backup.py put
\*   "return await scheduler.keep(ROW, names.EXPORT_BACKUP, {}, due_at=now, period=period)"
PeriodPasses ==
    /\ up /\ ~due /\ store # "gone"
    /\ due' = TRUE
    /\ last' = <<"period">>
    /\ UNCHANGED <<fleetv, bootv, keysv, herev, storev, vmv, exp, begun, retirev, budgetv, runv, job>>

\* code: lib/claude_vm/control/service/main.py _exported
\*   "await backup.again(made.scheduler, made.store, await made.fleet.handed())"
\* code: lib/claude_vm/control/service/backup.py again
\*   "if began is not None and began >= handed:"
\*   "return await scheduler.due(ROW, scheduler.clock())"
\* code: lib/claude_vm/control/service/opened.py Opened._handed
\*   "if held is None or held.controller == record.NONE or held.handing_over is not None:"
ExportAgain ==
    /\ up /\ crec = "C" /\ ~begun /\ ~due
    /\ due' = TRUE
    /\ last' = <<"export_again">>
    /\ UNCHANGED <<fleetv, bootv, keysv, herev, storev, vmv, exp, begun, retirev, budgetv, runv, job>>

\* code: lib/claude_vm/control/client/saves.py sync
\*   "done = [(save, *_export(save, key, opening, connected, err, controller.controller)) for save in exports]"
\*   "if newest and newest[-1][1] is False:"
\*   "print(_unfleeted(str(newest[-1][0]), due), file=err)"
\* code: lib/claude_vm/control/client/saves.py _export
\*   "restore.fleet_of(folder, controller)"
SyncCollects ==
    /\ pc = "s_collect"
    /\ IF up
       THEN /\ here' = IF exp = "none" THEN here ELSE exp
            /\ exp' = "none"
            \* sync says EXPORT_UNFLEETED of an export that holds no record naming the controller.
            /\ LET said == exp = "unfleeted"
               IN synced' = (synced /\ (exp = "unfleeted" /\ rec.ctl = "C" => said))
            /\ Ends(IF exp = "unfleeted" THEN <<"sync_unfleeted">> ELSE <<"sync">>)
       ELSE /\ Failed({}, <<"sync_unlisted">>) /\ UNCHANGED <<here, exp, synced>>
    /\ UNCHANGED <<fleetv, bootv, keysv, vault, same, storev, vmv, due, begun, retirev, budgetv, job>>

(***************************************************************************)
(* The controller's one job, and the hold's lift.                          *)
(***************************************************************************)
\* code: lib/claude_vm/control/service/jobs.py _admit
\*   "if rekeying(connection) is not None and method != names.EXPORT_BACKUP:"
\*   "if not _held_admits(method, caller, connection):"
\* code: lib/claude_vm/control/service/jobs.py _held_admits
\*   "if retired(connection):"
JobAdmitted(m) ==
    /\ up /\ job.st = "none" /\ ~rekeying /\ ~hold /\ ~retired /\ store = "held"
    /\ job' = [st |-> "admitted", on |-> m]
    /\ last' = <<"job_admitted", m>>
    /\ UNCHANGED <<fleetv, bootv, keysv, herev, storev, vmv, exportv, retirev, budgetv, runv>>

\* code: lib/claude_vm/engine/fleet.py _marked
\*   "rule = mark.refusal(comment, host.fleet, own)"
\* code: lib/claude_vm/fleet/mark.py at_control
\*   "if mark.controller == record.controller:"
JobGated ==
    /\ up /\ job.st = "admitted"
    /\ job' = [job EXCEPT !.st = IF GateThere(job.on) THEN "running" ELSE "done"]
    /\ last' = IF GateThere(job.on) THEN <<"job_gated", job.on>> ELSE <<"job_refused", job.on>>
    /\ UNCHANGED <<fleetv, bootv, keysv, herev, storev, vmv, exportv, retirev, budgetv, runv>>

\* code: lib/claude_vm/guest/layer2/github.py GitHubAuth._rest
\*   "await claude_settings.write_file(ctx, MARKER, MARKER_MODE, f\"{want.digest}\\n\")"
JobWrites ==
    /\ up /\ job.st = "running"
    /\ IF fkey[job.on]
       THEN /\ gh' = [gh EXCEPT ![job.on] = TRUE] /\ late' = (late \/ proved)
            /\ last' = <<"job_writes", job.on>>
       ELSE /\ UNCHANGED <<gh, late>> /\ last' = <<"job_unreached", job.on>>
    /\ job' = [job EXCEPT !.st = "done"]
    /\ UNCHANGED <<fleetv, bootv, pkey, fkey, reader, ctoken, herev, storev, vmv, exportv, rj, proved, budgetv, runv>>

\* code: lib/claude_vm/control/service/retiring.py _lifted
\*   "if owing(found, _named(None, found, now, connection)):"
\*   "_unowed(connection, None)"
\* code: lib/claude_vm/control/service/retiring.py lifted_hold
\*   "if jobs.holder(connection) != device or jobs.retired(connection):"
\* The retire's proof stands while its hold does: a retire run again proves again after its hold (_before).
Lift ==
    /\ up /\ hold /\ lifts = 0 /\ ~Owing
    /\ hold' = retired /\ rekeying' = FALSE /\ released' = FALSE /\ lifts' = 1 /\ proved' = (proved /\ retired)
    /\ last' = <<"lift">>
    /\ UNCHANGED <<fleetv, bootv, keysv, herev, store, retired, moved, vmv, exportv, rj, late, stops, losses, downs,
                   runv, job>>

(***************************************************************************)
(* The control VM stops and boots (A2).                                    *)
(***************************************************************************)
CtrlStops ==
    /\ Stops /\ up /\ downs = 0
    /\ up' = FALSE /\ downs' = 1
    /\ job' = IF job.st \in {"admitted", "running"} THEN [job EXCEPT !.st = "done"] ELSE job
    /\ last' = <<"ctrl_stops">>
    /\ UNCHANGED <<fleetv, bootv, keysv, herev, storev, onboot, exportv, retirev, stops, losses, lifts, runv>>

CtrlBoots ==
    /\ ~up /\ onboot /\ store # "gone"
    /\ up' = TRUE
    /\ last' = <<"ctrl_boots">>
    /\ UNCHANGED <<fleetv, bootv, keysv, herev, storev, onboot, exportv, retirev, budgetv, runv, job>>

(***************************************************************************)
(* The retire (aw control retire): steps 2 to 6 before the hold, the hold *)
(* and its drain, the proof, the record, the mark, step 8, the tell, the   *)
(* tokens and the controller's end.                                        *)
(***************************************************************************)
\* code: lib/claude_vm/control/retire.py _imported
\*   "await asyncio.to_thread(_keep, home, plan.controller, **{REKEY: True, TAKING: False})"
RetireRekeyKept ==
    /\ pc = "r_rekey"
    /\ rj' = [rj EXCEPT !.on = TRUE, !.rekey = TRUE, !.taking = FALSE]
    /\ Goes("r_handback", <<"rekey_kept">>)
    /\ UNCHANGED <<fleetv, bootv, keysv, herev, storev, vmv, exportv, proved, late, budgetv, job>>

\* code: lib/claude_vm/control/retire.py _imported
\*   "imported = await over.imported(await held.handed_back())"
\* code: lib/claude_vm/control/service/jobs.py _admit
\*   "if method == names.RETIRE_HANDED:"
\*   "released(connection, caller.device, now)"
\*   "if holder(connection) is None:"
HandedBack ==
    /\ pc = "r_handback"
    /\ \/ /\ up /\ ~rekeying /\ ~retired
          /\ released' = TRUE /\ hold' = TRUE
          /\ Goes("r_import", <<"handed_back">>) /\ UNCHANGED losses
       \/ /\ up /\ ~rekeying /\ ~retired /\ Lose
          /\ Failed({}, <<"handback_lost">>) /\ UNCHANGED <<released, hold>>
       \/ /\ ~(up /\ ~rekeying /\ ~retired)
          /\ Failed({}, <<"handback_refused">>) /\ UNCHANGED <<released, hold, losses>>
    /\ UNCHANGED <<fleetv, bootv, keysv, herev, store, rekeying, retired, moved, vmv, exportv, retirev, stops, lifts,
                   downs, job>>

\* code: lib/claude_vm/control/retire.py _imported
\*   "await asyncio.to_thread(_keep, home, plan.controller, **{EXPORTED: imported.digest, JOINED: imported.machines})"
\* code: lib/claude_vm/control/client/handback.py imported
\*   "sealed.write(home, own, secrets_, expect=current)"
\* Inside the window (rj.held) the retire holds the controller again after the import, which drains a job a lift let
\* in while the hand-back was asked: it is the hold's digest the proof goes on from.
\* (A store that changes under every hold stops the retire after AGAIN_MOST of these, UNSETTLED: the model's one lift
\* and one re-key never reach it.)
\* code: lib/claude_vm/control/retire.py _before
\*   "while _changed(hold, await asyncio.to_thread(_kept, home, plan.controller)):"
\* block: lib/claude_vm/control/retire.py _before
\*   "await _imported(home, plan, held, over, say)"
\*   "hold = await held.hold()"
HandBackImported ==
    /\ pc = "r_import"
    /\ vault' = TRUE /\ same' = FALSE /\ moved' = FALSE
    /\ rj' = [rj EXCEPT !.exported = TRUE]
    /\ Goes(IF rj.held THEN "r_hold" ELSE "r_keyed", <<"handback_imported">>)
    /\ UNCHANGED <<fleetv, bootv, keysv, here, synced, store, hold, released, rekeying, retired, vmv, exportv, proved,
                   late, budgetv, job>>

\* code: lib/claude_vm/control/retire.py _keyed
\*   "keyed = await held.keyed(vm)"
\* code: lib/claude_vm/control/service/jobs.py _held_admits
\*   "if method not in (KEYED, names.RETIRE_HANDED) or caller.role is not names.Role.BRIDGE or caller.device != held:"
RetireKeyed ==
    /\ pc = "r_keyed"
    /\ pkey' = [m \in Mach |-> IF m \in VMs /\ up /\ ~rekeying /\ ~retired THEN TRUE ELSE pkey[m]]
    /\ Goes(IF rj.held THEN "r_proved" ELSE "r_hold", <<"keyed">>)
    /\ UNCHANGED <<fleetv, bootv, fkey, reader, gh, ctoken, herev, storev, vmv, exportv, retirev, budgetv, job>>

\* code: lib/claude_vm/control/client/hold.py held
\*   "answer, method = _asked(session, retiring.HOLD, controller, again), retiring.HOLD"
\* code: lib/claude_vm/control/service/retiring.py _hold
\*   "if jobs.rekeying(connection) is not None:"
\*   "connection.execute(\"INSERT INTO settings (name, value, changed_at) VALUES (?, ?, ?)\", (jobs.HOLD, device, now))"
Hold ==
    /\ pc = "r_hold"
    /\ IF up /\ ~rekeying
       THEN /\ hold' = TRUE /\ Goes("r_drained", <<"hold">>)
       ELSE /\ UNCHANGED hold /\ Failed({}, <<"hold_refused">>)
    /\ UNCHANGED <<fleetv, bootv, keysv, herev, store, released, rekeying, retired, moved, vmv, exportv, retirev,
                   budgetv, job>>

\* block: lib/claude_vm/control/client/hold.py held
\*   "if not jobs and method == retiring.DRAINED:"
\*   "answer, method = _asked(session, retiring.HOLD, controller, again), retiring.HOLD"
\*   "continue"
\*   "if not jobs:"
\* code: lib/claude_vm/control/retire.py _before
\*   "await asyncio.to_thread(_keep, home, plan.controller, **{HELD: True})"
\*   "while _changed(hold, await asyncio.to_thread(_kept, home, plan.controller)):"
\* code: lib/claude_vm/control/retire.py _changed
\*   "same = hold.listed is None or hold.listed == listed or (not listed and hold.listed in empty)"
\*   "return hold.digest != kept.get(EXPORTED) or not same"
Drained ==
    /\ pc = "r_drained"
    /\ \/ /\ up /\ hold /\ job.st \notin {"admitted", "running"}
          /\ rj' = [rj EXCEPT !.held = TRUE]
          /\ Goes(IF rj.exported /\ ~moved THEN "r_proved" ELSE "r_rekey", <<"drained">>)
       \/ /\ up /\ job.st \in {"admitted", "running"}
          /\ UNCHANGED rj /\ Failed({}, <<"drain_left">>)
       \/ /\ ~(up /\ hold)
          /\ UNCHANGED rj /\ Failed({}, <<"drain_unheld">>)
    /\ UNCHANGED <<fleetv, bootv, keysv, herev, storev, vmv, exportv, proved, late, budgetv, job>>

\* code: lib/claude_vm/control/retire.py _before
\*   "proved = set(await _proved(over, [vm for vm in plan.vms if done.get(vm) == PROVED], say))"
\*   "machines = await _proved(over, plan.machines, say) if plan.machines else ()"
Proved ==
    /\ pc = "r_proved"
    /\ proved' = TRUE
    /\ Goes("r_still", <<"proved">>)
    /\ UNCHANGED <<fleetv, bootv, keysv, herev, storev, vmv, exportv, rj, late, budgetv, job>>

\* code: lib/claude_vm/control/retire.py retired
\*   "await held.still()"
\* code: lib/claude_vm/control/client/hold.py still
\*   "answer = session.call(retiring.DRAINED, {})"
\*   "raise _said(LIFTED if answered.code in NOT_HOLDING else MAYBE, controller, why) from None"
\* code: lib/claude_vm/control/service/retiring.py operations
\*   "if held[\"holder\"] is None:"
Still(at, next) ==
    /\ pc = at
    /\ \/ /\ up /\ hold /\ Goes(next, <<"still">>) /\ UNCHANGED losses
       \/ /\ up /\ hold /\ Lose /\ Failed({}, <<"still_lost">>)
       \/ /\ ~(up /\ hold) /\ Failed({}, IF up THEN <<"still_lifted">> ELSE <<"still_down">>) /\ UNCHANGED losses
    /\ UNCHANGED <<fleetv, bootv, keysv, herev, storev, vmv, exportv, retirev, stops, lifts, downs, job>>

\* code: lib/claude_vm/control/retire.py _recorded
\*   "changed = dataclasses.replace("
\*   "found, controller=records.NONE, controllers=named, retiring=listing, handing_over=None"
\*   "records.write(home, changed)"
RetireRecorded ==
    /\ pc = "r_recorded"
    /\ rec' = [ctl |-> "none", handing |-> FALSE, retiring |-> Mach, gone |-> TRUE]
    /\ Goes("r_still2", <<"recorded">>)
    /\ UNCHANGED <<mark, marker, crec, bootv, keysv, herev, storev, vmv, exportv, retirev, budgetv, job>>

\* code: lib/claude_vm/control/retire.py retired
\*   "said.extend(await unmarked(home, plan, admin, told))"
\* code: lib/claude_vm/control/take_over.py taken
\*   "for line in await retire.unmarked(home, plan, made.admin, say, again):"
\* code: lib/claude_vm/control/retire.py unmarked
\*   "line, written = await admin.unnamed(marks.Mark(plan.fleet, plan.controller))"
\*   "await asyncio.to_thread(_keep, home, plan.controller, **{MARKED: True})"
Unmarked(at, next) ==
    /\ pc = at
    /\ mark' = "none" /\ rj' = [rj EXCEPT !.marked = TRUE]
    /\ Goes(next, <<"unmarked">>)
    /\ UNCHANGED <<marker, rec, crec, bootv, keysv, herev, storev, vmv, exportv, proved, late, budgetv, job>>

\* code: lib/claude_vm/control/retire_run.py Here.unkeyed
\*   "told = list(await self._finished(adopted, keys, done) if adopted or passed else ())"
\*   "told.extend(await self._unkeyed(host, mine, keys, done))"
\* code: lib/claude_vm/control/machines.py unkeyed
\*   "removed = await keylines.remove("
\*   "kept_by, gone = await _reader_dropped(ctx, host, found[0], name)"
\*   "gh_kept, gh_gone = await _gh_dropped(ctx, host, found[0], name)"
\*   "await asyncio.to_thread(done, name)"
\* code: lib/claude_vm/control/retire.py _off
\*   "left = retire.finished(name)"
UnkeyedVM(v) ==
    /\ pc = "r_step8" /\ v \in (rec.retiring \cap VMs) \ tk
    /\ tk' = tk \cup {v}
    /\ \/ /\ fkey' = [fkey EXCEPT ![v] = FALSE] /\ reader' = [reader EXCEPT ![v] = FALSE]
          /\ gh' = [gh EXCEPT ![v] = FALSE]
          /\ rec' = [rec EXCEPT !.retiring = @ \ {v}]
          /\ last' = <<"unkeyed", v>> /\ UNCHANGED losses
       \/ /\ Lose /\ last' = <<"unreached", v>> /\ UNCHANGED <<fkey, reader, gh, rec>>
    /\ UNCHANGED <<pc, cmd, left, ends, owed>>
    /\ UNCHANGED <<mark, marker, crec, bootv, pkey, ctoken, herev, storev, vmv, exportv, retirev, stops, lifts, downs,
                   job>>

\* code: lib/claude_vm/control/retire_machines.py _one
\*   "swapped = await each.swap(data, marker.token(read), read)"
\*   "taken = await _taken(each, fleet, controller, key, readers)"
\*   "return await _read_back(each, fleet, controller, key, readers, *taken)"
\* code: lib/claude_vm/control/retire_machines.py _taken
\*   "removed = await each.remove((key,), given, read if read.fingerprints else None, login)"
\*   "gh_kept, gh_gone = await each.gh_dropped()"
\* code: lib/claude_vm/control/retire_machines.py Reached.gh_dropped
\*   "return await machines.gh_dropped(on, self.target.account)"
UnkeyedAdopted ==
    /\ pc = "r_step8" /\ Adopted \in rec.retiring \ tk
    /\ tk' = tk \cup {Adopted}
    /\ \/ /\ marker' = "none"
          /\ fkey' = [fkey EXCEPT ![Adopted] = FALSE] /\ reader' = [reader EXCEPT ![Adopted] = FALSE]
          /\ gh' = [gh EXCEPT ![Adopted] = FALSE]
          /\ rec' = [rec EXCEPT !.retiring = @ \ {Adopted}]
          /\ last' = <<"finished", Adopted>> /\ UNCHANGED losses
       \/ /\ Lose /\ last' = <<"unreached", Adopted>> /\ UNCHANGED <<marker, fkey, reader, gh, rec>>
    /\ UNCHANGED <<pc, cmd, left, ends, owed>>
    /\ UNCHANGED <<mark, crec, bootv, pkey, ctoken, herev, storev, vmv, exportv, retirev, stops, lifts, downs, job>>

\* code: lib/claude_vm/control/retire.py retired
\*   "told(await held.told())"
\*   "await asyncio.to_thread(_keep, home, plan.controller, **{TOLD: True})"
\*   "if kept.get(TAKING) is True:"
\*   "await asyncio.to_thread(_keep, home, plan.controller, **{WORD: True})"
\* code: lib/claude_vm/control/service/retiring.py _told
\*   "if jobs.rekeying(connection) is not None:"
\*   "connection.execute(insert, (jobs.RETIRED, device, now))"
Told ==
    /\ pc = "r_step8" /\ rec.retiring \subseteq tk
    /\ IF rj.told \/ rj.word
       THEN /\ UNCHANGED <<retired, rj, losses>> /\ Goes("r_left", <<"told_kept">>)
       ELSE \/ /\ up /\ hold /\ ~rekeying
               /\ retired' = TRUE /\ rj' = [rj EXCEPT !.told = TRUE]
               /\ Goes("r_left", <<"told">>) /\ UNCHANGED losses
            \/ /\ \/ up /\ hold /\ ~rekeying /\ Lose
                  \/ ~(up /\ hold /\ ~rekeying) /\ UNCHANGED losses
               /\ rj' = IF rj.taking THEN [rj EXCEPT !.word = TRUE] ELSE rj
               /\ UNCHANGED retired
               /\ Goes("r_left", IF rj.taking THEN <<"untold_taken_over">> ELSE <<"untold">>)
    /\ UNCHANGED <<fleetv, bootv, keysv, herev, store, hold, released, rekeying, moved, vmv, exportv, proved, late,
                   stops, lifts, downs, job>>

\* code: lib/claude_vm/control/retire.py retired
\*   "told(printer.said(LEFT, {\"names\": \", \".join(left), \"retire\": RETIRE}))"
RetireLeft ==
    /\ pc = "r_left" /\ rec.retiring # {}
    /\ Failed(rec.retiring \cap VMs, <<"retire_left">>)
    /\ UNCHANGED <<fleetv, bootv, keysv, herev, storev, vmv, exportv, retirev, budgetv, job>>

\* code: lib/claude_vm/control/retire.py retired
\*   "if not kept.get(TOKENS):"
\*   "told(await admin.tokens())"
\*   "await asyncio.to_thread(_keep, home, plan.controller, **{TOKENS: True})"
RetireTokens ==
    /\ pc = "r_left" /\ rec.retiring = {}
    /\ IF rj.tokens THEN UNCHANGED <<ctoken, rj>> ELSE /\ ctoken' = FALSE /\ rj' = [rj EXCEPT !.tokens = TRUE]
    /\ Goes("r_removed", <<"tokens">>)
    /\ UNCHANGED <<fleetv, bootv, pkey, fkey, reader, gh, herev, storev, vmv, exportv, proved, late, budgetv, job>>

\* code: lib/claude_vm/control/retire.py retired
\*   "told(await admin.removed())"
\*   "await asyncio.to_thread(_keep, home, plan.controller, **{REMOVED: True})"
\* code: lib/claude_vm/control/retire_hosts.py Admin.removed
\*   "vm = await asyncio.to_thread(_vm_removed, admin, folder, kept, self.waits)"
RetireRemoved ==
    /\ pc = "r_removed"
    /\ IF rj.removed
       THEN UNCHANGED <<store, up, onboot, rj>>
       ELSE /\ store' = "gone" /\ up' = FALSE /\ onboot' = FALSE /\ rj' = [rj EXCEPT !.removed = TRUE]
    /\ Goes("r_alone", <<"removed">>)
    /\ UNCHANGED <<fleetv, bootv, keysv, herev, hold, released, rekeying, retired, moved, exportv, proved, late,
                   budgetv, job>>

\* code: lib/claude_vm/control/retire.py retired
\*   "told(await over.standalone())"
\*   "told(DONE.format(controller=plan.controller))"
Standalone ==
    /\ pc = "r_alone"
    /\ rj' = NoRetire
    /\ Ends(<<"standalone">>)
    /\ UNCHANGED <<fleetv, bootv, keysv, herev, storev, vmv, exportv, proved, late, budgetv, job>>

(***************************************************************************)
(* The retire given up before its record, and aw control rekey.            *)
(***************************************************************************)
\* code: lib/claude_vm/control/retire.py given_up
\*   "owed = await held.given_up(kept.get(REKEY) is True)"
\* code: lib/claude_vm/control/service/retiring.py _given_up
\*   "if word or owing(found, _named(device, found, now, connection)):"
\*   "held_for_rekey(connection, device, now, None if found is None else found.identity)"
\*   "_unowed(connection, device)"
GivenUp ==
    /\ pc = "g_asked"
    /\ IF up /\ ~retired
       THEN /\ IF rj.rekey \/ Owing
               THEN /\ rekeying' = TRUE /\ released' = TRUE /\ hold' = TRUE
               ELSE /\ rekeying' = FALSE /\ released' = FALSE /\ hold' = FALSE
            /\ proved' = FALSE
            /\ Goes("g_unlinked", IF rj.rekey \/ Owing THEN <<"given_up_owed">> ELSE <<"given_up">>)
       ELSE /\ UNCHANGED <<rekeying, released, hold, proved>> /\ Failed({}, <<"given_up_refused">>)
    /\ UNCHANGED <<fleetv, bootv, keysv, herev, store, retired, moved, vmv, exportv, rj, late, budgetv, job>>

\* code: lib/claude_vm/control/retire.py given_up
\*   "await asyncio.to_thread((state.folder(home) / FILE).unlink, missing_ok=True)"
GiveUpUnlinked ==
    /\ pc = "g_unlinked"
    /\ rj' = NoRetire /\ proved' = FALSE
    /\ Ends(<<"retire_unlinked">>)
    /\ UNCHANGED <<fleetv, bootv, keysv, herev, storev, vmv, exportv, late, budgetv, job>>

\* code: lib/claude_vm/control/client/bridged.py Bridged._rekeyed
\*   "control.acted(acting, retiring.REKEY, {control.REQUEST_ID: secrets.token_hex(16)})"
\*   "session.call(REKEY, {\"secret\": secret.reveal()})"
\* code: lib/claude_vm/control/keys/store.py Store.rekey
\*   "self._write(recipient=recipient, slots=slots, kept=kept)"
Rekeyed ==
    /\ pc = "e_rekey"
    /\ IF up /\ store = "held"
       THEN /\ released' = FALSE /\ moved' = TRUE /\ Goes("e_given", <<"rekeyed">>)
       ELSE /\ UNCHANGED <<released, moved>> /\ Failed({}, <<"unrekeyed">>)
    /\ UNCHANGED <<fleetv, bootv, keysv, herev, store, hold, rekeying, retired, vmv, exportv, retirev, budgetv, job>>

\* code: lib/claude_vm/control/client/bridged.py Bridged._lifted
\*   "answer = self._sessioned(lambda session: session.call(retiring.GIVEN_UP, {retiring.OWED: False}))"
\* code: lib/claude_vm/control/retire.py rekeyed
\*   "if done.given_up:"
\*   "await asyncio.to_thread(file.unlink, missing_ok=True)"
\*   "await asyncio.to_thread(functools.partial(_keep, home, controller, **{REKEY: False}))"
\* code: lib/claude_vm/control/service/retiring.py _given_up
\*   "_unowed(connection, device)"
RekeyLifted ==
    /\ pc = "e_given"
    /\ \/ /\ up /\ ~retired
          /\ rekeying' = FALSE /\ hold' = FALSE /\ rj' = NoRetire /\ proved' = FALSE
          /\ Ends(<<"rekey_lifted">>) /\ UNCHANGED losses
       \/ /\ \/ up /\ ~retired /\ Lose
             \/ ~(up /\ ~retired) /\ UNCHANGED losses
          /\ rj' = IF rj.on THEN [rj EXCEPT !.rekey = FALSE] ELSE rj
          /\ UNCHANGED <<rekeying, hold, proved>> /\ Ends(<<"rekey_ungiven">>)
    /\ UNCHANGED <<fleetv, bootv, keysv, herev, store, released, retired, moved, vmv, exportv, late, stops, lifts,
                   downs, job>>

(***************************************************************************)
(* The take-over (aw init --import --take-over).                           *)
(***************************************************************************)
\* Where the take-over goes past the hello: kept_down at FRESH, else the mark and the tokens where not kept.
Past == IF rec.ctl = "C" THEN "t_standing" ELSE IF rj.marked THEN "t_tokens" ELSE "t_unmarked"

\* code: lib/claude_vm/control/take_over.py answers
\*   "answered = rebuilt.answering(found, paths.control_dir(environ))"
\*   "if answered:"
Answers ==
    /\ pc = "t_answers"
    /\ \/ /\ up /\ Failed({}, <<"answers">>) /\ UNCHANGED losses
       \/ /\ up /\ Lose /\ Goes(Past, <<"silent">>)
       \/ /\ ~up /\ Goes(Past, <<"silent">>) /\ UNCHANGED losses
    /\ UNCHANGED <<fleetv, bootv, keysv, herev, storev, vmv, exportv, retirev, stops, lifts, downs, job>>

\* code: lib/claude_vm/control/take_over.py Here.kept_down
\*   "found = await asyncio.to_thread(rebuilt.standing, admins, old, words)"
\* code: lib/claude_vm/control/rebuilt.py standing
\*   "if current.status != \"stopped\":"
Standing ==
    /\ pc = "t_standing"
    /\ IF ~up THEN Goes("t_unbooted", <<"standing">>) ELSE Failed({}, <<"standing_runs">>)
    /\ UNCHANGED <<fleetv, bootv, keysv, herev, storev, vmv, exportv, retirev, budgetv, job>>

\* code: lib/claude_vm/control/take_over.py Here.kept_down
\*   "written = await asyncio.to_thread(rebuilt.unbooted, admins, old, found, words)"
\* block: lib/claude_vm/control/rebuilt.py unbooted
\*   "if current.status != \"stopped\":"
\*   "raise Refused(words.said(words.runs, vmid=old.vmid, node=found.node, host=old.host))"
\*   "if not found.onboot:"
\*   "return False"
\*   "try:"
\*   "outside.configure(admin, found.node, old.vmid, {\"onboot\": \"0\"}, found.digest)"
Unbooted ==
    /\ pc = "t_unbooted"
    /\ IF ~up
       THEN /\ onboot' = FALSE /\ Goes("t_taking", <<"unbooted">>)
       ELSE /\ UNCHANGED onboot /\ Failed({}, <<"unbooted_runs">>)
    /\ UNCHANGED <<fleetv, bootv, keysv, herev, storev, up, exportv, retirev, budgetv, job>>

\* code: lib/claude_vm/control/take_over.py taken
\*   "await asyncio.to_thread(retire._keep, home, plan.controller, **{TAKING: True})"
TakingKept ==
    /\ pc = "t_taking"
    /\ rj' = [rj EXCEPT !.on = TRUE, !.taking = TRUE]
    /\ Goes(IF rj.exported THEN "t_recorded" ELSE "t_taken_in", <<"taking">>)
    /\ UNCHANGED <<fleetv, bootv, keysv, herev, storev, vmv, exportv, proved, late, budgetv, job>>

\* code: lib/claude_vm/control/take_over.py taken
\*   "imported = await made.over.taken_in(export, passphrase, again)"
\* code: lib/claude_vm/control/restore.py fleet_of
\*   "if held is None or held.controller != controller or held.handing_over is not None:"
\*   "raise Refused(UNFLEETED.format(controller=controller))"
TakenIn ==
    /\ pc = "t_taken_in"
    /\ IF here = "fleeted"
       THEN /\ vault' = TRUE /\ same' = FALSE /\ rj' = [rj EXCEPT !.exported = TRUE]
            /\ Goes("t_recorded", <<"taken_in">>)
       ELSE /\ UNCHANGED <<vault, same, rj>> /\ Failed({}, IF here = "none" THEN <<"no_export">> ELSE <<"unfleeted">>)
    /\ UNCHANGED <<fleetv, bootv, keysv, here, synced, storev, vmv, exportv, proved, late, budgetv, job>>

\* code: lib/claude_vm/control/take_over.py taken
\*   "await asyncio.to_thread(retire._recorded, home, plan)"
TakeOverRecorded ==
    /\ pc = "t_recorded"
    /\ rec' = [ctl |-> "none", handing |-> FALSE, retiring |-> Mach, gone |-> TRUE]
    /\ Goes(IF rj.marked THEN "t_tokens" ELSE "t_unmarked", <<"take_over_recorded">>)
    /\ UNCHANGED <<mark, marker, crec, bootv, keysv, herev, storev, vmv, exportv, retirev, budgetv, job>>

\* code: lib/claude_vm/control/take_over.py taken
\*   "if not kept.get(retire.TOKENS):"
\*   "say(await made.admin.tokens())"
TakeOverTokens ==
    /\ pc = "t_tokens"
    /\ IF rj.tokens THEN UNCHANGED <<ctoken, rj>> ELSE /\ ctoken' = FALSE /\ rj' = [rj EXCEPT !.tokens = TRUE]
    /\ Goes("t_rekeyed", <<"tokens">>)
    /\ UNCHANGED <<fleetv, bootv, pkey, fkey, reader, gh, herev, storev, vmv, exportv, proved, late, budgetv, job>>

\* code: lib/claude_vm/control/take_over.py taken
\*   "status, lines = await made.rekeyed(plan.vms, key) if plan.vms else (EXITS[\"done\"], ())"
TakeOverRekeyed ==
    /\ pc = "t_rekeyed"
    /\ pkey' = [m \in Mach |-> IF m \in VMs THEN TRUE ELSE pkey[m]]
    /\ Ends(<<"take_over_rekeyed">>)
    /\ UNCHANGED <<fleetv, bootv, fkey, reader, gh, ctoken, herev, storev, vmv, exportv, retirev, budgetv, job>>

(***************************************************************************)
(* The steps.                                                              *)
(***************************************************************************)
HereStep ==
    \/ \E c \in Commands : Run(c)
    \/ Import \/ Imported \/ Handing \/ \E v \in VMs : Hand(v) \/ AdoptedHanded \/ PoolsNamed \/ RecordNamed
    \/ \E v \in VMs : TakeOne(v) \/ TakeLeft \/ Unvaulted
    \/ SyncCollects
    \/ RetireRekeyKept \/ HandedBack \/ HandBackImported \/ RetireKeyed \/ Hold \/ Drained \/ Proved
    \/ Still("r_still", "r_recorded") \/ RetireRecorded \/ Still("r_still2", "r_unmarked")
    \/ Unmarked("r_unmarked", "r_step8") \/ \E v \in VMs : UnkeyedVM(v) \/ UnkeyedAdopted \/ Told \/ RetireLeft
    \/ RetireTokens \/ RetireRemoved \/ Standalone
    \/ GivenUp \/ GiveUpUnlinked \/ Rekeyed \/ RekeyLifted
    \/ Answers \/ Standing \/ Unbooted \/ TakingKept \/ TakenIn \/ TakeOverRecorded
    \/ Unmarked("t_unmarked", "t_tokens") \/ TakeOverTokens \/ TakeOverRekeyed

ThereStep ==
    \/ ExportRuns \/ PeriodPasses \/ ExportAgain
    \/ \E m \in Mach : JobAdmitted(m) \/ JobGated \/ JobWrites
    \/ Lift

WorldStep == Stop \/ CtrlStops \/ CtrlBoots

Next == HereStep \/ ThereStep \/ WorldStep

\* Fairness: each of this computer's steps once its run is at it, the stop's command run again, and the service's
\* steps; never a person's choice of another command, a job's admission, the export's period, a lift or a fault.
Fair ==
    /\ WF_vars(HereStep /\ pc # "idle")
    /\ WF_vars(owed # "none" /\ Run(owed))
    /\ WF_vars(ExportRuns) /\ WF_vars(ExportAgain)
    /\ WF_vars(JobGated) /\ WF_vars(JobWrites)

Spec == Init /\ [][Next]_vars /\ Fair

(***************************************************************************)
(* The properties, each one sentence of tools/formal.py's PROPERTIES.      *)
(***************************************************************************)
OneParty == \A m \in Mach : ~((HereMay(m)) /\ ThereCan(m))

AtRest ==
    (pc = "idle" /\ owed = "none" /\ ~rec.handing /\ rec.retiring = {}) => \A m \in Mach : HereMay(m) \/ ThereMay(m)

HandOverOneWriter == cmd = "control" => \A m \in Mach : HereMay(m) \/ ThereMay(m)

\* Each of these four is read when a run ends (Kept, above), and stays broken once one end broke it.
UntakenFailsByName == ends.untaken

SyncSaysUnfleeted == synced

ExportFollowsRecord == (crec = "C") ~> (begun \/ retired \/ store = "gone")

TakeOverOnlySilent == pc \in Taking => ~up /\ ~onboot

TakeOverFailsWhole == ends.takeover

NoLateJobWrite == ~late

LiftNotBetweenStillAndRecord == pc = "r_recorded" => hold

NoCredentialLeftOnVMs == ends.vms

NoCredentialLeftOnMachine == ends.machine

SecretsOpened == vault \/ store = "held"

CrashResumes == (owed # "none") ~> (owed = "none")

\* Once the control VM is kept down (A2: it never starts again), with the export to take in collected or taken in.
TakeOverResumes == (owed = "takeover" /\ ~up /\ ~onboot /\ (here = "fleeted" \/ rj.exported)) ~> (owed = "none")

\* The step just taken is not part of a state's identity (VIEW); the VMs are alike (SYMMETRY).
View == <<fleetv, bootv, keysv, herev, storev, vmv, exportv, retirev, budgetv, runv, job>>
Perms == Permutations(VMs)
=============================================================================
