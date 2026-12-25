# Security policy

## Reporting a vulnerability

Please report security issues privately through GitHub's ["Report a vulnerability"][advisory] button on
this repository's Security tab, not in a public issue. You should get an acknowledgement within a week.

[advisory]: https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability

## Scope

This project is `aw`, a program a person runs on their own computer that makes VMs on a Proxmox host and installs
software on them, so the interesting surface is what it trusts and what it stores. How each part below is enforced is
the [security model](docs/architecture/security-model.md):

- **The engine**, `lib/claude_vm/`, which holds each Proxmox host's API token and opens the vault at each run, and
  the helper it sends to each VM on standard input at each run (`lib/claude_vm/guest/helper/`), with the modules
  there it carries; what `aw destroy` saves, the VM's tar stream unpacked here by
  `lib/claude_vm/guest/export.py`; and the agents' server, `tools/mcp`, which `aw mcp` registers with Claude Code.
- **Supply chain**: the vendored signing keys - apt's in `roles/dev_tools/files/` and `roles/tailscale/files/`,
  and Anthropic's release key and Ubuntu's cloud image key in `lib/claude_vm/vendors/` - the verifier that checks the last two's signatures on this computer
  (`lib/claude_vm/openpgp.py`), and every other download a VM gets - the uv release, the Ubuntu cloud image, Claude
  Code - each verified as [What the VM trusts](docs/guides/what-the-vm-trusts.md) says; and a release of `aw` itself,
  which `aw install` takes only from a tag signed by a key `release_signers` names.
- **Credential handling**: the Proxmox API token, the GitHub token, the Anthropic API key, the Tailscale auth key and
  API credential and the VMs' password, which live in the vault, `fleet/vault.age`, encrypted whole with age to a key
  kept apart from it; and the Claude sign-in's one-time code. A secret is never taken from a command line, travels to
  a VM on a command's standard input alone, and is struck from every event, record and log of a run, and the tests
  grep every run for canned ones
  ([The credentials a run handles](docs/architecture/security-model.md#the-credentials-a-run-handles)). What
  `claude`, `gh`, `tailscale` and the helper print on the VM, which its user controls, reaches this computer only
  stripped of escape sequences and control characters, and a sign-in page opens here only when it is the service's
  own ([What a VM says, quoted here](docs/architecture/security-model.md#what-a-vm-says-quoted-here)). Beyond that:

    - The GitHub token is also stored on the VM, by `gh` (`~/.config/gh/hosts.yml`, mode 0600), so that `git` and
      `gh` there can push, and a device-flow login made on the VM stores its own token the same way. Either is
      readable by the VM user, and so by Claude Code ([What the VM trusts](docs/guides/what-the-vm-trusts.md)).
    - The Tailscale auth key joins a VM once: every login a run sees on the VM's Tailscale - the key's, the web
      login's - is written to the VM's record in Proxmox, which the VM cannot change, and a VM whose record says it
      joined, or whose node has a login, is never sent the key again, so a VM's root cannot log the node out to be
      handed the fleet's key. A login no run has seen, made by hand and logged out before the next run, leaves no
      record.
    - When `aw destroy` releases a VM, gh signs out there and no GitHub token is revoked: revoking one GitHub CLI
      token through GitHub's credential revocation endpoint ended every GitHub CLI sign-in of the account, this
      computer's included, so the report says where to revoke it, and nothing a VM reports can get a token revoked.

- **What the VM ends up trusting**: the SSH key material, the passwordless sudo rule and the docker group membership.
  Turned off, the rule goes with the one cloud-init writes and the groups that reach root without sudo, and sudo asks
  for the vault's `vm_password`.
- **What is written on this computer**: what
  [On the controller](docs/architecture/security-model.md#on-the-controller) lists, from the engine's one list of its
  writes - the fleet's home, the vault's key and the state folder; the VMs' SSH host keys in
  `~/.ssh/agent-warehouse.known_hosts`, under each VM's identity, and the Proxmox host's in `~/.ssh/known_hosts`,
  taken on the first root SSH or the first run that reaches the VMs through the host (`vm_ssh_route`); the managed
  SSH config `~/.ssh/agent-warehouse.conf` with one `Include` line at the top of `~/.ssh/config`; the checkout's own
  Python environment outside it; VS Code's Remote - SSH extension, which `aw code` has VS Code's own command line
  install from VS Code's marketplace when it is missing, and no other extension or VS Code setting; and the MCP
  server's entry in `~/.claude.json`, which `aw mcp` has Claude Code's own command line add. A bug in the SSH config
  reaches every `ssh` on the computer, and the VM chooses what goes in it: its address, which its own guest agent
  reports, and its name, which is Proxmox's; that section says how each is held. Each run's text log is written in
  the state folder, or the checkout's `.logs/`, or `LOG_DIR`: a secret is struck from it as from the screen, but the
  files name hosts and addresses, so a checkout's `.logs/` is git-ignored and refused by
  `tests/check_no_local_files.sh`, and the logs are pruned after `LOG_RETENTION_DAYS`. A secret that appears in a log
  is in scope.

Findings in any of those are in scope, as is anything that would cause a secret to be written to a log or the
repository.

## Known trade-offs, not vulnerabilities

Some defaults trade strictness for a working first run, and the program's shape - a command line alone, with nothing
of it running anywhere between runs - trades away what only a resident service could give. These are documented in
the wiki - the defaults a VM lives with in [What the VM trusts](docs/guides/what-the-vm-trusts.md), how each is
enforced in [docs/architecture/security-model.md](docs/architecture/security-model.md) - and reports that only restate
them are not treated as vulnerabilities:

- **One account holds everything.** Each `aw` runs as your own account on your own computer, and that account holds
  the engine, the vault's key, every secret once the vault is open, each Proxmox host's one token, your SSH keys
  through your own agent, and root SSH to the host where a template is built. No second account, no resident service
  and no second token keeps any of them apart: whatever runs as you, or takes your session, can do all that `aw` can,
  to every VM of the fleet and, through the token, to what the token reaches on each host. What stands in the place
  of a service of its own ([One account, one token](docs/architecture/security-model.md#one-account-one-token)):

    - **A lock binds one computer.** Two runs on one computer are kept apart by the kernel's file locks, one for each
      VM. A second computer of the fleet's is refused nothing, unless `machine_claims: refuse` has a run stand back
      where another computer's run is recorded: a run writes its line in each VM's record while it changes it,
      `aw status` shows it on any computer, and Proxmox's own digest and task locks hold two writes to one VM apart.
    - **A second computer is a copy.** The fleet is a folder, `fleet/`, copied to a second computer with, apart from
      it, the key; two copies are two sets of settings and secrets that can drift, and a computer is revoked only by a
      new token and its keys taken off the VMs.
    - **What was done is said in files you can rewrite**: each run's record and text log on this computer, Proxmox's
      own task log on the host, and each VM's own log of its SSH logins and its sudo. Nothing keeps an account of what
      `aw` did that the acting account cannot change.
    - **The vault is opened at each run**, by a key read from a file at mode 0600 or from a command you name, and a
      process that holds it dumps no core and, on Linux, keeps its memory from your other processes.
    - **A confirmation is typed, and only the command checks it**: `aw destroy`'s question, or its `--confirm` with
      the names; for an agent, Claude Code's own prompt and a dialog with a code.
    - **The agents' cap is the server's.** `agents_vm_cap` limits the VMs an agent's runs through `aw mcp` make; an
      agent with a shell can run `aw` itself, which the cap does not count.
    - **Your own keys open every VM**, for `aw` and for you alike: `aw` makes no key of its own, and none held to reads.
    - **A template is built over root SSH**, with your key to the host's root account, which is there for every
      rebuild.
    - **A run's own files lie in the per-user temporary directory**, in a folder of its own at 0700 that holds no
      secret, removed at its end; a run killed outright leaves its job `lost`, and the step it had under way on a VM
      may still finish there.
    - **A detached run outlives its terminal and its session, never its computer**: nothing of `aw` runs while the
      computer is asleep or off, so nothing warns before a login or a credential lapses, and `aw status` shows it
      once it has.

  A control VM is what keeps these apart - accounts of its own, a lock and an audit trail the acting account cannot
  reach, a store that seals again, a scheduler - and it is an add-on, with trade-offs of its own:
  [The add-on: a control VM](#the-add-on-a-control-vm).
- **Opening a VM in your editor trusts that VM with this computer.** `aw code`, and the last step of `aw deploy`
  (`deploy_code`, on by default), open a VS Code Remote - SSH or Zed window on a VM where an agent runs with
  passwordless sudo. Microsoft says of Remote - SSH: "A compromised remote could use the VS Code Remote connection to
  execute code on your local machine"
  ([its Security Note](https://marketplace.visualstudio.com/items?itemName=ms-vscode-remote.remote-ssh)). VS Code's
  server on the VM is in the same trust boundary as the window
  ([vscode-remote-release#6608](https://github.com/microsoft/vscode-remote-release/issues/6608)), the VM's root can
  replace it, and published research has a server open a terminal on the client and type into it, in default
  settings; no VS Code setting, profile or Workspace Trust prevents that. Zed says nothing either way of what its
  remote server can do to the client. So a window on a VM whose agent was talked into something - by a repository, a
  web page, a tool's output - can run commands here, as you, while it is open. Open a window only on a VM you would
  let do that, and close it when you are not working in it; `deploy_code: false` keeps `aw deploy` from opening one.
  Remote Control (claude.ai/code and the Claude apps, which `aw deploy` sets up by default) and plain `ssh <vm>` keep
  the VM at arm's length ([What a window on a VM trusts](docs/guides/vscode.md#what-a-window-on-a-vm-trusts)). This is
  the largest of these trade-offs, and no code of this project's can close it.
- **The API's certificate, and the VMs' network.** Every run checks the API's certificate against the anchor `aw init`
  settled before any credential was sent: this computer's trust store, or the host's CA or its node's certificate
  read over root SSH, or, where nothing on the host vouches for it, a fingerprint kept only on your yes or by
  `--certificate`
  ([Trusting the Proxmox certificate](docs/getting-started/proxmox-access.md#trusting-the-proxmox-certificate)).
  A fingerprint taken on a yes is trust on first use: what answered at the host's address then is what every run
  trusts. The VMs sit on the bridge you choose (`proxmox_bridge`), by default `vmbr0`, the bridge the host's own
  address is usually on, with no Proxmox firewall on their network device, so that network always has a device you
  cannot fully trust on it: root on any VM - an agent with passwordless sudo, or another fleet's VM on a shared host -
  can try to answer for the host's address before its certificate is kept, and for your other machines' at any time.
  A network of the VMs' own keeps them off the host's address and your other machines
  ([The VMs on a network of their own](docs/getting-started/proxmox-access.md#the-vms-on-a-network-of-their-own)).
- **The API token's reach.** The token, `agent-warehouse@pve!aw`, holds the role `AgentWarehouse` on the fleet's
  pool: it can set the SSH keys cloud-init installs on any VM in the pool, restart it into them, and delete it, and so
  can anyone who obtains the token from the vault. It can grant on the pool's VMs, to any user or token, a role no
  wider than its own. Under `proxmox_audit_scope: node`, the default, it also reads every VM of the node, so that
  `aw status` shows them; `pool` keeps its reads of single VMs within the pool. Under either scope, `Sys.Audit` on
  the node reads every guest's configuration, and any token reads every pool's comment and members. Guard the vault
  and its key as you would the pool's VMs
  ([What the token reaches beyond the fleet](docs/architecture/security-model.md#authentication)).
- **A shared Proxmox host.** Two fleets on one host each have a pool and a token of their own, and each fleet's runs
  change only VMs of its own pool whose record names them. What they still share: under `proxmox_audit_scope: node`
  each token reads the other fleet's VMs; `Sys.Audit` reads every guest's configuration; and the roles are one, so a
  privilege one person's `aw init` adds to `AgentWarehouse` is every holder's. The pool's mark is no permission:
  anyone with root on the host, or an administrator's token, can do anything to any pool, a fleet's included, and
  `aw init` at a terminal of a computer that reaches the host as root can take a pool over, making its token's secret
  again. Share a host only with people you would trust with your VMs
  ([Sharing the host](docs/getting-started/proxmox-access.md#sharing-the-host)).
- The VM's user gets passwordless sudo and docker group membership by default; both are toggles, and
  [What the VM trusts](docs/guides/what-the-vm-trusts.md) says what they mean.
- `vm_password`, when the vault holds it, is one password for the VM user on every VM, for the Proxmox console and
  for sudo with `common_user_passwordless_sudo: false`. SSH never takes it. Each VM holds its hash (in `/etc/shadow`
  and on its cloud-init drive), and a run becomes root with it whenever sudo asks, so root on one VM can make its sudo
  ask and read the password from the next run. With it, that VM's root has the password to every other VM's console
  and, on the tighter box, to every other VM's sudo. Make it one you use nowhere else; a password of each VM's own is
  not built.
- **The vault's key is a file beside the fleet.** In a checkout, `.aw/vault-key` sits at 0600 beside `.aw/fleet/`: a
  backup, a sync or anything that reads your files has both, and the vault's encryption then protects only what
  leaves the computer without the key. `vault_key_command` reads the key from your keychain or password manager
  instead, which takes it out of backups and of the reach of anything that only reads files
  ([Keeping the vault's key in your keychain](docs/getting-started/first-deploy.md#keeping-the-vaults-key-in-your-keychain));
  a process that can run commands as you can still ask the keychain for it. The one document `aw vault` opens holds
  the secrets in the clear while your editor has it, and on a disk that is not encrypted can outlive its deletion.
- **One GitHub login for every VM.** A token in the vault is every VM's, and a device-flow login leaves a token on its
  VM that does not expire, with gh's scopes (`repo`, `read:org`, `gist`): the agent on any VM can read and push to
  every repository that login reaches. GitHub keeps ten such tokens for one user, one application and one set of
  scopes and revokes the oldest at an eleventh, which may be your own computer's `gh` login: every road that starts
  gh's device flow on a VM - `aw deploy`, `aw login` and the Claude terminal `aw code` opens - counts the fleet's
  logins first and asks before an eleventh ([GitHub's ten sign-ins](docs/guides/github.md#githubs-ten-sign-ins)).
  [A narrower GitHub login](docs/guides/github.md#a-narrower-github-login) gathers the ways to bound it - a
  fine-grained token with chosen repositories and an expiry, no `workflow` scope (the default), no login on a VM that
  should push nothing; a token of each VM's own is not built.
- **A new VM's host key is taken at first use.** Its first connection takes the key into a scratch file of the run's
  own and files it under the VM's identity - `agent-warehouse-<its SMBIOS UUID>`, which Proxmox holds and makes anew
  for every VM - in `~/.ssh/agent-warehouse.known_hosts` and in the vault; every later connection, `aw`'s and the
  alias's, is `StrictHostKeyChecking yes` against that file alone, and a changed key is refused with both
  fingerprints. A VM cannot have this computer forget another host's key, a recycled address means nothing for a VM
  already known, and a VM that reports a sibling's address is refused there, since the sibling does not hold its key.
  A deleted VM's key stays, so a VM later given its identity is refused rather than trusted.
- The `vscode_server` role keeps `AllowTcpForwarding` on, which VS Code's Remote - SSH, Claude's sign-in in the
  browser and Zed's port forwards use, and OpenSSH defaults to anyway; the VM user can forward ports, as a user with
  passwordless sudo always could. SSH agent forwarding to the VM is off unless `claude_ssh_forward_agent` turns it
  on, because the VM user is root-equivalent and runs an AI agent.
- In VS Code, `aw code` opens a workspace file whose tasks start `claude` in a terminal, and a shell beside it, when
  the window opens (`editor_claude_terminal`, on by default). The file is written by this project beside the
  repositories, never in one, and what its tasks run is fixed
  ([In the editor](docs/architecture/security-model.md#in-the-editor)) - against a repository, not against the VM:
  the file is on the VM, where its root can rewrite it as it can replace VS Code Server (above). VS Code still runs
  it only in a window you have trusted and once you have allowed automatic tasks; the project reads that setting to
  explain what will happen, and never writes it, sets trust, or relaxes either check. Allowing automatic tasks is a
  VS Code-wide choice: it also lets a trusted repository's own `folderOpen` tasks run, as it would without this
  project.
- The same file's "Session notes" task writes a page about the VM next to it (`editor_session_notes`, on by default):
  its addresses, and the Claude, GitHub and Tailscale accounts signed in there, read from the VM as the window opens.
  It is the VM user's alone (0600, in a 0700 directory), never in a repository; no command the task runs prints a
  token, and what the VM reports is stripped of escape sequences and control characters before it is written. In
  Zed, `aw code` alone writes the page, and nothing rereads its sign-ins as the window opens.
- `aw code` copies this computer's Claude Code sessions of the last 30 days to the VM it opens
  (`claude_sessions_sync`, on by default): the transcripts of the repositories that VM has checked out, matched by
  git origin, the newest first, at most `claude_sessions_sync_max_size` (256M) a run. A transcript holds whatever its
  tools printed - command output, the contents of files, tokens - so every VM you open gets those of its
  repositories' sessions, in the VM user's `~/.claude` (0600 files, 0700 folders), never in a repository; `false`
  keeps them here from then on, and leaves what is on the VM already for you to delete, or for `aw destroy` to take
  with the VM. A VM chooses which of this computer's sessions it gets through the GitHub origins of its checkouts,
  and only those; a checkout's origin counts by its owner and name whatever its host, so a VM whose checkout names
  `github.com/team/internal` also gets the sessions of a checkout here of `team/internal` on another server, and a VM
  whose root is not yours can name every repository your GitHub token lists. `--session <id>` moves the VM's checkout
  of that session's repository to the commit it is pushed at, by fast-forward only, never over changes of the VM's
  own and never while a `claude` works in it.
- `aw code` refuses to write its files inside a checkout of the projects directory, for every editor, and every path
  it will write there that is a link, but looks nowhere else: not outside the projects directory, where
  `editor_files_dir` may point ([In the editor](docs/architecture/security-model.md#in-the-editor)). Keep
  `editor_files_dir` out of every repository.
- With `editor: zed`, `aw code` writes two files for Zed in its own directory on the VM - a **Claude (aw code)** task
  of fixed text with no tag, and the helper it runs - and no Zed setting, keymap, task or trust of yours; no task
  starts on its own, and you start that one, or `claude` in Zed's terminal, which is the VM's
  ([In the editor](docs/architecture/security-model.md#in-the-editor)). Zed lists a folder's tasks in Restricted Mode
  too, your repositories' own beside it, and trusting the projects directory's window trusts every checkout in it, so
  do not trust it for the Claude task alone. The project binds no key and publishes no tag, which any repository could
  put on a task of its own; the key `docs/guides/zed.md` shows is yours, with a tag of yours, and reaches every
  window. Zed's Agent Panel runs its Claude Agent on the VM as well, as the VM's user, with the VM's `~/.claude` and
  claude.ai login, at the version Zed's registry installs, not the one `aw deploy` keeps current. Zed's remote server,
  in the VM's `~/.zed_server`, and that agent, in `~/.local/share/zed/`, are the VM user's to replace, as VS Code
  Server's is ([What Zed decides](docs/guides/zed.md#what-zed-decides)).
- `aw destroy` saves the Claude Code sessions and auto memory that exist only on a VM before deleting it
  (`destroy_save_sessions`, on by default), into `destroy_sessions_dir`, or else a folder of this computer's own
  outside the fleet's folder: plaintext transcripts holding whatever their tools printed, in 0600 files and 0700
  folders readable by you alone, and, in a checkout, ignored by git and refused by the tracked-file guard. They stay
  until you delete them; `false` deletes them with the VM. What the VM sends is not trusted, since a VM's root can
  make up anything: only plain files and folders under the names Claude Code gives its own are written - never a link
  and never outside that folder. A save holds at most `destroy_sessions_max_size` (4G); a VM that sends more, or one
  that stops sending, fails the save and is kept. A saved transcript is still the VM's writing - treat what it says,
  and what resuming it here asks to run, as you would the VM itself.
- A new VM's first contact is trust on first use: whatever answers at the address its guest agent reports, when the
  VM is first reached, is trusted - and `aw deploy` then sends it your GitHub token and Anthropic API key. The
  sign-ins hand it more: `aw deploy` and `aw login` run `claude auth login` and `gh auth login` there and ask you to
  authorise what they print, so an impostor that prints a genuine sign-in page or device code of its own receives a
  claude.ai login, or a GitHub OAuth token with gh's scopes, and any `github_login_scopes` adds, that does not expire
  until revoked. Authorise only a page or code for a VM you have just created or know to be yours. On a network where
  you do not trust every device, put the VMs on a bridge that only trusted devices can reach (`proxmox_bridge`, set
  before the template is built, since every clone inherits the template's network device). A fixed address from
  `vm_ipconfig`, outside the DHCP pool, keeps the address from being leased to anything else, but only for a single
  VM: that one value applies to every VM a run provisions.
- **Tailscale reach.** A tailnet's default policy lets every device reach every other, tagged devices included, and
  these VMs run an AI agent with passwordless sudo. The
  [policy edit](docs/guides/tailscale.md#keeping-an-agent-vm-off-your-other-devices) narrows the default rule to the
  people's own devices, so a tagged VM can be reached but can open no connection, and adds a test the admin console
  runs on every save; a VM joined by the web login without a tag is your own device, and reaches what your devices
  reach. On the VM, sudo can always log the node out, use `tailscale serve` or `funnel` where the policy allows them,
  or read `/var/lib/tailscale/tailscaled.state`: only the tag and the policy bound what the node can reach. By default
  the VM keeps its own resolver (`tailscale_accept_dns: false`). Tailscale's log upload is on, as Tailscale ships it;
  `tailscale_upload_logs: false` turns it off.
- **What a destroyed VM tells this computer.** `aw destroy` releases a VM before deleting it, from what the VM
  reports - and the VM runs an agent with sudo. The Tailscale node ID the device is deleted by is the VM's to report,
  and the API credential can delete any device in the tailnet, so the device is looked up first and deleted only when
  its name is the VM's; anything else is said, not deleted. The address the release connects to is the VM's own
  report too, but the host key it is held to is the one kept under the VM's identity: a VM that reports another
  machine's address fails the connection there, and nothing is sent to it.
- **The Claude sign-in's forward.** While Claude's browser sign-in waits, one port on this computer's loopback, on both
  its addresses, reaches claude's callback on the VM's own `127.0.0.1`, so any process on this computer can reach that
  callback for those minutes - as any process on the VM always can. The port is the VM's to choose: it must be between
  1024 and 65535, and the forward fails rather than share a port already in use here on either address. On macOS,
  though, the forward can bind the port beside a program of yours that listens on every address, and then takes that
  program's loopback connections at that port to the VM for those minutes. The redirect, a cross-site top-level
  request from Claude's site to `localhost`, carries the browser's `localhost` cookies that are not `SameSite=Strict`
  and whose `Path` matches `/callback`, whichever local web app set them, to whatever listens on the VM's port; the
  project cannot strip them, because Claude Code fixes the `localhost` redirect. The page opens here only when it is
  Claude's own sign-in page.
- **A pending web login.** While Tailscale's web login waits for an approval, its page is readable by every local
  user on the VM (`tailscale status --json`), and whoever approves it first decides which tailnet the VM joins. Each
  report names the tailnet joined, so one that is not yours shows; the key path has no page at all. The page is
  opened on this computer only when it is Tailscale's own sign-in page. An impostor's page, approved, joins the
  impostor to your tailnet.

If you can show one of these is exploitable beyond the documented trade-off, please report it.

## The add-on: a control VM

A control VM ([A control VM](docs/guides/control-vm.md)) runs the engine as services on a VM of the fleet's own, and
it is in scope too: `lib/claude_vm/control/`, the release `aw control` installs on it, and the page it serves. Five
programs under five accounts, and root's updater, keep apart what one account holds without it
([What runs on the control VM](docs/guides/control-vm.md#what-runs-on-the-control-vm)), and these hold on it, each a
rule of [CLAUDE.md](CLAUDE.md) with its test; a finding that breaks one is in scope:

- the service keeps no secret but the key that signs its notifications, is handed no value by the key holder and runs
  no step of a job;
- a job gets only what its kind allows, on a grant it redeems itself from its own unit;
- an approval is verified by one check, on the passkey's assertion as it arrived and the approval as it was stored, or,
  where you turned on `approvals_cli typed:<device>`, by that computer's terminal (below);
- a job changes only the machines it names, each under a lock of its own;
- no job waits on a person, but the one below that still does;
- the status read job changes nothing and holds its two credentials only for its run;
- no administrator's credential reaches the control VM.

Its trade-offs, which reports that only restate are not treated as vulnerabilities:

- **The approvals' check runs in the process that serves the page.** A bug in the page's handling of a request runs
  beside the check. The check takes from the page only the assertion as the browser signed it and the names a person
  typed, and works out the rest from the approval it stored; the page answers only enrolled devices, over the tailnet.
- **A revoked device's SSH login ends at a rewrite, not a look-up.** A revoke closes the device's connections and
  sessions at once, but `sshd` reads the device's key from a file the control VM writes again; where that write fails,
  the key's line stays until the next write succeeds, and the revoke says so.
- **Under `approvals_cli typed:<device>`, one computer's terminal is the approval.** You turn it on for one computer;
  its own listed requests through its terminal are then admitted with no passkey: a destroy of the VMs typed there, a
  fleet-wide change, a start, the repositories or a push given under the GitHub App, the control VM's update or reboot,
  a setting, a secret replaced.
  Adding or revoking a device, an enrolment and the setting itself still take a passkey, and a request from the page,
  another device or an agent is never admitted this way.
- **The service holds one key**, the one that signs its notifications to the devices that turned them on, a credential
  of its unit that systemd hands it, made once by the install and sealed to the control VM's own host key.
- **The service reaches the internet to send a notification.** It sends each push itself, over HTTPS, to the push
  service the device's browser named, held to Apple's, Google's, Mozilla's and Microsoft's push hosts on port 443,
  following no redirect and reading only the answer's status. The control VM's firewall filters what comes in, not what
  goes out, so a bug in the service could reach other hosts too; a separate sender with network access of its own was
  weighed and not built, for one program less on the control VM.
- **A step back to the release before loses what was written since a store's migration.** Two releases are kept, the
  one that runs and the one before; going back across a change of the service's store format puts back the copy made
  before the migration, so every row written since, the audit trail's included, is gone, and the signers file is not
  stepped back.
- **The ways back go through the Proxmox administrator.** A phone and this computer each hold a passkey; with both
  lost, or the passphrase forgotten, the way back is the administrator's console on the control VM, or new
  secrets for the whole fleet ([Locked out](docs/guides/control-vm.md#locked-out-and-the-ways-back)).
- **Not built yet:**
  - one job still waits on a person, holding its lock: GitHub's first sign-in, up to about 15 minutes at GitHub's
    page; it is to be split into a job that starts it and one that completes it, as the GitHub App's setup is;
  - `aw control --retire`, and a control VM made again from its export;
  - one lock for a Claude sign-in and a deploy of the same VM;
  - a deploy job is granted every secret of the fleet's store, the VMs' `sudo` password among them, not only its own
    machine's;
  - your own SSH key stays on every VM after the hand-over to a control VM, until you take it off;
  - a lost computer's key taken off the machines by a job; until then it is done by hand on each machine.

## Secrets committed by mistake

CI runs gitleaks over the working tree and over every commit a push or pull request brings in, so a token committed
and then deleted in a later commit still fails the run
([docs/architecture/security-model.md](docs/architecture/security-model.md#secret-scanning) lists what it cannot
see). A failing scan means the secret has already been pushed to a public repository, and rewritten commits stay
reachable by SHA, from pull requests and in forks. Revoke or rotate the credential first, as GitHub's guide to
[removing sensitive data][sensitive] advises; rewriting history comes second.

[sensitive]: https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository
