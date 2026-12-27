---
name: verify-fleet-ownership
description: Model-check who may change the fleet's machines - this computer or its control VM - through the hand-over's last step, aw control take, the scheduled export and aw control sync, aw control --retire and its give-up, aw control rekey and aw init --import --take-over, against the pool's mark, the fleet's records, the controller's store and hold, and one job, with TLC over tests/formal/FleetOwnership.tla. Use it before committing any change to control/bootstrap.py's _half (last, imported, vms_handed, took), _handed, _imported or adopted_over, handover.py's imported, machines.py's handed or unkeyed, adopted.py's handed, client/taken.py, the backup's again, put or inputs, client/saves.py's sync, restore.py's fleet_of, retire.py, retire_run.py, retire_machines.py, client/hold.py, client/bridged.py's _rekeyed or _lifted, service/retiring.py, jobs.py's _admit or _held_admits, take_over.py, rebuilt.py's standing or unbooted, or fleet/mark.py's may_change or at_control; and whenever tests/unit/test_fleet_ownership_model.py fails.
---

# Verify who may change the fleet's machines

`tests/formal/FleetOwnership.tla` is a TLA+ model of who may change the fleet's VMs and its adopted machine: this
computer, or the control VM it handed the fleet to. The parties run at once: this computer's runs (the hand-over's
last step, `aw control take`, `aw control sync`, `aw control --retire`, `aw control --retire --give-up`,
`aw control rekey`, `aw init --import --take-over`), the controller's service (its scheduled export, its admission of
a job, its hold), one job it runs, and the world (the control VM stops and boots, a message is lost, a run of this
computer's stops). What they share is the pool's mark, the adopted machine's marker, this computer's fleet record, the
controller's own record, its store and hold, and the keys and logins on each machine. TLC, the TLA+ model checker,
walks every order in which their steps can interleave, within the bounds below, and checks each property in every
state. `tools/formal.py` runs it and tells each counterexample as numbered steps of the code, so no TLA+ is needed to
read one.

## What it verifies

| Property | In one sentence | The harm it guards against |
| --- | --- | --- |
| `OneParty` | At most one of this computer and the controller can change a VM or the adopted machine at any moment. | Both write one machine: a deploy of this computer's and a job of the controller's undo each other, or one takes the other's key off it. |
| `AtRest` | Whenever no run is under way (none runs or is owed, and the record stands in no hand-over or retire), this computer or the controller may change each machine. | A machine neither may change: no command reaches it, and only an edit of the mark or the record by hand frees it. |
| `HandOverOneWriter` | Through the hand-over, each machine stays one that this computer or the controller may change. | A hand-over stopped there leaves a machine no one may change. |
| `UntakenFailsByName` | A hand-over or `aw control take` that leaves a VM handed and not taken ends failed, naming it. | The run ends 0 failed while the VM still holds the person's key and this computer its vault, and nothing says so (finding 32). |
| `SyncSaysUnfleeted` | Once the record names the controller, the export `aw control sync` collects is one a take-over accepts, or sync says it is not. | The person keeps an export a take-over refuses, believing the fleet can be taken back from it (finding 29). |
| `ExportFollowsRecord` | Once the controller's record names it, an export is begun, unless the controller is told it is retired or is removed first (a property over time). | Until the next period, a day, no export exists that a take-over accepts (finding 29). |
| `TakeOverOnlySilent` | A take-over goes past `rebuilt.unbooted` only while the control VM is stopped and kept from starting at boot. | The control VM answers while this computer takes the fleet back: both hold it. |
| `TakeOverFailsWhole` | A take-over that fails leaves the old holder whole: the record and the pool's mark still name the controller, or this computer holds the fleet's vault. | A fleet held by neither: the record names no controller, and no vault opens its secrets here. |
| `NoLateJobWrite` | A job admitted before the retire's hold writes nothing after the retire's proof. | A job writes after this computer proved its login: the retire takes back machines it never checked. |
| `LiftNotBetweenStillAndRecord` | No lift lands between `held.still()` and the retire's record. | The record is written while the controller no longer holds: a job admitted then writes as this computer takes the fleet back. |
| `NoCredentialLeftOnVMs` | A retire that ends done leaves on no VM a credential the retired controller delivered: the fleet key's line, `aw-reader` or the gh login. | A removed controller's credential still opens the VM, and the client's next configure signs the gh login out as its own (finding 35). |
| `NoCredentialLeftOnMachine` | The same for the adopted machine. | The adopted machine keeps a gh login a controller that is gone delivered (round 9). |
| `SecretsOpened` | The fleet's secrets are always opened by this computer's vault or the controller's store. | The fleet's secrets lost: nothing opens the token, the host keys or the sign-ins. |
| `CrashResumes` | A run of this computer's stopped between any two steps is finished by running the same command again (a property over time). | A run that can neither finish nor begin again leaves the fleet half handed, taken or retired. |
| `TakeOverResumes` | A take-over stopped once the control VM is kept down, with its export at hand, is finished by running it again (a property over time). | The fleet half taken back, the control VM kept down, and no command that goes on. |

The invariants run where the control VM may stop (`Stops` TRUE), which the take-over needs. `ExportFollowsRecord` and
`CrashResumes` run where it stays up (`Stops` FALSE): a stopped control VM exports nothing, and the take-over has a
property of its own, `TakeOverResumes`, run where it may stop.

Four properties are read when a run ends: `UntakenFailsByName`, `TakeOverFailsWhole`, `NoCredentialLeftOnVMs` and
`NoCredentialLeftOnMachine` (the model's `Kept`, kept in `ends`), and `SyncSaysUnfleeted` when sync collects
(`synced`). Each stays broken once one end broke it, so its counterexample ends at that end.

### How the model stays true to the code

- Each action is one step the code takes without another party able to change the shared state in the middle of it:
  one call to the controller, one write of a record or of `bootstrap.json` or `retire.json`, one store transaction, one
  Proxmox call. A loop over the machines is one step per machine (A6).
- Above each action, `\* code: <path> <function>` comments quote the lines it stands for, and
  `\* block: <path> <function>` comments quote lines that must follow one another there, in their order, blank lines
  aside: `hold.held`'s drain and `rebuilt.unbooted`'s read of the control VM before its write. The helpers the actions
  rest on are anchored the same way: the gates to `mark.may_change` and `mark.at_control`, `Owing` to
  `retiring.owing`, and `Runs` to `retire.planned`, `retire._giving_up` and `take_over.planned`.
  `tests/unit/test_fleet_ownership_model.py` fails when a quoted line is no longer in its function, or a block's lines
  no longer follow one another, naming the action. A plain `code:` quote is checked for presence alone. The test also
  holds the runner's words for each step (`said`), its properties, its planted breaks, its known findings and their
  closings to the model, and that no property or break name is both models'. `tests/unit/formal_kit.py` reads the
  quotes for both models' tests.
- What is assumed, not read from code, is the model's header:
  - A1: one Proxmox host and pool, so the pool's mark is one value. The adopted machine's marker is the mark on it.
  - A2: the control VM, once stopped, starts again only at its host's boot and only where onboot is set, and its host
    answers no API call while it boots: no boot falls between `rebuilt.unbooted`'s read and its write. A person never
    starts it by hand during a take-over.
  - A3: one message may be lost: the take-over's hello, the retire's hand-back, a `still()`, the tell, one VM's take or
    one machine's step 8. A call to a control VM that is stopped fails.
  - A4: the controller's one job is a deploy of one machine. It reads the fleet once, at its start
    (`engine/fleet.py`'s `_marked`), then writes over the fleet key, the gh login among what it delivers.
  - A5: the export's period may never come: only a row the code makes due is taken to run.
  - A6: one machine's part of a loop (the hand of one VM, its take, step 8 on one machine) is one step. A run again does
    each of its acts again, each changing nothing where it was done.
  - A7: steps that change none of this state are left out: the hand-over's `HAND`, the bootstrap key forgotten, the
    saves, the tailnet.
  - A8: this computer runs one command at a time: `aw control` and `aw init` take the fleet's lock. The one lift comes
    from another of the controller's devices (`aw control --lift` there, a person approving).

## Covered code

Synced at `c25c7ae61` ("Merge pull request #421", on `main`). The model was confirmed to describe the code below at
that commit.

- `lib/claude_vm/control/bootstrap.py`: `_half.last`, `_half.imported`, `_half.vms_handed`, `_half.took`, `_handed`,
  `_imported`, `adopted_over`.
- `lib/claude_vm/control/handover.py`: `imported` (and `_named`, which it writes).
- `lib/claude_vm/control/machines.py`: `handed`, `unkeyed` (with `_reader_dropped` and `_gh_dropped`).
- `lib/claude_vm/control/adopted.py`: `handed`.
- `lib/claude_vm/control/client/taken.py`: `take`, `untaken`, `unvaulted`, `word`.
- `lib/claude_vm/control/job/take.py`: `Take.__call__`.
- `lib/claude_vm/control/service/backup.py`: `Backups.inputs`, `again`, `put`; `control/service/main.py`'s
  `_exported`; `control/service/opened.py`'s `Opened._handed`.
- `lib/claude_vm/control/client/saves.py`: `sync`, `_export`; `lib/claude_vm/control/restore.py`: `fleet_of`.
- `lib/claude_vm/control/service/jobs.py`: `_admit`, `_held_admits`.
- `lib/claude_vm/control/service/retiring.py`: `owing`, `operations`, `_hold`, `_told`, `_lifted`, `_given_up`.
- `lib/claude_vm/control/retire.py`: `planned`, `retired`, `_before`, `_changed`, `_imported`, `_keyed`, `_recorded`,
  `unmarked`, `_off`, `given_up`, `_giving_up`, `rekeyed`.
- `lib/claude_vm/control/retire_run.py`: `Here.unkeyed`; `retire_machines.py`: `_one`, `_taken`;
  `retire_hosts.py`: `Admin.removed`.
- `lib/claude_vm/control/client/hold.py`: `held`, `still`; `client/handback.py`: `imported`;
  `client/bridged.py`: `Bridged._rekeyed`, `Bridged._lifted`; `control/keys/store.py`: `Store.rekey`.
- `lib/claude_vm/control/take_over.py`: `planned`, `answers`, `Here.kept_down`, `taken`; `control/rebuilt.py`:
  `standing`, `unbooted`.
- `lib/claude_vm/fleet/mark.py`: `may_change`, `at_control`; `lib/claude_vm/engine/fleet.py`: `_marked`.
- `lib/claude_vm/guest/layer2/github.py`: `GitHubAuth._rest`.

### Does my change touch it?

Run this from the checkout's top, with the sync commit above as `SYNC`. It compares `SYNC` with your working tree, so
it also catches a change you have not committed:

```
git diff --stat SYNC -- lib/claude_vm/control/bootstrap.py lib/claude_vm/control/handover.py \
  lib/claude_vm/control/machines.py lib/claude_vm/control/adopted.py lib/claude_vm/control/client/taken.py \
  lib/claude_vm/control/job/take.py lib/claude_vm/control/service/backup.py lib/claude_vm/control/service/main.py \
  lib/claude_vm/control/service/opened.py lib/claude_vm/control/client/saves.py lib/claude_vm/control/restore.py \
  lib/claude_vm/control/service/jobs.py lib/claude_vm/control/service/retiring.py lib/claude_vm/control/retire.py \
  lib/claude_vm/control/retire_run.py lib/claude_vm/control/retire_machines.py lib/claude_vm/control/retire_hosts.py \
  lib/claude_vm/control/client/hold.py lib/claude_vm/control/client/handback.py \
  lib/claude_vm/control/client/bridged.py \
  lib/claude_vm/control/keys/store.py lib/claude_vm/control/take_over.py lib/claude_vm/control/rebuilt.py \
  lib/claude_vm/fleet/mark.py lib/claude_vm/engine/fleet.py lib/claude_vm/guest/layer2/github.py
```

If `git merge-base --is-ancestor SYNC HEAD` fails, the history was rewritten and `SYNC` is gone. Use the commit that
added this skill in its place: `git log --diff-filter=A --format=%H -- .claude/skills/verify-fleet-ownership/SKILL.md`.
The covered code was the same there.

If the diff lists a file, read its hunks against the functions above. A change outside those functions needs nothing.
A change inside one needs the check run, and the model brought in step first if the change alters a step (see "Keep
the model true"). `service/main.py` and `opened.py` are large: only `_exported` and `Opened._handed` are covered.

## Run it

TLC needs Java, and `tools/formal.py` pins both by version and SHA256 (TLA+ tools 1.7.4, Temurin JRE 21.0.13.1+2),
the pins `.claude/skills/verify-control-update/SKILL.md`'s model uses too. It fetches them once into the checkout's
folder outside it (`tools/env-run --data`). The Java pinned is Linux's, so run it on Linux, x86_64 or aarch64, wherever
this repository's tests run: a lane or a container, never on a Mac.

```
just formal                          # both models, every property: exit 0 when each result is the one expected
just formal OneParty AtRest          # only these properties, found in whichever model has them
just formal --breaks                 # each planted break of both models must fail its property: CAUGHT, never MISSED
just formal --breaks finding-32-reverted
tools/env-run pytest tests/unit/test_fleet_ownership_model.py -q -p no:xdist   # the quotes, in a second
```

`just formal` takes about twelve minutes on four CPUs for both models, this one's part about ten:

- the invariants run together over two VMs and the adopted machine: about 13.0 million distinct states in 129 s; each
  property a known finding fails runs alone, in 31 to 54 s;
- the three properties over time run alone, over one VM and the adopted machine: `ExportFollowsRecord` about 0.73
  million states in 48 s, `CrashResumes` failing in 4 s, and `TakeOverResumes` about 5.0 million states in 318 s, the
  longest.

`just formal --breaks` takes about twelve minutes for both models: the closings first, then each break, the
take-over's the longest.

`just test unit` and `just test engine` run the quote test too. CI runs both commands in its `formal` job,
`Formal (the controller's protocols)`, on Linux: on every push to `main`, the weekly run and a manual run, and on a
pull request that changes a model, `tools/formal.py`, a quote test or their kit, the justfile or `ci.yml`. TLC reads
the model alone, never the covered code above, so a pull request that changes only that code does not run the job,
and a green `Formal` check never means the change was model-checked. What sees a change to the covered code is the
quote test, in every unit run: a quoted line or block gone fails it. A change to a step that leaves every quote
standing passes it, which is why this skill says to read the diff and bring the model in step by hand.

Exit codes:

- 0: each result is the one expected, a pass, or a failure the model's `known` names whose counterexample takes the
  finding's steps (below);
- 1: a result differs, a failure of a known property by another counterexample among them; with `--breaks`, a break
  `MISSED` or a known finding's closing `OPEN`;
- 2: TLC checked nothing, for example a model that does not parse, or a planted break's edit no longer matches the
  model. Exit 2 is always a modeling error;
- 3: the tools could not be had: not Linux on x86_64 or aarch64, a fetch that failed three times, or a file whose
  SHA256 differs from its pin. Nothing was checked;
- 4: a command line it does not take, an unknown property or break among them.

## Read a result

The runner's own output is enough to read a result. Where the pstack plugin is installed (it is not part of this
repository), its `/statechart` skill also shows each invariant violation as its shortest path in plain words, and
draws how the system moves between states when the check passes. A known finding reads:

```
FAIL NoCredentialLeftOnMachine      may stop  2 VMs 1 mach      3556731 states   32.7 s
  Known:    round 9's gap: retire_machines.finished takes the fleet key's line and aw-reader off the adopted machine, but not the gh login a controller's job delivered there
  Property: A retire that ends done leaves on the adopted machine no credential the retired controller delivered: the fleet key's line, aw-reader or the gh login.
  Harm:     the adopted machine keeps a gh login a controller that is gone delivered (round 9).
  Counterexample, the fewest steps TLC found:
    1. Nothing is handed over yet: this computer holds the fleet, its vault and the person's key on each machine; the control VM runs, its store empty, its export's row due (backup.due: the saves keys were kept at the hand-over's recovery-key step).
    2. The person runs aw control: the hand-over's last step (bootstrap._half.last), going on from what the record and bootstrap.json keep (rehanded where the record hands over).
    ...
   10. _half.last writes this computer's record naming the controller, no hand-over under way (_marked), and the take begins (took).
   11. This computer's aw control stops here (a crash, a Ctrl-C): what it wrote stays, and it is owed.
   12. The person runs aw control --retire (retire.retired), going on from what the record and retire.json keep.
    ...
   19. The deploy of m1 writes over the fleet key, the gh login among what it delivers (GitHubAuth._rest writes its marker).
   20. The retire asks retire.hold (hold.held): the controller holds for this computer, and admits no job from now on.
    ...
   26. unmarked: the pool's mark names no controller (admin.unnamed), and retire.json keeps MARKED.
   27. Step 8 on v1 (machines.unkeyed): the fleet key's line, aw-reader and the gh login the controller delivered taken out (_reader_dropped, _gh_dropped); it leaves the retire's list.
   28. Step 8 on the adopted machine m1 (retire_machines.finished): its marker swapped, the fleet key's line and aw-reader taken out (_taken), and its gh login left as it is; it leaves the retire's list.
   29. Step 8 on v2 (machines.unkeyed): the fleet key's line, aw-reader and the gh login the controller delivered taken out (_reader_dropped, _gh_dropped); it leaves the retire's list.
   30. The tell does not land (the control VM silent, or the call lost: A3): UNTOLD said, and the retire goes on.
   31. The controller's Proxmox tokens are removed (admin.tokens), and retire.json keeps TOKENS.
   32. The control VM is removed (admin.removed), its store with it.
   33. The retire ends: this computer stands alone (over.standalone), DONE, and retire.json is taken out.
```

Each numbered step is one action of the model, said in the code's words. The words come from `OWNERSHIP_SAID` in
`tools/formal.py`, keyed by the action's `last` tag; `--raw` adds TLC's own output, every variable in every state.
`stays up` and `may stop` are the two settings of `Stops`.

### The known findings

The model found three in the code it was written against, at the sync commit below. Each is reported to the owner.

1. **The retire's hold taken again with no drain** (`OneParty`, `NoLateJobWrite`). A lift can land between the
   retire's drain and the hand-back it asks again where the store changed since the one it imported (`retire._before`'s
   `_changed`). Only a re-key lets the lift in there: `retiring._lifted` refuses while the release the first hand-back
   recorded names the store's identity (`owing`), so the path is a re-key whose give-up did not land
   (`REKEYED_UNGIVEN`), the retire run again, and a lift approved in the window, which takes in the wait for the second
   hand-back's approval. That hand-back holds the controller again (`jobs._admit`: `if holder(connection) is None:`, it holds for the
   caller), and nothing drains after it: `_before` goes on to `held.synced`, `_keyed` and `_proved`, and `held.still()`
   reads only the holder (`retiring.DRAINED`). A deploy admitted after the lift passes its gate (the mark still names
   the controller) and runs on through the proof, `still()`, the record and the mark. So this computer and the
   controller can both change the VM, and the job writes after the proof. Its steps: `drained`, `lift`,
   `job_admitted`, `handed_back`, `proved` (and `job_writes` for `NoLateJobWrite`).
2. **Round 9's gap** (`NoCredentialLeftOnMachine`). `retire_machines.finished` (`_one`) takes the fleet key's line and
   `aw-reader` off the adopted machine, but not the gh login a controller's job delivered there. `machines.unkeyed`
   does it for the VMs (finding 35's fix). Its steps: `job_writes`, `finished`, `standalone`.
3. **A stopped run the same command does not finish** (`CrashResumes`), by two paths:
   - The hand-over stopped after its record, in its take. `aw control` run again goes to the controller
     (`remote.client`: the record names it and lists no adopted machine). What finishes the take is `aw control take`,
     which `aw status` names (`UNTAKEN_TODO`). Its steps: `record_named`, `stop_control`.
   - An `aw control take` stopped while this computer's retire holds the controller, or a take or an
     `aw control --retire` stopped while a give-up left a re-key owed. `jobs._admit` refuses the take while held
     (`_held_admits`), and every job but the export while a re-key is owed, the retire's hand-back among them, until
     `aw control rekey` or a give-up lifts it. So running the same command again never finishes it, and
     `taken.goes_on` says to run the take again without naming the hold. Its steps (the entry's `also`): `stop_take`,
     `take_refused`; or `stop_retire`, then `handback_refused` or `hold_refused`. This path may be by design, its gap
     the wording: the hold and the re-key refuse on purpose, and the give-up says to re-key. It is reported for the
     owner to decide.

A finding the code is known to fail is kept in `OWNERSHIP_KNOWN` in `tools/formal.py` with the steps its
counterexample takes (`marks`, the `last` tags in their order, or those of another of its paths in `also`), so the run
still exits 0. A failure of the same property whose counterexample takes none of those is another finding: the runner
says "Not KNOWN's finding" and exits 1. A finding is reported to the owner, never a modeling error. Never weaken the
model or the property to make one pass.

Each entry's `closed` holds the model edits that close the finding as a fix would, and the quote test refuses an entry
without them. For the first, the retire drains again after a second hand-back (`HandBackImported` goes to the hold).
For round 9's, the adopted machine's step 8 takes its gh login off too (`UnkeyedAdopted`). For the third, `aw control`
past the record goes on as `aw control take`, and a person whose stopped hand-over, take or retire the hold or an owed
re-key refuses runs `aw control rekey` (`Unheld`; strong fairness, since running the stopped command again keeps
interrupting it). `just formal --breaks` first checks each such
property with only those edits made: `CLOSED`, or `OPEN` with its counterexample, which fails the run, since then the
finding has a path its closing misses or another finding hides behind it. It then makes those edits under each break of
that property, so the break is caught by its own fault, never the known one. A known finding's `marks` are step names
alone, its machine left out (`job_writes` is a write to any machine), which is why the closing is checked too.

When a fix lands, the property passes and the runner prints "KNOWN says it fails ... take it out of KNOWN": remove the
entry in the same commit as the fix, and say so in the commit's body.

### A real bug or a modeling error?

Decide before changing anything:

1. **`test_fleet_ownership_model.py` fails: the model is out of step.** A quoted line moved or changed. Read the code
   change against the action the failure names:
   - If the step is the same (a rename, a reflow, a line moved within its function), move the quote to the new line.
   - If the step changed (a new call, a new check, a write moved before or after another), change the action, its
     words in `OWNERSHIP_SAID` and any planted break that edits it. Then run `just formal`.
2. **TLC exits 2, or a step says "a step the runner does not name": a modeling error.** Fix the model or the runner,
   never the property.
3. **A property fails that no known finding names.** Walk the counterexample step by step against the quoted
   lines:
   - Is each step one the code can take in that order? This computer runs one command at a time (A8), the controller's
     service serializes its store's transactions, and a job reads the fleet only at its start (A4).
   - Is each refusal the code makes there in the action? The hold, the re-key's row (`REKEY`), `RETIRED` and the
     release (`owing`) each refuse something: `_admit`, `_hold`, `_told`, `_lifted` and `_given_up` say what.
   - Does any step stand for two of the code's steps with a write or a call between them? Then the model hides an
     interleaving, and the step must be split.

   If a step is impossible in the code, it is a modeling error: fix the action, and quote the line that makes it
   impossible. If every step is possible, it is a real bug. Do not commit the change. Tell the person you work for:
   the property, the counterexample as printed, and in one sentence what a user would see. Do not change product code
   unless they ask.
4. **The counterexample needs an assumption** (a lost message, A3; the control VM's boot, A2). Then it is real only as
   far as the world behaves so. Report it with the assumption named.

## Keep the model true

- **A change to a covered function.** Bring the action in step as in (1) above, run `just formal` and
  `just formal --breaks`, and fix any break whose edit no longer matches. The runner says which.
- **A new property.** Add the definition to the model, an entry to `OWNERSHIP_PROPERTIES` (its sentence, its harm,
  whether it is over time, and the settings of `Stops` it runs under), and a planted break in `OWNERSHIP_BREAKS` that
  makes it fail. A property never seen failing proves nothing. Its name must be no other model's.
- **A new step.** Add the action with its `code:` quotes, the action to `HereStep`, `ThereStep` or `WorldStep`, and its
  `last` tag to `OWNERSHIP_SAID`. The quote test refuses a tag the runner does not name, and an action that quotes
  nothing, except those in its `UNQUOTED` (the person's choice of a command and the world's faults).
- **A new command that changes who holds the fleet.** It is a new party: model it, or say in "Bounds and what is not
  covered" that it is left out.

Move the sync commit above forward only when both of these hold:

- you have read every covered function the diff lists, and confirmed that each action still stands for exactly one of
  its steps, with the quotes, the words and the assumptions still true;
- `just formal` gives the expected results, and `just formal --breaks` catches every break.

A passing run alone is not enough. A new write, or a new path the model does not take, goes unseen, and the run still
passes.

## Bounds and what is not covered

The bounds, as the owner set them:

- one computer, one controller and one Proxmox host and pool (A1);
- two VMs, taken as alike (TLC's symmetry), and one adopted machine for the invariants; one VM and the adopted machine
  for the three properties over time, which TLC checks without symmetry;
- one job, a deploy of any machine, admitted at most once;
- one stop of this computer's runs, anywhere; one stop of the control VM; one lift; one lost message (the controller's
  silence is a lost message or a stopped control VM);
- the person may run any command whenever this computer is idle; for the invariants, a stop's or any other
  (`Insist` FALSE), so a stopped run followed by another command is checked; for the properties over time, the one a
  stop left again before any other (`Insist` TRUE), which is what "running the same command again" asks; nothing
  makes them run another;
- time is not measured: the export's period is `PeriodPasses`, which may never come (A5);
- weak fairness on this computer's steps once its run is at one, on running again the command a stop left, and on the
  export's steps and the job's; none on a person's choice of another command, a job's admission, the export's period,
  a lift or a fault.

It does not cover:

- the hand-over before its last step: the bootstrap, the recovery key, `HAND`, the saves (A7). The model begins with
  the control VM up and empty;
- several hosts or pools, a second controller, or a second fleet;
- `aw init --import` without `--take-over` (`engine/init_import.py`, `fleet/importing.py`'s reading of an export: its
  passphrase, its checks), and `aw init --rekey` (`engine/rekey.py`), which the take-over's last step runs and the
  model takes as one step (`TakeOverRekeyed`);
- the controller's own record of the VMs taken (`fleet/taken.py`): the model's controller reaches a VM by the fleet
  key's line or its token, taken or not;
- the controller's other jobs (sign-ins, destroy, status read), its updates (`.claude/skills/verify-control-update/
  SKILL.md`), its grants (`.claude/skills/verify-control-grants/SKILL.md`), approvals and revokes (`revoked_hold`);
- the store's content: the model knows whether it holds the fleet's secrets, not which;
- what a refusal prints, NEXT STEPS lines included, but the VMs a failed take names;
- a drain that finds the hold gone: the model fails the run (`drain_unheld`), where `hold.held` asks `retire.hold`
  once more at its deadline and drains again, which only the properties over time could feel.

Two of the properties hold by the very check the code makes at the step that ends the run: `SyncSaysUnfleeted`
(`saves._export`'s `restore.fleet_of`) and `UntakenFailsByName` (`_half.took`'s `_untaken`), each read at every end
of its command, not only at that step. Their planted breaks (`sync-unsaid`, `finding-32-reverted`) show each fails
without that check; no interleaving of the other parties bears on them as modelled.

## Proven on the real code

The three fixes the model was written to catch were each reverted from `lib/` in a scratch change, and caught. The
three commits are reachable from `base-next`. To do it again for one of them, on a lane:

```
git show --format= 3bade5426 -- lib/ | git apply -R    # finding 29's fix out; 9a4a459dd for 32, 996aa3b2e for 35
tools/env-run pytest tests/unit/test_fleet_ownership_model.py -q -p no:xdist   # names the actions out of step
just formal --breaks finding-29-reverted              # the model brought in step: CAUGHT
git checkout -- lib/                                  # the scratch change dropped
```

What the quote test named, and the property TLC failed with the model brought in step (each break's edits):

| Fix reverted | Actions the quote test named | Property failed |
| --- | --- | --- |
| Finding 29 (`3bade5426`, folded into `5aa07c503`) | `ExportAgain`, `SyncCollects` | `ExportFollowsRecord` (`sync-unsaid` fails `SyncSaysUnfleeted`, its other half) |
| Finding 32 (`9a4a459dd`, folded into `5aa07c503`) | `TakeLeft`, `TakeOne` | `UntakenFailsByName` |
| Finding 35 (`996aa3b2e`, folded into `e6b36deb0`) | `UnkeyedVM` | `NoCredentialLeftOnVMs` |

With the scratch change dropped, the quote test passes and `just formal` gives only the known findings above.

To bring the model back in line after changes that did not recheck it, follow "Keep the model true" above; where the
pstack plugin is installed (it is not part of this repository), its `/pstack:maintain-formal-verification-skill` walks
the same steps.
