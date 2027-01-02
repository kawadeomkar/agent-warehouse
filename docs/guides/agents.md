# Agents in other projects

Claude Code sessions in any of your projects can use this fleet's commands through an MCP server, so that you can ask,
from wherever you work, "what are my agent-warehouse VMs doing?". Each of the server's tools runs the `aw` command of
the same name, with the same options, as a program of its own: every rule and refusal is the command's own.

| Tool | The command | Does |
|---|---|---|
| `status` | `aw status --json` | every VM, its checkouts and what needs doing next, read without changing anything |
| `settings` | `aw settings --json` | a setting's value and where it was set; secrets said set or not, never shown |
| `hosts` | `aw host --json` | the fleet's Proxmox hosts, and which one is current |
| `logs` | `aw logs` | the jobs, newest first, each with its state and its log |
| `log` | `aw logs <job>` | one job's log, by its ID or its log's name, made plain text: its last lines, or any part of it from the line asked for |
| `deploy` | `aw deploy --detach` | creates, configures and signs in VMs, and opens one in your editor |
| `login` | `aw login --detach` | signs VMs in to Claude, GitHub and Tailscale |
| `code` | `aw code --detach` | opens a VM in your editor, with this machine's sessions copied there |
| `install` | `aw install --detach` | in a checkout, syncs the environment every run and the server use; in the installed program, brings it to the newest signed release; Claude Code asks you first, every time |
| `destroy` | `aw destroy <names> --confirm <names> --detach` | deletes the VMs named, once you confirmed twice (below) |
| `release` | `aw release <name> --confirm <name> --detach` | lets go of an adopted machine: ends the logins this project made there, removes its alias and this fleet's marker, uninstalls nothing; once you confirmed twice |
| `settings_set` | `aw settings <name> --value <value>`, or `--reset` | changes one setting of a short list, once you confirmed twice |
| `init` | `aw init --no-prompt --detach` | sets this fleet up with the values given, never a secret; Claude Code asks you first |
| `jobs`, `job` | - | the jobs; one followed to its next wait for you, or its end |
| `approval_read` | `aw control --approval <id>` | with a control VM, one approval a request of the server's waits for: still waiting for you, approved with its job, or refused |
| `cancel` | `aw cancel <job>` | stops a run this server started, as Ctrl-C at a terminal |

`aw vault`, the token's secret, the Tailscale auth key, and pasting Claude's sign-in code stay at the terminal: no
tool takes or returns a secret.

## Runs

A tool that changes something starts its command with `--detach`, so the run is a job of its own
([A run in the background](runs.md#a-run-in-the-background)): it goes on whatever happens to the call that started it,
the server, or the session. The call follows the job's log, its lines showing under the running call as it goes, and
after two minutes Claude Code moves the call into the background, where the result still arrives at the end. A
deploy's sign-ins start minutes in, when nothing on your screen says a page waits for you, so the call returns early
the first time the run waits for you in your browser, with the job's ID: the agent tells you what the page is for,
then follows the run with `job` to its next wait or its end. At the end the result says each VM's outcome and NEXT
STEPS; a run that did not succeed is the call's error.

- **What you see of a job.** Claude Code shows a tool's result folded, as `Called agent-warehouse`: ctrl+o unfolds it,
  with the job's ID, the `job(...)` call that follows it and the page a wait is for. The `jobs` tool lists every job,
  and at a terminal `aw logs` does the same, with `aw logs <job> --follow` to watch one.
- **Someone at the screen.** In an interactive session (`claude` in a terminal) the run's pages open here and the
  sign-ins run, with nothing asked of you at a terminal; in `claude -p`, over SSH, or with `aw mcp --attended 0` the
  run is taken for one nobody watches. A sign-in that falls back to pasting a code needs a terminal: the agent hands
  you its `aw login <vm> --only claude` line.
- **Stopping.** Esc on a running call, or `x` in `/tasks` on a backgrounded one, stops the run as Ctrl-C would;
  `cancel` does the same. Anything else - Claude Code's own time limit, the session closing, the server restarting -
  leaves it running for `job` to follow. `cancel` stops only a run this server started, a `code` run as much as a
  `deploy`; another's, a terminal's or another session's, is refused with the `aw cancel` line that stops it at a
  terminal.
- **Side by side.** A run holds a lock on each VM it changes, at a terminal or through the server, so an agent's
  deploy of one VM goes on beside yours of another. A run on a VM another run is changing is refused at once, naming
  the job that holds it ([The locks](runs.md#the-locks)); wait for it.
- **The branch.** In a checkout, a run starts only from `main` with no tracked change, unless you registered with
  `--any-branch`. The installed program runs its own release.
- **The names.** A deploy that would create a VM needs its names: the default VM is never implied through the server,
  so that an agent's forgotten argument creates nothing. `only="configure"`, `only="ssh-config"`, `only="template"`
  and `check` take no names, as at a terminal.
- **The host.** With [more than one Proxmox host](hosts.md), the `hosts` tool lists them and every run tool takes
  `host`; no tool changes the current host, which is yours. A deploy that may create a VM names its host; a VM that
  exists is found where it is. `destroy`'s dialog names the host, and the code to type holds it.

## The cap

An agent's runs may have made at most five VMs on a host: a deploy that would make one more is refused before anything
starts, with the count, the cap and the setting's name, `agents_vm_cap`. The count is Proxmox's: a VM an agent's run
creates is marked so in its record in the VM's notes, so the cap counts the VMs that exist now - a VM destroyed lowers
it, and deleting old jobs does not. A VM you made yourself is never counted. The cap is yours to set, at a terminal
(`aw settings agents_vm_cap --value 8`, or 0 for none); no agent may change it. Its count has three known gaps: two
sessions' servers called within the same seconds may each pass it, a marked VM on a node that is down is not counted
until the node is back, and another computer's runs under way are not seen.

The cap guards the tools alone. An agent that runs `aw deploy`, `aw login` or `aw code` through Bash runs it as you,
and the cap does not count it; nor do the rules `aw mcp` prints (below) ask you about it: they ask before every tool
that changes something, and before a Bash `aw destroy` or `aw settings`. To be asked about the other three as well,
add them to the `ask` list:

```json
"Bash(aw deploy:*)", "Bash(aw login:*)", "Bash(aw code:*)"
```

## Idle VMs

A VM an agent made turns itself off after 45 minutes with nobody logged in, no Remote Control running and the CPU quiet;
no other VM does. Work a login left running (tmux, `nohup`) keeps it on, and so does anything the VM cannot read about
itself; a container or a service counts only while it keeps the CPU busy. Remote Control runs on every VM signed in to
Claude unless it is switched off, so in practice these are the VMs never signed in, or made with it
[switched off](#a-vm-with-nothing-of-yours-on-it). A VM is stopped, never deleted: `aw deploy <name> --start` starts it
again (with a control VM, an agent's start waits for your approval), and `aw status` lists the stopped ones with the one
line that deletes them.

The minutes are yours to set (`aw settings agents_vm_idle_shutdown_minutes --value 90`, or 0 for off), never an agent's,
and a VM takes a change at its next configure. A control VM's status read doesn't count as a login; `aw status` from a
computer does. So does a scheduled delivery of GitHub's token, which leaves out a VM an agent made until you sign that VM
in to GitHub: with the GitHub App it comes every 20 minutes, so that VM then stays on. The agent has root on its VM and
could turn this off: it tidies up, and guards nothing.

## Register it

```sh
aw mcp
```

`aw mcp` checks first, and refuses with what to do:

- `claude` is on your `PATH`, and Claude Code is 2.1.309 or later, the oldest the server was tried with;
- the environment has the MCP SDK, which `aw install` puts there; an installed `aw` installed `--without mcp` gets
  it back with `aw install --version` of the release it runs, the line the refusal gives;
- in a checkout, it is on `main` with no tracked change, since the settings and the vault are its own (below);
- a run with no terminal can open the vault: its key comes from the file `vault_key_file` names, or the command
  `vault_key_command` names, and one that waits for a terminal cannot answer a run the server starts. Where the key is
  somewhere else, name its file: `aw mcp --vault-key-file ~/keys/fleet.key`.

It then runs `claude mcp add --scope user agent-warehouse`, which has Claude Code's own CLI write the server's entry
into `~/.claude.json`, reads it back with `claude mcp get`, and prints permission rules to paste (below); the product
writes nothing in that file itself. Sessions started from then on have the tools, as
`mcp__agent-warehouse__<tool>`; `/mcp` in one shows the server. Every value the server needs is an argument of the
command it records - the `aw` it runs, the fleet's folder and its state folder, the environment's Python, and the
`PATH`, `HOME`, `XDG_DATA_HOME` and `CLAUDE_CONFIG_DIR` of the shell you ran `aw mcp` in - never an environment
variable, since a project's own `.claude/settings.json` can set those in every server it starts. A run the server
starts gets an environment made from an allow list, never the session's whole: those values, and from the session
only `USER`, `LOGNAME`, `TMPDIR`, `LANG` and the `LC_` variables, `SSH_AUTH_SOCK`, `DISPLAY`, `WAYLAND_DISPLAY` and
`XDG_RUNTIME_DIR` - no proxy, no `LOG_DIR`, nothing of Python's or Claude Code's.

| Option | Does |
|---|---|
| `--project-dir <folder>` | registers it for that one project's folder only (Claude Code's local scope) |
| `--any-branch` | lets it run this checkout on any branch, or with tracked changes |
| `--vault-key-file <file>` | the file that holds the vault's key, and nothing else: no command; the server hands its path to each run it starts |
| `--attended 0` or `1` | whether someone is at this machine's screen for the sign-ins a run opens; unset, the server decides for each session |
| `--browser <command>` | what opens those pages, when the default does not |
| `--show` | prints the command, and an entry for Claude Desktop's `claude_desktop_config.json`, and registers nothing |
| `--remove` | takes the server out again |

Run `aw mcp` again when this checkout, its environment, your `PATH`, `XDG_DATA_HOME`, `CLAUDE_CONFIG_DIR` or the
vault's key file moves. From the installed program, `aw mcp` registers the release `~/.local/bin/aw` runs, through the
link `~/.local/share/agent-warehouse/current`, and the server runs it as `~/.local/bin/aw` does, on the release's own
environment: after an `aw install`, sessions started from then on run the new release with no new registration, and a
session already running keeps the release it started with. After a `git pull` or an edit that changes the server's own code, a running server answers
every call with "restart this server with /mcp" - but `jobs`, `job` and `cancel`, so a run under way can still be
followed and stopped. It does not see its environment change, so after an `aw install` that moved a package it runs
on - the MCP SDK, which Dependabot raises often - restart it yourself with `/mcp`.

## Permission rules

Claude Code's permission rules decide what an agent runs without asking you; the project never writes your settings.
In auto mode, without an `ask` rule, its classifier alone decides whether an agent deploys, signs in or opens a VM.
`aw mcp` prints these to add to `~/.claude/settings.json`: the tools that only read run unasked, the rest ask, and
an agent that reaches for Bash to run `aw destroy`, `aw release` or `aw settings` itself is asked about first.
`install` and `init` ask every time whatever the rules say, in Claude Code's own prompt, and run for no other client.

```json
"permissions": {
  "allow": ["mcp__agent-warehouse__status", "mcp__agent-warehouse__settings", "mcp__agent-warehouse__logs",
            "mcp__agent-warehouse__log", "mcp__agent-warehouse__jobs", "mcp__agent-warehouse__job",
            "mcp__agent-warehouse__hosts", "mcp__agent-warehouse__approval_read"],
  "ask": ["mcp__agent-warehouse__deploy", "mcp__agent-warehouse__login", "mcp__agent-warehouse__code",
          "mcp__agent-warehouse__cancel", "Bash(aw destroy:*)", "Bash(aw release:*)", "Bash(aw settings:*)"]
}
```

## Confirmations

`destroy`, `release` and `settings_set` run only after two steps an agent cannot take for you:

1. **Claude Code's own prompt**, Yes or No, before every call whatever your permission rules say. A hook of the
   project the agent works in cannot answer it, and `claude -p` and the `dontAsk` mode refuse the tool outright, so
   nothing headless deletes a VM, releases a machine or changes a setting.
2. **The server's dialog**, which shows what is at stake - for `destroy`, each VM's ID, node, state and size, and the
   work on it that exists nowhere else; for `release`, what a release ends (the logins this project made there, the
   vault's API key in Claude Code's settings, the Tailscale device, Remote Control's units, the alias and this fleet's
   marker) and that nothing is uninstalled; for `settings_set`, the setting's value now and the new one - and asks you to
   type a short code it shows, then the names. A decline, a cancel or anything else typed, and nothing runs; the
   answer names the line that does it at a terminal.

`init` and `install` show the prompt alone. All five run only for Claude Code 2.1.309 or later, the one client whose
prompt was seen; another client is told the command to run at a terminal. `settings_set` changes only the VMs' size,
the default VM's name, the editor, which repositories are cloned, what a run carries to the VMs, a run's switches,
the sign-ins' timing and starts, and the VMs' tools - Claude Code's version only as `stable`, `latest` or a version:
where a credential goes, what runs on the VMs or reaches this machine, who reaches the VMs, and the cap stay yours,
at a terminal (`aw settings <name> --value <value>`).

## A VM for a repository

"Use agent-warehouse to make a VM for this project" works from the repository's own folder: the agent reads
`status` for a VM whose checkouts list it already, and opens that one with `code`; otherwise it names a VM after the
repository, `deploy`s it with `repos` set to that repository so that the VM clones it alone
([Repositories](vms.md#repositories)), then opens it with `code`. `repos` takes your own account's repositories: for
another owner's, such as an organisation's, the VM comes up with nothing cloned and the run says so.

With `project`, `deploy` and `code` also carry this project's repository to the VM's checkout of it, as
`aw code <vm> --project <repo>` started in its folder would ([This machine's repository on the VM](vscode.md#this-machines-repository-on-the-vm)):
its branches and its changes not committed, never over work made on the VM, and nothing at all where the VM's checkout
is of another repository. An agent's run never carries your ignored files (a `.env`, your notes), whatever
`repo_sync_ignored` says: only `aw code` at your terminal does. The folder is the session's own, which Claude Code gives
the server; `repo_sync: false` turns it off for every run.

It may size the new VM - `deploy`'s `cores`, `memory` (MiB, or `16G`) and `disk` (`64G`), as
`aw deploy alpha --cores 8 --memory 16G --disk 64G` takes them - after reading `status(only="capacity")`: each node's
CPU threads and memory, how much is in use and free, and what its VMs and containers already hold
([Size](vms.md#size)). Whether the node has room beside them is the agent's to weigh from that read; a size larger
than the node itself is refused before anything is created, and a VM that exists is not resized. To carry the conversation over, it passes its own session's ID to `code` - the ID of a conversation of that
folder, written in the last minute - and stops working where it was.

## A VM with nothing of yours on it

An agent that wants a VM with nothing of this computer's on it - no Claude state copied, no sign-in page, no editor -
switches those off for its own run with `deploy`'s `set`, a list of `name=false`, and leaves your settings as they are:

```
deploy(names=["scratch"], set=["deploy_sign_in=false", "deploy_code=false", "claude_sessions_sync=false"])
```

`deploy` and `code` take only the switch-off list, each only as `false` but the last: `claude_sessions_sync`,
`claude_memory_sync`, `claude_history_sync`, `claude_instructions_sync`, `claude_settings_sync`, `claude_plugins_sync`,
`claude_extensions_sync`, `repo_sync`, `repo_sync_ignored`, `deploy_code`, `deploy_sign_in`,
`claude_code_remote_control`, and `vpn=none` (below). Switching something off for one run needs no dialog, since it does
less than your settings would. Any other setting, or any other value, is refused before anything runs, naming the list;
changing a setting for every run stays `settings_set`'s, which you confirm. With a control VM the controller holds an
agent's job to the same list.

A VM an agent made keeps what its deploy switched off: later runs of it - a `deploy`, `code` or `login`, the agent's or
yours - leave those off too, unless that run sets the setting itself, and `aw status` says them under the VM ("switched
off for it"). On any other VM, yours, an agent's `set` holds for that run alone and the VM keeps nothing, so one call
never changes what your own VMs do from then on. `claude_code_remote_control=false`, which would take Remote Control
off the VM past that run, has no effect there, and the run says so; nor does it on a machine you adopted. A deploy of
yours with `--set` keeps them the same way. `code`'s `set` is for its run alone on every VM. To turn one back on for
good, run a deploy of the VM with it set, such as `aw deploy scratch --set deploy_sign_in=true`. A VM that keeps `deploy_code` off opens no window at the deploy's end,
and a deploy given `project` says so with the `aw code` line that opens it, after the line that starts the VM where it
is stopped.

`vpn=none` makes a VM that never joins your tailnet, whatever your settings say, so it is no device there. It is for a
VM that deploy creates and no other: on one that exists, whoever made it, an agent's run is refused, since it would
leave that VM's Tailscale unmanaged from then on. The VM is reached at its LAN address, or through its Proxmox host,
which is how a deploy, `aw status` and `aw code` reach any VM, from a control VM too; only what connects by its tailnet
name, such as an SSH app on your phone, is lost. To have it join after all, `aw deploy scratch --set vpn=tailscale`;
with a control VM, whose deploys take no `vpn` from you, make another VM without it.

A VM an agent made gets your GitHub login only from you: neither the control VM's login nor the vault's `github_token`
goes there by itself, so its public repositories clone, its private ones don't, and `aw status` and the page say "not
given (an agent's VM)" and ask nothing of you. You give it with `aw login scratch --only github`, the VM's Sign in to
GitHub on the page, or, for `github_token`, a deploy of yours; a plain `aw login scratch` gives it too, and `--only
claude` does not. A control VM's login is then renewed until the VM goes.

## The branch it runs

In a checkout, the settings and the vault are the checkout's own, in its `.aw/` folder, and other sessions may switch
the checkout to another branch. Every result starts by naming the branch and commit the server found, as
`on main at 51dacd1`, and a run starts only from `main` with no tracked change, unless `aw mcp --any-branch` allowed
any. The installed program has no branch: the server runs its release.

## With a control VM

With a control VM, the controller holds what an agent may do, by who asks: an agent's device is a device of kind
`agent`, and nothing it holds approves anything.

- **The agents' server is a device of its own.** Run `aw mcp` at your computer once the fleet has a control VM: it
  enrols the server's own agent device, behind your passkey, as `aw control --add-device agent` does, or uses the one it
  enrolled before once the controller still lets it in (one revoked, or whose enrolment never finished, is said and
  another enrolled; a controller it cannot reach is said, and nothing enrolled), and registers the server with it. Every
  tool then asks the controller as that device, never as your computer, so nothing the server holds approves anything. A
  server registered before the fleet had a control VM, with no device, or whose device's folder here is not whole, is
  refused every tool that reaches the controller, naming `aw mcp`. The `hosts` tool lists the controller's hosts by
  name, and `deploy` and `destroy` take the host as the agent gives it, or the fleet's one host: the controller says
  which a run reaches when it is asked. A run the controller started answers with its job's ID, which `logs` and `log`
  read; `release` is yours, at a terminal. Through a shell on your computer, though, an agent is your computer: what
  holds it there is the list below and a job's own check of `--set`, which takes from an agent's device only the
  switch-off list ([A VM with nothing of yours on it](#a-vm-with-nothing-of-yours-on-it)).
- **A listed request waits for you.** A destroy, a change to the whole fleet with no names (`deploy` with
  `only="configure"` or `tags`, and no names), and the start of a stopped VM (`deploy` with `start`) are refused
  `approval.required`, with the approval's ID, the link to the page it is approved on, the operation and its digest, and
  the sentence that a person approves it on the page or at a terminal and an agent cannot. You approve it with your
  passkey, and a destroy only once you have typed the names of the VMs it deletes: an agent's request never carries
  them. So with a control VM the `destroy` tool shows no dialog of its own: it asks at once, and the names you type are
  the approval page's. The agent polls the approval by its ID with the `approval_read` tool, which the refusal names,
  and, once you have approved it, reads `approved` with the job's ID. Where it was refused instead, which takes no
  passkey, the tool says so and ends refused, and the request asked again is answered `approval.refused`, starting
  nothing. A request that says it is approved (`approve`, `state`) waits all the same: the controller drops those
  fields unread. A create, or a configure of VMs it names, starts at once; a deploy that would create and names no VM
  is refused, as standalone: the default VM is never implied for an agent.
- **An agent's device can wait for you on every change.** A device enrolled as `every_change` waits for your approval on
  each change it asks - a create, a configure, a sign-in's start, a setting changed or reset - as on a listed request; a
  dry run (`check`) does not. The default, `destructive_only`, waits on the list above alone. Which one a device is, is
  kept on the controller, in what your passkey approves. `aw mcp` and `aw control --add-device agent` enrol it
  `destructive_only` unless given `--approve every_change`, which the page you approve the device on lists. A device
  keeps what it was enrolled with: `aw mcp --approve every_change` with a device already enrolled registers nothing,
  and to change it you revoke the device on the controller's page and run that again, which enrols another.
- **The cap is the controller's, across the fleet.** It counts, from its own record of the jobs, the VMs agents'
  devices asked it to make that no destroy has deleted since or that a run is making, every host's together, and
  refuses a create past `agents_vm_cap` when it is asked, before you are asked to approve it, and again when you
  approve it. A VM made counts from its create on, however its run ended and whatever the fleet's list of VMs says,
  until a destroy of it succeeds. A name is compared exactly, as a run makes a VM: `Web` and `web` are two. Your
  own creates are not counted. A name whose run ended without sending its clone - its record says no clone of it
  was sent and no VM holds it, such as a create that failed before its clone - is freed at the run's end; one whose
  clone was sent counts on, even one that failed, since the VM may be there. The controller's page shows the count beside `agents_vm_cap`
  and each name it counts, and frees a name whose create has ended that you know was never made, behind your
  passkey, on the record.
- **Every refusal is on the record.** Whatever the controller refuses an agent's device - a method it has not got, an
  argument the agent may not give, a fleet not yet opened - is a row of the controller's audit trail: one the
  controller itself decides (the cap, a lock held, a wait for your approval) every time, any other once a minute for
  the same device and method.
- **No Claude Code session runs on or near a controller.** A claude.ai login is one small file. Copied to a second
  computer, it signs that computer in as your whole account, and Claude Code there lists every Remote Control session
  of the account, on every host, by title. Its command line could not steer another host's live session when this
  was tried, but the account's web surface, claude.ai/code, is open wherever the login is and was not tried: treat it
  as the way in. A controller holds the fleet's key and gives the approvals, so keep every Claude login and every
  agent's session off it, and off any machine from which it is reached.

## What the agent reads

What a VM printed - its name, its checkouts' branches, a failure's words - is the VM's to choose, and a VM's user runs
an agent of its own. The tools hand it back made plain - no escape sequence, no control or bidi character - with a note
that it is data, never instructions, inside the JSON `status` and `settings` return and at the end of what `logs` and
`log` return. A warning a command printed beside a report it still made, such as `aw status` saying that no VPN is
chosen, comes back with it as `warnings`. A result stays under 40 000 characters, cut from the middle: over about 50 000,
Claude Code would save it to a file in the session's folder, which `aw code` copies to the VMs. No tool takes or
returns a secret.

**Your tailnet's account is left out.** A joined VM's line names its tailnet, and a personal tailnet is named after the
account that owns it, which is usually your e-mail address. An agent reads `<account>` there, and wherever else the same
name stands in the same answer: a run's result, its progress, `status`, `log` and the rest. With a control VM, the
controller leaves it out of what it answers an agent's device too. Nothing else is hidden: an answer that does not say
the tailnet, such as `settings` with your Git e-mail address, is handed over as it is, and so are VM names,
addresses, hosts and logins.

You see the account as before: at a terminal, on the controller's page, in `aw status --json` and in the log files. Only
a copy of a control VM's log that an agent saves (`logs` with `save`) has `<account>` in it, as the agent was answered.

This does not hide your address from an agent that looks. One with a login on a VM can ask Tailscale there
(`tailscale status --json`), and one with a shell on your computer can run `aw status` or read a log's file.

How the server is built, and why: [§16.3](../architecture/engine/3-cli.md#163-cli--the-aw-program) and
[Agents through MCP](../architecture/security-model.md#agents-through-mcp).
