---
name: verify-control-grants
description: Check the controller's authorization whole against its hand-written spec - who may ask for each method of the service's API, and what each kind of job's grant releases and on which hosts. Use it before committing any change to the controller's admission (control/service/admission.py), a job kind's grant or plan (keys/service.py GRANTS, service/main.py granting, a job module's grant or PLAN), how a job reads its hosts (control/job/opening.py), or the key holder's release check (keys/service.py _granted); and when adding a job kind, an API method or a secret.
---

# Verify the controller's grants

`tests/unit/test_control_grants.py` holds the controller's authorization to one spec written by hand, over every case
of a small bounded domain, run through the real code. No part of it is a model of the code: the service, the starter,
the key holder and the job's host check that run are the product's own.

## What it verifies

| Test | Property | The harm it guards against |
| --- | --- | --- |
| `test_each_method_is_admitted_to_exactly_the_seats_the_spec_names` | `admission.table`, over the service's real registry of operations (`main.parts`), admits each method to exactly the seats in `ADMITTED`: root, a job, a computer, an agent, an editor, the page. | An agent's or an editor's device, or a job, reaches a method meant for a computer or the page. |
| `test_grants_is_the_spec_s_and_the_spec_names_every_kind_and_every_host_s_own_secret` | `keys/service.py`'s `GRANTS` equals what `GRANTED` grants each kind; the spec names every kind of `names.JOB_KINDS` and every secret that is a host's own (`token`, `audit_token`). | A kind silently gains a secret, a verb or a flag. |
| `test_the_job_reads_a_hosted_kind_s_hosts_by_the_service_s_own_plan` | (3) `opening.hosted_plans()` names exactly the kinds `GRANTS` marks `hosted`, each with the very `reached` function the service's plan calls. | The job reads a hosted kind's hosts by a second reading of its arguments that drifts from the grant's. |
| `test_every_job_opens_the_hosts_its_grant_names_and_is_released_only_what_its_kind_lists` | (1) For every kind, every seat that may ask for it and every argument set of the bound, the places the job's `opening.Fleet.opened` lets through equal the hosts the spec says its arguments name, and the service's `grant.open` names the same. (2) On each grant so opened, the key holder releases a name by `secret.get`, `secret.put`, `sign.jwt` or `setting.get` only where the spec lists it for that verb, and a host's own entry, `status.facts` or `status.keyed` only for the hosts the job opens. | (1) A job is refused the host its grant names, as in L43's finding 27, or opens a host its grant does not name. (2) A job is handed another host's token, or a secret its kind never needs. |

How the sweep runs each case:

1. Build the real service parts (`main.parts`) with `test_control_wiring.py`'s `_service`, and a real key holder from
   `test_control_keys.py`'s `_unsealed`.
2. Call `parts.jobs.launch` with the arguments the service would hand it (`_given`). The service's own plan computes
   the hosts (`Plan.reached`) and writes the job's `inputs.json`.
3. The real `starter.Units._opened` picks the kind's grant function (`main.grants`) and sends `grant.open` to the key
   holder through a forwarder.
4. Read the job's context back from `inputs.json` with the job's own reader, `main.Job._named`, and put each place to
   `opening.Fleet.opened`. A stand-in for `opening.home` stops the call just past the host check.
5. Redeem each distinct grant from its job's unit, then ask the key holder for every verb against every entry.

One run makes about 140 launches, 50 grants and 10,000 key holder answers in under a second.

## Covered code

Synced at `f13312f43343b032b988fdf0ce912eb95d92c4cc` ("fix(control): a name two hosts hold names no machine for
GitHub's renewal or status's sign-in lines at a controller", PR 2's B1-B10 over `main`). At that commit
the check passed and described the code below.

- `lib/claude_vm/control/service/admission.py`: `table`, `ROLES`, `KINDS`, `PAGE`, `PERSONS`, `Methods`, `Kind`.
- `lib/claude_vm/control/service/main.py`: `parts` (the registry of operations and `jobs.plans`), `granting`,
  `grants`, `_signin_grant`, `_placing`, `_naming`.
- `lib/claude_vm/control/service/jobs.py`: `Jobs.launch`, `Jobs._asked`, `Jobs._made`, `Plan` (`reached`, `asker`,
  `inputs`, `handed`), `ASKER`.
- `lib/claude_vm/control/service/starter.py`: `Units._opened`.
- `lib/claude_vm/control/keys/service.py`: `Allowed`, `GRANTS`, `Holder._open`, `_redeem`, `_granted`, `_get`,
  `_put`, `_sign`, `_setting_get`, `_status_facts`, `_status_keyed`.
- `lib/claude_vm/control/keys/store.py`: `rule`, `ADDED`. `lib/claude_vm/fleet/secrets.py`: `ROWS` (each row's
  `scope`).
- `lib/claude_vm/control/job/opening.py`: `Fleet.opened` (its host check, up to `home`), `_target`, `hosted_plans`.
- `lib/claude_vm/control/job/main.py`: `Job._named`, `Context`.
- Each kind's grant and plan: `control/job/status_read.py` (`grant`, `reached`, `PLAN`), `keyed.py`, `tailscale.py`
  (`grant`, `hosted`, `PLAN`), `verbs.py`, `images.py`, `take.py`, `prove.py`, `github.py`, `github_app.py`,
  `github_manifest.py`, `github_repos.py`, `apikey.py`, `control/service/backup.py`, `control/service/signins.py`;
  `control/names.py`'s `JOB_KINDS`.

### Does my change touch it?

Run this, putting the sync commit above as `SYNC`. It compares `SYNC` with your working tree, so it also catches a
change you have not committed:

```
git diff --stat SYNC -- lib/claude_vm/control/service/admission.py lib/claude_vm/control/service/main.py \
  lib/claude_vm/control/service/jobs.py lib/claude_vm/control/service/starter.py lib/claude_vm/control/service/backup.py \
  lib/claude_vm/control/service/signins.py lib/claude_vm/control/keys/ lib/claude_vm/control/job/ \
  lib/claude_vm/control/names.py lib/claude_vm/fleet/secrets.py
```

If `git merge-base --is-ancestor SYNC HEAD` fails, the history was rewritten (a rebase, or the branch squashed onto
`main`) and `SYNC` is gone. Use the commit that added this skill in its place:
`git log --diff-filter=A --format=%H -- .claude/skills/verify-control-grants/SKILL.md`. The check described the code
there too. Then move the sync commit above to a commit on the current history, under the rule in "Keep the spec true".

If the diff lists a file, rerun the check, then read the diff for anything listed under "Keep the spec true" below.

## Run it

From the checkout's top, wherever this repository's unit tests run:

```
tools/env-run pytest tests/unit/test_control_grants.py -q -p no:xdist
```

It takes about a second. `just test unit` and `just test engine` run it too, since a `test_control_*` file is an
engine test.

## Read a failure

Each failing assertion lists its counterexamples in the code's words: the kind, who asked (a seat and a device, or the
service itself), the arguments with a machine's place shown by its host, and what differed. Two examples:

- `retire.keyed asked by bridge/computer (device laptop) with {"machine": "...", "place": "<a place on pve>"}: its job
  opens [], the spec's ['pve'] (grant.open target '...' hosts 'pve': opened)`. The grant names `pve`, but the job's
  `Fleet.opened` refuses it. This is finding 27.
- `retire.keyed asked by ...: get token@nuc released, which the spec never grants`. The key holder hands a job one
  host's token for another host.

### A real bug or a modeling error?

Decide before changing anything:

1. **The spec says what the owner wants, and the code differs: a real bug.** Do not commit the change. Tell the person
   you work for: the failing test, the first counterexample line as printed, and in one sentence what it means (who
   could reach what). Do not change `GRANTED`, `ADMITTED` or `_given` to make the check pass, and do not change product
   code unless the person asks. Signs of a real bug:
   - the job and its grant disagree about hosts (1);
   - a name or a host's own entry is released that the spec does not list (2);
   - a method is admitted to a seat the spec does not name.
2. **The change was intended: update the spec in the same commit.** Examples are a new kind, a new secret in a
   kind's grant, or a method opened to another seat. Edit `ADMITTED` or `GRANTED`. Say why in the commit's body, and
   point to the card or the owner's decision.
3. **The check's own inputs are out of date: a modeling error.** Signs of one:
   - a launch raised (`launch raised ...`);
   - the starter was never asked;
   - a refusal other than `opening.UNNAMED` came back;
   - a kind's arguments no longer match what its API handler hands `launch`, for example a renamed argument, or a
     place that now comes from somewhere else.

   Fix `_given` (the arguments of each kind, made as the service's handlers and `_placing` make them) or the
   harness, and never the spec.

The check is deliberately one-sided where the property is one-sided. Property (2) says what a grant may release at
most, so anything released beyond the spec always fails. The other direction, failing when the code refuses what the
spec grants, is checked only for owners that are host names. So an every-host kind (`image.collect`, `pool.read`) may
read `token@machines`: the job opens every place, and `machines` passes the store's host pattern. A kind that names one
host by its target refuses that same entry, through `model.name_refusal`. Both behaviours are within the spec. No
entry can be stored under `machines` by the fleet's own roads, and an every-host job already reads every host's token.

## Keep the spec true

- **New job kind.** Add it to `GRANTED`, to `ADMITTED` (with the seats that may start it, or `NO_ONE`), and to
  `_given` (its arguments, and the hosts the spec says they name). The first test fails until all three are there.
- **New API method.** Add it to `ADMITTED`.
- **New secret that is a host's own.** Add it to `HOSTS_OWN`.
- **Kind whose hosts come from its plan.** It belongs in `opening.hosted_plans()` and is `REACHED` in `GRANTED`.

After any of these, run the check, and once more on a scratch break of the code you changed, to confirm the check
still fails. Then move the sync commit above to the commit where you confirmed it.

Move the sync commit forward only after you have read every covered file the diff lists and confirmed that the spec,
the arguments in `_given` and the harness still describe it. A passing run alone is not enough: a new argument, a new
place or a new kind the check does not make goes unseen, and the test still passes.

## Bounds and what is not covered

The bound has:

- three hosts: `pve`, `nuc`, and `controller`, which collides with the target the service gives its controller-only
  kinds;
- `machines`, the listed machines' place (`verbs.ALONE`, `status_read.LISTED`), a name no host can have;
- two devices, `laptop` and `pve` (a device's name can equal a host's).

What each kind is given:

- a status read: every non-empty set of the four places, and none;
- a retire's key job and Tailscale's jobs: a place on each host, and a place with no host;
- deploy and destroy: each of the four places;
- an image build: each host;
- every other kind: the arguments its handler gives.

Every entry the store knows is asked for: each bare, a host's own under each place, and the fleet's under a host. One
unknown name is asked too.

The code decides only by equality and membership of these names, by the store's host pattern, and by
`model.name_refusal`. So one host per such class of name covers the classes that exist today. A change that decides by
some other feature of a name, such as its prefix or its length, needs the bound widened.

It does not cover:

- the API's own checks and the approvals before `launch`. It starts at the arguments a handler hands `launch`, made by
  hand in `_given`;
- the page's `BARRED`: `test_control_admission.py`. The review narrowing (`REVIEWING`): `test_control_restore.py`'s
  restated invariant, which holds it to a device's methods, with no job kind, `job.cancel` or approved act but its
  own;
- the key holder's own table of verbs by peer (`METHODS`, `DEVICE_METHODS`): `test_control_keys.py`'s `TABLE`;
- `host.key`, `host.file`, `host.unfile`, `key.public`, `store.export` and the wrap. Their flags are held to the spec,
  but not their checks host by host;
- the VM identities a handed kind's grant carries (`Allowed.handed`);
- which hosts an every-host job lists (`Fleet.hosts`). Each place is only put to `Fleet.opened`'s check;
- the grant's life: redeemed once, ended with its connection, and the release log.

It caught L43's finding 27 when the fix was reverted. That fix is the commit "fix(control): L68b a hosted job opens
the host its plan's reached names" (`a921196e9`, and `b98a15f3f` on `base-next`, before `main`'s rewrite; on
`main` it is part of `459271115`). Its change to `opening.py` is what was reverted. It also caught a scratch break of
each other property:

- a hosted grant releasing every host's own entry;
- `status.facts` answering a host the grant does not name;
- `hosted_plans` leaving out `retire.keyed`;
- an editor admitted to `host`.

At PR 2's close (card B10) it caught, one at a time, a seat dropped from `admission.PAGE` for each method PR 2 added
or widened there (`status.refresh`, `approval.list`, `approval.refuse`, `inbox.read`, `push.unsubscribe`,
`secret.remove`, `credentials.renew`, `tailscale.start`, `tailscale.check`), `github.repos` admitted to an agent's
seat, and a grant name added to `github.repos`'s row of `GRANTS`.

To bring it back in line after changes that did not recheck it, follow "Keep the spec true" above; where the pstack
plugin is installed (it is not part of this repository), its `/pstack:maintain-formal-verification-skill` walks the
same steps.
