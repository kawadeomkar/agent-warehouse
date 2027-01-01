# GitHub

Each deploy clones your GitHub repositories onto the VM and signs `gh` in there, so that `git push` and
`gh pr create` work from the VM.

## Choosing repositories

`github_projects`, a setting of the fleet's, is a list of repository names. Leave it empty and every repository
owned by `github_username` (which `aw init` writes from its `--github-user`) is cloned; list names to clone only
those. With `github_username` empty - `aw init` asked for it and you pressed Enter - a deploy clones nothing and
goes on: the rest of the VM is set up, its projects folder made, `gh` signed in as below, a `git_user_name` or
`git_user_email` you set written, and the run says once, under NEXT STEPS and in `aw status`, what to set:
`aw settings github_username --value <account>`. While it is empty a `github_projects` list, or `--repos` given to a
run, is refused at the deploy's start before anything is made, since there is no account to compare its names with; a
list a VM's record already holds is refused by its configure. Forks and archived
repositories are skipped unless `github_projects_include_forks` /
`github_projects_include_archived` are true, and `github_projects_exclude` always wins. One VM can have a list of its
own instead: [Repositories](vms.md#repositories). A repository with nothing in it yet - created, no commit pushed - is
skipped and named as empty, and cloned by the first run after its first push. A repository whose name starts with a
dot is never cloned, and is named in the report: in the projects folder, `.claude` would be the settings, hooks and
`CLAUDE.md` of every Claude Code session started there, Remote Control's included, and `.vscode` or `.zed` the tasks
and settings of the window `aw code` opens.

At a [control VM](control-vm.md), the list of repositories a new VM may take is read by a short job of the
controller's, `github.repos`, which a computer or the page asks for and an agent cannot. It lists
`github_username`'s repositories, the account a deploy clones from, and with `github_username` empty it lists none. It
uses the controller's GitHub login where it keeps one and lists at GitHub's own API, else `github_token`, else no
token. A token GitHub refuses is passed over for the next. Private repositories are listed where the token is that
account's own; otherwise only the public ones. Forks, archived repositories, names with a leading dot and `github_projects_exclude`'s names are left
out as a deploy leaves them out, and at most 1000 names are kept. The job says the names alone and which token it
used, never the token. A list under an hour old is answered again without a new job.

## Private repositories, and pushing from the VM

A private repository takes two credentials: a token to *list* it and one for `git` to *clone* it, and a
push or a `gh pr create` later needs the second again. A deploy covers all of them through `gh` on the VM, one
of two ways:

- **With `github_token` in the vault** (`aw vault github_token`), the token lists your repositories, private ones
  included, and signs `gh` in on the VM where gh is signed out or signed in by this project with the vault's token,
  so one `aw deploy` ends with everything cloned and a VM that pushes. A login you made on the VM yourself stays, and
  so does one the device flow made, and the token only lists there; each run says so, and
  `github_auth_method: token` puts the token over it. As a classic token it needs `repo`
  and `read:org` (with `repo` alone it only lists, and the run names the scopes to add; under `github_auth_method:
  token` the run fails instead); as a fine-grained one, Metadata (read), Contents and Pull requests (read and write)
  on all repositories - a token limited to selected repositories lists and clones only those. Add `workflow`
  (classic) or Workflows (fine-grained) only if the agent should change `.github/workflows/`, which is the road to a
  repository's Actions secrets. The same token serves every VM, but one an agent made only once you deploy it or sign
  it in yourself: an agent's run never puts the token there.
- **Without one**, `aw deploy` signs the VM in itself, with no question first (`github_login_auto_start`;
  `aw login alpha --only github` does the same for a VM that exists). It runs GitHub's device flow for you, as far
  as GitHub allows: gh runs on the VM, held by the run, the page github.com/login/device opens in your browser, the
  one-time code is on your clipboard and shown at your terminal (above the run's live view, whole with the page and
  the count, and on the view's line for the wait: `enter WXYZ-2345 at github.com/login/device`), and the run waits
  up to fifteen minutes while you
  paste the code and authorise GitHub CLI; then it makes gh git's credential helper, lists with the token gh has
  stored and clones the private repositories, all in that one run. Nothing is ever in the vault. The paste and the
  click are the floor: GitHub's device flow never pre-fills the code, and gh has no other browser flow for
  github.com. Each device-flow login is one of the ten GitHub keeps for GitHub CLI, which the run counts first:
  [GitHub's ten sign-ins](#githubs-ten-sign-ins).

```bash
aw deploy alpha                  # ... the GitHub page opens, the code is on your clipboard: paste,
                                 # authorise, and the private repositories are cloned in the same run
aw login alpha --only github     # the same, later, for a VM left signed out
```

With a [control VM](control-vm.md), the controller keeps one GitHub login and gives it to the VMs; its page renews it
for the VMs you name. On its own it checks the login every five minutes, renews it before it ends, and gives it to
each running VM that lacks it: that run fails only when the controller's own login does. A VM left without a login
GitHub takes is that VM's to-do on the page, its GitHub line or that it was not read, never a failed run; a delivery
you ask for, `aw login alpha --only github` or a VM's Sign in to GitHub, fails when a VM you name isn't given it.
You sign the controller itself in once, with no VM: **Sign in** on Credentials' GitHub sign-in, **Connect GitHub** on
Setup, or `aw login --only github` at a computer of yours. Each shows a code and GitHub's page, waits up to 15
minutes, and says when your VMs get the token: a running one now or at the next renewal. `aw login <names> --only
github` signs it in first too, where it holds no login, then gives the token to those VMs. **Test** on that row asks
GitHub whether it still takes the login; it renews nothing and sends nothing to a VM. With no control VM,
`aw login --only github` only reports how each VM is signed in, as `aw login` does.

A VM an agent made is left out until you sign it in yourself, by `aw login <vm>` (`--only github` for this alone) or
the VM's Sign in to GitHub, never by the controller's own sign-in: then the controller gives it the login, or the
GitHub App's token, once it runs, and renews it as any other VM's. Until then `aw status` and the page say "not given
(an agent's VM)", with no to-do, and only its public repositories clone. A login it was given before this rule came runs
out the same way.

### Signing VMs in by the device flow

`aw login` with no name only reports how each VM is signed in; given several names, it signs them in one after
another, since the browser takes one sign-in at a time. A code left unapproved expires after fifteen minutes and
that VM's sign-in fails saying so, with the line that gives a fresh code, and the run fails at its end, after the
others have had their turn. `aw deploy` starts it for every VM but one whose Claude sign-in you skipped, which it
says, with `aw login alpha --only github` to start it later; a deploy that nobody can answer signs nothing in
([What a run asks of you](runs.md#what-a-run-asks-of-you)). Once the code is shown the run waits until it is
approved or expires, and Ctrl-C there ends the whole run; with `github_login_auto_start: false` a deploy asks first,
Enter starting it where Claude signed the VM in and `y` elsewhere, and `n` leaves a VM for later.
`aw deploy alpha --only configure` never runs it.

The page opens and the code is copied only under `login_desktop`, its default: on a computer with no browser or
clipboard, or whose `BROWSER` runs a shell, `cmd.exe` or PowerShell, the run shows the page and the code at the
terminal and waits all the same, and `login_desktop: false` makes it never try. With no terminal to show the code
at and `login_desktop` off, no one can be given the code, so the flow is not started, and the run says so with the
`aw login` line that starts it.

The Claude terminal that `aw code` opens in VS Code signs gh in by the same device flow where gh is signed out, after
the Claude sign-in, with the page opening by itself and the code printed to copy (a Remote-SSH terminal cannot fill your
clipboard); Ctrl-C there skips it and starts Claude. It is held to the same count ([GitHub's ten
sign-ins](#githubs-ten-sign-ins)): where the VM's gh is signed out, `aw code` counts the fleet's device-flow logins as
`aw login` does, the VM it opens left out and every sign-in under way elsewhere (another window's, another `aw code`'s
count, or an `aw login` or `aw deploy` waiting for its code) counted as one, and lets the terminal start the sign-in
only where that count was under ten, once, within 15 minutes of it. Two sign-ins started at the same time are never both
let through at the tenth: at worst both are held. Two windows of one VM never sign in at once: while one window's
sign-in waits for its code, another window of that VM starts none and says so. At ten or more, where the count could not
be made, or in a window reopened after its sign-in started or more than 15 minutes after its `aw code` counted, the
terminal starts no sign-in and says `aw login <name> --only github` (with `--host` where your checkout has several
hosts), which counts again and asks before an eleventh. The private repositories then take one `aw deploy alpha --tags
github_projects`, as the terminal says: `aw login` clones only the VMs it signed in itself.

### Choosing the sign-in

`github_auth_method` picks between the two: `auto` (the default) is the token when there is one and the
device flow otherwise, `web` is the device flow always, with a token used for the listing only, and
`token` is the token only, where an empty vault fails by name instead of falling back. `github_login_scopes`
is what the device flow asks for on top of gh's own, nothing by default: `[workflow]` lets the VM's agent
push a change to `.github/workflows/`, which runs with the repository's Actions secrets, and without it GitHub
refuses such a push and names the scope. A login keeps the scopes it was given: a change to `github_login_scopes`
reaches a VM only when it signs in again.

### Pushing from the VM

Either way `gh` becomes git's credential helper for github.com (`gh auth setup-git`), so the checkouts
keep their HTTPS remotes and `git push` and `gh pr create` work, in a terminal, in the `aw code` window
and in a Remote Control session alike. The token lives in `~/.config/gh/hosts.yml` on the VM, readable by
the VM user and so by Claude Code (see [What the VM trusts](what-the-vm-trusts.md)). The run marks the login
it made with the vault's token - a digest of the token, in `~/.config/agent-warehouse/` on the VM - and signs out
only that one when you take `github_token` out of the vault; a login you made yourself is never replaced by the
vault's token nor removed, a token of your own pasted into `gh` included. `gh auth status --json`, which the run
reads, needs gh 2.81 or newer: GitHub's apt repository, which `dev_tools` installs from, provides it, and an older
gh is a named failure rather than a VM reported as signed out on every run. A login whose token GitHub refuses - the
token revoked, or the controller's GitHub login it was given gone - is never reported as signed out either:
`aw status` says GitHub refused the token gh holds there, whose login it is, and the line that gives gh a new one
(`aw login alpha --only github`, or wherever a token is the method, the configure line, a `github_token` first
where none is filed); a login gh could not check with GitHub, out of reach from the VM, is said as not checked, with no sign-in advised,
since the login is not at fault. `github_auth: false` leaves `gh` and
`~/.gitconfig` alone: a token then only lists. A private repository is cloned over HTTPS only where git can ask gh
for it - gh signed in and made git's credential helper, by the run or by you (`gh auth setup-git`) - and is
otherwise skipped and named rather than failed; over SSH your key clones it either way.

## GitHub's ten sign-ins

GitHub documents - and no run here has observed - that it keeps ten tokens for one user, one application and one set
of scopes, revokes the oldest when an eleventh is made, and makes at most ten in an hour. Every VM signed in by the
device flow holds one of GitHub CLI's, so an eleventh VM's sign-in can end another VM's login, with nothing said on
that VM, whose gh then reads as signed out.

So before a device flow starts, `aw deploy` and `aw login` count, and `aw code` for its Claude terminal. They read the
kind of login gh holds on each of the fleet's other running VMs, on the VM itself, so that the token never leaves it,
and count the device-flow logins: never a token pasted into gh or the vault's, a gh signed out or a login GitHub
refused. A running VM the count cannot read is named with why and counted as a login: one out of reach or with no
address yet, one whose gh is too old to report, one whose gh holds a login it could not check with GitHub, and the
running VMs of the fleet's other hosts, which the run does not read. Stopped VMs and your own computers are left out.
The count takes every account's logins and every set of scopes alike, since which account you approve is not known
before the page opens.

The line that shows the code says the count, "This is GitHub CLI sign-in 4 of the ten GitHub keeps", with what it
counted and left out, and GitHub's rule as documented. At the tenth it adds that the next sign-in will end one of
these logins, or that it may, where the count could not read every running VM. Past ten it asks first, and Enter is
no:

```text
Start GitHub CLI sign-in 11 on alpha anyway?
```

`github_login_auto_start` never skips that question. With no terminal to ask at - an agent's job, a script,
`--detach` - the eleventh is never started, and NEXT STEPS names the two ways on: `aw login alpha --only github` at a
terminal, which asks; or one token for every VM, `aw vault github_token`, then
`aw deploy alpha --tags github_projects` (with `aw settings github_auth_method --value auto` first where the method is
`web`, which never uses a stored token). Ten device-flow sign-ins in an hour is GitHub's other limit.

## A narrower GitHub login

Whatever signs gh in on a VM, the agent there has: it can read and push to every repository that login
reaches, on every VM it is on. Ways to narrow it, from the least change:

- **No extra scopes for the device flow**, the default (`github_login_scopes: []`): gh's own `repo`, `read:org` and
  `gist`, which reach every repository of the account and do not expire, but cannot change `.github/workflows/`,
  where a repository's Actions secrets are within reach.
- **A fine-grained token in the vault**, limited to the repositories the VMs need and given an expiry:
  `aw vault github_token`, with Metadata (read) and Contents and Pull requests (read and write) on those repositories,
  and `github_auth_method: token`, so that it is the one login and a device flow never adds another. It lists and
  clones only those repositories, and stops working on the date you chose. It is still one token on every VM: a
  token of each VM's own is not built. Past ten VMs it is the one way that ends no VM's login.
- **No login at all**, where the VMs should push nothing: `github_auth: false` - one setting for every VM a
  run reaches, not a choice of one VM's - and no token in the vault. Public repositories are still cloned; gh
  on the VM is left as it is.

A device-flow login a VM already holds keeps its scopes until you sign it out or it signs in again, as above;
`aw destroy` signs gh out on each VM it deletes and says whose token it held, revoking none: a device flow's token stays
valid until revoked under GitHub's Authorized OAuth Apps (GitHub CLI), which ends every GitHub CLI sign-in of the
account.

## Commit identity

Commits need an identity. `git_user_name` and `git_user_email` are written to `~/.gitconfig` on the VM when set;
left empty, each is derived only where `~/.gitconfig` has none, so an identity you set on the VM stays: the display
name (or login) and GitHub's noreply address, `<id>+<login>@users.noreply.github.com`, of the account the token
belongs to, or of `github_username` without one, so no private email lands in commits by default. An organisation
gives none, which the run says: set the two, or sign gh in as yourself. With `github_username` empty nothing is
derived, even where gh is signed in, and the run's line about it says so: set the two, or name the account.

## Cloning over SSH

`github_projects_clone_protocol: ssh` clones over SSH instead, with a key of your own on the VM; the run reads
GitHub's published host keys and puts them in the VM's `known_hosts`, so there is no trust-on-first-use prompt. That
covers `git` only: `gh pr create` still needs the login above.

## See also

- Settings: [GitHub](../reference/settings.md#github_projects) and
  [Secrets: GitHub](../reference/settings.md#secrets-in-the-vault)
- How it works: gh's sign-in, the listing and the clones, the device flow and GitHub's ten in
  [§16.10](../architecture/engine/10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2), and the
  sign-ins one VM after another in [§16.4](../architecture/engine/4-engine.md#164-engine--the-workflows-one-module-a-verb)
