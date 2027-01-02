# The controller's page

The control VM's web page, served to a person's devices over the tailnet by Tailscale Serve: the fleet's view, a new
device's sign-in by its one-time link and a passkey, approvals of what an agent or another device asked, the runs and
the setup, the Inbox and the other screens, in one shell (tabs and More on a phone, a rail of icons from 768 px, a
sidebar from 1024 px). Every journey below drives a control the page draws: none is pending.

## Sub-features

- The fleet's view, `/` (screen S1): the heading Fleet, Refresh (pressed once, it waits for its read, saying so
  under the heading, follows it and draws what it found) and the link New VM, what needs you by the Inbox's own number with a link to it, each host's
  machines (a table on a desktop, cards on a phone), a link per VM and its menu (⋯); Runs, Controller and All
  operations are the shell's; at a phone's width (390) and a desktop's (1280), inside the shell (the tabs and More on
  a phone, the sidebar on a desktop).
- A device's sign-in by its link: `aw control`'s one-time link opened on the new device, its code compared with the
  computer's ("Same code: create a passkey"), the passkey made (resident, for the control VM's name), the session's
  cookie set (secure, httpOnly, SameSite Strict); then a sign-in by that passkey ("Sign in with passkey"); then a
  sign-out from the More sheet ("Sign out"), which ends the session, and a sign-in again.
- An approval approved: phone1's delete of alpha, approved by phone2's passkey ("Approve with passkey"), the job
  started ("Approved: job <id> runs.").
- An approval refused: by the browser, the authenticator unable to verify the user ("The passkey was not used:
  NotAllowedError."), nothing approved; and by the person, with no passkey: the button "Refuse" opens its dialog, whose
  "Refuse this request" posts the refusal (B2, screen S7), the page then shows the refused state, no job is made, and
  the approval's page then says no approval waits.
- Notifications set per device (B4, decision D3): phone1's Not now at `/setup` is its own answer, and phone2's task
  still says Not started.
- A sign-in waiting, on its run's screen (screen S4): the seeded create of app waiting for its code shows its card,
  with the link "Open claude.ai sign-in" in a new tab and the field "Code"; and in the Inbox (B3, screen S6), `/inbox`'s
  section "Waiting for you" lists it as "app waits for its Claude sign-in", its link Open going to the sign-in's run.
- A run that ended, under the title its row has in `/runs`, its kind in plain words and its machines; a step it never
  began says "not run".
- A new VM's repositories (screen S3, B7): `/new` lists the fleet's repositories from the fresh list `github.repos`
  answers (the browser job's, made four minutes before), each a checkbox in the Repositories group, ticked at first as
  the default a deploy with no `--repos` clones (every one, as the browser job keeps no `github_projects`), says when
  the list was made, and the ones still ticked after one is unticked are the command's `--repos`.
- The controller's own sign-in to GitHub (card L8): `/credentials`' row "GitHub sign-in" says Not set where the
  controller keeps none, and its button "Sign in" starts the sign-in with no VM named and goes to its run, whose card
  "The controller's GitHub sign-in" holds the code, with Copy, and the link "Open GitHub's page", then says it is signed
  in and when the VMs are given the token.

## How to get to it (user POV)

A person who runs a control VM opens its tailnet name on their phone or computer. A new device is added by the link
`aw control` prints on the computer: the person opens it on the device, sees that the codes match, and makes a
passkey. When an agent asks for a destroy, the person gets an approval's page and approves it with the passkey. Its
pages are [The control VM](../../../docs/guides/control-vm.md) and
[Testing](../../../docs/development/testing.md) ("The browser job").

## Driving it with verify_page.py

```
tools/env-run python -I tests/browser/verify_page.py journey page
tools/env-run python -I tests/browser/verify_page.py journey page --only fleet
```

The world is `tests/browser/served.py`'s `served()`, as the browser job starts it: the service's parts over a scratch
store with its stand-in fleet, uvicorn over TLS on loopback for `control.stand-in.ts.net`, a stand-in for Tailscale
Serve that says which tailnet node each request came from (phone1 at `100.64.0.7`, phone2 at `100.64.0.11`, the
browser job's stand-in tailnet addresses, which nothing dials), and a proxy that refuses every other address. Chromium is launched trusting the
service's certificate alone (`--ignore-certificate-errors-spki-list`) through that proxy, and WebAuthn is Chromium's
virtual authenticator over DevTools. Every control is found by its ARIA role and accessible name, never coordinates. The
steps, each a folder under `page/` holding `url.txt`, `aria.yml`, `screenshot.png`, `console.txt` and `store.json`:

1. `fleet-390`, `fleet-1280`: phone1's session, `/`. Checks: 200, heading Fleet, a link named alpha, a link New VM,
   beta, an agent's VM, said "not given (an agent's VM)" for GitHub, nothing broken (no console error, no policy violation). Heading Fleet and link New VM are each looked for once
   inside the page's main region: the shell's navigation links Fleet and New VM too (the tabs below 768 px, the rail
   from 768, the sidebar from 1024). Every control and each sign-in's chip is whole (`shape.js`), and the link "See all
   in the Inbox" goes to an Inbox whose line starts with the number `#needs` says. Then `refreshed-1280`: the status
   read's schedule row written, button Refresh pressed once, the read run (`refreshing-1280`: the header says so, over no button) and ended
   by `served.reading`, and each
   host's age says "Read just now".
2. `sign-in-link`, `sign-in-saved`, `sign-in-again`: phone2's link opened, the code checked against the computer's, the
   address stripped of the link's secret (`/enrol`), button "Same code: create a passkey", text "Passkey saved", the
   cookie's flags, one resident passkey for the control VM's name, one row in the store's `passkeys`; then cookies
   cleared, `/signin`, button "Sign in with passkey", the fleet. Then `sign-out`: button More (the tabs', at 390),
   button "Sign out" in its sheet, `/signin`; the session's cookie gone from the browser and its row from the store's
   `sessions`, and `/` going to `/signin`; then "Sign in with passkey" again, for the approval entry.
3. `approval-asked`, `approval-approved`: a new approval of phone1's delete of alpha; button "Approve with passkey";
   `#done` says "Approved: job <16 hex> runs.".
4. `approval-refused-by-browser`: the authenticator set to not verify the user, a new approval; the alert says "The
   passkey was not used: NotAllowedError." and nothing is approved. Then `approval-refuse-dialog` and
   `approval-refused`: a new approval, the store's count of `jobs` read, button "Refuse" (looked for with `exact`,
   as is the dialog's "Refuse this request", since a name matches by substring), the dialog's button visible, then
   clicked; the card's `data-state` is `refused`, the count of `jobs` unchanged, nothing broken; the approval's page
   loaded again answers 404 and says "No approval waits under that ID".
5. `new-vm`, `signins-run`, `runs`, `run-ended`, `inbox` (the entry `redesign`). `signins-run` at 390: `/runs/<WAIT_JOB>`, the browser job's
   create of app whose sign-in waits; `#signin` visible, holding textbox "Code" and link "Open claude.ai sign-in" with
   target `_blank` and rel `noopener noreferrer`. `new-vm` at 390: `/new`, Change opens the sheet; the group
   "Repositories" holds one checkbox per name of the browser job's list (`served.REPOSITORIES`, in its order, each
   ticked, waited for up to 5 s), says "Listed N min ago", and unticking my-app makes the next `/new/check` line hold
   `--repos` with the other four. `runs` at 390: no title is a kind's raw name. `run-ended` at 390:
   `/runs/<READY_JOB>`'s heading is its row's title, and one step says "not run". `inbox` at 390 (the check `signins-waiting`): `/inbox` answers 200, its region
   "Waiting for you" holds the list item "app waits for its Claude sign-in", whose link Open goes to
   `/runs/<WAIT_START>`, the seeded start whose attempt waits (`inbox.read`'s `job_id`), and nothing broke.
6. `setup`, `setup-not-now`, `setup-phone2` (the entry `redesign`): phone1 answers "Not now" in `details#notifications`
   at `/setup` (radio "Not now", button Save). Checks: the store keeps it as phone1's own answer alone,
   `setup.notifications.<phone1's row ID>` (card B4, decision D3); then `/setup` opened as phone2, whose task still says
   "Not started". With no phone2 (the sign-in entry not run) that is a failure, said.
7. `github-agent`, `github-credentials`, `github-waiting`, `github-signed-in` (the entry `github`): first, with the
   setting `github_app` on for this page alone, `/vm/pve/beta`, an agent's VM, has a button "Sign in to GitHub" of its
   own beside its GitHub line, and nothing broke. Then `/credentials` at 390, the row
   `tr#github_login` with the pill Not set; its button "Sign in" goes to `/runs/<job>`, a `credentials.renew` whose
   arguments are `signin` alone in the store and whose heading is "Sign in to GitHub". The browser job starts no job, so the journey appends the job's two
   `signin` events itself, with the renewal's own words: the card then holds the code, a link to GitHub's device page,
   and last the sentence that says when a VM is given the token; nothing broke on any of the three.

## Gotchas

- **Launch needs the browser group and Chromium in the lane's checkout**, which a lane's first install does not give:
  `UV_PROJECT_ENVIRONMENT="$(tools/env-run python -c 'import sys; print(sys.prefix)')" tools/env-run uv sync --locked
  --inexact --group control --group browser`, then `tools/env-run playwright install --only-shell chromium`. Never
  `--with-deps`: Chromium's system libraries are the lane's, installed by the owner on the VM lanes and named in the
  Docker lane's Dockerfile (from 2026-12-27), and a lane without them is no lane for the page (`doctor` says whether
  Chromium is there and lists the libraries the lane lacks; a launch that fails is a broken world, exit 2, its
  `world-error.txt` naming the library).
- Refuse is a form posted to `/approvals/<id>/refuse`; with the page's script it first opens the dialog `#refuse`, so
  the journey clicks Refuse, then "Refuse this request". A refused approval is never shown again: its page answers 404,
  so the refused state is the post's answer alone, read by its card's `data-state`, never its words.
- The journey holds no pending check: a check that fails is a finding, on a control the page draws.
- Some controls have ids and no distinct name (`#done`, `#code`): the journey reads them by id where the page gives no
  role and name, as the browser job does.
- The page's script is checked against its policy: `console.txt` keeps every violation the page's document saw.
- Unproved here, for a live run: a real Tailscale Serve and tailnet identity, a real phone's browser and passkey
  (iCloud Keychain, Android's), push notifications to a real device, the control VM's own key holder and updater, and
  the jobs an approval starts actually running.
