---
name: verify-control-update
description: Model-check the control VM's update against the jobs it runs - the updater's drain and switch, the service's admission, start, cancel and settling of a job, and the job's own first steps - with TLC over tests/formal/ControlUpdate.tla. Use it before committing any change to the updater's update, serve, _drained, _idle, _jobs, _reopened, _restarted or _stopped_through (control/updater/updater.py), to jobs.py's _admit, launch, _unstarted, settle, _closing, recover or _cancel, to starter.py's Units (start, busy, alive, cancel, _handshake), to job/main.py's Job.run, _granted_run, _worked or _cancels, or to the job socket's unit text (control/job/units.py); and whenever tests/unit/test_control_update_model.py fails.
---

# Verify the control VM's update against running jobs

`tests/formal/ControlUpdate.tla` is a TLA+ model of four parties that run at once while the control VM updates
itself: the updater (root's program that drains the jobs, switches the release and restarts the service), the
service (admission, `Units.start`, `Units.cancel`, `Jobs.settle`), systemd's job socket and units, and each job's own
process. TLC, the TLA+ model checker, walks every order in which their steps can interleave, within the bounds below,
and checks each property in every state. `tools/formal.py` runs it, and tells each counterexample as numbered steps of
the code, so no TLA+ is needed to read one.

## What it verifies

| Property | In one sentence | The harm it guards against |
| --- | --- | --- |
| `NoStartAcrossSwitch` | No job unit starts between the updater's last empty listing (`_jobs` in `_drained`) and the reload of the new plan (`_applied`). | A job runs the release being left, then the new release's `ExecStopPost` after its stop (X21). |
| `BusyBindsNothing` | No start is admitted while the job socket's path is gone, and a start refused `controller.busy` leaves no row and no lock row. | A start admitted across the switch holds its locks and ends lost; a refused one holds locks no one frees. |
| `RefusedConnectNotAlive` | An admitted start whose connect `_handshake` finds refused is not alive at once (`Units.alive`). | Its lock rows stay held for the start's pending seconds, refusing every job that needs them. |
| `RefusedConnectSettlesLost` | Such a start is always closed lost, its lock rows deleted (a property over time). | Its row stays open and its locks held. |
| `CancelReachesWhileStarting` | A cancel that reaches `Units.cancel` while `Units.start` runs is written on the job's connection once it redeems, or its unit is stopped (L43's O2). | The person is told the job is cancelling while it works to its end. |
| `CancelReachesFromAdmission` | The same for a cancel that reaches it between `_admit` and `Units.start`, or the job's start never begins (F2's fix). | As above, with `"sent": false`. |
| `UnstartedCloses` | A job whose start is never begun is always closed, cancelled or (the service gone first) lost, its lock rows deleted (a property over time). | It stays open, its locks held. |
| `SocketListeningAtReturn` | Every return of the updater leaves `aw-job.socket` listening. | Every job asked afterwards is refused busy. |
| `OutcomeStands` | Once the updater rests (done, or died), the release is whole (`names.CURRENT`, the applied plan and the restarted units agree) or the `PENDING` mark stands for the next update to finish. | The switch restarts the service that asked, so its answer is lost: a release half applied that `report` does not show. |
| `DrainEnds` | Every drain ends, either empty or refused at `WAIT` (a property over time). | The update, and every job asked meanwhile, waits forever. |
| `UnstartedSaysSo` | A job whose connection broke before its work began ends with `UNSTARTED_SAID`, and only such a job (L43's finding 11). | A bare `BrokenPipeError` for a job that never ran, with no word to ask again. |

Each property runs twice: with systemd's late start (assumption A1 below) and without.

Three of them hold by the construction of one action each, so TLC adds little to what that action's quotes already say:

- `BusyBindsNothing`: `Ask` writes the row and the lock rows only in its branch where the socket listens.
- `RefusedConnectNotAlive`: `Connects` clears `until` in the same step that marks the connect refused.
- `UnstartedSaysSo`: `JobAnswers` and `JobGranted` write `"unstarted"` exactly where they set `broke`.

Their worth is as tripwires: a change that splits or reorders one of those steps breaks the property, and its planted
break shows the property can fail. The other eight depend on how the parties' steps interleave, which is what TLC is
for.

### How the model stays true to the code

- Each action is one step the code takes without another party able to run in the middle of it: one `await` of the
  service's event loop, one store transaction, one `systemctl` call or one blocking call of the updater or of a job.
- Above each action, `\* code: <path> <function>` comments quote the lines it stands for, and
  `\* block: <path> <function>` comments quote lines that must follow one another there, in their order, blank lines
  aside: Jobs.launch's awaits from the admission to `Units.start`, the start of `Units.start` and its end, and
  `Units.cancel`'s way to `_found`. `tests/unit/test_control_update_model.py` fails when a quoted line is no longer in
  its function, or a block's lines no longer follow one another, naming the action. A plain `code:` quote is checked
  for presence alone: it says nothing of what comes between two quoted lines, which is why the steps where an await
  between them would change the interleaving are blocks. The test also holds the runner's words for each step
  (`SAID`), its properties, its planted breaks and `KNOWN`'s findings to the model.
- What systemd does is assumed, not read from code. The model's header lists the assumptions:
  - A1: a connection systemd accepted gets an `aw-job@` unit whose start may begin late, after later `systemctl`
    calls have returned. This applies only when `Lag` is TRUE.
  - A2: a unit whose start has not begun lists as `inactive`, its pending start in the JOB column of
    `list-units --all`, which `_jobs` reads in the same listing (`JOB_TYPES`, F1's fix).
  - A3: the socket's stop resets the connections still in its queue, and nothing it already accepted.
  - A4: the socket's path exists exactly while it listens (`RemoveOnStop=yes`).
  - A5: `systemctl start` succeeds, and each stop, switch, plan or restart may fail.

## Covered code

Synced at `f13312f43` ("fix(control): a name two hosts hold names no machine for GitHub's renewal or status's sign-in
lines at a controller", PR 2's B1-B10 over `main`). The model was confirmed to describe the code below at
that commit.

- `lib/claude_vm/control/updater/updater.py`: `serve`, `update`, `_drained`, `_idle`, `_waits`, `_jobs` (`LISTING`,
  `SETTLED`, `JOB_TYPES`), `_reopened`, `_listening`, `_restarted`, `_stopped_through`, `main`, `_flushed`, `WAIT`.
- `lib/claude_vm/control/service/jobs.py`: `_admit`, `Jobs._asked`, `Jobs.launch`, `Jobs._unstarted`, `_started`,
  `_running`, `Jobs.settle`, `Jobs._closing`, `Jobs.recover`, `_close`, `Jobs._cancel`, `_cancelling`.
- `lib/claude_vm/control/service/starter.py`: `Units.start`, `Units._start`, `Units.busy`, `Units.alive`,
  `Units.cancel`, `Units._sent`, `Units._answer`, `_handshake`, `_kept`, `PENDING`.
- `lib/claude_vm/control/job/main.py`: `Job.run`, `Job._granted_run`, `Job._worked`, `Job._cancels`, `received`.
- `lib/claude_vm/control/job/units.py`: `units` (`Accept=yes`, `RemoveOnStop=yes`).

### Does my change touch it?

Run this from the checkout's top, with the sync commit above as `SYNC`. It compares `SYNC` with your working tree, so
it also catches a change you have not committed:

```
git diff --stat SYNC -- lib/claude_vm/control/updater/updater.py lib/claude_vm/control/service/jobs.py \
  lib/claude_vm/control/service/starter.py lib/claude_vm/control/job/main.py lib/claude_vm/control/job/units.py
```

If `git merge-base --is-ancestor SYNC HEAD` fails, the history was rewritten and `SYNC` is gone. Use the commit that
added this skill in its place: `git log --diff-filter=A --format=%H -- .claude/skills/verify-control-update/SKILL.md`.
The covered code was the same there.

If the diff lists a file, read its hunks against the functions above. A change outside those functions needs nothing.
A change inside one needs the check run, and the model brought in step first if the change alters a step (see "Keep
the model true").

## Run it

TLC needs Java, and `tools/formal.py` pins both by version and SHA256 (TLA+ tools 1.7.4, Temurin JRE 21.0.13.1+2).
It fetches them once into the checkout's folder outside it (`tools/env-run --data`). The Java pinned is Linux's, so
run it on Linux, x86_64 or aarch64, wherever this repository's tests run: a lane or a container, never on a Mac.

```
just formal                          # every property, both settings of A1: exit 0 when each result is the one expected
just formal CancelReachesWhileStarting
just formal --breaks                 # each planted break must fail its property: CAUGHT, never MISSED
tools/env-run pytest tests/unit/test_control_update_model.py -q -p no:xdist   # the quotes, in a second
```

`just formal` checks this model in about two minutes on four CPUs, and both models in about twelve:

- the invariants are checked together over two jobs: about 4.2 million distinct states in 41 s without A1, and 4.8
  million in 44 s with it;
- the three properties over time are checked alone, over one job, in seconds each.

This model's planted breaks take about ten seconds; `just formal --breaks` runs the ownership model's too, about
twelve minutes in all. `just test unit` and `just test engine` run the quote test too.

CI runs both commands in its `formal` job, `Formal (the controller's protocols)`, on Linux: on every push to `main`,
the weekly run and a manual run, and on a pull request that changes a model, `tools/formal.py`, a quote test or their
kit (`tests/unit/formal_kit.py`), the justfile or `ci.yml`, or a file a model quotes (`tools/formal.py --covers`
prints them, from the models' own quotes). `just formal` checks `FleetOwnership.tla` too
(`.claude/skills/verify-fleet-ownership/SKILL.md`); `just formal NAMES` finds each name in whichever model has it.
TLC reads the model alone, never the covered code below: a green `Formal` check on a change to that code says the
model as it stands still holds, not that the model still describes the code. The quote test, in every unit run, fails
on a quoted line or block gone; a change to a step that leaves every quote standing passes it, which is why this skill
says to read the diff and bring the model in step by hand.

Exit codes:

- 0: each result is the one expected, a pass, or a failure `KNOWN` names whose counterexample takes the finding's
  steps (below);
- 1: a result differs, a failure of a `KNOWN` property by another counterexample among them;
- 2: TLC checked nothing, for example a model that does not parse, or a planted break's edit no longer matches the
  model. Exit 2 is always a modeling error;
- 3: the tools could not be had: not Linux on x86_64 or aarch64, a fetch that failed three times, or a file whose
  SHA256 differs from its pin. Nothing was checked;
- 4: a command line it does not take, an unknown property or break among them.

## Read a result

The runner's own output is enough to read a result. Where the pstack plugin is installed (it is not part of this
repository), its `/statechart` skill also shows each invariant violation as its shortest path in plain words, and
draws how the system moves between states when the check passes. F1's failure, before its fix, read:

```
FAIL NoStartAcrossSwitch          A1 on   2 job(s)         2688 states    0.4 s
  Property: No job unit starts between the updater's last empty listing and its reload.
  Harm:     a job started there runs the release being left, then the new release's ExecStopPost after its stop (X21).
  Counterexample, the fewest steps TLC found:
    1. Nothing runs yet: the job socket listens, the old release runs, no job is asked.
    2. Jobs._admit writes j1's row 'admitted' with its lock rows, and launch makes its inputs and folder.
    ...
```

Each numbered step is one action of the model, said in the code's words. The words come from `SAID` in
`tools/formal.py`, keyed by the action's `last` tag. `--raw` adds TLC's own output, every variable in every state.

### Known findings

The current code fails no property, so `KNOWN` in `tools/formal.py` is empty. A finding the code is known to fail goes
there with the steps its counterexample takes (`marks`, `SAID`'s tags in their order), so the run still exits 0; a
failure of the same property whose counterexample does not take those steps is another finding: the runner says "Not
KNOWN's finding" and exits 1. A finding is reported to the owner, never a modeling error. Never weaken the model or the
property to make one pass.

The model found two, both fixed, each fix with a planted break that reverts it:

- **F1, `NoStartAcrossSwitch`, with A1 only** (marks `drain_empty`, then `begins`). A job's connection is accepted and
  systemd queues its unit's start; the update's `_drained` stops the socket, and `_jobs` found nothing running, the
  queued unit listing `inactive`; the unit began after that last empty listing, inside the switch. L43's finding 11
  measured starts that waited longer than `starter.WAIT`, 10 s, so A1 is realistic. The fix: systemd queues an accepted
  connection's unit's start as a job, the unit stays `inactive` until it runs, and `systemctl list-units` names the
  job in its JOB column ("Pending job for the unit"), shown where any listed unit has one. `_jobs` counts an instance
  with a job pending (`JOB_TYPES`), from the same listing as its state. Break: `queued-uncounted`.
- **F2, `CancelReachesFromAdmission`, both settings** (mark `cancel_unfound`). A cancel between `_admit`'s write and
  `Units.start` (while `launch` awaits `handed()`, the plan's inputs, `_made` or `handing`, or a sign-in's code is put)
  found the job in neither `asked` nor `held` and no `unit.json`, was answered `"sent": false`, and the job worked to
  its end. The asker can know the job's ID by then: a repeat of the same `request_id` answers it, and so does the
  page's `job.list`. The fix, two parts, each with its break: `Jobs._launching` keeps a cancel asked from
  `launch`'s first line on, answered sent (`unreserved`), and `launch` reads the row last before `Units.start`, for a
  cancel set before it began (`cancel-unread`). Either closes the job `cancelled` with its lock rows (`_unstarted`),
  never started, and `UnstartedCloses` holds that it closes. No await comes between giving up the kept cancel and
  `Units.start`'s `asked`, so a later cancel is sent once the job redeems; nothing rests on the order the event loop
  resumes tasks in.

When a fix lands, its property passes, and the runner prints "KNOWN says it fails ... take it out of KNOWN". Remove
the entry in the same commit as the fix, and say so in the commit's body.

### A real bug or a modeling error?

Decide before changing anything:

1. **`test_control_update_model.py` fails: the model is out of step.** A quoted line moved or changed. Read the code
   change against the action the failure names:
   - If the step is the same (a rename, a reflow, a line moved within its function), move the quote to the new line.
   - If the step changed (a new await, a new check, a step moved before or after another), change the action, and its
     `SAID` words and any planted break that edits it. Then run `just formal`.
2. **TLC exits 2, or a step says "a step the runner does not name": a modeling error.** Fix the model or the runner,
   never the property.
3. **A property fails that `KNOWN` does not name.** Walk the counterexample step by step against the quoted lines:
   - Is each step one the code can take in that order? Another task runs only at an `await`, another thread or process
     at any time, and the store serializes its transactions.
   - Does the order respect each lock and each wait the code holds?
   - Does any step stand for two of the code's steps with an `await` between them? Then the model hides an
     interleaving, and the step must be split.

   If a step is impossible in the code, it is a modeling error: fix the action, and quote the line that makes it
   impossible. If every step is possible, it is a real bug. Do not commit the change. Tell the person you work for:
   the property, the counterexample as printed, and in one sentence what a user would see. Do not change product code
   unless they ask.
4. **The counterexample needs an assumption** (a step marked A1, or one that relies on A2-A5). Then it is real only as
   far as systemd behaves so. Report it with the assumption named, as F1 was.

## Keep the model true

- **A change to a covered function.** Bring the action in step as in (1) above, run `just formal` and
  `just formal --breaks`, and fix any break whose edit no longer matches. The runner says which.
- **A new property.** Add the definition to the model, an entry to `PROPERTIES` (its sentence, its harm, and whether
  it is over time), and a planted break that makes it fail. A property never seen failing proves nothing.
- **A new step.** Add the action with its `code:` quotes, the action to `JobStep`, `ServiceStep` or `UpdaterStep`, and
  its `last` tag to `SAID`. The quote test refuses a tag the runner does not name, and an action that quotes nothing,
  except those in its `UNQUOTED`.

Move the sync commit above forward only when both of these hold:

- you have read every covered function the diff lists, and confirmed that each action still stands for exactly one of
  its steps, with the quotes, the `SAID` words and the assumptions still true;
- `just formal` gives the expected results, and `just formal --breaks` catches every break.

A passing run alone is not enough. A new await, or a new path the model does not take, goes unseen, and the run still
passes.

## Bounds and what is not covered

The bounds:

- two jobs for the invariants, taken as alike (TLC's symmetry), each asked once and cancelled at most once;
- one job for the three properties over time;
- one update request, and a second one only after the updater died once (`UpdaterDies`, at most once);
- time is not measured, only events: `WAIT` and `READ_WAIT` passing are one `Tick`, `starter.WAIT` is the choice of
  "unanswered", and `PENDING` passing is `PendingPassed`;
- weak fairness on the updater's steps, `Tick`, `Settle` and `PendingPassed`, and none on a job's or the service's
  other steps. So a property over time never relies on a job ending.

It does not cover:

- requests other than `update` (`reboot`, `restart`, `report`, `keyfiles`), and an update without `wait` (the status
  read's `READ_WAIT` road);
- going back to a kept release onto an older store (`restoring`). The pending road of `_stopped_through` is covered, as
  a crash's mark;
- the release's checks before the mark: the signed tag, the plan's comparison (`differs`), the walks;
- the service dying outside an update, and `Jobs.recover`'s settling after a restart other than the switch's;
- the key holder refusing a redeem, kinds that take no grant, and two cancels of one job;
- a job's watchdog, its runtime limit and the memory bound;
- a stop that lands between a job's answer and its SIGTERM handler. `Job.run` sets the handler a few lines after it
  sends its answer, so in the code such a job dies with no record; `UnitStopped` takes every job past its answer as
  one whose handler is set, which is stopped and ends cancelled;
- the client: its reconnect after the switch, and how it reads `hello`. `OutcomeStands` says what stands on the
  controller, not what the client is told.

It caught L43's finding 11 and O2 with their fixes reverted in the code, each by
`git show <commit> -- <file> | git apply -R`. In each case the quote test saw the reverted code first, and the model
was then rewritten by hand to match it (the two breaks below are those rewrites): TLC caught the bug in that model, not
in the code itself.

- **Finding 11.** Its fix is `71602b373` ("fix(control): L43 round 4", L15a), the `UNSTARTED_SAID` lines of
  `lib/claude_vm/control/job/main.py`'s `Job.run` and `Job._granted_run`. With it reverted, the quote test fails on
  `JobAnswers` and `JobGranted`. Brought in step, the model is the break `finding-11-reverted`, and TLC fails
  `UnstartedSaysSo` in under a second: the starter gives up on a job's answer, and the job ends on the bare exception.
- **O2.** Its fix is `83a4e30fa` ("fix(control): L43 round 6, O1-O3"), `Units.asked` in
  `lib/claude_vm/control/service/starter.py`. With it reverted, which also folds `Units._start` back into
  `Units.start`, the quote test fails on `StartBegins`, `Connects`, `Answered`, `Kept`, `Granting`, `Redeemed` and
  `CancelUnits`. Brought in step, the model is the break `o2-reverted`, and TLC fails `CancelReachesWhileStarting`:
  a cancel during the start finds no `unit.json` yet, is answered `"sent": false`, and the job works to its end.

Each property has a planted break of its own, `NoStartAcrossSwitch` two (`list-before-stop`, and `queued-uncounted`,
F1's fix reverted, checked with A1) and `CancelReachesFromAdmission` two (`cancel-unread` and `unreserved`, F2's fix's
two parts reverted): thirteen breaks in all (`just formal --breaks`).

To bring the model back in line after changes that did not recheck it, follow "Keep the model true" above; where the
pstack plugin is installed (it is not part of this repository), its `/pstack:maintain-formal-verification-skill` walks
the same steps.
