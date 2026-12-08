# GitHub

The `github_projects` role clones your GitHub repositories onto each VM and signs `gh` in there, so
that `git push` and `gh pr create` work from the VM.

## Choosing repositories

`github_projects` (in `local.yml`) is a list of repository names. Leave it empty and every repository
owned by `github_username` is cloned; list names to clone only those. Forks and archived repositories are
skipped unless `github_projects_include_forks` / `github_projects_include_archived` are true, and
`github_projects_exclude` always wins. One VM can have a list of its own instead:
[Repositories](vms.md#repositories). A repository with nothing in it yet - created, no commit pushed - is
skipped and named as empty, and cloned by the first run after its first push. A repository whose name starts
with a dot is never cloned, and is
named in the report: in the projects folder, `.claude` would be the settings, hooks and `CLAUDE.md` of every
Claude Code session started there, Remote Control's included, and `.vscode` or `.zed` the tasks and settings of the
window `just code` opens. Naming one in `github_projects_include` does not change that, and a clone of one that an
earlier version made stays where it is, unreported: on a VM an earlier version configured, look in the
projects folder (`ls -d ~/projects/.[!.]*`, or under `vm_projects_dir`) and remove any you find.

## Private repositories, and pushing from the VM

A private repository takes two credentials: a token to *list* it and one for `git` to *clone* it, and a
push or a `gh pr create` later needs the second again. `github_projects` covers all of them through `gh`
on the VM, one of two ways:

- **With `vault_github_token` set**, the token lists your repositories, private ones included, and signs
  `gh` in on the VM where gh is signed out or signed in by this project, so one `just deploy` ends with
  everything cloned and a VM that pushes. A login you made on the VM yourself stays, and the token only
  lists there; each run says so, and `github_auth_method: token` puts the token over it. As a classic
  token it needs `repo` and `read:org` (with `repo` alone it only lists, and the run says which
  scopes to add); as a fine-grained one, Metadata (read), Contents and
  Pull requests (read and write) on all repositories - a token limited to selected
  repositories lists and clones only those. Add `workflow` (classic) or Workflows (fine-grained) only if the
  agent should change `.github/workflows/`, which is the road to a repository's Actions secrets. The same
  token serves every VM.
- **Without one**, `just deploy` signs the VM in itself, with no question first (`github_login_auto_start`;
  `just login alpha --only github` does the same for a VM that exists). It runs GitHub's device flow for
  you, as far as GitHub allows: gh
  starts on the VM in the background, the page github.com/login/device opens in your browser, the
  one-time code is on your clipboard and printed, and the run waits up to fifteen minutes while you paste
  the code and authorise GitHub CLI; then it makes gh git's credential helper, lists with the token gh just
  stored and clones the private repositories, all in that one run. Nothing is ever in the vault. The
  paste and the click are the floor: GitHub's device flow never pre-fills the code, and gh has no other
  browser flow for github.com.

```bash
just deploy alpha                  # ... the GitHub page opens, the code is on your clipboard: paste,
                                 # authorise, and the private repositories are cloned in the same run
just login alpha --only github     # the same, later, for a VM configuration left signed out
```

### Signing VMs in by the device flow

Without a name, `just login --only github` only reports each VM's state; given several, it signs them in one
after another, since the browser takes one sign-in at a time. A code left unapproved expires after
fifteen minutes and that VM's sign-in fails saying so, after the others have had their turn; run it
again for a fresh code. `just deploy` starts it for every VM but one whose Claude sign-in nobody
answered, which it says, with `just login alpha --only github` to start it later, and a run with no
terminal skips it ([What a run asks of you](runs.md#what-a-run-asks-of-you)). Once the code is shown
the run waits until it is approved or expires, and Ctrl-C there ends the whole run; with
`github_login_auto_start: false` it asks first, and `n` leaves a VM for later. `just deploy --only configure`
never runs it. On a controller with no browser or clipboard, or whose `BROWSER` runs a shell, `cmd.exe` or
PowerShell, the run prints the page and the code and waits all the same, and `login_desktop: false` makes it never try. The terminal that `just
code` opens runs the same flow after the Claude sign-in, with the page opening by itself and the code
printed to copy (a Remote-SSH terminal cannot fill your clipboard); Ctrl-C there skips it and starts
Claude. The private repositories then take one `just deploy --only configure`, or `just login alpha --only github`,
which on a VM already signed in runs the clone straight away.

### Choosing the sign-in

`github_auth_method` picks between the two: `auto` (the default) is the token when there is one and the
device flow otherwise, `web` is the device flow always, with a token used for the listing only, and
`token` is the token only, where an empty vault fails by name instead of falling back. `github_login_scopes`
is what the device flow asks for on top of gh's own, nothing by default: `[workflow]` lets the VM's agent
push a change to `.github/workflows/`, which runs with the repository's Actions secrets, and without it GitHub
refuses such a push and names the scope. A login made before 2.6 keeps the `workflow` scope it was given,
and no run or `just status` says so: `gh auth refresh -h github.com -r workflow` on each such VM drops it.

### Pushing from the VM

Either way `gh` becomes git's credential helper for github.com (`gh auth setup-git`), so the checkouts
keep their HTTPS remotes and `git push` and `gh pr create` work, in a terminal, in the `just code` window
and in a Remote Control session alike. The token lives in `~/.config/gh/hosts.yml` on the VM, readable by
the VM user and so by Claude Code (see [What the VM trusts](what-the-vm-trusts.md)). The role marks the login
it made - a digest of the token, in `~/.config/agent-warehouse/` on the VM - and removes only that one
when you clear `vault_github_token`; a login you made yourself is never replaced by the vault token nor
removed, a token of your own pasted into `gh` included. `gh auth status --json`, which the role reads, needs gh 2.81 or newer: GitHub's apt repository,
which `dev_tools` installs from, provides it, and an older gh is a named failure rather than a VM reported
as signed out on every run. `github_auth: false` in `local.yml` leaves `gh` and `~/.gitconfig` alone: a
token then only lists. A private repository is cloned over HTTPS only where git can ask gh for it - gh
signed in and made git's credential helper, by this role or by you (`gh auth setup-git`) - and is
otherwise skipped and named rather than failed; over SSH your key clones it either way.

## A narrower GitHub login

Whatever signs gh in on a VM, the agent there has: it can read and push to every repository that login
reaches, on every VM it is on. Ways to narrow it, from the least change:

- **No extra scopes for the device flow**, the default since 2.6 (`github_login_scopes: []`): gh's own `repo`,
  `read:org` and `gist`, which reach every repository of the account and do not expire, but cannot change
  `.github/workflows/`, where a repository's Actions secrets are within reach.
- **A fine-grained token in the vault**, limited to the repositories the VMs need and given an expiry:
  `vault_github_token` (`just vault`), with Metadata (read) and Contents and Pull requests (read and write) on
  those repositories, and `github_auth_method: token`, so that it is the one login and a device flow never
  adds another. It lists and clones only those repositories, and stops working on the date you chose. It is
  still one token on every VM: a token of each VM's own is not built.
- **No login at all**, where the VMs should push nothing: `github_auth: false` - one setting for every VM a
  run reaches, not a choice of one VM's - and no token in the vault. Public repositories are still cloned; gh
  on the VM is left as it is.

A device-flow login a VM already holds keeps its scopes until you sign it out or refresh it, as above;
`just destroy` signs it out, and revoking it is under GitHub's Authorized OAuth Apps, which ends every GitHub
CLI sign-in of the account.

## Commit identity

Commits need an identity. `git_user_name` and `git_user_email` (in `local.yml`) are written to
`~/.gitconfig` on the VM when set; left empty, each is derived only where `~/.gitconfig` has none, so an
identity you set on the VM stays: the display name (or login) and GitHub's noreply address,
`<id>+<login>@users.noreply.github.com`, of the account the token belongs to, or of `github_username`
without one, so no private email lands in commits by default. An organisation gives none, which the run
says: set the two, or sign gh in as yourself.

## Cloning over SSH

`github_projects_clone_protocol: ssh` clones over SSH instead, with a key of your own on the VM; the role
pre-seeds GitHub's published host keys, so there is no trust-on-first-use prompt. That covers `git` only:
`gh pr create` still needs the login above.

## See also

- Settings: [GitHub](../reference/settings.md#github_projects) and
  [Secrets: GitHub](../reference/settings.md#secrets-in-the-vault)
- Role: [`github_projects`](../reference/roles/github_projects.md)
- How it works: [§5.6](../architecture/roles.md#56-github_projects--sign-in-to-github-clone-an-accounts-repositories),
  and the listing module in [§7.2](../architecture/custom-code.md#72-rolesgithub_projectslibrarygithub_repospy)
