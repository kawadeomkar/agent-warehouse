# 16.6 `ssh/` — the runner over OpenSSH

`lib/claude_vm/ssh/` is where the runner over OpenSSH goes. It runs `ssh` as a child under hard limits, takes a
machine's host key at first use and files it under the machine's identity, keeps one shared control directory, and holds
the `ssh` children a run holds. It imports `schema/`, `runs/` for the one way a child is started, `fleet/` for the modes
of a file it makes, and `secret.py`; of `lib/claude_vm/`'s own modules what `REUSED` names (`checks`, `route`, `store`
and `text`); nothing of `engine/`, `cli/` or `control/`, and no pydantic.

**A target: `runner.py`'s `Target`.** A frozen record of everything a connection is made from, each value held before
any child starts: the machine's identity (`checks.HOST_KEY_ALIAS_RE`, `agent-warehouse-<its SMBIOS UUID>`; or, for a
machine listed in `machines.yml`, `LISTED_IDENTITY`, `agent-warehouse-machine-<its name in lower case>`, a shape no IPv4
address, pattern character of a known-hosts line or comma can take, which `hostkeys.py` files a key under too:
`is_identity`); the one IPv4 address it is reached at, the one value a machine supplies, held with
`ipaddress.IPv4Address` and never `0.0.0.0`, loopback, multicast, the reserved range or broadcast (a listed machine's is
the owner's, as `machines.yml` gives it, by `listed_address`: one IPv4 address, loopback kept for a tunnel, or one host
name, `schema/patterns.py`'s `machine_address`, never a spelling `ssh` reads as an address, so that the person's own
`~/.ssh/config` applies to it as to their own `ssh`; its key is checked under `HostKeyAlias` all the same); the account and the port; the known-hosts file its key is checked
against, the product's own `~/.ssh/agent-warehouse.known_hosts` (`KNOWN_HOSTS`), one file for every fleet beside the
person's own, which the editor's alias names too, or a scratch file; the one shared control directory, of plain
characters, where a machine whose socket's path would pass 86 bytes (a long home: 103, the most macOS binds a socket's
path to, less the 17 `ssh` adds while it binds one) takes no shared connection (`shared`: each of its connections logs
in alone, `ControlPath=none`), as does every connection of a `Target` marked `alone`, never riding a master that
lives, which is how `control --retire` proves this computer's own login ([§16.12](12-handover.md)); an identity file or
none (this computer's `claude_ssh_identity_file`, which `Route.targets` gives each machine's `Target`, so that a person
with no agent logs in with the key file it names, where none named leaves `ssh` to offer what the agent and the default
files hold); the hop through the Proxmox host or none (`Hop`, the route settles
it: route.py's `ProxyCommand` to the machine's own address, and its connection's name); the person's own options for the
machine (the setting `vm_ssh_options`); whether this is a first use; the `ssh` program; and the route's mark
(`routed_as`, one of `ROUTED_AS`: `direct`, `hop` or `own`), which `connections.target_for` alone gives and
`dataclasses.replace` carries, with what the route decided it from (`routed_from`, made by `decided_from`: the address,
account, port, `ssh` program, options and hop, `ROUTED_FROM`). `machine()` makes one, unmarked, and the runner makes no
command line of a machine's `Target` unmarked (`options`, which every line goes through, layer 1's inventory among
them), nor of one marked `hop` without a hop, refused already as it is made, so a `replace` that takes the hop off
fails there, nor of one whose fields of `ROUTED_FROM` are no longer those it was marked with: refused as it is made
where a `replace` changed one, and at every line where anything else did. The known-hosts file, a first use, the
identity file and the control directory decide no road and go with the mark. The Proxmox host is
its second form, `proxmox_host()`, for root SSH and as the hop: no identity, no mark, its account, port and address
from the host's file, its key from this computer's, and its settings held by `route.hop_settings`, the rules the
hop is made by, whose socket's name it shares: a connection to it rides the hop's master where one lives. From a
home so long that the hop's socket would pass `route.SOCKET_MOST` it is still made, and each connection to it logs in
alone (`shared` false, `ControlPath=none`), as a machine's does: a run opens the hop's master by `ensure_hop` alone,
only where the settled route goes through the host, and from such a home that route is refused (`LONG_HOP`), so no master
could have been there to ride. A `Target` with no identity that carries what only a machine's takes - a known-hosts file
of the product's, a hop, the person's options, a first use or a route's mark - is refused as it is made and again at
every line, so a machine's made the host's in place, its identity taken off a copy, reaches nothing. Every line of the
runner's carries `ControlMaster=no`, the host's among them.

- **A person's own options.** `vm_ssh_options` is a mapping of `ssh`'s option names to values, given as `-o Name=value`
  after the product's options: `ssh` keeps the first value it is given, so a person's option changes whatever the
  product leaves, a `ProxyJump` or a `ProxyCommand` among them, and never a value it pins. What the product writes
  itself is refused by name (`REFUSED_OPTIONS`) - `HostKeyAlias`, `UserKnownHostsFile`, `CheckHostIP`, `UpdateHostKeys`,
  `BatchMode`, `ControlPath`, `ControlMaster`, `ForwardAgent` (`claude_ssh_forward_agent`'s), `IdentityFile`
  (`claude_ssh_identity_file`'s), and `HostName`, `User` and `Port`, where and as whom it connects - and
  `StrictHostKeyChecking` may be given only as `yes`; with them `IdentityFile2`, `ssh`'s old name for
  `IdentityFile`, and what would hand the strict check a key the product's file does not hold, `GlobalKnownHostsFile`
  and `KnownHostsCommand` (a program run here for each connection, whose keys the check takes). So is what would undo
  what every connection holds (`UNDOING_OPTIONS`): `StdinNull`, which would leave a secret never arrived while the call
  reads `Done`; `ForkAfterAuthentication`, which takes `ssh` out of its group and the run's reach; `SessionType` and
  `RemoteCommand`, another command or none; `ForwardX11`, `ForwardX11Trusted` and `ForwardX11Timeout`;
  `PermitLocalCommand` and `LocalCommand`, a program run here for each connection; and `PKCS11Provider`, with
  `SmartcardDevice`, its other name, and `SecurityKeyProvider`, a library loaded here. Each is refused by the name it
  was given. Any other option a refusal names is said by its place (`the second option`, `_said`), never as typed: a
  word typed there may be a secret pasted in the wrong place; and a value that is not text, a number or a yes the
  `{name: value}` form made one, is refused saying to quote it. They are the person's own setting, which a `Host *` of
  their own `~/.ssh/config` could still set; what is refused is the setting the product reads. Of them, a machine's line
  pins `GlobalKnownHostsFile=/dev/null` after its own known-hosts file, so no global file a `Host *` of the person's or
  the computer's `/etc/ssh/ssh_config` names, nor `ssh`'s own default ones, hands its strict check a key; the Proxmox
  host's line keeps them, its key the person's own files'. A `KnownHostsCommand` a configuration file names stays the
  person's own: `KnownHostsCommand=none` needs OpenSSH 8.5. A machine given a jump of its own takes no hop.
- **A first use.** A machine's first connection - one the run created, one being adopted, or the first a changing verb
  makes from a computer that has filed no key for it - takes the key with `StrictHostKeyChecking=accept-new` into a
  fresh scratch file of its own, under the machine's identity as `HostKeyAlias` and never by its address, and never into
  the product's file or the person's own; the caller files the key it took, and every later connection checks the
  product's file with `yes`. A first use is a connection of its own (`ControlPath=none`): a master of the identity and
  the address that still lives would carry it, and `ssh` would write no key. The Proxmox host's key is taken at first
  use into the person's own `known_hosts`, as Ansible's `ssh_args` take it.

**A host key: `hostkeys.py`.** A machine's key is filed under its identity in the product's own known-hosts file, and no
function there takes an address. `parse` holds one line of a public key: its type one of `checks.KNOWN_KEY_TYPES`, its
body the base64 (`checks.KNOWN_KEY_RE`) of a key of that very type, its comment left off; an option or a name before
the type, a second line and a control character are refused, and nothing of the line is said back. `line` is the
known-hosts line under the identity. `kept` reads the product's file as `ssh` reads it - a name, names and patterns
split by commas with `*`, `?` and `!`, or a name `ssh` hashed under `HashKnownHosts` - and returns the keys filed under
the identity, passing over a comment, a marker's line and a key of a type it does not file. `file` adds the line under
the file's short lock (`runs/locks.py`'s `short`, 16.8), a lock file of its own in the fleet's `locks/`, never one
beside the file, reading the file only once it holds it, so that two writers at once lose neither line: only where no key of the key's type is filed for the identity
(the three ECDSA curves count as one), and where another is, it raises `Changed`, which names both fingerprints and the
line the new key goes on in place of the old, the file left byte for byte. It never replaces or removes a line, so a
deleted VM's key stays under an identity no VM made later has. A listed machine keeps its name, and so its identity,
when it is installed again: `replace`, for a listed machine's identity alone, puts the key it answers with in place of
the old, under the same lock and by a rename, only where the file still files under it the keys a person was shown
beside the new one and said yes to (16.4's `_rekeyed`), and refuses a line that files them under more names. For a
first use, `fresh` makes an empty
scratch file, 0600, in the run's own directory, named for the identity, which is the file a first use's `Target`
names; `taken` reads back the one line `ssh` wrote there - three words, under the identity by name or hashed - and
refuses a file with no line, two, or one under another name, an address among them, with nothing filed. The caller
shows the key where it asks a person (an adopted machine's question) and files it with `file`, by name, never by the
hash `ssh` wrote. Neither ever opens the person's own `known_hosts`: `keys_in` finds the keys a text its caller read
files under a name, lowercased as `ssh` looks a host up, the one function here that takes what may be an address, for
the comparison a listed machine's question shows beside its fingerprint (16.4's `_own`).

**A key kept with the fleet: `engine/fleet_keys.py`.** The fleet's vault holds each machine's key under its identity
too (16.9), so that a second computer of the fleet's, one its folder and its vault's key were copied to, reaches a VM
the first one made, or a listed machine one filed on a person's `y`, and checks it strictly from its first connection,
asked nothing. A provision (`create.py`'s `_key`), and a deploy's `y` to a listed machine's fingerprint (`deploy.py`'s
`_filed`, from the vault's format 3), puts the one key
this computer files for the machine in the vault, where it holds none under that identity (`keep`), once a connection
took or checked it: the run's own first use, its master, or, where the machine takes no shared connection, one login. A
key the vault does not take, or another one there, is said and fails nothing. The product's aliases take no key
(`StrictHostKeyChecking yes`, 16.4), so that none a person's own `ssh` met at first use is there to be kept. A run that
reaches machines (`fleet.requested`, where it asks their addresses, `deploy --check` among them) first files here the
vault's key of each machine this computer has none for (`taken`); a vault or a known-hosts file that cannot be read is
said and ends no run, since no first use takes the key of a machine whose record is `keyed`. Neither takes an address,
and neither replaces a VM's key, in the file or in the vault; a deleted VM's key stays in both. A machine that answers
with another key is refused by `ssh`, as any changed key is. No verb replaces a VM's copy in the vault: where a VM's key
was changed knowingly, the new one takes the old one's place by hand, on that identity's line of each computer's
known-hosts file, since a line only taken out would be filed again from the vault. A listed machine's is replaced in
both on a person's `y` at a terminal to the question that shows the old key and the new (`replace`, through
`sealed.replace_host_keys`, only where the vault holds the old key or none), so a second computer then takes the new
one, asked nothing; a line taken out by hand is filed again from the vault, so no text offers that way.
`tests/unit/test_aw_fleet_keys.py` holds it, with two fleet folders against one fake.

**The command line.** `argv(target, command)` is `ssh`, then the product's options, then the hop's, then the person's,
then `-l <account> -p <port> -- <address>` and the command joined with `shlex.join`; every value is one word and none
passes a shell. `shown_argv(target)` is the same line with `-G` and no command, which dials nothing, and `shown` runs it
as `run` runs a command: what this computer's ssh would use for the machine, which `keys.py` reads its agent and
identity files from ([§16.10](10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)). No `-F`: the person's own `~/.ssh/config` is read, where a key, an agent or a
jump of theirs is named. The product's options, in order: `checks.vm_ssh_args` as it stands (the known-hosts file,
`CheckHostIP=no`, `UpdateHostKeys=no`, `HostKeyAlias` the identity, `ForwardAgent=no`; for the Proxmox host
`UpdateHostKeys=no` and `ForwardAgent=no` alone), `ControlPath=<the shared directory>/<checks.vm_control_name>-%r-%p`
(`none` for a first use), `ControlMaster=no`, `BatchMode=yes`, `ForwardX11=no` and `PermitLocalCommand=no` (pinned,
where a person's `ForwardX11 yes`, or Ubuntu's own `ForwardX11Trusted yes`, would hand the machine this computer's
display), `StrictHostKeyChecking=yes` (or `accept-new` for the two forms above), `ConnectTimeout=10`,
`ServerAliveInterval=15`, `ServerAliveCountMax=3`, `PreferredAuthentications=publickey`, `ClearAllForwardings=yes`,
`RequestTTY=no`, `LogLevel=ERROR`, and the identity file where there is one. `BatchMode=yes` on every `ssh` the engine
starts means a key that wants a passphrase fails in one sentence and never waits at a terminal it cannot reach. Every
connection authenticates by public key alone, the Proxmox host's too: Ansible's connection also offers GSSAPI and
host-based authentication, and those are added only if someone asks. `ControlMaster=no` means a child rides a master the
engine opened in the shared directory (`connections.py`'s `ensure`), or connects alone where none lives, and is never a
master itself. The hop's own `ssh` keeps `LogLevel=INFO`, which route.py pins because it reads `ssh`'s words, and the
new engine's pins `ForwardX11=no`, `PermitLocalCommand=no` and `ClearAllForwardings=yes` first on every line it is run
with, the `ProxyCommand` a machine is given among them (`route.hop_settings`' `pinned`, which status's engine does not
pass): a master the hop's open makes, or a `ProxyCommand`'s `ssh` that finds none live and becomes one, would otherwise
run a person's `LocalCommand` here, and `-W` clears forwards only where a person's configuration says nothing of it, so
their `ClearAllForwardings no` would have the `ProxyCommand` and the forward check open each `LocalForward`,
`RemoteForward`, `DynamicForward` and `Tunnel` they give the host. `ansible_vars(target)` gives layer 1's Ansible child
the address, the port, the account, the program and `ansible_ssh_common_args` holding exactly the same options in the
same order, so that its `ssh`, `sftp` and `scp` ride the same master and a jump of the person's reaches the file
transfers too.

**A bounded call.** `run(job, target, command, stdin, limits, env, started)` is a coroutine. The child is started
through `children.start` as an `ssh` child of the job's run, in a process group of its own, with `env` and the job's
marker, entered in the run's registry; `started` is handed asyncio's process object, never a bare pid. Its standard
input is written, drained and closed: bytes, text, a `Secret` or a list of them, a `Secret` revealed in `_bytes` alone,
so a password or a code is never in a word, a variable or a file: the VM user's sudo password among them, which a
root step where sudo asks sends ahead of its own input on a held child's, sudo's alone ([§16.10](10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)). Its standard output is read a line at a time under
`Limits`: a bound for one line, one for the whole, a deadline, and a time to say anything at all, and, where the caller
sets one (`lines`, none by default), a bound on its lines; its standard error is kept to a fixed size, its first
`said` bytes, and read to its end so the child never blocks on it, a line at a time as it comes (`_Said`); where it
outlives the child, held open by a process the `ssh`'s `ProxyCommand` left on this computer (a helper of a person's
own jump, or a `ControlPersist` master that an `ssh -v` in it forked into a session of its own; the hop's, at `INFO`,
holds none, by OpenSSH 9.6p1 on a lane; what the command leaves on the machine keeps the `ssh` itself running instead),
its reading ends `SAID_GRACE` (1 s) after the child, and `said` is what was kept by then, a part line with it. On a breach the child's group is killed, its `ProxyCommand` with it. The result is
`Done(status, lines, said)`, or `Cut` (a line past its bound, more than the whole, more lines than its bound, a line
with no end), `Silent`, `TimedOut` or `Unreachable(said, lines)` (status 255; `Lost`, below), each line and `said` made
plain (`text.plain_text`). The default limits are `status/reach.py`'s, held equal by the test: a line of 16
MiB, 45 s, 20 s to say anything, 64 KiB of standard error, and four of the longest lines in all. A call cancelled by its
run ends its child's group too, where the cancel comes while asyncio still connects the `ssh`'s pipes as anywhere
else: `children.start` ends that group itself, with the second signal below, before the cancel comes out
([§16.8](8-runs.md#168-runs--a-runs-record-and-text-log-the-locks-a-detached-run)).

- **A group is signalled again at its `ssh`'s end.** On macOS a child forked while its group's signal goes out may miss
  it (Linux's `fork` checks for such a signal on its way to the parent and starts over), so a call cancelled while `ssh`
  forks its `ProxyCommand` could leave that child running, as the test's stand-in seemed to leave its own now and then
  on CI's macOS runner. Wherever the runner ends an `ssh` - a breach, a cancel, a held child's deadline, its cut or its
  `end()` - and a signal ended it, it sends its group `SIGKILL` once more, once for each `ssh` (a held child's ends
  share one wait, `Held._ending`): by the `ssh`'s exit every child it forked is in the group. An `ssh` that ended by
  itself, or one reaped earlier than the runner waits, is not signalled again; the cases named `..._signal_missed_...`
  in `test_aw_ssh_runner.py` hold each end. The second signal never goes to an id that may be another group's. Where the
  runner has just sent `SIGKILL`, it goes before the reap: the runner looks for the `ssh`'s exit before asyncio reaps it
  (`_caught`: `os.waitid` with `WNOHANG | WNOWAIT`, every millisecond for `UNREAPED_GRACE`, 0.2 s) and signals the group
  then, since an exited `ssh` not yet reaped keeps its pid, and so the group's id, from any new process. It holds the
  loop meanwhile, since asyncio reaps in a callback of the loop's that an `await` would let run first. It looks only
  where asyncio reaps on the loop's own thread, as its pidfd watcher does (Linux) and its threaded one from 3.14.7
  (macOS: it waits with `WNOWAIT` and hands the loop the reap, or `StopTakingWatcher` does in its place,
  [§16.8](8-runs.md#168-runs--a-runs-record-and-text-log-the-locks-a-detached-run)): there the look and the signal run
  in one step of the loop, the only reaper, so there is no gap between them in which the `ssh` could be reaped. The
  threaded watcher before 3.14.7 (macOS, 3.13 and 3.14.0 to 3.14.6) reaps with a blocking `waitpid` on a thread of its
  own once that thread is scheduled after the exit, so a look there could find the `ssh` either way, and where it found
  it exited the thread could reap between the look and the signal: there `_caught` does not look
  (`children.reaps_in_a_thread`, beside `HOLDS_THE_LOOP_AT_A_STOP` on the same releases), and the second signal always
  goes after the reap, under the two checks below. Elsewhere
  (`end()`'s `SIGTERM`, which an `ssh` need not end on at once, an `ssh` not seen to exit within the grace or reaped
  first, a Python with no `os.waitid`) it goes after the reap, and only where no process has its pid (`os.kill(pid, 0)`)
  and the group still has a member (`os.killpg(pid, 0)`), a child of the call's that keeps the id from any new process.
  What is left there: the group empties between the check and the signal and a new group takes the id in those
  microseconds, or a new group took the id after the reap and its leader has already died. The first signal looks too
  (`_kill`): Python 3.13 sets the return code a turn of the loop after the reap, later on macOS, so the group is
  signalled only while the return code is unset and `os.waitid`'s look does not find the `ssh` reaped. On Linux, where
  the loop reaps, that is exact; on macOS before 3.14.7 the watcher's thread may reap between the look and the signal,
  in microseconds. A process left for good with its group's leader gone, as CI's macOS runner showed under 3.13, is
  none of these: it was a cancel asyncio took while it connected the `ssh`'s pipes, killing the `ssh` alone before the
  runner held it, which `children.start` now ends with its group
  ([§16.8](8-runs.md#168-runs--a-runs-record-and-text-log-the-locks-a-detached-run)).
- **255 is `ssh`'s or the command's own, and cannot tell which.** `ssh` exits 255 where it could not reach the machine
  or lost it, and also where the command on the machine exited 255 or was ended by a signal, which `ssh` has no status
  to pass on for. `Unreachable` keeps the lines the command printed, and no more: a command that ran and printed nothing
  reads as a machine never reached, and one that printed may go on on the machine after a connection lost (a cut
  network, keepalives unanswered). So `Unreachable` never says that a command did not run, and a caller whose command
  changes something - above all one that must run once, as Tailscale's key goes once - never tries a machine again on
  `Unreachable` alone: it reads the machine's state again first (`tailscale status --json`, for the key), and decides
  from that. A line of the runner's own printed before every command would tell a command that started from a login
  that failed, but not the other way: a connection lost after the line was printed and before it arrived reads as one
  never made, so a second try would be no safer, while every command line would grow a word of the login shell's and
  `Silent` would bound the login alone; so there is none.
- **A 255 with nothing said once the command printed is `Lost`, which says the connection was lost.** Experiment 61's
  night leg: a step whose far side kept printing lost its connection across each sleep of ten minutes or more, and
  `ssh`, at `LogLevel=ERROR`, exited 255 and said nothing, so a run's one sentence could not say why. Where the command
  printed (`_Output.spoke`) and `ssh` said nothing, the result is `Lost`, an `Unreachable` whose `said` is `LOST`: the
  connection ended once the command had begun, lost as across a sleep or a change of network or the command ended
  there, it may have run or be running still, and `aw logs <id>` (the run's own, by the printer) has what the run
  kept, where it keeps a log. Every caller that says an `Unreachable`'s words says it, a detached run's record and log
  alike, and layer 2's steps say it whole (`runner.unreached`). A 255 before the command printed, with `ssh` silent,
  may be a machine never reached or a connection lost before a command that prints only at its end said anything:
  layer 2's steps say both (`UNSAID`), and `ssh`'s own words, where it said any, keep what they said. Being an
  `Unreachable`, a `Lost` never tells a caller the command did not run (the tests hold its class).
- **A login the machine answered and that no wait changes fails at once, a refused key at a first boot after a grace;
  a machine that does not answer is waited for.** `ssh` says `Permission denied (<ways>)` only once the machine's
  `sshd` has answered, its host key checked, and let no key in: no agent, an agent whose socket is gone, a key locked
  with no agent to ask, or one the account does not list; and `Too many authentication failures` where an agent's
  other keys met its limit. No wait changes these. `runner.key_refused(said)` reads them. A key the machine accepted
  waits on the person's agent for its signature, a touch or a confirmation, and `ssh` says nothing of that wait at
  `ERROR` or `VERBOSE`. So every login of the engine's own (a master's open, create's first use and the hop's open)
  runs at `route.SIGNS` (`DEBUG1`). There, its last line while it waits is the key accepted or the agent asked
  (`route.signing`), and one ended at its limit there says `route.UNSIGNED`'s words; one denied after a signing that
  failed, as where the agent refuses, says `route.DECLINED`'s. `route.unsigned` reads both. Any other failure says
  `ssh`'s own words after its last debug line, the machine's banner left out (`route.login_words`).
  `runner.ended_at_once(name, address, why)` is the sentence for either: `NOT_SIGNED`'s for no signature, which names
  the person's side, never the machine, and `KEY_NOT_TAKEN`'s for a
  refused key; `aw login` says the same. Given the known-hosts file and the identity a login was checked under, it
  reads a third: `ssh`'s warning that the machine's host key changed (`runner.key_changed`), which no wait changes
  either, said in `Changed`'s sentence (`hostkeys.met`, which reads the key offered from `ssh`'s words and the filed
  ones of the offered key's family from the file, through `hostkeys.changed`, `Changed`'s own words), never `ssh`'s
  advice of `ssh-keygen -R`; configure's reach gives both and ends at it at once (card G49, from X42). No signature ends configure's
  reach and create's first use at once. For a
  refused key, two waits for a machine's `sshd`
  (configure's reach, and destroy's before its save), which meet a machine whose keys are on its disk already, end at
  the first one with `runner.KEY_NOT_TAKEN`'s sentence, which says what to do: the key added to the person's
  `ssh-agent`, or `claude_ssh_identity_file` set to its file. Create's first use (step 8) meets a first boot, where a
  base whose `sshd` answers before cloud-init has written the account's keys refuses a key it takes seconds later: it
  tries again for `GRACE` (60 s) from the first refusal, then says the same sentence. A refused connection and a
  time-out before the `sshd` answered are a machine still booting, and are waited for as before. Through the hop,
  configure's reach and create's first use read the machine's own refusal as they do directly: configure's at the
  first, create's after its grace. These words say how long destroy's reach waits, never whether the VM is kept: that
  is whether its `sshd` spoke (`route.spoke`, a login's `Master.spoke`: `Remote protocol version`, or a line it sends
  before that as it takes no login), as [§16.4](4-engine.md#164-engine--the-workflows-one-module-a-verb) has it. Every
  login has a bound, so that one waiting on the agent for a touch or a confirmation nobody gives ends with a sentence.
  Each runner call's is its `Limits`. One touch has one limit, `runner.OPEN` (45 s): a master's open, create's first
  use (`connections.take`) and the hop's open (`route.LIMITS["open"]` given as `OPEN`). A login of layer 1's child has
  the same `OPEN`, apart from a task's silence, which `layer1.QUIET` bounds
  ([§16.10](10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)).
- **Which agent a run uses.** A run's logins ask the agent its environment's `SSH_AUTH_SOCK` names, or the one the
  person's `IdentityAgent` names. A detached run is started with the environment of the session that started it
  ([§16.8](8-runs.md#168-runs--a-runs-record-and-text-log-the-locks-a-detached-run)), so it asks that session's agent,
  and needs it only until each master is open. A machine that takes no shared connection logs in on every connection,
  and needs the agent all through.
- **The local `ssh` is ended, never the command on the machine; its own limit ends it there.** A breach, a cancel and a
  held child's `end()` end the `ssh` here: with no terminal on the session, `sshd` sends the command no signal, so one
  that neither reads its input nor writes goes on after `TimedOut`, `Cut`, `Silent` and `end()`, and after every end of
  its run, the run's `kill -9` included, under the shared master's session or, once its connection has gone, under init
  (experiment 37). So `run` bounds each command at its far end by its own limit, `timeout <seconds>` around it, and
  `hold` by its deadline where it has one (`runner.bounded`), as a forward's far end is by its deadline; the
  seconds are rounded up, so the local end, which started first, is ended first and is what the caller sees. A remote
  terminal (`-tt`), which would end the far end with its client, is not the way: `RequestTTY=no` was chosen against it.
  A step a stopped run leaves may so finish on the machine within its limit, and the run's stopping line says so
  ([§16.8](8-runs.md#168-runs--a-runs-record-and-text-log-the-locks-a-detached-run)). A caller whose command changes
  something still reads the machine's state again before it tries the machine again.

**A held child.** The sign-ins hold their own `ssh` children, and so do a helper call and a layer-2 step run as root
where `sudo` is handed a password, and a save's `tar` ([§16.10](10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)). `hold(job, target, command, env, started, deadline, limits)` starts the same command line the same
way and returns a `Held`: `send(line)` writes one line to the child's open standard input, a `Secret` revealed only
there; `write(data)` writes bytes as they are, never a `Secret` or text, what follows a line once the child has
answered it; `feed(given)` writes a command's own input as `run` takes one, bytes, text or a `Secret`, revealed only
there, which follows sudo's password once the command runs; `lines()` yields what the child prints while it runs, a line at a time
under the same bounds; `errors()` yields what it says on its standard error, a line at a time, plain, from the
child's start, those not yet read first: the lines of the bytes `said` keeps, the line that reaches that bound cut
there, and the end's `said` is their join, stripped, read or not; it runs to the stream's end, which `result()` ends
`SAID_GRACE` after the child, so it is read beside `result()`, not before it: Claude Code asks its second question
there, and gh prints its device code there; `read(size)` gives at most that many bytes of an output that is no lines, a tar stream, as
they come, its caller's bounds holding it, and is never mixed with `lines()`; `close()` closes its standard input; `end()` ends its group, `SIGTERM` and then `SIGKILL`;
`result()` reads what is left and says how it ended. Its deadline is the caller's; the run's end ends every held child
through the registry of `children.py`. `forward(job, target, specs, env, started, deadline=)` is a held `ssh` with
each `-L` the caller gives, `ExitOnForwardFailure=yes`, `ClearAllForwardings=no` and `AddressFamily=any` (each loopback
family bound, as 2.x's forward did whatever a person's settings say), made as a connection of its own
(`ControlPath=none`), since a forward asked of a shared master would outlive the run on it. Its deadline is required,
and its far end is the command `timeout <deadline> cat`, the deadline rounded up, in place of `-N`; its standard input
is a pipe the run holds open and never writes: the `Forwarded` it returns keeps that pipe from its process
(`process.stdin` is `None`), refuses every writer at the one place each takes the stream from (`_stdin`), and lets
`close()` end it. Its line pins `SessionType=default` and `StdinNull=no` ahead of the person's options and
configuration, since `ssh` takes the first value it is given: a `SessionType none` of a person's `~/.ssh/config` would
make it `-N` again, which a closed pipe does not end, and a `StdinNull yes` would end it at once. Both need OpenSSH 8.7,
which is why a connection that is no forward refuses them (`UNDOING_OPTIONS`) rather than pins them. The
forward so ends on both sides the moment its run ends, however it ends (experiment 26): the local end is ended at its
deadline, by its caller or at the run's end, and the far end's `cat` reads the end of its input once the channel or the
pipe closes; where the run was killed outright (SIGKILL, an OOM kill), which ends nothing it holds,
the kernel closes the pipe, `ssh` passes its end on to `cat`, and the forward ends by itself and lets this computer's
port go: `ssh` ends once its command has and no forwarded connection is open, so a browser's kept connection to the
callback holds it until it closes. `-N` would leave a killed run's forward listening here for good, and a far end's
`sleep` would be left on the machine after every end until its deadline; `timeout` still ends the far end at its
deadline where a connection outlives its run. Nothing is recorded on the machine.

**The one control directory and the route: `connections.py`.** Every shared connection, a machine's master and the
hop's, lives in one control directory that every run on the computer shares, `~/.ansible/cp`, which `fleet/paths.py`'s
`control_dir()` names: short, as a socket's path must be, the account's alone, outside every repository, and the one
layer 1's Ansible child and the status probe use. `Connections(control_dir, env)` is made once a run and refuses a
target or a hop whose socket is anywhere else. It holds the directory to its owner by one `lstat`: a link, a directory
of another account's, and one its group or others may write in are refused (`Unsafe`, with the `chmod 700` to run),
since anyone who may write there could put a socket at a machine's path before its master and be handed what every child
sends it, secrets included; one not made yet is made 0700 by the first master's open. A machine's socket is
`checks.vm_control_name` of its identity, its address and its road (`runner._control_name`): the hop's name, else the
jump its own options give (`route.ssh_jump`), else `own` where the route is the person's own, else none (`direct`). A
master is then ridden only by the road that opened it, and the name stays a digest of 15 characters. `aw status`
names a VM's socket with no road unless it takes the hop, so it may ride a `direct` master and never
another's. Where its path would pass `route.SOCKET_MOST`, the
machine takes no shared connection, `ensure` opens nothing for it, and the run says so once (`notes`), as it does for
the Proxmox host's own `Target` from such a home, whose connections log in alone too (`UNSHARED` names both). Three
rules hold every master. A machine's master is opened only by `ensure`, which starts it with `children.MASTER`, the one
kind of child that carries no job's marker and is entered in no registry, in a session of its own. The hop's master is
`route.py`'s, opened by `ensure_hop`, and by `aw status` for its own probes (`route.hop_held` too), with the engine's
own environment: a machine's `ProxyCommand`, status's among them, carries `ControlMaster=no`, so it rides the hop's master where one lives and otherwise logs in to the hop alone, never as a
master, which would carry its child's marks and be ended with them (`tests/unit/test_route.py`). So `Route.first_use`
makes sure of the master (`Route.ready`) before a VM's first connection, which may come after a long boot, and a
configure before it reaches a VM and before each layer-1 child, so that a killed master's socket file, which a
`ProxyCommand` leaves there and says "Connection refused" of, heads no VM's failure. No run ever ends a master, the hop's or a machine's, but a golden's build VM's, below: it ends by itself, `ControlPersist`
after its last client (`60s` for a machine), and two runs never ride one machine's master at once, since each
holds that machine's lock. And `-O exit` is never sent, which would cut another run's sessions, but by a job of the
control VM's to its own masters in its unit's private `/tmp`, which no other run reaches ([§16.11](11-control.md#1611-control--what-exists-only-with-a-control-vm)); `-O stop` only through
`route.hop_stop`, for the hop, and `Connections.let_go`, for a golden's build VM ([§16.4](4-engine.md#164-engine--the-workflows-one-module-a-verb)), which
no other run reaches and no later one rides: its master ends once its last session has, its socket gone at once, and until then it outlives any idle step of the
bake (`ControlPersist` of `BAKING`, the bake's own limit).
A Target that `rides` (`connections.riding`, the build VM's alone, once it is proved) carries `ProxyCommand=false`
before every other option, so ssh takes it over the hop's `ProxyCommand` and a person's own jump, and runs it only
where no shared connection answers: a lost master fails the command, and no login is made again. It is the product's
option, not one of `vm_ssh_options`, which a person may still give a `ProxyCommand` in. The route is `route.py`'s, called as it stands, its `ssh` children started in a process
group of their own (`process_group=0`, which status's engine does not pass), so that a terminal's first Ctrl-C, which the
run takes as "finish the step", never kills one and has its silence read as an answer, each with every signal at its
default and none blocked, as `children.start` starts a run's child (`preexec_fn=children._default_signals`, which
status's engine does not pass either), so that a hop that asks at the terminal is stopped there and read as asking
([§16.8](8-runs.md#168-runs--a-runs-record-and-text-log-the-locks-a-detached-run)) even where the run was started
with SIGTTIN or SIGTTOU ignored, rather than failing its read or turning the echo off under the run, and so that it
starts as every other child of the run does. No end of a run sends a hop's group a signal the run ignores, since the
run takes only a signal it does not ignore and ends a hop with SIGTERM, SIGKILL or the signal it took: the reset is
not for that. And `route`, `ensure_hop` and
`held` are coroutines that run it off the event loop, so that the run takes the Ctrl-C at once and its other tasks go on
while one of them waits on its `ssh`. Each `ssh` route.py
starts, the `ssh -G` of `route_settle` and `ssh_shown` too, is checked against the door, started and recorded in one
step under the lock `route.end_all` takes, and ended by the thread that waits for it, at its limit or when its caller
ends; a run that is stopped ends them with the rest of its tree, and `end_all`, which shuts the door under the same lock,
ends every one still running and starts none after, so that no `ssh -G` goes on to run a person's `Match exec`, is for
a caller about to end at once. Each of route.py's ends ends the `ssh` with its process group, which it leads, so that
the program a person's `Match exec` started, or a `ProxyCommand`'s, ends with it: one the `Match exec` put in the
background too, which outlives an `ssh -G` that has exited, since a leader not yet reaped is still ended with its group
(`route._kill` decides by `returncode`, set once it is reaped, never by `poll()`, which would reap it and leave the
group running); status's engine's `ssh`, in their own process's group, is ended by its pid alone. An `ssh -G`'s
standard error is read from a file, as the hop's own `ssh`'s is, so that a program its `Match exec` left holding it
never holds the answer back to the limit; one left by an `ssh -G` that exited by itself is the person's, as their own
`ssh` leaves it. The one caller of `end_all`, `status`, starts none of them on its main thread, where Python raises
a Ctrl-C and could raise it between a start and its record, and starts and records its own probes (`status/reach.py`)
in one step under the lock of its own `end_all`, which a run's end calls before `route.end_all` and which ends a probe by
its pid. A run watches each of route.py's for a stop at the terminal as it watches its own children (`route.leading`,
[§16.8](8-runs.md#168-runs--a-runs-record-and-text-log-the-locks-a-detached-run)). `route(setting, host)`
settles it for the Proxmox host's own `Target` - its account, or `vm_ssh_jump`'s, its port, key and `ssh` - by
`route.hop_settings` and `route.route_settle`, as `{route, setting, hop, policy, addresses}`, and raises
`route.HopRefused` as it is, which names `vm_ssh_route: direct`; under `auto` only where the rule would go through the
host, and where the `ssh -G` that says where `ssh` dials for the host gave no answer - ended by a signal, out of its
time, whose kill is a signal too, not started, since the run is ending, or not run at all, the `ssh` program or the
temporary file its errors are read from not made, said with what could not be - or exited with an error, a line of
the person's configuration it refuses for the host alone (a `ControlPath` with a token it does not know, which the
hop's own lines outrank with theirs), said in `ssh`'s own words, which settles nothing (`signalled_settles=False`,
where status's engine settles from the address as written). Where the route goes through the host and the hop's socket
would pass `route.SOCKET_MOST` (a long home), `route` refuses it in this engine's words (`LONG_HOP`), naming
`vm_ssh_route: direct` or a shorter home: the hop is one shared connection, and none can be bound there.
`target_for(job, machine,
settled, given)` gives a machine's `Target` the person's own options for it and, where the route goes through the host,
the hop's `ProxyCommand` to its own address (`route.vm_hop`, `-W <address>:%p`), unless it brings a jump of its own: a
`ProxyJump`, a `-J` or a `ProxyCommand` other than `none` in `vm_ssh_options`, or in what `ssh -G` resolves for its
address from the person's own `~/.ssh/config`, read once a run for each machine; it marks the `Target` with the route it
gave (`routed_as`) and what it decided that from (`routed_from`), the one place a `Target` is marked.
`held(target, settled)` asks the
machine's own `ssh` which proxy its whole line takes (`route.ssh_shown`, `-G -F /dev/null`) and refuses any other
(`route.vm_route_refusal`) before anything connects; a jump only the person's configuration gives is the one the line
cannot outrank. `ensure_hop(settled)` is `route.hop_held`, the one place a run opens the hop's master, only where
the settled route goes through the host; and while that open runs a run remembers
nothing of its tree (`children.opening`), as for a machine's; a hop that cannot be used raises `Unusable` with
its sentence in the new engine's names (`_login_said`: ssh's last lines, the hop's own `ssh` line, the key this
computer's `ssh_identity_file`), so the run stops
and nothing dials a machine. `ensure(job,
target)` makes sure of a machine's master before anything rides it, and refuses the Proxmox host's own `Target`: `-O
check`; where nothing answers, a socket file nothing listens at removed (never one whose check ran out its time), and
the master opened once, the runner's options with `ControlMaster=yes` and `ControlPersist` in place of
`ControlMaster=no`, `LogLevel` at `route.SIGNS`, and `-N`, ended where `ssh` says the socket exists already, else at
`runner.OPEN` (45 s: past `ssh`'s own 30 s to connect, since the open is the run's one login to the machine and may wait
on the person's agent for a touch or a confirmation); then checked once more. `take(job, target)` is the one login of a
first use, and of a machine that takes no shared connection at configure's reach: `true` run on a connection of its own
at `route.SIGNS` within `OPEN`, a `Master` whose `said` says why it failed; it opens no master.
Each answers a
`Master(ok, opened, said)`, `ok` where a master answers at the socket, or `None` where no master is used, and none is
made sure of: a machine that takes no shared connection, and the hop where the route is direct. Never for a first use:
a master opened before the key is filed would carry later runs with no key checked. `first_use(job, target)`
makes a machine's `Target` one where the product's file holds no key under its identity (`hostkeys.kept`), its scratch
file fresh in the run's own directory (`rundir.made`): a changing verb's first connection to a machine calls it, files
the key it took, and only then asks `ensure`; `status`, which takes no key, never calls it. `forward(target, settled)`
is the one forward of its own through the hop to a machine that takes it (`route.hop_forward`: a connection of its own,
`ControlPath=none`, at `LogLevel=VERBOSE`, under its hard limit), its `ssh` in a process group of its own and off the
loop, and answers `route.forward_verdict`'s verdict; it refuses a machine with no hop and a route that is direct. Nothing
in `ssh/` tries a connection again. The engine settles its route once a run, and gives every machine its `Target`,
through `engine/routes.py` alone (16.4).

`tests/unit/test_aw_ssh_runner.py` holds it against a stand-in `ssh` that records its words, its environment and its
standard input: the options and their order, word for word, for every form but a machine's command line; the values they hold as this machine's own
`ssh -G` shows them, a person's options among them and a person's configuration outranked; each option refused by its
name, ssh's other names among them, which this machine's own `ssh -G` reads as the one refused; the Proxmox host from a
long home, its lines and its forward's carrying `ControlPath=none`, nothing refused; no secret in a word or a
variable; each bound's result, a 255 after output with its lines and no more, a silent one there `Lost` with the run's
log in its sentence, a call's and a held child's, and nothing left in the process table;
a held child's lines while it runs and a line sent later; on a stand-in machine, a held child's standard error read
a line at a time while it runs, each before the next is said, the end's `said` the same bounded text, a line past
the bound cut and given at once, none where it says nothing, and, where a process a person's `ProxyCommand` left in a
session of its own holds it open past the `ssh`'s end, `said` what was kept by then, a part line with it, for a call and
a held child alike; a
forward's far end word for word, its standard input a pipe
that takes nothing sent, and, on a stand-in machine (`tests/unit/aw_machine.py`), nothing of it left on either side
long before its deadline once its pipe is closed, its `ssh` ended or its run killed with SIGKILL; the route's mark, one of three, through the hop only with a hop and none on the host,
carried by `dataclasses.replace`, and no command line made of a machine's `Target` unmarked; and four rules by scans:
a child named `ssh` is started in the new subpackages only from `ssh/`; no option is made of a value a machine supplied
but its address; `accept-new` is written in `ssh/` only for a first use and the Proxmox host; and the runner carries
no `ControlMaster` but `no`. `tests/unit/test_aw_hostkeys.py` holds `hostkeys.py`, with blobs of every type it
files and real keys of this machine's own `ssh-keygen`, whose `-l` gives each fingerprint, `-F` a name as `ssh` reads
one and `-H` one hashed: a key filed once and found, a second of its type refused with the file unchanged byte for byte,
two writers at once, a deleted machine's line kept through every call, a first use's scratch file taken and filed or
refused with nothing filed, the person's own files never read or written, and, by the signatures, no function that takes
an address. `tests/unit/test_aw_ssh_connections.py` holds `connections.py` against a stand-in `ssh` that plays OpenSSH's
control commands and its master, as `tests/unit/test_route.py` does, every socket in a short directory of the test's
own, and that runs this machine's own `ssh -G` given the test's own `~/.ssh/config`: each route settled, the hop's
command word for word, a jump of a machine's own from its options and from its configuration, each marked as
`target_for` gave its route and a marked machine refused there, the held check, a first use decided by the key filed,
its scratch file in the run's directory and no master opened for it, a master opened once and found again, unmarked
and in a session of its own, a dead socket file removed and a busy one kept, a hop that cannot
be used stopping the run with nothing dialled, a control directory that is a link, another's or writable by others
refused, a long one connecting alone, said once for the machines and the host together, a first Ctrl-C sent to the
run's group while `ssh -G` settles the route killing no `ssh` (its stand-in waiting for a file the test writes after
the Ctrl-C, never for a time), `route`, `ensure_hop` and `held` each waiting on an `ssh` held until a task on the same
loop lets it go, an `ssh -G` ended by a signal or out of its time settling nothing, the hop's lines holding the three
pins first, the route through the host refused from a long home while `direct` settles there, a master's open, a
machine's and the hop's, left out of what a run remembers, and the forward, `route.hop_forward`'s, in a group of its
own and only for a machine that takes the hop; and three rules by scans: no control
command but `-O check` in the new subpackages, and `let_go`'s `-O stop`, which `bake` alone calls, never `-O exit` but a
job's one to its own masters; nothing in `ssh/` tries a connection again; and only
`ensure` opens a master, with the kind that carries no marker, an f-string's `ControlMaster` and ssh's flags run
together (`-NM`) read too.
