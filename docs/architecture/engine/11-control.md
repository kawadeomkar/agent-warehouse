# 16.11 `control/` — what exists only with a control VM

`lib/claude_vm/control/` is where the add-on goes: everything that exists only with a control VM, its services and its
page.
The base, the command line alone, writes nothing here. It may import the rest of the new engine, and it is the one
subpackage that may import pydantic. Nothing outside it imports it. Its packages are the dependency group `control` of
`pyproject.toml` (fido2, segno, Starlette and uvicorn; [§13](../toolchain.md)). No release's install brings fido2 and
segno (a checkout's `just install` does), and every other subpackage imports without them; Starlette and uvicorn come
with the `mcp` group too. No module outside `control/` and the add-on's own tests imports one of the four, or `control/`
itself: ruff's banned names refuse them (`pyproject.toml`, `tests/ruff.toml`; `tests/unit/test_aw_guards.py` holds
that they are), and `control/`'s own `ruff.toml` keeps every other name banned there.

Every name the add-on gives a controller is spelled once, in `lib/claude_vm/control/names.py`: the accounts of its five
programs (the service, which holds the page, the API, the scheduler, the approvals and the notifications; the job; the
key holder; the bridge; and the jump, with root for the updater), the two groups of the sockets more than one account
connects to (the API's, for the bridge and the jobs; the key holder's, for the service, the jobs and the bridge), its
units, its sockets, its directories and files, the roles a peer can have, and the kinds of job that renew GitHub's login
and read the machines' status. A directory a unit makes is there also in the form its unit's line takes (relative to
/run, /var/lib or /var/cache), a socket and a file also by its own name, and `in_unit` writes a path with systemd's
specifier. Every account, group and unit begins with `aw-`, the prefix needrestart's override for the product's units is
to match. The module imports the standard library alone, so that the bridge's programs and the updater read it with no
package of a release installed. No other file of `control/`, and none of the controller's role, spells a name of it,
whole, in a unit's form, by its prefix, or in a file's own name. A role's file named for a unit of `names.UNITS` is that
unit's. And a name of it that is a piece of another (a root, a directory with a name under it, a socket's or file's own
name, an account a unit begins with) is used only whole: nothing that holds a letter (a job's `%i` aside), and no other
name, is joined to it, by `+`, `/`, `%`, `format`, an f-string or a path's join in code, or by `~`, `+`, a joining
filter or text against `{{ }}` in a role's file, a loop's variable aside. The scan follows a name in code through an
import, a variable assigned it whole, a parameter's default, a class's field and a loop over the module's collections;
not through a dict or other container, a function's return or an argument, nor two variables glued in a template or
Ansible's bare Jinja (`that:`, `when:`) (`tests/unit/test_control_names.py`).

The service's API is `lib/claude_vm/control/service/api.py`: newline-delimited JSON-RPC 2.0 on the socket the service
is handed, at most 262,144 bytes a line, a longer line answered and its connection closed, and the socket's path never
removed, since systemd's socket unit holds it. A request's arguments are decoded strictly against its operation: an
operation of the registry names the verb of the table of verbs and options ([§16.2](2-schema.md)) whose options and words are its
arguments, and the one check holds them, with exact JSON types and no coercion; a member the operation does not take is
refused even as null, and a VM's name given as JSON holds no comma,
since the check takes `alpha,beta` whole and a list already holds several names.
The base's table and check are used as they are; the registry, its coded refusals and the table of errors are the API's
(pydantic is not used: the check on JSON is the one decode). `Api.dispatch` is the one way a request is served: the
socket's server calls it for each line, and the page, in the same process, calls it for a form's request, so both meet
one decode and one refusal. An error is a code of the API's one table, in the classes of JSON-RPC and the service's own
(not JSON, not a request or a line too long, no such method or one not admitted, arguments refused by
`operation.field:kind` or by a rule's code, refused from live state, locked with the holder, an approval required with
its ID, its page, its method and its digest, the store sealed, the service's own fault), and its message is the table's for that code: the input is never
copied into an error, so no refusal says back a value that may be a secret (`tests/unit/test_control_api.py`). `hello`
answers with the release, the schema's version and the extensions, and is the one operation the API adds itself.
What a client must keep: every request has an ID, an integer within plus or minus 2**53 or 1 to 64 of letters, digits
and `._:-`, which the reply carries back, and a request without one is answered `request.invalid` with a null ID,
where JSON-RPC 2.0 has a server not reply to a notification (every method of the service answers); a line holds one
request, never a batch; and a member given twice, in the envelope or the arguments, is refused. A member of a verb's
operation that names an approval or its state (`approve`, `approved`, `approval`, `state`), where the verb has no
field of that name, is dropped by the decode and never read, so a request that carries `approve: true` waits as the
same request without it does; any other member the operation does not take is refused.
An operation may take arguments of its own beside its verb's, each a string held to its form, a flag or a count, held as
strictly and refused by its own codes: a job-starting operation's `request_id` and `validate_only`, and `job.follow`'s
job and sequence number. The service sends a client a notification, a message of no ID, only on a connection that asked
to follow a job, each line whole between the replies, and none once that connection ends.

Admission is `lib/claude_vm/control/service/admission.py`. A connection to the API's socket is admitted by the account
of its peer, which the kernel recorded when it connected (`SO_PEERCRED` on Linux, `LOCAL_PEERCRED` on macOS, where the
service never runs and its tests do), to the frozen set of methods of its role: root's, which is the updater's too,
since no socket tells the updater from any other root process; a job's, only what a job sends about its own job; and
the bridge's. A peer of any other account is admitted to nothing. The bridge's peer must first attach a device: its
connection's first line, `bridge.attach` with no ID and exactly the device, the key's fingerprint, the client's address
and the channel; the device must exist, not be revoked and own that fingerprint, and its kind (`computer`, `agent`,
`editor`) narrows the bridge's set again. Any later line that names `bridge.attach`, and one from any other account,
cuts its connection off with one refusal, and no operation may take that name, so a client cannot state a device. The
page, in the service's own process, is admitted by its session's device, from the tailnet node the session was made
from, to the page's set: every operation of a verb
but the four kinds of thing the page may not call (what needs the administrator's credential, the first device's
enrolment and an export's import, what carries a secret or a code, the computer's own features, `release` among them
since card L44), written as data beside the table and refused by the one dispatch, so that a bug in the page's
handling runs in the process that refuses it.
The page holds no method of no verb but `hello`, `health`, `approval.get`, `approval.approve`, `approval.list`,
`approval.refuse`, `job.follow` (its stream's, below), `job.cancel`, `status.refresh` (a status read asked for now,
below), `inbox.read` (what waits for a person, below), `push.unsubscribe` (its own device's subscription taken out,
below), `github.repos` (a computer's too, never an agent's; below), `secret.remove` (a computer's too, behind a
passkey's approval; below, card B8), and Tailscale's web login and GitHub's renewal
(`tailscale.start`, `tailscale.check` and `credentials.renew`, below, card B6), and the bridge's
computers and agents `hello`, `health`, `job.follow`, `job.cancel`, `host` (the hosts' names, which an agents'
server's `hosts` tool reads, card L30a) and `approval.read`, a read of the device's own approval (a computer's of any),
so that no device of the bridge's, an agent least of all, ever gives an approval; a computer's alone also asks
the controller's own acts, `controller.update`, `controller.reboot`, `device.add`, `device.enrol` and `device.set`
(below): one
that a person sends is put into their sets by the card that adds it, and a job's, root's and an enrolment's never are.
Each refusal of admission is answered `method.not_admitted` and given to the API's audit. A revoke marks the device,
closes its open connections, a connection being its device's from before its attach reads the store (an attach whose
connection closed meanwhile admits nothing), and only then has the bridge's key file rewritten without its line. From
the close on, no line of such a connection reaches a handler, one read before it included; a request already in its
handler runs on. A revoked device's next login fails at that rewrite, not at a look-up by `sshd`, and a row or an
address out of form elsewhere cannot keep it (`tests/unit/test_control_admission.py`,
`tests/unit/test_control_keyfiles.py`).

The bridge is `lib/claude_vm/control/bridge/forced.py`, the program `sshd` forces each device's key to, with the
device's name as its one argument. It takes the channel from the client's command, compared with a fixed set (`api`,
which no command means too; `input`; `bulk` and a save's ID) and never evaluated, and anything else ends it before it
connects anywhere; the key from the file `sshd` exposes, as its SHA256 fingerprint; and the client's address. It
connects to the API's socket, or the key holder's for `input`, writes the `bridge.attach` line before it reads a byte
of the client's, and then only copies bytes both ways at once, holding a bounded amount each way, so that a service
answering while it is still sent to never waits on it. At the client's end it shuts its side for writing and copies the
rest of the answer; it ends when the service closes, the client's input open or not, so a revoke's close ends a
session; and where the service closes without reading all the client sent, it drops the rest and still delivers all
the service wrote (a `request.too_long` answer). It runs as `python3 -I -S` with no package of the release installed,
reading `names.py` from its own path (`tests/unit/test_control_bridge.py`). The key files `sshd` reads for the
bridge's and the jump's accounts are made by `lib/claude_vm/control/service/keyfiles.py`: the bridge's a line for each
device not revoked, its key forced to the bridge with the device's name and nothing else allowed; the jump's a line for
each editor device, with a forward to port 22 of each machine that device holds, at the address the service's `Fleet`
gives for it, in order, and no session. `sshd`
takes the first line whose key matches, so an editor's machines are all on its one line, and an editor with no machine
has none, since a line with no `permitopen` would forward anywhere. A machine's address is one IPv4 address, a string,
that a machine can have: never a loopback, unspecified, broadcast, multicast, link-local or reserved one. A device
whose name or key is outside its form, an address outside it, and a machine whose address raises, is not known or is
no string, are left out of the files and given to the writer's report, never the whole kept: an allow list
fails closed by leaving a line out, so one bad row cannot keep a revoked device's lines. The writer makes both files
whole from the store's devices at send time, under one lock, so a later rewrite never sends older files, and hands
them to the updater, which writes them as root, since `sshd`'s `StrictModes` refuses a key file the service's account
owns: the module's `written` is the service's call, the updater's request `keyfiles` on its socket, and raises the
updater's refusal in its own words. Only then does the writer give the report the parts left out, so a report that
fails never keeps the old files. The writer is not re-entrant: a `send` or a report that calls it again waits on
itself. The check that holds a line to its one form is in the
same module, which imports the standard library and `names.py` alone, so the updater reads it by its path and runs it
again before it writes (`tests/unit/test_control_keyfiles.py`). The service's parts are given the writer, sending
through `written`, and call its start before the sockets are served, which sends both files where either differs from
the store; each part left out is said on its log and in an audit row of the device, never the part (L46,
`tests/unit/test_control_wiring.py`). Which machines each editor device holds is the store's `editor_machines`, set on
the controller's page (L35a, below); the writer reads it with the devices in its one read (`keyfiles.held`), and the
`Fleet`'s `address(machine)` gives each its address, synchronous and with no call out, `None` for a machine it does not
know, which is said as left out: the opened fleet's is `None` only where the machine is gone, never for one its host's
newest read left unread (below, `lib/claude_vm/control/service/opened.py`). The enrolment
refuses a name or key out of form where it enters (L35), and the controller's role installs the bridge
as a wrapper that runs it under `python3 -I -S` and `sshd`'s configuration (L17).

The service's store is `lib/claude_vm/control/service/store.py`: one SQLite file in the service's state directory, on
one connection that one worker thread owns, which the loop awaits, so every call to it is serial and a commit's fsync
never stalls the loop. Before any transaction the connection enforces foreign keys, trusts no schema, keeps a rollback
journal (not WAL: with one connection WAL buys nothing and adds two files that must travel with the database) and syncs
at `EXTRA`. The file carries the service's `application_id` and its schema's version in `user_version`: a file of
another program's, or one newer than the code, is refused from its first 100 bytes, read before SQLite opens it, so
that neither the file nor a journal or WAL beside it is written, by SQLite's own recovery either; a damaged file is
refused too. Migrations run in order, each in a
transaction of its own, after a backup of the file as the last release left it. Every table is `STRICT`, which needs
SQLite 3.37.0, so the interpreter's own SQLite is read at open and an older one refused; a JSON document is `TEXT`,
never queried into. Every write is a function run in one `BEGIN IMMEDIATE`, all of it or none, and a read refuses
writes. A backup is the connection's own copy into a scratch file, synced, checked by `quick_check` and only then
renamed over the last, its folder synced after; a scratch copy a killed backup left, and its journal, are removed by
the next. An open that is cancelled closes what it opened on the store's thread, the loop never waiting for it, and a
close that is cancelled still closes the connection (`tests/unit/test_control_store.py`).

The store is kept to a size by `lib/claude_vm/control/service/retention.py`, a sweep the scheduler starts each day (its
row `store.sweep`, put at the service's start beside the export's; the operation is the service's own, in no role's
methods). It removes an ended job's row past `JOBS_KEPT` (30 days), its ended sign-ins and its folder, the folder first
and the row only once the folder is gone, so that a folder that cannot be removed keeps its row for the next sweep; at
most `JOBS_MOST` (5,000) a sweep, within the scheduler's deadline. It keeps every job something reads again: an open
one, one a lock or an open sign-in names, the one a row of the schedules last started, the newest of each kind and state
and of each scheduler's row and state (attention, health and the builds read the newest), each job of a kind whose verb
makes or deletes VMs (the agents' cap counts them, so a repeat of their request ID is answered for as long as the store
holds the job; any other's is admitted anew past 30 days), and one whose folder holds a save that waits. It removes
approvals expired and those consumed past 30 days that no job names, sessions expired and those of revoked devices,
links spent or expired that made no passkey, and a revoked device's pushes and editors' machines; a device's row stays,
since its name and ID are never given again. The audit trail is folded, never cut (below). Each sweep is one audit row
of what it removed, its subject the newest fold's last row, and a `VACUUM` gives the file's free pages back once they
are a quarter of it. The last sweep's record is kept in the store (`store_swept`), so health says it after a restart
too. At the product's own rates, 384 to 1,104 jobs a day (review 609's count, with no minted machine and with ten), a
year of trail and 30 days of jobs level at about 40 to 115 MiB, a quarter of the export's bound or less; the test's
two years at 12 jobs and a session a day stay near 1.5 MiB (`tests/unit/test_control_retention.py`).

Jobs are `lib/claude_vm/control/service/jobs.py`. A job-starting call names its whole lock set (a machine's identity
exclusively, a host's template shared by a clone and exclusive for a rebuild), and one transaction of the store reads
the asking device again and refuses it where it is revoked, answers the device's repeat of the call's `request_id` with
the job already made and refuses one with other arguments (`request.reused`), refuses a conflict at once with the
holder's job, its kind and the resource it holds (`lock.held`), and writes the job, its lock rows and its audit row, all of them
or none: so there is no lock order, no queue and no deadlock, and a partial unique index on a resource held exclusively
refuses a second holder in the store itself. `validate_only` returns the locks, the refusals from live state and the
stages, and writes nothing. At most twenty `deploy` jobs are open at once (`jobs.DEPLOYS_MOST`): X17 measured a deploy
job at about 115 MiB of the control VM, so that twenty at once left about 1 GiB of a 4 GiB VM and thirty 62 MiB. The
same transaction refuses the twenty-first `controller.full`, audited alone, with no row, lock or `request_id` bound, so
the same request asked once one of the twenty has ended is admitted; no other kind is counted (a status read's job is
about 0.1 GiB), and the job socket's `MaxConnections=` bounds every kind together.
A job's folder in the jobs' state directory is made its group's whatever the umask, and its inputs are written into it
as a new file, never through a link, before it is started through a `Starter` (the job's unit). A job ends, its state
set and its lock rows deleted in one transaction, only once its unit is gone, the program its stop runs included: from
its exit record, the base's `job.json` ([§16.8](8-runs.md)), `lost` where it has none. Its outcome is never taken from
its row alone, nor from a record while its unit lives, and at the service's start each job its last run left open is
closed so, or watched while its unit lives; a look whose unit's check, store or audit fails is said and taken again, one
job's apart from another's, and a hook that says it and fails is passed over. A state machine over the real `Jobs`,
`Units` and store (`tests/unit/test_control_jobs_lifecycle.py`) places admission, each await of a start, a cancel,
a unit's end, the job socket's stop and a restart in any order, and holds what each observes: a job ends once, in one
state its row, its audit, `ended` and its events agree on; its lock rows are its open plan's alone, freed only once its
unit is gone; a cancel accepted while it ran ends it `cancelled`, one accepted before its start answered is on its
connection before its first step, and `"sent": false` once its launch began means none reached it; and a job whose
launch is over and whose unit is gone closes. What a job writes is read through its
folder's own descriptor, as a regular file alone, never through a link, the folder's or the file's, never waited on, and
at a bounded size, off the service's loop. The record's answer is `Job.read`'s, but that one past its bound (1 MiB) or
holding a number past a float's range is none: a record that cannot be opened, is no regular file or is a link is none,
and a job whose unit is gone and whose record is none is `lost`. One follower reads a job's numbered event file from a
sequence number, the job's row before the file, a line once its newline is written and passed over past its most, each
event once and in order, until the job has ended and every event before its end is said. It serves the page's stream in
the service's process, with no bounded wait over a socket, and a bridge's connection through `job.follow`, as notices
(`job.event`, then `job.ended` however the relay ends), so a client that follows again from the last number it drew
misses nothing and sees nothing twice. A connection follows a job once and a bounded number at once; a computer follows
any job, an agent only the jobs its own device admitted (`tests/unit/test_control_jobs.py`). `job.cancel`, what a
client's first Ctrl-C sends, admits a job as `job.follow` does, refuses one that has ended (`job.over`), sets the row
`cancelling` with its audit row in one transaction and only then asks the job's unit to stop (the starter's `cancel`),
naming the device that asked; `hello` lists it among the extensions, so a client one release older degrades by that
list. A device of kind `agent` gives no argument its tool refuses (`--push`, `--adopt`, `--set` but on `deploy`, `-v`
and every other of `words.py`'s refusals, `api.refused_to_agents`), whatever the opt-in says: the one dispatch refuses it with
`<method>.<argument>:agent` before any handler runs, the MCP's gate held again at the API
(`tests/unit/test_control_api.py`). Every refusal of an agent's request is a row of the audit trail: the dispatch
writes it for a method there is none of (under `method`, never the name the agent sent, so an agent's asks are never
rows of the page's own operations), an argument refused at the decode and a handler's refusal, but not for one its
handler wrote in the refusing transaction (`api.Audited`), so none is written twice; and once a minute for a device and
method, at most 1024 kept, so its asks cannot fill the trail. What such a device is answered leaves out the tailnet's
account: the same dispatch, and the notices of a job it follows, pass it through `text.without_account`, while the page,
a person's computer and the job's own files have the text as the job wrote it (`tests/unit/test_control_jobs.py`).
The cap on the VMs agents make, `agents_vm_cap` (0 for none), is held at admission,
in the transaction that writes the job, from the job rows, which record the device that asked: a `deploy` a device of
kind `agent` asks that names a VM the fleet does not hold records those names on its row (`creates`), and is refused
`agents.cap`, audited and with nothing started, where they and the names agents' rows record that the fleet still
holds, or whose job is open, are more than the setting: every host's VMs together, the fleet's cap. A name is
compared exactly, as a run finds and makes a VM (`Web` beside `web` is a VM of its own): only the approvals list folds
case, `-` and `_`, where the fold makes more wait for a person. An ended create, whatever it ended in (a cancelled,
failed or lost run leaves its clone to land after it), counts until a destroy that names it has succeeded after it,
whatever the listing says: the listing is read outside the transaction that judges it, so a read older than another
ask's may lack a VM that is there, and none passes the cap while the listing lags the job's end (X30); a person's VM
made later under that name is never the agents'. A name freed is no longer counted, by the job's own word or a
person's: a create's names its exit record says no clone was sent for (no key of its `cloning`, the clones its base
runs sent that none saw end, none of its `sent`, each name they sent a clone for whatever its end, and no value of its
`names`, the machines its runs hold), written by the job at its end, are freed as the service closes it (`freed` on
its row, said in the close's audit row), never inferred from the listing: a clone sent and seen failed counts on,
since a VM Proxmox failed to clean up may be there. A record the job wrote no `cloning` or `sent` in (a job killed, a
unit's word alone, no record, or a base run's record without either, unread among them) frees nothing; and
`agents.free`, an act of the page's run at its approval, frees a name only ended creates count on each such row,
audited (`agents.running` where an open one counts it, `agents.uncounted` where none does). A name the
listing still holds past a destroy of it that succeeded is a create all the same until a job of a creating verb,
anyone's, has succeeded after that destroy naming it (`jobs._stale`), so a person's VM made again is a configure. A
listed create is
held to it at the ask too, so none past it is put to a person, and again at its approval, which does not lift it; a
person's own create is not counted, and a configure of a VM the fleet holds, a dry run and a repeat of an admitted
request are not creates. A `deploy` of an agent's that may create (no `check`, `only` none or `provision`) and names no
VM is refused `agents.unnamed` before the gate, in the words the MCP server refuses it with standalone: the default VM
is never implied for an agent. The setting is read at the ask from the settings the controller keeps (`settings.set`,
below), and the service's `Fleet`'s where it keeps none; the fleet's machines through that `Fleet`: until the
controller's fleet is opened (L46) its setting is the default and every name an agent's deploy gives is counted as one
it makes (`tests/unit/test_control_approvals.py`, `tests/unit/test_control_settings.py`).

**The command line as a client.** Where the fleet's record names a controller, `cli/dispatch.py` hands every verb but
`init`, `install` and `release` (its `AT_THE_COMPUTER`) to `lib/claude_vm/control/client/remote.py`, loaded by name as a verb's handler is, so nothing of
the base imports `control/` and the client takes none of the add-on's group's packages. The client's state folder,
`controller/` in the fleet's state folder (`client/state.py`), names the controller, its address and this computer's
device beside the device's key and the controller's pinned host key, the account's alone, or the verb is refused in one
sentence, as is one whose path holds a `%`, a double quote or a control character, which `ssh` cannot be given.
`client/transport.py` reaches the bridge's account by `ssh` reading no config, the person's or the system's (`-F none`,
as the base's hop with a known-hosts file of its own), with a fixed option list (no agent, the device's key alone, the
pinned key under the controller's ID, each path quoted as one word, no forwards, `ServerAliveInterval=15` and
`ServerAliveCountMax=3`, since with the server's keepalives alone a client whose controller vanished waits for ever:
X10). Its master is one key's alone: a session on a master never authenticates and the bridge names the device by the
master's key, so the socket in the shared control directory is named for the controller, its address, the state folder's
real path, the device and a digest of its key, and no other device's session (an agent's beside the computer's, another
checkout's) rides it. It is opened as the base opens the hop's (`route.hop_held`): the directory made 0700 and refused
as `Unsafe` by `lib/claude_vm/ssh/connections.py`'s rule, `-O check` first, a socket nothing listens at removed, the
open run by `route.py` with `ControlPersist=60`, and one that finds another program's master made meanwhile ended and
that master taken; the open is held by the base's short lock on the socket in that state folder (`runs/locks.py`), so
two calls at once share one master, and two state folders opening at once leave one connection each. One session a call
speaks on the `api` channel, `hello` first: a schema other than this release's is refused, naming both, and a connection
the service refuses at `hello` (`method.not_admitted`, of no request's) is the connection's own end, never a verb's
refusal. A job's verb is asked as its method with a fresh `request_id`; once that request is written, a dropped
connection or a first Ctrl-C before its answer opens a new session and asks again with the same `request_id`, which the
service answers with the same job; while no write of it has reached `ssh`, a Ctrl-C or a connection that never opens
says "Nothing was asked of it", and once one has, an end says the job may run there. `client/follow.py` follows the job
by sequence number, opening the connection again three times since the last event drawn, backing off, from the last
number drawn; a `job.ended` with a state still open is a relay that stopped, and is followed again. The first Ctrl-C
sends `job.cancel` (again after a reopen, where the connection ended before its answer), says whether the stop was sent,
and keeps following, wherever it lands (an answer given up on is passed over, a line whose parse it ended is read
again); the second stops following, ends the session's `ssh` at once and exits 130. The run exits as it would at a
computer by the job's end (`succeeded` 0, `failed` and `lost` 2, `cancelled` 130, `declined` 1); `--detach` says the job
and how to follow it, a first Ctrl-C before the job is known sending its `job.cancel` first; `cancel <job>` is
`job.cancel` and `logs <job> --follow` is `job.follow`. `status` is the controller's own operation, `status`
(`status_read.py`'s `shown`), which starts no read and writes nothing: of the eight newest status read jobs that
succeeded, each host the newest was asked is its newest document, of a job asked that host, that landed a read, else
the newest's unread line, with that job and when it was read (the report's time, else the job's end), and no older
folder is read once every host has landed; the newest read that failed after them is answered too, with its hosts'
unread lines. A document is read with no number that is not finite; one past 512 KiB, or past what is left of 1 MiB
for the whole answer (the client reads a line of 2 MiB at most), is given as its unread line, each said so; `--set` is
refused (`status.set`). The client (`lib/claude_vm/control/client/status.py`) cleans each string of a report to one
line of at most 400 characters (status's line limit; a line is cut again to the screen's width), fills each key of
status's report, says a document it cannot draw, by its form or by a trial draw, as one unread line, and reconciles
several hosts as a computer does (a VM name two hosts each have is a problem on both); each host's title says how long
ago it was read, or tried where it was not, and by which job where it is not the newest, and one host's last line names
its job. A read that failed after the newest success is an unread item in each host's report, naming the job, when and
its words for the host; where no read succeeded, the failed read's lines are the hosts', and where it wrote none, one
sentence names the job and its log. `--json` is `status/hosts.py`'s document of the hosts with `controller` (its name,
the newest read job, the read that failed since, its time) and, on each host and each row, `age_seconds` and each
host's `read_job`, keys a release never removes (`tests/unit/test_control_status.py`). A client is not a computer in
these: no host is current (there is no `▸`, a host not read counts toward the exit as a computer counts a host that
is not current, and `--json`'s top keys are the first host's); `--only` and names choose from what the read job read
of every host, where a computer reads only those sections and names on the current host; and the attention list is
kept whole under `--only`.

**`login` at a client (cards L21e, L21o).** `login` is no job of its own, since a job for the whole queue would wait on
a person: the client (`lib/claude_vm/control/client/login.py`) signs each VM it names in to Claude, one after another,
through the sign-in's operations below. With nobody to ask (no terminal the run holds) it starts nothing and says each
VM skipped in the base's words, as a computer does; an agent's device needs no terminal. For each VM it asks
`signin.start`, follows its job to its end, and reads the attempt (`signin.read`), again for a while where the job's end
has not reached it yet; an attempt that still reads `starting` or `completing` then is cancelled and the VM fails. A job
that ended other than succeeded is said with its last failed step's words (else its end's) and the `aw logs <job>` line,
where the attempt gives no words of its own. A waiting attempt's page is said in the base's words, never opened here,
and the code is read hidden at the terminal and sent only as `signin.complete`'s argument. The paste's prompt waits only
while the attempt does (card L92, X5's case 3): at a terminal the line is waited for `POLL` (30 seconds) at a time, and
to `GRACE` past the attempt's `expires_at` where that comes first (`_step`), the attempt read once after each
(`_polled`); one read ended ends the prompt, an expired one said in `EXPIRED`'s words, any other end in its state,
nothing cancelled, and one read `starting` or `completing` (its code given on the controller's page) is waited on. A read
that fails (a connection lost a moment, a refusal but the attempt's own `signin.unknown`) is said once in `UNREAD`'s
words and waited past, nothing cancelled, until a read says the attempt ended or its `expires_at` and `GRACE` have
passed, when it is said expired. The prompt's mode, as the browser's wait's, is set and put back by `TCSAFLUSH`'s
changes (`_quiet`, through `tui/live_region.py`'s `change` and `put_back`, [§16.8](8-runs.md)'s rule for a hidden answer): an Enter
typed before the prompt is flushed, never taken as a blank code, and the rest of a paste is discarded at its end, never
left for the next prompt or the shell; a line typed in the browser's wait is read where it waits, a byte at a time
(`_line`), before the mode is put back. That job is followed and the
attempt read again, claude asking the whole code again where it does. A code the controller refuses for its form
(`signin.complete.code:value`) is said and asked again, the attempt still waiting. Enter alone or a blank code cancels
the attempt (`signin.cancel`) and skips the VM. Once a start has answered an attempt, a Ctrl-C anywhere (at the code, at
a read, at the complete's call, during a followed job) cancels it and stops the run (130). During the start's or the
complete's job a first Ctrl-C asks no `job.cancel`: the client waits for that job's end, so that the attempt it leaves
is ended by the keeper's own end; a second stops following. The cancel's own job is followed with no `job.cancel`
either: a Ctrl-C there, or at the cancel's call, stops following, says the cancel goes on there, and stops the run. A
cancel's job that ended it is the cancel made; else the attempt is read: one signed in meanwhile is said signed in, with
no NEXT STEPS line; one `cancelled`, `failed` or `expired` was ended, and a Ctrl-C at an attempt found expired says so
(`STOPPED_EXPIRED`), never that it was cancelled; one still waiting after a refusal is cancelled once more. Any other end is a miss, said in `UNCANCELLED`'s words at Enter, at a failure and at a Ctrl-C alike: claude
then waits on the VM until its deadline. A refusal, a lost connection, a refused code or an attempt that ended unsigned
fails that VM alone, in claude's words where it gave some, the attempt cancelled where it still could wait, and the next
VM goes on; a start an agent's device must have approved is said with the approval's ID, its link and the tool that
reads it (`remote.awaits`). A controller that cannot be reached at the run's first call is said once, in every verb's
words at a client, and the run stops (1); a connection that fails to open after that is that VM's lost connection. An
agent's device starts the attempt and says its link and that a person completes it on the page, asking no code. Each VM
left signed out, a VM stopped at among them, keeps its `aw login <name> --only claude` line, said under NEXT STEPS at
the end, and the VMs a stop leaves unbegun are named; the run exits 2 where any VM failed, else 0. With no `--only`, the
client first asks `settings` with `fleet` (card L92, X5's point 4) and asks Tailscale's web login only where the fleet's
`vpn` is `tailscale`, and GitHub's token only where its `github_auth` is on, as the controller's jobs read them: with
`vpn: none` and `github_auth: false` neither is asked and no NEXT STEPS line is left for either; a controller that gives
no fleet (an agent's device, an earlier release, a fleet's `settings.yml` it cannot read) is asked all three, and a
controller that cannot be reached there is said once, as at a start, and the run ends refused. A job's answer names it by its `id` (`Jobs.launch`),
a sign-in's by its `job_id`, and the client follows each by the one it gives. After a VM's Claude sign-in, or alone under
`--only tailscale`, comes its Tailscale web login (card L21m), by two job kinds that wait on no
one, each reaching the machine by its identity (the service resolves the name asked, as a sign-in's start does,
`signin.no_machine` for none, and places it, `machine.no_address`; neither takes a host, so a name two hosts hold is
refused `signin.no_machine` at the page as at a terminal), each a computer's or the page's (card B6), never an
agent's, under the
VM's lock, granted the hop key and its host's change token (`Allowed.hosted`, the place's host): each first reads the VM
by a changing read of its host, as a computer's login does, for what Tailscale's join reads of its record
(`configure.tailscale_of`: its name, whether its record names Tailscale, and that the key may reach it), and writes the
record's `joined` once a login is seen or a sign-in is under way, as a computer's run does (`configure.record_joined`;
where that write fails, `UNRECORDED` with the deploy line that records it fails the job). `tailscale.start`, where
`web.possible` holds, runs one keyless `tailscale up` with a short timeout, reads the page `tailscaled` keeps, held to
Tailscale's own (`OURS`) or under `tailscale_login_server`, marks the sign-in pending as a computer's run does and ends,
its `tailscale` event carrying the page and `tailscale_login_timeout` (the page, in its data and its words, relayed
whole only to the person's computer whose own start the job is, `jobs.withheld` as a sign-in's full page is: at that
computer's terminal for any start of its own, the page's included, and on its own page, by the page's stream, only for
a start that page made, D1 of card B6, since whoever holds Tailscale's page can join the VM to their own tailnet. The
jobs keep no role, so a page's start is told from the same computer's terminal start by the job's `admitted` audit
row, whose account is the service's (`ROLE_ACCOUNTS`), and a row folded away fails closed: a phone (a device with no
key), another computer's page, an agent, a revoked device and the page following a terminal's start never read it
whole, `jobs._whole`); a page of
another's is said to nobody and fails the job; Tailscale off or not installed, and a node it may not sign in (a
Tailscale not the role's, an expired login made by hand, the method key), are said as a computer's run reports them, the
line left for NEXT STEPS in the event's `left`, which the client keeps. The client says the page, opens it in this
computer's browser, and asks a `tailscale.check` at each Enter, which reads the node's state once and, `Running` or
`NeedsMachineAuth` on a sign-in of the role's (`decide`'s adopt: the node pending and signed in), settles it and marks
its node key on the machine as a computer's run does; any other login, made by hand or on a Tailscale not the role's, is
reported and left, never marked, so that `aw destroy` never takes it for the product's; past `tailscale_login_timeout`
it stops asking, the VM left under NEXT STEPS (`aw login <name> --only tailscale`), no failure, and a Ctrl-C stops the
run, the page still valid. The auth key at a controller stays the deploy's (card L46k). Last, unless `--only` names
another, comes GitHub (card L21l): one `credentials.renew` with `deliver`, narrowed by its `names` (the VMs named,
joined by commas; a computer's to ask over the bridge, or the page's, card B6, never an agent's), gives the
controller's token to those VMs
alone, each said by its name from its `github.delivered` event, each machine's marker as the delivery writes it; a name
the fleet holds no running VM of fails that name alone (`NOT_RUNNING`), after the others took it, and a name two hosts
hold is refused `signin.no_machine` before the job starts, as Tailscale's are (`main._narrowing`; S1-1's P3), since
its delivery would reach both VMs; under the GitHub App
opt-in, where each VM's token is minted, each VM named is said not given (`MINTS`, a mint gives it one) and the renewal
fails. GitHub's code and page in the renewal's `signin` event reach every device of the person's that follows the
renewal, and the page, whole: unlike Tailscale's page, withheld from all but the computer whose own start it is, it
signs in the controller's one GitHub login, not one computer's VM, which any of the person's devices may finish, and it
hands no device a token; an agent can neither ask a renewal nor follow another device's job, and a revoked device is
refused. Where no login is kept on the controller, or GitHub refused it, the renewal says so in a `signin` event of
GitHub's, state `wanted`, before it ends: under `--only github` at a terminal the client then asks a renewal with
`signin` too, the first sign-in, which waits on the person for up to `FLOW` (the one job that does), says its code and
GitHub's page and opens that page here; otherwise the VMs are left under NEXT STEPS (`aw login <names> --only github`),
no failure. A Ctrl-C cancels the renewal and stops the run. Before any renewal, `--only github` reads the fleet's
`github_auth` as the controller's jobs read it (`_github_off`): where it is off nothing more is asked and no device flow
starts, the run refused naming the setting (`GIVE_OFF`); where the renewal finds it off on every VM named the run fails
in the same words, and where on some alone those take the token and the rest are said off. A delivery that fails says
why on its line and in the job's log, and the machine's settings layer 2's step runs with carry the run's own, as a
configure's do (`reach.step_settings`: `vm_name`, `host_flag`, and `vm_repos` and `vm_push` from the record as the
place carries them; card L21l). `--only github` with no name signs the controller itself in (`_Queue.own`, card L8): a
login with no name already speaks of every VM's sign-ins rather than one's, and GitHub's is the one login the
controller keeps itself. It asks GitHub first by a check (`credentials.renew` with `check`, below), says so where
GitHub takes the login and starts nothing, and only where none is kept or GitHub refuses it asks a renewal with `signin`
and no name, its code and page said as above; with nobody to ask it leaves its line, an agent's device starts nothing,
and `github_auth` off refuses it as above. Where another run holds the renewal's lock, as a sign-in waiting with its
terminal closed does, the line that follows that run is said (`_why`, every refusal of a held lock alike). Any other `--only` with no name, or none (`aw status --only sign-ins` reads
every VM's), and `--set`, `--take-over-past` or `--detach` are refused with nothing asked. `--host` (card B6, the
owner's word: the page adds no sign-in the command line lacks) is Claude's sign-in alone, given to each `signin.start`
as its `host`, so a name two hosts hold is signed in on that host's VM, and each line the run says that names a VM
names the host by `host_flag`; with no `--only` it asks neither Tailscale's web login nor GitHub's renewal, which take
no host, and says so (`UNHOSTED`), leaving their `aw login <names> --only tailscale` and `--only github` lines, with no
`--host`, under NEXT STEPS; beside `--only tailscale` or `--only github` it is refused with nothing asked. So a status
read at a controller (`status_given.settings`) gives those two lines no `--host` either, the one exception to
`host_flag`'s rule, and a VM of a name two hosts hold none: its GitHub and Tailscale lines say why instead
(`status_inputs.TWIN`), from the names the controller last held on more than one host. A client is not a
computer in Claude's sign-in: its full page opens in no browser here, as `login_desktop` is the controller's setting
(Tailscale's and GitHub's pages do open here, as said above); the browser comes back to the client itself, not over a
forward: where the read gives the full page (card L21k) and the run is not itself over SSH (`SSH_CONNECTION`, where the
browser would be another computer's, as `_at_the_desk` has it), the client listens on this computer's loopback alone at
its port, `127.0.0.1` and `::1` where there is one, says the full page in `COMES_BACK`'s words, answers any request but
the attempt's own return 404, and posts that return, a `Secret`, as the complete's value, the code asked of nobody;
meanwhile it reads the terminal, its echo off (`INSTEAD`): a code pasted there is sent as the paste's would be, and
Enter alone goes on to the paste's prompt; Claude's refusal brought back, an OAuth `error` with the attempt's own
`state`, ends the wait at once, sends nothing and goes on to the paste (`ERRED`); a port held here, or no return within
`RETURN_SECONDS` (5 minutes), falls back to the paste, and a Ctrl-C there cancels the attempt as anywhere else; the run
is no declared run with a live view; the marker of a login made and Remote Control's start after it are not the
client's; and no VM's Claude state is read before its start. A computer reads it first and asks only a VM that wants a
sign-in; a client starts one on each VM named: a VM signed in already shows its page again (Enter keeps its login), one
the vault's API key signs is asked too, and one with no claude fails in the keeper's words. The controller's status read
is no stand-in for that read, since it may be older than the VM's state and a client has no way past a skip it would
make (`tests/unit/test_control_login.py`).

**`release` at a client (card L44).** The controller holds no command that writes or removes a marker, so the person's
computer releases a listed machine itself: `release` is one of `cli/dispatch.py`'s `AT_THE_COMPUTER`, and its handler,
`lib/claude_vm/control/client/released.py`'s `run`, runs J13's steps ([§16.4](4-engine.md)) through `engine/release.py`'s
`run`, under the machine's run lock, with the person's own sudo. Where the record names a controller, once the machine
is released, `told` takes it off the record's hand-over list (a hand-over left with none dropped) and its retire's
(`Retiring.finished`), and tells the controller by one call, `machine.released`, with the machine's name and identity
(`runner.listed_identity`); `machines.yml` stays the person's, never written. The controller holds the identity to the
name (`machine.identity` otherwise), has the key holder take that identity out of the hosts it files for the fleet key
(`host.released`, the service's alone: a listed machine's identity, never a VM's, sealed or not; `relay.unfile` takes
either form, while `host.unfile`, a job's grant's, refuses all but a VM's), and records the release in the audit trail;
a key holder that did not answer, or did not give its agent the fleet key again, is `machine.unfiled`, recorded too, and
nothing else (each `host.released` gives the agent the key again, filed or not, so a retry loads it where a reload
failed). The same call again answers the same. Admission gives `machine.released` to a device of kind `computer` alone
(`ROLES`, `KINDS`), never to an agent or the page, and asks no passkey: the release was the person's own. A list not
written is said with `release <name>` as the line that does it again, and a controller not told (unreached, refused, or
an agents' server's run, whose agent device is not admitted) with `release <name> --tell`; each exits 2, and neither
ever undoes the release. `--tell` (`told_alone`) tells the controller alone, reaching no machine and reading no
`machines.yml`, so a machine that no longer answers, or one taken out of `machines.yml`, is still reported; it is taken
only where this computer's record names a controller and lists the machine on neither its hand-over nor its retire's
list, and refused otherwise. A machine handed over (its marker this fleet's and the record's controller's) is released
only by its name typed, the marker naming a controller; at a client `--confirm=<name>` naming it stands for the typed
name, as destroy's does (`release.asked_by`, `CONFIRMED_GO`; card L44d), never an agent's, and a bare `--confirm` is
refused before any run (`tests/unit/test_control_released.py`).

**`deploy` at a client naming a listed machine (card L44b).** The person's computer adopts a machine new to the fleet
and hands it over in the same command, so no marker ever names a controller that cannot log in to it.
`lib/claude_vm/control/client/remote.py` hands a `deploy` that names a machine `machines.yml` lists to
`lib/claude_vm/control/client/adopting.py`'s `run` first (an agents' device's run is not: the controller's job refuses
it). `machines.yml` is sent before it, where the controller's copy is another, by `remote.client`'s one send for every
verb naming a machine (`remote.relisted`, `bootstrap._relisted`, the call `machines.listed`; card L44c, review 703's
M1), so the controller's record holds the machine before anything on it changes; a send that fails stops the run
before any machine, and `--check` sends nothing. Then `engine/deploy.py`'s own adopting runs for the listed machines named alone,
with a `Handing` (`AtClient`), the fleet opened with no vault key (`fleet.open_machines`'s `client`: the vault read only
where its key is there, and never written, so a host key's first use files it in this computer's known-hosts file
alone): J7's `y` (its question names the hand-over), J9's typed name (its marker to name the controller), `--adopt`
unattended and the host key's first use are deploy's own ([§16.4](4-engine.md)), and `--check` says the hand-over a real
run would make, a question only where it would ask one (review 706's L1). What a computer refuses of the command
before its run (`deploy.refusal`, `fleet.listed_refusal`: `--cores` beside a listed machine, and the rest) is refused
whole before the send, nothing asked (`adopting.refused`, review 706's M1). Before the question, the controller's scan of the machine (`machine.scan`) is compared with the host
key this computer sees; a machine the controller does not reach, or reaches with another key, is named (by its keys'
fingerprints) and changed by nobody. After the yes, in place of the marker's write, `adopted.one` hands that one machine
over under the run's own run lock: the controller's key line, the controller's proof (`machine.prove`, which files the
key held), then the marker written once by the compare-and-write, naming the controller; a proof that fails takes the
line out again and writes no marker, said with `aw deploy <name>` run again as the way out where the machine is on no
hand-over's list. The machine stays on the controller's copy of `machines.yml`, said unproved (`UNPROVED_HERE`; card
L44d, review 716's H1): it holds no controller key line, no filed host key (the proof unfiles it) and no marker naming
the controller, so the controller's own proof refuses it at each job, and no send narrows the copy, which would make
the next send a widening held for an approval. A computer joined to the controller, which keeps no bootstrap record,
keeps the digest the controller took in `listing.json` (`taken`), so it too sends `machines.yml` only where it
changed. A machine whose sudo asks a password fails the proof there (`sudo -n true`, `prove.UNSUDO`), its line taken
out. The proof's ways out are a computer's: `aw deploy <name>` where the marker names
the controller already (login's `AUTO_NOT_LET_IN`), and `aw release <name>`, then `aw deploy <name>`, where the
controller files another host key (`prove.OTHER_FILED`). A machine that opts in has its `aw-auto` account made without the controller's key, whose line only
the hand-over adds to `aw-auto`'s file, the account the controller proves (and its undo takes out; review 706's M3). A typed name's take then takes out a retired controller's lines and offers
another fleet's, as at a computer. The run configures nothing: every listed name the walk did not stop on (each handed
over, and each whose marker names the controller already, never one declined: review 706's M2) goes with the rest of the names, never `--adopt`, to the
controller's `deploy` job, which configures a listed machine typed by its name (card L44c, below); `--only
ssh-config` of listed machines runs here alone, the aliases being this computer's. A cancel at the adoption asks the
controller's job nothing, said with the line that asks it (`adopting.UNASKED_REST`, review 706's L2). The exit status is the worse of the two (`tests/unit/test_control_adopting.py`,
`tests/unit/test_aw_controller_lines.py`). `--detach` there (review 700's L7, card L44d) sends `machines.yml`, then
starts the same command detached (`runs/detached.py`'s `start`, `adopting.adopts`) as a computer's run is, a job of
this computer's whose log holds the adoption; that run (`cli/dispatch.py` begins it before the client's handler) asks
the controller's job of the rest detached inside its own job (`Handing.finished`, `AtClient.ask`; review 716's M2):
the job's ID, a refusal and an approval's wait are in its log, its exit status the worse of the two, an unattended run
opens no approval's page but says its line, and `aw cancel` ends the wait at once, saying the approval still waits
(`remote.asked`'s `stopping`, `UNWAITED`; review 720's L1). A verb is asked of the controller in the values its
operation takes (`remote.sent`): never the habits' own `default_vm` (`printer.HABITS_OWN`), which the service's one
decode refuses, so a verb typed with no names sends none and the controller's job reads that as a computer's handler
does (a deploy the default VM, a configure every VM; a destroy at a controller names the VMs it deletes; card L43's
third round). A client's detached run asks no vault key before its job
(the draft's `ready` is None where a `Handing` is given; review 720's H1), as its opening needs none; one refused before
its walk, or cancelled in it, asks the controller nothing and says the line that asks it (`UNASKED_REST`; 720's M1). A `--detach` naming no listed
machine asks the controller's job detached at once. A machine whose marker names the controller already is never adopted here, so its configure is the
controller's job's alone.

**`logs`, `settings`, `vault` and `host` at a client.** `logs` with no job, and `logs <job>` without `--follow`, ask the
controller's `logs` (`lib/claude_vm/control/service/listing.py`), which starts and writes nothing: with no job, the jobs
the caller may follow, newest first, 200 at most, each with its kind, state, start, end, the device that asked, its
command as the printer writes it from the job's arguments, and a verb's `host` and `machines` read from those stored
arguments (`hosted` and `names`, never parsed from the command): no host for a run of listed machines alone, which
has none, and of the names only those of a VM's pattern, in order, 400 characters in all at most, as the command is
cut; `None` and none for another kind, a sign-in's among them, and for arguments out of form. A device of kind `agent`
lists its own alone, as `job.follow` follows. Given `machine` or `host`, the operation's own arguments beside the
verb's, held to `vm_name`'s and `current_host`'s patterns, it lists a verb's jobs alone whose stored arguments name that
machine among their `names` (under the one fold, `patterns.named_vm`), that host as `hosted`, or both where both are
given, chosen in the store's query before the 200, so a VM's runs are not cut by others' (card B9); with a job, both
are held to their patterns and choose nothing. With a job, it answers that job's events from a byte offset of its
`events.jsonl` on, 128 KiB a page at most and whole
lines alone, with the next offset, a line longer than a page passed over, and a job past what the caller may
follow is `logs.unknown`, as `job.follow` refuses it. `client/logs.py` draws the list in `aw logs`' columns with who asked,
and a job's events as its run said them (a line said on a stream as it is, any other as `-v` says it), page by page to
the file's end (`--follow` and `--save` together are refused, nothing asked); with `--save` it keeps that copy in this computer's logs folder (`runs/textlog.py`'s, a new file
`<start>-job-<id>.log`, 0600, never through a link) and says where. Below the controller's list, `aw logs` lists this
computer's own runs, every job of its jobs folder (`client/logs.py`'s `own`, review 700's L8, card L44d),
and `logs <job>` or `cancel <job>` of one of them reads or stops it here (`remote.own_job`, `runs/listing.py`'s `logs`,
`runs/stop.py`'s `cancel`), never asking the controller. `settings` reads and changes the fleet-wide settings
the controller keeps in its store's `settings` table (`lib/claude_vm/control/service/settings.py`): `settings` answers
every one kept of the names `settings.set` takes (another row of the table, the saves' recipients, is never read
as one), and to a computer's ask (a bridge's device that is no agent's) that names a host in `layer` the layer its jobs
read narrowed to that host (`control/layer.py`'s `of`: the fleet's `settings.yml` with the rows kept over it, its
machines, and that host's own `settings.yml`; why where it is unread), which a computer's template repair is built by
(card L82), and to one asked with `fleet` the fleet's part of that layer alone, which a client's `login` asks its
sign-ins by (card L92); and `settings.set` changes or resets one row that `settings_verb.settable` takes whose home is the fleet's and
whose scope is not each host's, the value typed at the service as `overrides.typed` types it; a value with the shape of
a secret the vault holds (a GitHub token, `ghp_` or `github_pat_` and their kin, a Tailscale key, `tskey-`, an
Anthropic key, `sk-ant-`, an age key), as typed or once typed, is refused `setting.secret` and never kept or said back;
the Proxmox token's UUID, `vm_password` and the OAuth client's ID have no shape to refuse. The rules rest on the check before the
list is asked, the agents' with the asking device (by its kind and the caller's flag), held again where the approval
is spent and in the transaction that writes; a device of kind `agent` changes only a row its agents' server lets it,
and each operation names its MCP tool at the API (`settings`, `settings_set`; `Operation.tool`), so an agent is held to
that tool's refusals alone. A caller whose device no row holds unrevoked (revoked in flight) is refused
`method.not_admitted` there. Each change (outcome `set` or `reset`, naming the approval it spent where it waited for
one) and each refusal of `settings.set`'s own is an audit row in the transaction that checks or writes it, naming the
setting, never its value, and raised `api.Audited`, so the dispatch writes it no second row; the API's own refusals
before it (a verb's rule, a pattern, a missing `request_id`) are audited only for an agent, as for every operation. It
is an act of the list's (`Approvals.act` with the verb `settings`, the reason `setting`, run at the asker's repeat)
only where the list names the change, or an agent's device at `every_change` asks it (the reason `change`): a setting of
`approvals.LISTED`, or a role's option passed through (`listed_setting`), changed or reset, or one that widens
repositories under the opt-in; any other runs at once. `LISTED` is every name `control/job/verbs.py`'s `DEPLOY_REFUSED`
leaves to the fleet's settings (the repositories' and the GitHub App's widening names aside, which the opt-in lists),
with `tls_ca_file` and `github_app_api_url`, which decide whom the App's JWT is sent to: whatever gives a party what it did not have, a key or account that may log
in, a package, image or flag that runs as root, a login server, tag or route that changes whose a machine is or where
a secret goes, what a machine's agent may do unasked, or how a person's consent is taken, listed rather than refused;
a name `DEPLOY_REFUSED` holds that is neither listed nor widening (a program, file or ssh option on the machine a job
runs on) is refused `setting.refused`. `LISTED` is read only for the names `settings.set` takes: those of it that are
each host's rows (`proxmox_node`, `proxmox_pool`) or this computer's (`tls_ca_file`, `network_proxy`, `run_lock`) are
never taken here. The client (`client/settings.py`) shows the base's forms with the controller's values
as the fleet's layer (`Read`'s `layers`, `overrides.resolve`'s), this computer's client rows beside them, the vault left
unopened with a note and a row each host keeps said to be each host's, with no change line; `--value` and `--reset` of a client row write this computer's file as at a computer, and of a
fleet-wide one ask `settings.set`, typed here first, waiting for an approval as `control`'s words wait; `--host`,
`edit` and a row each host keeps are refused with nothing asked. The kept settings are the fleet's layer
(`lib/claude_vm/control/layer.py`, card L46e): the rows `settings.kept` reads, each one `settings.set` would take now
(so a row of `LISTED` took an approval, and a name `DEPLOY_REFUSED` holds that is neither listed nor widening, each
host's row, or no setting, is never read, however it was written), are read over the fleet's `settings.yml`, each
held to its row's type there and one it refuses left out; each host's `settings.yml` beside them, a host whose file
cannot be read refusing its own runs alone; and no row that may hold a secret, nor a value with a secret's shape, in
it. Each file is built from its mapping (`overrides.mapped`), never written as text and read again, so a value is the
file's own, a character outside the Basic Multilingual Plane and a float written with an exponent alike; the client's
`Controlled` reads the kept rows so too. `claude_code_settings` may hold a secret, so it never enters the layer: the
import puts it into the key holder's store (`keys/store.py`'s `MANAGED`, JSON's compact text of an object, 64 KiB at
most), and a job whose kind's grant reads it (`Allowed.settings`: a deploy's) asks it with `setting.get` as it opens its
host (`opening.managed`), each of its strings with a secret's shape struck from the job's events, one the store holds
none of left at its default (card L59c, `tests/unit/test_control_opening.py`). Nothing changes it at a controller
after the hand-over: no verb, page or device puts `MANAGED` (`settings.set` refuses a row that may hold a secret, a
device's puts are the vault's rows, and the computer's mode is refused once the mark names a controller), so the value
the import put stays until a card gives a way (review 685's L4). The layer holds
no reach key either: a host's address and jump account (`host.yml`) ride in the place argument of card L46c, the route
and ssh options at a controller with them as the controller's own rows. The service's own settings (the agents' cap,
the sign-in code's time, the App's opt-in) are read through it, the one host a setting is asked for read alone, and
`Jobs.launch` hands each job the layer as it stands in its inputs (`layer`, 256 KiB at most as JSON; the kept rows
alone where no fleet is opened), with the controller's own values beside it (`controller`, read from the client.yml
of the service's home, never in the layer): `network_proxy`, `tls_ca_file` and `vm_ssh_options` (`layer.ROWS`), the
hosts map's `vm_ssh_route` (`layer.HOSTED_ROWS`) and the machines map's `vm_ssh_options` (`layer.MACHINE_ROWS`), a
person's `IdentityAgent` among the options put aside (`layer.unsigned`: a VM signs through the job's relay), the inputs
written compact; from them the job works its settings out as a computer works them out from its files
(`Context.values` and `Context.settings`, `overrides.resolve` given the layer's two files and a `client.yml` of the
controller's own rows alone, every other row of this computer's at its default), so that a deploy reaches a VM by the
road a sign-in takes to it (review 695's L5, `tests/unit/test_control_layer.py`); the key check's and the App's making's settings are read
so, and the renewal's scopes and opt-in and the mint's opt-in where no `Reach` gives it (`github.fleet_scopes`,
`github.opted_in`). A job reads one inputs document: what a kind's plan gives beside its arguments (`Plan.inputs`, the
renewal's running machines) is written in it with the layer. A status read's settings are the service's `fresh`, worked out with
no vault (card L46j, below), and its job is handed the layer beside them. The fleet-wide
values each kind's last job was handed are kept (`settings_handed`), in the transaction that marks the job running,
and `settings` answers `stale` beside the values: each row `settings.set` takes whose value in the layer now is
another than a kind's last job was handed, with those kinds (`settings.stale`), so a reset is said as a change is; a
kind that has not run is not named. `vault` asks the
controller's `vault` (`lib/claude_vm/control/service/lists.py`), which starts and writes nothing: the entries of the
vault's closed list the key holder's store keeps, by name only (`Holder.held`, from the key holder's `status`; never an
entry of the key holder's own, the fleet key's or a token it minted, and never a value), with the fleet's hosts (null
while it reads none, which the client says in `host.unread`'s words), refused `vault.sealed` while the store is sealed
and `vault.unreached` where the key holder does not say. The client (`client/vault.py`) lists each secret of the closed
list set or not set, a host's token once for each host, with `--host` that host's alone, and with no `--list` a sentence
on why no editor opens. `vault <name>` puts one of the fleet's secrets: the process made undumpable first
(`vaultkey.undumpable`, as `control unlock` is before the passphrase), typed hidden at the terminal (`control.py`'s own
read) or read from `--file`, held to its kind, then its entry's approval asked through the service's `secret.replace`
(the entry alone, with a request ID) and waited for as `control`'s acts wait (`control._Acting`: the approval read
until a passkey approves it on the page, then the same request asked again, which spends it and has the service tell
the key holder `secret.approved` for this device and entry; stopped, refused or expired, nothing is sent), and only
then handed to the key holder's `secret.put` on the bridge's input channel, which the key holder admits from a device
of kind `computer` alone, once for that approval, and which never passes through the service; under `approvals_cli`
typed (card L33) the one typed computer's `secret.replace` from its terminal is approved there with no passkey, as its
other listed requests are, the owner's opt-in for that computer, and the key holder is told as after a passkey;
the value is on that session's standard input alone, never on a command line, and no line says it back. A send whose
answer is lost or stopped is said unknown: `--list` says set or not set, never which value, so it says to put it again.
`vault <name> --remove` of a name the key holder lets go (`keys/service.py`'s `REMOVABLE`, `anthropic_api_key` alone)
asks the service's `secret.remove` with the name alone and waits for its approval as a put does, then says it is
removed; a host's token (renewed by `init --host` at a computer), any other `--remove`, which names the one it takes,
and `--rotate` are refused with what each is at a controller, nothing asked, and a name with the shape of a secret's
value is refused without being said.
`host` asks the controller's `host`, the hosts its `Fleet` reads (`host.unread` where it reads none), and lists them by
name with how a run reaches one; a name made current, `--remove` and the hosts' document (`--json`, `--for`, `--host`)
are refused, nothing asked. Admission gives both methods to a device of kind `computer` alone (`ROLES`, `KINDS`), never
to the page. Not built: the report's approval before a put (the key holder takes a computer's put as it takes its
unlock), a host's removal at a client, and a device's default host (`tests/unit/test_control_client.py`,
`tests/unit/test_control_logs.py`, `tests/unit/test_control_settings.py`, `tests/unit/test_control_vault.py`).

**The editor's road to a machine at a client.** `lib/claude_vm/control/client/jump.py` gives a machine its alias in the
managed SSH config as `lib/claude_vm/engine/aliases.py` writes every alias, under its rules (one plain word, `ssh -G`
before the write, a `Host` of the person's refused): at its tailnet name where it has one, and otherwise at its address
with `ProxyJump` through the controller's jump account. The jump's own block (`aliases.Hop`, named
`aw-jump-<controller's ID>` and recording that ID as its origin, refused where a block of that name records another
host) offers the editor device's key first (`editor_key` in the client's state folder, the account's alone, or nothing
is written), checks the controller's host key under its ID in the state folder's `known_hosts`, and pins what a `Host *`
of the person's would otherwise give it (port 22, no jump of its own, no canonical name, no other known-hosts file,
`KnownHostsCommand` or DNS record, no shared connection, no agent or token, no forwards or remote command, `BatchMode`,
the client's keepalives), since a `ProxyJump` carries no key and the editors' own `ssh` reads the person's config. ssh
takes an option's first value, so these pins hold only where the managed file is read before anything of the person's:
with a jump, its `Include` must be the first line of `~/.ssh/config` that is no comment, and is added there otherwise,
even where a line further down includes it. `IdentityFile` and `CertificateFile` add up, so a key of the person's may
still be offered after the editor's. The controller's address is a name or an IPv4 address; one recorded as IPv6 is
refused in so many words. The machine is offered the editor device's key too, and checked under its identity in the
product's known-hosts file, where `jump.write` files the host key the controller's store holds for it
(`ssh/hostkeys.py`'s `file`), never under an address and never taken at a first connection: a machine with another key
filed there refuses the write, and one the controller gives no address and no tailnet name, or no key, is left out and
said, its alias kept as it was. The jump's account takes a session from no key (`MaxSessions 0`), and each editor
device's one line in its key file forwards to port 22 of that device's machines alone (`keyfiles.jump_line`), so at the
jump the editor's key opens nothing else; the same key logs in at the bridge as its device. That line holds the
machine's address when it was written: an address that changes (a DHCP lease) is refused at the jump until a rewrite of
the key files (an enrolment, a revoke, the service's start) writes the new one, and nothing rewrites it on such a change
alone; the alias goes stale with it until the client writes it again. `tests/unit/test_control_jump.py` holds the
blocks; the `controller` scenario runs `jump.write` as a client account, then VS Code's and Zed's own `ssh` lines
(experiment X67's) reaching a machine through the alias while the client's own connections to it are refused, the jump
refusing a session, another port of the machine and another host, and forwarding to the machine's port 22.

**`code` at a client** (card L21g) calls the writer. `lib/claude_vm/control/client/code.py` asks the service's
`machine.road` (`lib/claude_vm/control/service/road.py`, a computer's method) with the name and the editor key's public
line. The service first checks that the editor device of that key, not revoked, holds the machine (`keyfiles.held`),
and reads nothing before; a key that is no key is not held. A machine not held, or unknown in the newest status read
(`Fleet.road`), is answered `road.unknown`, so the key learns of no machine it was not given. The hold is by the key
given and by the device asking (card L21n): each agent's and editor's device keeps the computer device that enrolled it
(`devices.enrolled_by`, written by `device.enrol` as the asker; the store's CHECK holds that these two kinds have one
and no other kind does), and the road answers an editor's key only to that computer, another computer's editor key
`road.unknown` alike (`tests/unit/test_control_code.py`, `test_control_store.py`). A held machine with no address, or not running, is answered `road.stopped` with its state, which
the client says as the base's `code` says a stopped VM, or one with no address (L3).
For a held machine it answers the identity,
the address, the account (`vm_user`) and state, what its record keeps switched off (`switched_off`, as status's row says
it, each of the switch-off list's names), the machines the device holds, and the host key, which the service
asks the key holder by `host.key` with no grant. It asks only on this road and only for the held machine's identity, a
VM's alone; every grant keeps its own narrowing. The client runs the base's window (`engine/code.py`'s `window`, given
the client's `Opening`). Its find takes the road, and its reach writes the alias by `jump.write`, says it as the base's
alias step does (`aliases.said_written`: the connect line, and the Include line where `claude_ssh_config_include` is
off, which the `ProxyJump` needs), and reaches the machine with `ProxyJump` to the jump and the editor key, checked
under its identity. Its find applies what the road says the machine keeps switched off, as the base's find applies its
record's (`Opening._kept`), so the session copy, the carry and the window do no more at a client than at a computer.
Its job records the starter `code.run`'s does: `mcp` for one the agents' server started, which may then
`cancel` it, `detach` for any other detached run, `terminal` for one at a terminal. The session copy, the carry and the
window go over that road. The session notes carry the
controller asked (`code_client`), so they say what a client has: the controller's VM, the alias `aw code` writes again,
and the key the controller holds (M2). GitHub's device flow is held, with `aw login`'s line, since its count reads the
fleet's hosts, and a gh too old is said as the base says it (L7). A tailnet name is not given yet, so every alias goes
through the jump. `--take-over` is refused, since a run of the controller's on a machine is not read at the client
(`machine_claims` is not checked there; L8), and an agents' server is refused `code` in its own words (L6). Before the
write, the client's own aliases through this controller's jump are taken out where they are departed: for a machine
the device no longer holds. A block of another controller's, which another fleet on this computer may hold, is never
taken out, as the base never removes another fleet's block (review 650's M1); a device that holds nothing gets
`road.unknown` before anything is read, and its blocks are left to the verb that leaves or retires the controller
(L11). A block written by hand is never read as one of these, and a standalone fleet's prune reads them as recorded
elsewhere and removes none, saying a client's `aw code` takes them out (`tests/unit/test_control_code.py`). `cancel`
with no job is refused in its own words, since the controller runs more than one.

**The base's verbs as jobs.** `deploy` is a kind of job (`names.DEPLOY`, `lib/claude_vm/control/job/verbs.py`) that runs
the base's own engine, never a copy of it: `engine/deploy.py`'s `parsed`, `asked_of` and `walk`, the reading and the
links a computer runs, on the host the job's reach opens for the run with the run's `--set` words (`Reach.opened`), the
engine's run it works under registered with the job. A stop asked of the job is the run's first Ctrl-C: its
`cancelled` and `stopping` set, as `runs/attached.py`'s ladder sets them, so a workflow sees it between its steps and a
blocking call in a thread is woken; the job's ladder leaves the walk to its own end within its grace, and past the
grace waits on while the run holds a shield (`Context.shield`: a clone or a deletion already sent), as a computer's
grace does, the unit's own limits bounding it. An agent's job (the service writes `agent` into its inputs, beside an
approval's) runs as an agents' server's run does (starter `mcp`), so a VM it makes is marked as an agent's. The service
names the host at the ask (`hosted`): the one `--host` gives, else the fleet's one host, refused `deploy.unhosted` where
it holds several and `deploy.unopened` where it holds no fleet, and says `many` where the fleet holds several, so the
run's header and summary name the host as at a computer. A deploy whose every typed name is a listed machine runs on
no Proxmox host whatever hosts the fleet holds, as a computer's does (`verbs.ALONE`, the
computer's `machines`; L43's fourth round): its job opens the machines alone as `fleet.open_machines` does
(`opening.Fleet.opened`), its locks are each machine's row alone, and its grant is `machines`'s, to which the key
holder gives no host's row (`Holder._granted`: an owner no host may be named is nobody's); in a fleet with no host, a
deploy naming any other name, a VM's, is refused in words (`deploy.hostless`). The job takes the base's locks
(`runs/lock_sets.py`) under names of the host's: its VMs (`vms:<host>`) exclusively where it names none and for
`--only template`, else shared beside each VM it names, exclusively (`vm:<host>/<name>`, case, `-` and `_` alike); the host's base template, shared as a clone
holds it and exclusive for `--only template`; and a `--check`, as the base's dry run, nothing. Its grant is that host's:
its change token and every value of the vault a deploy reads, never the Tailscale API's credentials, which only a
release reads; nothing else of the key holder's. A job takes by `--set` only the settings of its verb's allow-list
(`verbs.py`'s `SETTABLE`, by verb: what neither runs a program, chooses where a secret goes, nor loosens a check), and an
agent's job only those of them an agent may change (`mcp/confirm.py`'s `ALLOWED`); every other setting is refused
with its reason (`REFUSED`, by verb too: a program, a file or ssh's options on the controller, where the vault sends a secret
(`ROUTED`), the repositories, the host and its template, who reaches the VMs, what runs on them, and the guards).
`deploy --only ssh-config` is refused: its whole effect is this computer's aliases, which a job would write into its
own home on the controller. A machine machines.yml lists is configured by the job where it is typed by its name (card
L44c): the service reads its copy of machines.yml (`Fleet.listed`) once as it admits the job and fixes the typed
listed machines' identities in the job's arguments (`verbs.NAMED_MACHINES`, review 703's L2), so the locks hold
each one's row (`jobs.machine` of its identity, the row its sign-ins and its scan and proof take) exclusive in place
of a VM's, the job's inputs name the same identities, and the job's grant names
it among its hosts (`verbs.reached`), which the key holder takes for `deploy` alone (`Allowed.listed`): a listed
machine's key is read for a grant that names it, as a VM's is, and the walk adopts it at the controller with no
write of its marker (`marking=False`; one whose marker names no controller is refused, `MARKED_AT_THE_COMPUTER`).
The walk decides as the control VM, never as a client: each `adoption.party_of` it reaches (the adopting walk's,
`--check`'s, and `adoption.kept`'s by `Decided.own`) takes as its own the control VM's ID the service handed
(`deploy.controlled`, `paths.Handed.controller`), never the handed record's alone, so a machine handed over goes on
(`EQUAL`) and any other is refused in the control VM's words, asked nothing and handed nothing (card L46s, its ruling
(3)); a job handed no own ID, or one its record does not name, decides nothing and says so (`deploy._owned`, `UNOWNED`). A machine that opts in to `aw-auto` is
reached as that account from the first read (`deploy._acting`), the one its hand-over put the controller's key line
on (`machine.prove` logs in as it, `Opened.listed`): its marker, its account made whole as itself with the active
controllers' lines kept (`deploy._handing`), its system layer and layer 2's acts as root, and layer 2's other acts as
the machine's own account through `aw-auto`'s sudo (`Configuring.person`, `remote.person_command`), never a login as
that account, which takes no key of the controller's; `--remove-key` reads and takes the key off that account the same
way (`keylines`' `person`, `remote.helper`'s), and `aw-auto`'s own files after (review 708's H1). A Proxmox VM with an
automation account is configured at a controller the same way (`Configuring._change`), reached once, as that account,
which alone holds the fleet key after the hand-over, never again as vm_user, which holds none (card L43's third round);
and once the VM is taken (`aw control take`, the service's `layer.TAKEN`), common's include that gives the automation
account `vm_ssh_public_keys` is skipped (`common_automation_user_taken`, handed by `wiring.role_variables`' `taken`), so
the take's "fleet key alone" holds after every configure. A destroy at a controller takes the same rule (card L88, with
F23 and L20d; `destroy.through`): it reaches a VM whose record names an automation account as that account, and its save
(`export.save`, its `tar` run as vm_user through `remote.person_command`, so the files stay vm_user's) and its release
(`release.Machine`'s `person`) act as vm_user through that account's sudo; nothing logs in as vm_user, and a refused
login's words name the account tried and the fleet key (`destroy.FLEET_KEY_REFUSED`), never the ssh-agent of a computer.
At a computer nothing changes. Where `aw-auto` is
not made whole as itself there is no second try (`deploy._automated`). A machine the key holder files no key of is never a first use
here, `--check`'s neither: it is refused with the way a computer of the fleet hands it over
(`deploy.UNKEYED_AT_CONTROLLER`, its ruling (5)), and one whose key changed is said with a release and a hand-over
again from a computer of the fleet (`configure.REKEY_AT_CONTROLLER`), since the controller replaces no machine's key. The job signs no listed machine in (`deploy.signing`, with no
terminal and no `--attended`): its sign-ins are the sign-in jobs' (its ruling (6);
`tests/unit/test_control_opening.py`).
A listed machine is never sent the fleet's sudo password: one whose sudo asks one is never handed over (`machine.prove`
runs `sudo -n true`, review 663's M6); the job asks no `vm_password` where every name typed is listed
(`opening._left`), sends a listed machine's sudo none (`configure.sudo_password`), and one whose sudo starts asking
fails at its run lock, which sends none either, naming it and the way out (`runlocks.LISTED_ASKS`, `runlocks.Held`;
review 703's M2, 709's L2); its layer 1 is given no become password, so no `common_user_password` either, and one with
passwordless sudo off is never started, said (`configure.LISTED_SUDO_OFF`, review 709's H1). A listed machine the
deploy chose and did not type, a lock its name would
take never having been taken, is refused before the host is opened, no secret asked, by one sentence naming the line
that types it (`verbs.LISTED`): the default VM's (a `--set vm_default_name` over the layer's) or, for a configure
naming none, with `--check` or not, every machine the file lists. The walk's `listing` refuses any left the same
way (`verbs._listing`; a template's stage reaches none). What a computer refuses of the names typed first
(`fleet.listed_refusal`) is refused here as there. The
job reads the text of the controller's machines.yml the service hands in place of the file its home lacks
(`paths.Home`'s `handed`), which the service has held to the file's shape, so a malformed one is refused naming the
controller's file; one handed none, or one or an alias file past `layer.EACH_MOST`, is refused, a deploy alone
(card L58, below; reviews 670 and 676). A VM to create whose name no alias places, while the fleet has another host,
is refused then too (`fleet.unasked`, the sentence `_elsewhere` says once the host is opened).
A job writes and removes no machine's marker, which at a fleet with a controller the person's
computer alone writes: `--adopt` is refused before the host is opened, and the walk, asked with `marking` false
(`deploy.py`'s `Asked`), refuses at its start a machine it would adopt (the write at `adopting`) or whose unfinished
adoption a whole configure would finish (`configure.py`'s `_finished`), changing nothing on it; a deploy reaches no
removal (`release.py`'s alone). Its first event, `run.declared`, carries the run's declared stages, title, host, check
and start (`control/job/drawn.py`); each line the run says on standard output or error is a `run.said` event of its
stream, and the run's own events follow, its end with its exit status, each event numbered one writer at a time
whichever thread writes it. The client draws them with `runs/live.py`'s view
as the run is drawn at a computer and exits with that status, drawing nothing after it, so a deploy says, draws and
exits at a client what `deploy` does at a computer with no terminal, its refusals before the run among them (a refused
opening of the host said as one, though before any view, where a computer has drawn its summary); a job that declares
nothing is drawn as `-v` draws a run, a line an event. A `lock.held` on a host's base template is said as the golden
image's build on that host holding it, which ends by itself, where the holder is one, and else as a run of the holder's
kind. Under the GitHub App's opt-in, a job asked with `--repos` refuses a VM the fleet holds by the time
it runs, unless the approval that admitted it named that VM (the job's `approved` machines, from its inputs), since a
first list was admitted on a fleet read at the ask (the opt-in asked of the service as the job runs,
`github.opted_now`). Likewise a `deploy --start` admitted with no approval, since each VM it names was found running
at the ask, reads its VMs again as it runs and refuses one no longer running (`verbs.STOPPED`, by its name exactly as a
run takes it), nothing started, and its way on waits for the status read that finds it stopped; one an approval
admitted, or a `--check`, goes on (card L59c). A deploy no approval admitted is handed no start at all (`verbs.py`'s
`_unstarting`: `--start` taken off both plans, and `create.Plan`'s `kept_stopped`), so a VM stopped after that read
is left stopped, and no stopped VM the run did not create is started, a repair (`proxmox_vm_force_update`) or a VM not
yet provisioned either: its provision fails with `create.KEPT_STOPPED`, which names the `deploy --start` that waits
for a person's approval (review 685's H1 and M1, `tests/unit/test_control_verbs.py`, `tests/unit/test_aw_create.py`). Production runs it on the host a job opens (`opening.Fleet`, card L46k, below), each of the fleet's
name guards seeing what a computer's run would (card L58, below; `tests/unit/test_control_verbs.py`,
`tests/unit/test_control_opening.py`).

`destroy` is a kind of job on the same frame (`names.DESTROY`, `verbs.py`'s `Destroy`): `engine/destroy.py`'s own
reading (`listed_of`, `confirm_refusal`, `how_of`, `title_of`, split out of `destroy()`, which calls the same) and
`delete` on the host its reach opens, the host named at the ask as a deploy's is (refused `destroy.unopened`,
`destroy.unhosted`, `destroy.host_unknown`); production opens that host as a deploy's (`opening.Fleet`, card L46r,
below). Every destroy waits for a person's approval, so the job runs only on what
one approved: it refuses, before it opens anything, a job that names no VM, whose inputs give no approved machine whole
(name, identity and VMID: `Context.machines`), that carries no typed names, whose typed names (`confirm`, the approved
names) differ from the VMs given - in the base's own words - or that names a VM no approval named. In the fleet's
home and before its host is opened, a machine machines.yml lists is refused as a computer refuses it
(`listed_of`, on the machines.yml text the service hands, a home handed none refused; `Destroy.homed`, as a deploy's),
the VMs named beside it kept; so a destroy reaches no machine's marker, whose removal is `release.py`'s alone. Then `delete` reads each VM
as at a computer and holds it to the identity and VMID approved under its name
(`How.held`, `held_refusal`; names taken with case, `-` and `_` alike): a VM renamed or made again since the ask is
refused by name and nothing is deleted, and the base's second look holds each VM to that read until its deletion. The
release, a name two VMs carry and the interlock are the base's run, under the job's grant: that host's change token,
`vm_password`, `github_token` and the Tailscale API's credentials, which a release reads (none of them asked with
`destroy_release` off but `vm_password` for a save, `opening._left`), and the hop's key, asked only where a VM takes the
hop, nothing else of the vault; its grant is opened with the machines its approval names
(`verbs.APPROVED`, `Allowed.handed`), so `host.key` hands their keys alone, and a release reaches each VM on the route a
deploy's settles, signing through the relay. The Tailscale device's siblings are the VMs the service's newest reads
found on the fleet's other hosts, handed to the job (`layer.VMS`, `paths.Handed.vms`, `destroy._elsewhere`), a host
whose VMs were handed counting as read whether or not its files were; for a host whose VMs no read handed (never read,
or its newest read said a VM unread that the service holds none of: `Opened.missed`, review 713's M-a), the node is
logged out but the device is not deleted, and the person is told to delete it by hand (`release.UNSEEN`), since one of
that host's VMs may join under the same name (review 707's H1). A controller keeps no SSH alias of a VM, so the aliases
stage is skipped and says the person's next `aw code` there, of any machine the controller gives them, takes the alias
out (`aliases.forget`; `aw code` of the deleted VM would be refused its road). Each VM said gone is taken out of the keys the key holder files (`fleet_keys.unheld`,
`host.unfile`, which a destroy's grant answers for its approved VMs alone), so the fleet key signs for it no more; one
that stays filed is said and fails nothing. Its identity leaves the VMs taken (`fleet/taken.py`)
only once the job has closed, for each VM it said deleted that its approval named, never before (Q10; the service's
`_untook` on the jobs' `ended`, made again for each closed destroy at the service's start, `_start_untook`;
`tests/unit/test_control_destroy.py`). A
save at a controller is sealed, never written out: the service gives a destroy the age recipients the store keeps
(`saves.recipients`: the enrolled computer's key and the recovery key, `Saves.keep`) as its own argument `sealed`,
whatever the client sent, and with `destroy_save_sessions` on and none kept the job refuses before its run, nothing
deleted. Its `--set`
allow-list is `destroy_release`, `destroy_save_sessions` and `destroy_allow_unrecorded`, the last never an agent's;
every other setting is refused with its reason. A stop is the run's first Ctrl-C, as a deploy's: a VM's stop is
followed with the run's `stopping`, which leaves it stopped and not deleted, and a deletion already sent is waited out
in its shield, past the grace, then said. Its locks are the base's (`machines`): the host's VMs shared beside each VM
it names, exclusively, the lock a sign-in of that VM holds too (`verbs.placed`), so the two never run at once
(`tests/unit/test_control_destroy.py`).

The save itself is the base's ([§16.10](10-guest.md)) with its folder replaced by a sealed file (`export.seal`, `How.sealed`): the
helper's list on a first line, then the machine's `tar` of it, walked under `unpack`'s bounds with nothing written and
piped through age to the recipients into `save-<n>.age` in the job's folder (`Context.created`, `0640`, the service's
group), its record `save-<n>.json` beside it and a `job.saved` event naming the save `<job>-<n>`, its size and digest
(`control/job/verbs.py`'s `Saves`). A save that fails drops its file and keeps the VM, as at a computer; a sealed save
holds 4G of files at most (`export.MOST_BYTES`), so a controller's `destroy_sessions_max_size` past it is refused
before anything is deleted; a sealed file a job ended mid-save left with no record is removed when its job is
settled. The service (`control/service/saves.py`) lists the saves waiting (`save.list`), sends one down the bridge's
`bulk` channel, which a computer alone is admitted to, as a line of its name, size and SHA-256 and then its bytes, and
removes one (`save.collected`) only for the SHA-256 of what it seals, which a computer knows only by opening it; a send,
a removal or its refusal, and the recipients kept are each one audit row. At the client (`control/client/saves.py`) a
destroy collects each save its job said where the state folder holds the key (`saves_key`, age's identity file of one
key: `key_of`), into this computer's own `destroy_sessions_dir` (`root`, held as a destroy at a computer holds it): a
save's name held to the service's form before a path is made of it, fetched into a file of its own, refused past the
most a sealed save of 4G may be or for a digest that differs, opened, and unpacked by `export.unseal` with the base's
bounded unpacker into `<vm>-<time>/` with `sessions.json`, and then removed on the controller. A device without the
key says each save waits, and a key there but unreadable says so; `aw control sync` at the computer that holds it
collects every save waiting into the same `root` (card L18j: `client/control.py`'s `sync` word;
`tests/unit/test_control_saves.py`).

**The scheduled export** (card L24). Each day the scheduler starts a job of the kind `backup.export`
(`names.EXPORT_BACKUP`), its row put at the service's start where missing (`service/backup.py`'s `put`), and put again
due now each time `saves.keep` keeps the keys (`due`). The keys are kept at the hand-over's recovery-key step, before
its last step writes the fleet's record naming the controller, so that first export carries no such record and a
take-over refuses it (card L43's finding 29). So the row is also made due now wherever the fleet's record names a
controller with no hand-over under way and was written after the newest export not failed began (`again`, by
`fleet.json`'s time, `Opened.handed`): at the service's start and at each change of the fleet (`main.rows`), so the
export after the hand-over follows its record at once, never a day later. It takes no lock, so nothing the fleet
runs refuses it. At the ask the service reads the recipients the saves are sealed to, the
computer's key and the recovery key, as the job's own `sealed`, never a caller's, refused `backup.export.unsealed` where
none are kept, and removes the exports waiting past the newest six, so that seven wait with the new one, each an audit
row (`backup.pruned`). A save counts as an export only where its job's row in the store is `backup.export`, never by its
record's word alone (`Saves.waiting`), for the prune and for `save.list`. Before the job starts, the service backs the
store up beside itself (`backup.sqlite`, `Store.backup`, checked by `quick_check`), keeps the time and the check, and
copies it into the job's folder (`jobs.Plan.handed`, `handed.sqlite`, `0640`, the service's group), which the job's
settling removes; a start cancelled there, as the scheduler's deadline does, is watched and settled all the same
(`launch`). The job (`job/backup.py`) refuses it past `MOST_STORE` (512 MiB) by its size, before a byte is read, checks
it in memory alone (`quick_check`, then `audit.breaks` and the trail's last sequence and hash), asks the key holder for
its store's document on its grant (`store.export`, ciphertext alone), and makes one archive of the base's export format
([§16.9](9-fleet.md), mode `controller`: `manifest.json`, `service.sqlite.gz`, the store gzip packed, `keys.json`,
`audit.json`, `vm_host_keys`, the public host key the key holder files under each VM's identity, never an adopted
machine's (`keys/relay.py`'s `filed_keys`, card L99), and the fleet's folder as the controller holds it), sealed in
memory to the recipients and written as the job's save `save-1.age` with its record, kind `export`: nothing but
ciphertext reaches its folder. The folder (card
L78) is the service's to read: the export's plan hands it in the job's inputs (`Backups.inputs`, `layer.FOLDER`), each
file's text by its member's name (`layer.folder` over `export.folder`: `fleet.json`, `settings.yml`, `machines.yml`,
each host's files, `hop_keys`, `taken`), within what a job is handed; one that cannot be read whole, holds a file
that is no UTF-8 text or a value with a secret's shape (the layer's rule, so never in the job's inputs: the file and
the setting named, never the value; review 714's M3), or beside a fleet's record the service refuses (review 714's
L1), is said instead (`layer.UNFOLDED`) and the job fails with it (`backup.UNFOLDED`), never an export with part of it
or none; a controller that holds no fleet's folder yet hands none. So after a hand-over the export alone rebuilds the
fleet the controller holds - its list of machines and relists, the VMs it took, its hops' keys - which the computer that
rebuilds it may hold older or not at all, every listed machine's host key left to that computer's `control` to prove
again (the rebuild, below); the hand-back carries it too where it is handed, and is written without it
where it is not (review 714's L3). A store past `MOST_STORE` writes none, in a sentence naming the
bound. The bound was sized from review 609's growth probe, about 470 bytes a job and 384 to 1,100 scheduled jobs a day
for none to ten minted machines: some three to eight years to the bound at the scheduled jobs' rate alone, and half that
to the attention list's item, which names the store's size against it from half the bound (`store.large`); the store's
retention (above) keeps it far below. A trail that breaks is exported as it is and the job succeeds. The check goes on
past each break, the row's stored hash the next one's anchor, and the last row it breaks at and how many are said in an
event (`backup.broken`), which the attention list keeps as one item by that row (`audit.broken`): a dismissal holds for
each export after that finds the same last break, and a row changed after it is an item of its own. Health's last backup
is the newest export job that ended, its ID, state and end, with the copy's time and check and the store's size against
the bound. `save.list` gives an export's kind and when the export's row is next due (`next_export`); `aw control sync`
collects it into the computer's `control_export_dir`, in neither the fleet's folder nor a git work tree, fetched as a
save is, opened by the base's reader with `saves_key` and kept whole as `export-<time>-<save>.age`, never over a file,
then removed on the controller by the digest of what it seals; with no folder named, each waits and is said to
(`tests/unit/test_control_backup.py`). Where the newest export it collects carries no fleet's record naming the
controller (`restore.fleet_of`, the take-over's own check), it says the export was made before the hand-over, that the
take-over refuses it, and when the next is due (`EXPORT_UNFLEETED`). A control VM made again from it is the rebuild's,
below.

**A controller rebuilt from its export** (card L24b). `aw control --rebuild <file>` makes a lost or broken control VM
again from an export collected here, never a second copy beside one that runs. `remote.py` hands it to `bootstrap.py`'s
`control` at a computer whose fleet's record names the controller, over every host of the fleet as the hand-over goes
(card L24d); `rebuilt.py` refuses it where the record names none or hands the fleet to another, or where
`bootstrap.json` names no control VM (it runs at the computer that made or last rebuilt the controller); opens the file,
a plain file alone, by `restore.py`'s `opened` with the computer's `saves_key` alone (the base's reader, mode
`controller`: the store unpacked within its bound and checked by `quick_check`, its schema this program's, its trail's
last row and hash the head `audit.json` carries, and `keys.json` of its form), which this computer's device must be a
computer of, and whose fleet's folder must hold a record naming this controller with no hand-over under way
(`restore.fleet_of`, card L78: an export taken before the controller was handed the fleet, or another's, is refused,
and one whose record or a store it numbers is newer than this program reads in a sentence of its own, `NEWER_FLEET`); and asks the old controller a `hello`: one that greets, refuses or speaks another schema answers, and the
rebuild is refused with nothing asked; only a connection that never reached its ssh (refused, timed out, no route, no
name) is no answer, and any other loss refuses it with what was said. `opened` serves the rebuild and L25's take-over of
a dead controller; L19c's hand-over reads a fleet's export by `export.read_digested`, as `init --import` does, and the
retire its hand-back, a controller's export, the same way (`control/client/handback.py`, where a file sealed with a
passphrase, as the fleet's export `aw control` writes before its hand-over is, is refused as no controller's export,
naming `aw control sync`'s: `SEALED_BY_PASSPHRASE`, L43's sitting). As the administrator, the run reads the old control VM by the VMID and mark the record keeps, before the record is
replaced: one that runs refuses the rebuild, and one stopped is set not to start at boot (`onboot` 0, its one change; it
stays protected, the person's to remove), which the plan before the yes says with the export and where its trail breaks.
After the yes the old pin for the address is dropped, the record keeps the export's digest (`rebuild`) and the old VM
(`old`), and a run again with the same export goes on from it, the old controller never asked again. The control VM is
made, its release installed, as for the first; each host's token the old controller held, the fleet key and every
device, passkey and recovery key are the export's (a host added since has its token from the vault, below), so there is
no store, computer, passkey, approvers or saves step and no VM is handed over. No export carries an adopted machine's
host key (card L99), so the last step puts each machine this computer's `machines.yml` lists on the record's hand-over
list (`bootstrap._owed`, written with the record naming the controller, after the pools' marks), its key line and marker
standing, and says so (`REPROVING`, the plan before the yes `on.REPROVED`, and NEXT STEPS); it names each machine only
the export's `machines.yml` lists (`bootstrap._theirs`, from the restore's folder), which this computer cannot reach,
with what to do (`THEIRS`: its entry copied here from `machines.yml` at the computer that adopted it, as the export
is sealed and the rebuild keeps its folder in memory alone, review 748's L4; the review's end, or `aw control` run
again, proves it where this
computer holds its host key, and one it holds none of is named, `UNFILED`, for `aw deploy` at a terminal to file
before `aw control` run again; its name is said only in a machine name's form, `machines.named`). Card L98 keeps such
a machine listed and named until it is proved: the last step puts it on the hand-over list beside this computer's and
keeps its name in the bootstrap record (`bootstrap.THEIRS_KEPT`); while it is on that list and this computer's
`machines.yml` lists it not (`bootstrap._waiting`), the file is not sent (`_relisted` says `LISTED_KEPT` and sends
nothing, so the controller's copy, the export's, keeps it), the hand-over does not take it off the list
(`_unlisted`), and the run ends failed. Once a run sees this computer's `machines.yml` list it, it leaves the record's
`THEIRS_KEPT`, this computer's from then on as `retire.MINE` makes a joined machine the retire's (review 748's H1):
proved, it leaves the list; one never proved (off, wiped, another host key) stays on it as any of this computer's
does, and taken out of `machines.yml` it leaves as `UNLISTED_NOW`, the next send narrowing the controller's copy, the
person's own act, said. A machine this computer took out of its file since the export cannot be told from one adopted
elsewhere and is held alike until listed here. The rebuilt
controller's review admits no job, so `aw control reviewed`, once it has ended the review, goes on to prove each as a
run again of the adopted machines' hand-over (below, `client/remote.py`), one not reached staying on the list for
`aw control` run again, which a second `aw control reviewed`, none owed, names (`client/control.py`'s `UNOWED_LISTED`);
a run before the review, `aw control` or an `aw deploy` that adopts a listed machine, is refused at its first scan or
send, nothing changed, with the review's sentence that names `aw control reviewed` (`handing.Reviewing`,
`transport.told`, `adopting.AtClient.seen`). The rebuild's record keeps the take of the record it replaces, the VMs
handed and the import (`bootstrap._take_kept`, review 745's L7), so a first hand-over's list emptied after the rebuild
ends in the VMs' take and the vault's removal as before it. A list to the controller
the record names shuts no road back: the rebuild run again after a stop, a rebuild of a controller lost again, the
take-over and the retire each pass it (`rebuilt.controller_of`, `take_over.planned`, `retire.planned`), the retire's and
the take-over's record dropping it (`retire._recorded`) (card L99a, `tests/unit/test_control_bootstrap.py`). The `restore` step (`handover.py`'s
`restored`) takes its JSON line, then exactly the document's, the packed store's and the fleet's folder's archive's
bytes it names (`rebuilt.framed`, the archive within `export.MOST_TOTAL`), the folder read back alone (`export.folder_read`) and checked by `fleet_of` against
the request's controller before anything is done, and orders review 609's M2: the key holder first, its `keys.json` written where it keeps no store (a marker, `imported`, naming the
digest; a store made from another export refused), the key holder restarted, and the store opened by the passphrase,
whose first unlock opens every secret it keeps and makes its recipient afresh from the identity (`keys/store.py`'s
`hold`: an export's document carries none, nor the machine slot or GitHub's login), then re-keyed by root before the
machine slot is made (`_rekeyed`, §16.11's rule 5, card L74); then the machine slot, the keys and
the status reads' new token as the store step's; only then the service's store, unpacked, checked against the head again
and cleared (`restore.cleared`: page sessions, enrolments, push subscriptions and approvals no job spent removed, the
setting `devices.review` owed to this computer's device, the digest kept as `import.digest`, a trail row
`controller.import`), written whole where the service opens it (`store.PATH`) by a rename with the service stopped; a
store that keeps that digest already is not written again, and one that cannot be read refuses the step. Then each
VM's host key the export carries (`vm_host_keys`, read by `restore.opened` and sent as the request's `hosts` by
`rebuilt.framed`) is filed for the fleet key where the key holder files none for that VM, one it files already left as
it is, never refused (`handover._kept_host`, card L90): so the rebuilt controller's status reads inside every VM its
earlier self held and its deploy reaches them, before the service starts, as the hand-over's import files them. Last, root
keeps at the key holder the device and the recipient the request names, this computer's and the key to the saves that
`rebuilt.read` opened the export with (`computer.keep`, as the hand-over's saves step keeps them), so that the rebuilt
controller's hand-back is wrapped for the computer that rebuilt it; a run again keeps them again (card L73). Once the
key holder is open, and before the service's store is written or anything kept, on a first run and a run again alike,
the export's store is checked against its head and both against it (`restore.kept_for`): the device a computer not revoked and keyed (`reviewer`), the recipient one its saves are
sealed to (`saves.recipients`), so the kept computer is the export's, never the request's word alone. A new control
VM's service has never started, so its unit's `StateDirectory=` has not made the service's folder: the step makes it as
the unit does, 0700 and the service account's, in the folder the role makes, and leaves an existing one as it is; the
store written there is the service account's, 0600, so that the service starts on it (card L46o). Beside it the step
keeps the control VM's own ID, the controller the fleet's record names, which its request carries (`record.SELF_FILE`,
0600 and the service's, as the hand-over's import keeps it), so that every job is handed it and judges the pool's mark
by it; where it is not there the mark is refused, never passed (card L72). Before it, the step puts the export's fleet's
folder in the service's state folder as the import does (card L78): staged beside it (`.fleet-importing`), the service's,
renamed in place of any folder there, then a marker naming the export's digest (`fleet-restored` in the key holder's
folder), so a step stopped before the marker puts it again whole and a run again after it leaves the folder as the
service has it since; a new control VM, which holds none, so holds the record, `machines.yml` and the rest the lost
controller held, and its jobs open the fleet (`layer.files`, `opening.home`, never `UNHANDED`)
(`tests/unit/test_control_restore.py`). Each host added since the hand-over (`REBUILD_ADDED`) goes in that folder with
this computer's files of it, which the old controller never held - its `host.yml`, `settings.yml`, anchor and its
hop's key lines, as the hand-over's import takes them (`rebuilt.added`, folded over the export's by `rebuilt.folded`;
review 714's M1) - so the rebuilt controller serves it; one whose `host.yml` is not there or a file of which cannot be
read is left behind, said in the plan (`rebuilt.ADDED_UNREAD`), its token never given and its pool's mark never
changed (`ADDED_HERE` refuses the rebuild where it is the control VM's host). Once the restore step answers, this
computer keeps the digest of the export folder's `machines.yml` as the one the controller took (`imported_machines`,
review 714's M2), so the next `control` sends its own list where they differ. The tailnet
step is given the old full name (`name`): a node joined under another, the old device still holding it, is logged out
and refused, its removal in the tailnet's console said; under it, the service is started. The controller's new host key
is pinned again here and in each of this computer's agents' folders; every other computer copies it, as the run and the
guide say. The record is marked (`handing`) before the last step, so that one sent and not answered is sent alone by a
run again, and once that step is answered `rebuild`, `handing` and `old` are dropped, so that a later rebuild asks the
controller again. Until the tailnet step answers, this computer still dials the controller's old name and checks the
old host key under its ID, so a rebuild stopped before it leaves a controller this computer does not reach (a name that
resolves no more, a host key that fails, no answer): where the record names a rebuild (`rebuild`) and no `tailnet`,
every client command that loses the controller says so, whatever ssh said, and names `control --rebuild` to run again
(`transport.unreachable`, card L90, review 734's M1). The restore's request, its VMs' host keys among them, is one JSON
line within the step's bound (`handover.REQUEST_MOST`, some 460 VMs' ed25519 keys); a longer one is refused at this
computer, its size and the VMs said, never sent (`bootstrap.OVERSIZED`). While `devices.review` is owed, every caller, the page and the bridge alike, is answered only for the
review (`admission.REVIEWING`: the devices' list, a revoke, a passkey's removal and their approvals, the approvals that
wait listed and one refused, `devices.reviewed`, and `status`, which reads the attention list), every other request
refused `devices.review` and given to audit, the
client naming `aw control reviewed` in its refusal of a verb, of `code`'s road and of `control`'s later words alike
(`transport.told`, card L90); the attention list and the page say so, and the page asks nothing else meanwhile, so that a load writes no refusal.
`devices.reviewed` is the bridge's, and ends the review only for the computer the setting names, by its own key (`aw
control reviewed`), never at the page by a restored passkey; that computer is not revoked while the review is owed
(`device.reviewer`), so that the review can always end. The old control VM is looked for on the host the record keeps it
on, by that host's administrator, whichever of the fleet's hosts is current, that administrator checked before the yes
for `configure`'s rows for `onboot` too (`OLD_WRITE`, `VM.Config.Options`, `CALLS_OLD`) where it is another host's; one
on a host the rebuild does not reach goes on, that VM neither looked at nor changed, and the plan before the yes names
that host and VMID and asks the person to keep it down, deleted or never started; a VM at its VMID without its mark is
said as another's and left as it is; it is set not to start at boot before anything is made, so that a refusal there
leaves nothing made. Over several hosts each host is signed in to before the yes, gets its own new status token in the
restore step (`audit_token@<host>`, its `token@<host>` the export's), and has its pool's mark named at the last step,
the current host's first, as the hand-over's; a stop between two hosts' marks is finished by a run again, the old
controller never asked again. A host that does not answer at its sign-in before the yes (`engine/init.py`'s
`Unanswered`: no connection, or none in time; a certificate that does not verify, `Untrusted`, is the host's answer and
refuses the rebuild, as a refused login or a refused first read does; a password login sent and given no answer in time,
`Unknown`, is refused too, which fails closed) is said (`UNANSWERED`) and left behind only on the person typing its name
(`LEAVE`, else `KEPT_BACK`): nothing is made or named there, its mark and tokens stay as they are, the old VM there is
said as `OLD_HOST`, the plan names it (`BEHIND`), and the record keeps it (`behind`), so that a run again leaves it too,
never signing in there; once the controller answers, the person takes it out of the fleet there, never at a client. The
hosts read now are compared before anything is asked with those the old record kept (`old.hosts`, as `HOSTS_CHANGED`
compares): a host under a kept name at another Proxmox refuses the rebuild by name (`REBUILD_MOVED`); a host added since
is said (`REBUILD_ADDED`) and named for the rebuilt controller only with its own `token@<host>` from the vault, given in
the restore step; where the vault holds none, `engine_host`'s `opened.connect` refuses the rebuild before anything is
asked, `fleet_token`'s `UNTOKENED` standing behind it; a host gone is said as `LEFT_BEHIND`. GitHub's sign-in is asked
again at the page, as no export carries it (`tests/unit/test_control_restore.py`,
`tests/unit/test_control_bootstrap.py`).

**`control`'s later words at a client.** `remote.py` hands `control` to `client/control.py`, one word at a time; the
verb's row (`schema/words.py`, with the fleet's lock, one row with L18's bootstrap below) gives `unlock` and the
fields `add_device`, `update` and `reboot`; at a computer whose fleet's record names no controller the row's handler,
`bootstrap.py`'s, hands them to `computer`, which refuses them with nothing asked, and at a client the bootstrap's
options (`MAKING`) are refused as the controller made already, and `--retire` as L25's, before anything is asked of it
(`tests/unit/test_control_bootstrap.py`). `unlock` reads the passphrase at standard input's terminal with its echo off
(`fleet/vault_verb.py`'s read), refuses with nothing sent where there is no terminal or nothing was typed, and hands it
to the key holder's `unlock` of the slot `passphrase` on the bridge's `input` channel, on the client's master: the
passphrase is only ever on `ssh`'s standard input, never in an argument, a line said, an event or a file
(`tests/unit/test_control_words.py`). `--update <version>`, `--reboot` and `--add-device <kind>` are the service's
`controller.update`, `controller.reboot` and `device.add` (`lib/claude_vm/control/service/controller.py`), seated for a
computer's device through the bridge alone. Each is an act of the service's own on the approvals' list (`Approvals.act`,
the verb `control`, no job), the one way such an act is made: `approvals.RUNS` says by its reason when it runs, at the
approval (`approval`, a device revoked from the page, L35's, whose approval runs it and answers the approver) or at its
asker's repeat (`asker`, these three, whose answer the asking computer needs), and neither road runs the other's
(`tests/unit/test_control_controller.py`): the first ask writes its approval and answers `approval.required`; the client
says the approval once and reads it with `approval.read` every 3 s, which writes no audit row, until a passkey approves
it on the page, which marks it `approved` for a fresh approval's time; then it asks again with the same `request_id`,
which consumes it and runs the act once, and a later repeat is `request.reused`. Where the approval expires, or the
repeat names another, the client stops, saying nothing was done (exit 1), and never waits on a new approval. A Ctrl-C
between asks exits 130 and leaves the approval to expire unsigned, or unrun once approved; one while a request is
unanswered, or after the passphrase is sent, says it may still be done. The service then sends the updater its one
request (`update` with the version, or `reboot`, each with `wait`), relaying its sentence, its refusal in the updater's
words (`controller.refused`, said so at the client), an updater never reached (`controller.unreached`) or one whose
answer was lost after the request was sent (`controller.unanswered`); an update restarts the service before it answers,
so the client opens its connection again, for up to 300 s, and holds the run to the release `hello` then says: another
release says the update did not take or its updater still waits, the journal saying which. `device.add` takes a kind
(`passkey`, `phone`, `computer`, `agent`, `editor`); for an agent's alone (`enrolment.approve`), its `approve`,
`every_change` or `destructive_only`, the default, kept on the link's row and written on the device's, so the passkey
that approves the device added signs which it is (`aw control --add-device agent --approve every_change`, and
`aw mcp --approve every_change` at a client for the device it enrols, which with a device it holds the controller lets
in is refused, nothing registered); and, for a computer alone, the `name` the new computer takes (of the
key files' form, `enrolment.name` where it is given for another kind or missing for a computer, `enrolment.taken` where
a device or a live link holds it), all refused unasked; a passkey's is refused unasked too (`enrolment.node`) where the
asking computer has no tailnet node, since its link opens from that node alone, and that refusal is the passkey's alone
(L35c): a phone's or a computer's link is opened by the new device itself. It names the device (the asking computer's
own for a passkey, the name given for a computer, else the kind and eight hex digits, of both the client's and the key
files' forms) and answers a single-use link, `https://<the control VM's name>/enrol#<token>`, of 128 bits (a phone's or
a computer's `https://<the control VM's name>/join/<handle>/#<token>`, below), with a comparison code, good for ten
minutes and five tries: a row of
`enrolments`, the one table of the page's first-passkey link (L35), whose page reads and spends a passkey's rows alone,
keeping the token's SHA-256 alone, the device it is bound to (the passkey's own, or the computer that asked, which alone
may spend a keyed link), the code, the tries, when it was made and when it ends, and of this card's the `kind` and, for
a device still to make, its `name` and `approve`; a row past its time or its tries is deleted, and a link spent is
deleted. `device.set` changes an agent's device's `approve`, an act on the list run at its approval (`approval`), so a
person's passkey alone changes it, and refused `device.not_agent` there for any device but an agent's not revoked.
`device.enrol` takes that token and an SSH public key held to the key files' form (a key of another device refused, a
try counted): it writes the device's row, has L8's writer rewrite both key files from the store and pushes the devices
to the key holder, so the key reaches `sshd` only once the device is enrolled; where the writer fails the device stays
enrolled and the answer says so (`enrolment.unwritten`), and a push that fails goes to the service's fault, the answer
saying the key holder is not yet told (`pushed`). A passkey's link is said, with its code, to open in this computer's
browser, from its own tailnet node (the passkey it makes may be a phone's, through the browser): a passkey's enrolment
is the controller's page's (L35), and `device.enrol` refuses its token, counting no try; it refuses a phone's or a
computer's too (`enrolment.passkey`), which it never spends, counting one of that link's five tries. An editor's link
is spent by a computer with an SSH key alone (`enrolment.keyless`, a try counted): the road answers an editor's key to
the computer that enrolled it, and a phone, keyless, never asks the road (card L21n).

**A second device: the one-time link** (card L35c, the owner's choice of 2026-12-17). A phone's or a computer's link is
asked from a device already enrolled and approved with its passkey, the approval naming the kind and a computer's name;
only then is it minted, with a QR code of it on the page (`segno`), and the row keeps a `handle` of 128 random bits,
the path's, beside the token's SHA-256, the token itself in the fragment alone. The page's guard admits a node of a
person's that no device holds to that link's own paths alone, `/join/<handle>/`, its stylesheet, its module and
`/join/<handle>/open`, and only while the row lives; every other path stays refused to such a node, and a handle that
is not a live row's is refused as any stranger is. The new device opens the link once: its open posts the token
(`/join/<handle>/open`, with a computer's SSH public key, ed25519, made there), and in one transaction the token is
compared, a wrong one counted (`join.unknown`, the fifth try ending the link), the kind held to the key (`join.kind`),
the node held to be no live device's (`join.node`; a device's own node asking is `join.device`, but a pending
device's, which the open ends, below), the key to the key files' form and no device's (`join.key`); the device is written with its node (a phone a computer with no SSH key, as
L35's first passkey is, a computer with its key), the link deleted, spent at its first use, and a first-passkey link
of L35's bound to the new device is minted with the same comparison code, so the new device's browser goes on to
`/enrol` and enrols its own passkey there. A token no live row holds, an enrolment's (`enrol.unknown`) or a join's (`join.unknown`), is
answered with what to do (L35, L35c, found live): one load of the page spends its link, so it is never reloaded, and a
fresh one is `aw control --add-device passkey` at the computer the passkey is for, a phone's or a computer's
`--add-device phone` or `computer` at a computer already enrolled. A computer's open answers the controller's host key too (`join.host_key`
where it cannot be read, nothing spent), has L8's writer rewrite both key files and pushes the devices, as
`device.enrol` does. On the new computer, with the fleet's folder copied to it, `aw control --join` reads the link at
the terminal, makes the key, posts it over HTTPS to the link's host (the page's origin, verified by the vendors'
certificates) and, from an answer held to form, writes the client's state folder, `controller/`, whole (its
`controller.json` with the fleet's controller and the link's host as its address, its key, its `known_hosts` of the
host key under the controller's name), or nothing; where the answer is lost it says the computer may be added and how
to revoke it (`tests/unit/test_control_join.py`). The approval, the link's making (`join.link`), its use and every
refusal of it (`join`, with the node) and its expiry unused (`join.expired`, audited by the next sweep of the links)
are audited, the token never; a link ends at its first use or ten minutes, whichever comes first, and with the device
that asked for it: a link is read only while that device is not revoked, and a revoke deletes its links. An agent's and an editor's key is made at the
client (ed25519, by `cryptography`) and enrolled by the link at once: an agent's in a state folder of its own,
`controller/agents/<device>/`, of the client's three files, which `client/state.py` reads; the editor's as
`controller/editor_key`. The client holds the answer to the kind asked and the device's name to both forms before it
makes a path, and removes only what its run made, where the controller refuses the enrolment (`enrolment.*`); where its
answer is lost or another's, it keeps the key and says where, and how to revoke it
(`tests/unit/test_control_controller.py`).

**The agents' server at a client** (card L30a). An agents' server's run is never the computer's device: `tools/mcp`
gives every run it starts `state.AGENT_DEVICE`, the agent device `aw mcp` registered it with (`--device`), or none, and
`remote.client` then reads that device's own folder, `controller/agents/<device>/`, in place of the computer's, or
refuses the verb with nothing asked, naming `aw mcp`, where the variable names no device or that folder is not whole or
names another device. So its runs ride that device's own master and reach the service as a device of kind `agent`,
`caller.agent` set by admission's own attach: it approves nothing, and its listed requests wait for a person as any
agent's device's do. `aw mcp` at a client (`client/agents.py`), one at a time by the computer's folder's lock
(`runs/locks.py`'s `folder_held`), registers the server with the newest agent device whose whole folder is there once
that device's hello is answered; where the controller refuses it there (`transport.Lost`'s `refusal`), or none is here,
it says why and enrols one by `--add-device agent`'s road, behind a person's passkey, the page opened as for that
command; an unreachable or skewed controller is said and nothing enrolled. It opens no vault, its runs being the
controller's. With a device the server asks no `host --json`, which only a computer's files answer: `deploy` and
`destroy` take the host as given, and its `hosts` tool is plain `aw host`, the hosts' names, which the agent's seat
holds. Its `destroy` sends no `--confirm` and shows no dialog: the names are typed on the approval's page, behind the
passkey, the one exception to the dialog's code (the repository's MCP rule). A job's `approval.required`, which a
person's run waits on with its page opened (card L33, below), an agent device's run neither opens nor waits on: it is
said in one line with the approval's ID, its link and the server's `approval_read` tool, and the run ends refused, the
approval returned (`remote.awaits`); that tool runs `aw control --approval <id>`, which reads it once with
`approval.read`, as the device, and says a spent approval as nothing started. Its `settings_set` of a setting the list
names is answered the same way, never waited on (`control._Acting`'s `wait`, `control.Unwaited`), and the client's set
says its change as the base's write does under `--json` (`wrote` or `reset`, `now`), which the tool reads. Its `release`
is refused before its dialog, a terminal's, and its instructions and tools' descriptions say the controller's road
(`mcp_serve.DEVICE_INSTRUCTIONS`, `mcp_runs.DEVICE_DESCRIBED`). A job the controller started is the run tool's result,
its ID and the line that follows it, since no folder here holds it (`cli/mcp_runs.py`'s `Controlled`). A folder put
under `controller/agents/` by hand, a copy of the computer's own among them, is taken as the device it names: whoever
can write the account's files is the computer already, and through a shell at the computer an agent is the computer, the
approvals' list and the job's `--set` check holding it there (`tests/unit/test_control_agents_server.py`): an agent's
job gives only the switch-off list, each setting only as the value that does less (`schema/switches.py`, `_unset`;
`vpn=none` among them for an agent's deploy alone, since `vpn` is refused in any other run's `--set` here;
`tests/unit/test_control_verbs.py`).

**The control VM made: `bootstrap.py`** (cards L18 and L18b). `aw control --address <ip>/<prefix> --gateway <ip>`,
at a computer whose fleet names no controller, makes the control VM (`names.CONTROL_VM` unless `--name`) on the current
host's `proxmox_node`, a full clone of the base template (`proxmox_template_vmid`, or the template `proxmox_template_custom` names, card L18d:
judged before the `yes` by the template stage's own `foreseen` on the host opened as a run opens it, with the fleet's
vault and `fleet.json`, before the administrator is asked, so that a guest there that is no usable template - a VM no
build marked as its own, a cut build's whose run still runs, a container, another node's guest, a template not this fleet's - is refused with the stage's
sentence, as `deploy` refuses it, its way on naming `control`'s own line to run again; where the stage would build it,
the build and its route said in the question, root's SSH or, on the seed route, the token, and a template of the
fleet's that differs said to be removed and built again at its ID; after the `yes` a line says the build has begun and
where its text log is, `ensure` builds it, as `deploy --only template` builds it, and the control VM's VMID is asked of
Proxmox only then; a build cut short is removed and finished by running again on either route, and on the SSH route a
run again also removes a cut build's VM its own run could not remove, card L18g), in no pool, so that no verb of the fleet's ever counts, changes or destroys it (`pve/outside.py`'s calls, [§16.5](5-pve.md#165-pve--the-typed-proxmox-client-and-the-one-table-of-privileges)). Its
values are held to their forms before anything is asked (an IPv4 address, a name Proxmox takes); a run without a
terminal asks nothing, and `control` offers no `--detach` (`Verb.detach`: a job that asks at the terminal it was
typed at), its row a job's (`changes`) for the bootstrap's run. Under the fleet's lock the administrator
logs in as `init` asks one (`engine/init_api.py`'s `signed_in`, its refusal said), its privileges are checked on `/`
against `CONTROL_CALLS`, the plan is said with the VMID it takes (where the template is built first, that it is
asked once it is built), and only a `yes` goes on. The run is drawn by a live view of its own, as `init`'s is
(`runs/live.py`, [§16.8](8-runs.md)): the template's stage, passed over where the template is usable; each report
said above its region as it comes, the second approver's way among them; a run's sentence, where it ends short, said
above it too, before the summary, and in its text log; a `no` as the person's answer (`Context.decline`), exit 1, and
never as a failure; what a hand-over or a rebuild leaves to do NEXT STEPS' lines as well, and its last words after
the summary (cards L53 and L61, `test_control_bootstrap.py`). Each step reads what is
there first, so a run that stopped anywhere is run again, and each is said as it is done: after the `yes` and before the
clone, the VMID and the plan (its host, name, node, address, gateway, name server and TPM) are filed in the client's
state folder (`bootstrap.json`, 0600, in `controller/`, 0700) with a random mark the clone's `POST` writes into its
notes, as `create` ties a clone to its job ([§16.4](4-engine.md#164-engine--the-workflows-one-module-a-verb)), and a
run again giving another plan, at another host too, is refused before anything is written (`prepared`'s `Differs`),
unless the person drops the kept plan for it: asked with both plans said (`REPLAN_ASKED`), or given `--replan`, and
refused naming `--replan` otherwise (card L46y, from X19). `replanned` refuses, before any read and nothing changed,
where its hand-over began: a store, a VM handed or a hand-over under way (`UNDROPPED`), or its store step sent to its
control VM (`storing`, which the record takes before the store or restore step is sent: `MADE_FROM`). It reads the
kept VMID through the administrator of the host the record names, the run's own or one signed in before the plan is
looked at, whose rows of `REMOVE_CALLS` (configure, stop, delete) are asked there too (`CALLS_REMOVE`); where the run
signs in to no administrator of that host, it is refused (`UNPROVEN`; review 675's H1). It lets the plan go where
nothing of it is made there. A guest at its VMID without its mark (another's) is never touched; one with it that is
not the record's control VM, on its node, in no pool and no template (`_unlike`, which `_judged` says it by too), and
named as its plan, or that cannot be read, is refused (`UNPROVEN`). The record's own control VM is removed only once
the person confirms it (`REMOVE_ASKED`; a no, or no terminal, refused: `UNREMOVED`), and only after the run's `yes`,
whose plan says it (`REMOVES`), and its export: `removed`, through that host's administrator, turns its protection
off, stops it where its own status (`current`) is not stopped and deletes it with its disks (`pve/outside.py`'s `stop`
and `delete`, rows of `CONTROL_CALLS`), each call sent at a read that shows it the record's still and refused
(`Changed`) where its configuration changed since; a read after a change that does not show it so ends it, saying what
was done (`HALF_REMOVED`; card L54). Then the run plans afresh, a new VMID and a new mark, and deletes nothing of
the record before its `yes`: `_record` replaces it then, carrying its `keyed_export` mark and a rebuild's digest and old
control VM, so a run that ends before its `yes` leaves every later `--rebuild` as it was (review 664's H1 and M1).

Every hand-over is exported first (card L19a; review 607's M1: a fleet with no VM too, since card L19c's controller
imports it), so that a hand-over stopped anywhere leaves a fleet the person rebuilds. The vault's key is opened once,
before the `yes`, for the host's token and the export alike (`vault_key`). Before the `yes` the export's place is
`--export`'s file or one in the person's home folder (`aw-fleet-<the fleet's ID's first eight>-<the time, UTC>.age`,
`export_target`), held to `fleet/export.py`'s `checked` (never there, in the fleet's folder or in a git work tree:
`UNEXPORTED`, which names `--export`, with nothing made), and the plan names it (`EXPORTING`). Right after the `yes`
its passphrase is asked twice, hidden (`EXPORT_UNTYPED`, `EXPORT_UNMATCHED`), and `fleet/export.py`'s `write` writes
it, the one export of D14 that `aw init --import` reads, before the bootstrap key, any template build and the clone,
so that nothing of the fleet or Proxmox changes first (`EXPORTED`, said with the run's last lines). A write refused
stops there (`EXPORT_REFUSED`). `bootstrap.json` keeps its place: at once where it is there, else as it is first
written, so a run stopped between the two writes a second export when run again. A run again before the last step
whose `bootstrap.json` names an export that is still there writes none and names it (`EXPORT_KEPT`, whatever its
`--export` says); one moved away is written again, its passphrase asked again. A run again with the hand-over under
way, from which machines change (card L19), asks nothing of it, writes none and names it
(`tests/unit/test_control_bootstrap.py`). A run again judges the
guest at that VMID by its own configuration, never the listing's lagging name: a clone's lock is a clone under way,
waited out as `create` waits, 600 s at most, the run's stop heeded and the listing's lag of 15 s waited after the
clone's `Exists`. A VM whose notes carry the mark is the control VM, whatever its name; any guest at a VMID this run
filed itself, a container, and a VM with neither the mark nor the plan's name are another's: nothing of it is changed,
the record is given up and said so, and the next run plans a free VMID; the record keeps what `_record` carries
alone (`_carried`: the export's mark, and a rebuild's digest and old control VM, so a rebuild run again after the
listing's race still knows the old VM: card L64). One named as the plan but on another node, in
a pool, a template or unmarked, and one whose node does not give its configuration, is refused, the record kept. The
configuration is written only where it lacks
the plan's (the static `ipconfig0`, so no DHCP answer re-points it, `nameserver`, the bootstrap account
`names.BOOTSTRAP` with a key made here, `onboot`, `protection`, the guest agent, `backup=0` on every disk, since a
backup would carry the store (Proxmox takes none on `tpmstate0`, so every backup holds the TPM's state, from which the
machine slot, below, does not open without the disk), a `tpmstate0` volume on `proxmox_storage` unless `--no-tpm`, and `SIZE`'s cores and
memory, X17's trial size of 2 cores and 4 GiB, where it has fewer); its disk `proxmox_vm_disk` is grown to `SIZE`'s
16 GiB before its first start; it is started where it does not run; cloud-init's
`/var/lib/cloud/instance/boot-finished` is read through the agent every 2 s for 300 s at most, as `pve/agent.py` waits
(Proxmox's refusal, a read out of time and a connection refused or reset are "not yet", a VM not running is not
waited on); and only then is its
ed25519 host key read through the agent (`/etc/ssh/ssh_host_ed25519_key.pub`) and pinned in the state folder's
`known_hosts` by its address, another key filed for that address refused (the file's line for the address alone is
read, review 552's L6: step 7 files the controller's own line beside it). A clone this run sends drops that address's
line first, so a kept plan whose VM was deleted pins its clone's new key, every other line kept (card L46t, from X19),
and files it again where the clone finds a VM there after all (`Exists`, review 664's L1); a VM the run did not clone
keeps the refusal, which names that address's line alone and `ssh-keygen -R` to remove it,
never the file: `client/state.py` refuses every later run without it once the fleet names a controller. The administrator's credential - the password, the one-time code, the ticket and its CSRF value - is held in
memory for the run alone: nothing written to the control VM's configuration, which cloud-init hands it, nor to the state
folder holds it (`tests/unit/test_control_bootstrap.py`); each host's login is kept for the run, in memory alone,
and closed at its end, so the last step asks no administrator while Proxmox still takes the ticket (card L46v, from
X19: `renewed`, below). From step 4 on, control's half after the control VM answers is module-level (card L60):
`_half` binds its steps to a `Half`, whose `Where` gives the fleet's home, its Proxmox hosts (none at a fleet with
none, card L20g, where no host is signed in to or marked), the vault's key, the hosts' logins kept for the run and
whether the current host holds the controller (`holds`, false for `control --on`, which asks there only the last
step's calls), and returns the steps the Proxmox part calls (`Halves`). The Proxmox part both roads drive is
module-level too (card L20h): the hosts' places (`places`, `audit_taken`), each host opened and its pool's mark read
(`hosts_opened`), each administrator signed in (`signed_there`, `signed_elsewhere`, `left_there`), the fleet tokens
and the audit tokens (`fleet_tokens`, `audit_tokens`, `host_secrets`), the fleet's VMs listed (`handing_over`) and the
plan's lines of the hosts and VMs (`handing_lines`). Then step 4 installs
the release this program runs (its `release.json` and `release_signers`; a checkout, which has none, and a release of
a repository that is no `https://` address, which the control VM could not clone, are refused before anything is asked)
by the updater's own road: one `ssh` to `names.BOOTSTRAP` at the address, by the route a run settles for the host
([§16.4](4-engine.md): `engine/routes.py`'s `way`, settled before the yes: under any route a jump of the person's own,
from their `vm_ssh_options` or their ssh configuration, kept, that configuration then read for it; else nothing more
where the route is direct, and through the host the hop's `ProxyCommand`, its login and a forward made first, the hop
made sure of again before the `ssh`, with no configuration read but for a jump), its `ssh` the host's `ssh_executable`
and its port named, with the bootstrap key alone, the pinned host key, no master and nothing forwarded first on its
line, runs as root (`sudo -n`) the distribution's `python3 -I -S` on a
stub that writes the updater and `names.py` sent on its standard input into a folder of its own and runs the updater's
`first` on the request sent with them. `first` runs only before the hand-over: once the hand-over's mark
(`names.HANDED`, card L18c's) stands it refuses, naming `control --update`. Under the updater's lock, it takes the
computer's tag where `current` names none, the same or an older one, and otherwise the release `current` names (review
538: a newer release, which an update refuses, is installed here, its whole plan applied); refuses while an update a
crash cut short stands, which only the controller's own update finishes, and while a job runs, naming its unit, but
the service's own status read (card L88a), which it waits for, `READ_WAIT` at most (a read's longest deadline and its
unit's stop), its answer then saying it waited (`updater._idle`): a running unit is a read where each job folder
under `names.JOBS_STATE` whose `unit.json` names it holds `inputs.json` naming `names.READ_STATUS`, both the service's
account's, a method the scheduler alone asks, as no seat of `admission.table` holds it; a unit no `unit.json` names
yet (the starter writes it once the unit has answered) is looked at again, `NAMING` at most from its first sighting,
its unit's start bound, but only while a read's folder names no unit yet and its `inputs.json` is younger than
`NAMING` (a read whose start failed leaves such a folder for retention). A read still running at the bound, or any
other job beside it, is refused as before, nothing installed; installs git
where the machine has none, as Ubuntu's minimal cloud image, the default template's, has none (card L46m: `apt-get
update`, then
git alone, noninteractive, dpkg's lock waited for up to `APT_LOCK`, a failure said in apt's words naming git); checks a
kept release again, or fetches the tag as an update does (`_fetched`: the signature against the
computer's signers, then `_synced`'s walk, every file root's alone); runs the release's own role by its own
`ansible-playbook` from its own `roles/` and `lib/`, so that the plan is made from the release installed and never from
a checkout, with a play and configuration of its own, whose task makes `current` where none is (a first install); and
otherwise only then makes `current` name it by one rename. The control
VM's name (until `controller.json` keeps the tailnet's, which a run again's step 4 sends: card L18j) and agents' bridge
are placeholders until the hand-over gives them, the owner's interface is the one that
holds the address, so that the firewall admits this SSH and the next, and `controller_listen` is none. A refusal is said
as what was made stays; a busy updater and an answer lost, as what a run again goes on from: run again, `first` changes
nothing
(`tests/unit/test_control_updater.py`, `molecule/controller/`'s `installs`).

The hand-over's first steps (card L18c) follow, each one `ssh` as step 4's but running, as root, the release `current`
names (`python -I -m claude_vm.control.handover <step>`, `lib/claude_vm/control/handover.py`), its request one JSON
object on its standard input alone, which holds every secret, and its answer one line. Before the login a host whose token
ID is `outside.AUDIT` is refused, naming it (control would delete the token the fleet runs on, and `audit_token` itself
refuses to), and before the yes the host's token is read from the computer's vault (none there is refused, naming `aw
vault`). After the yes the store's passphrase is
asked hidden twice at the terminal, and only then, with the login still open, the status reads' read-only token is made
as the administrator (`outside.audit_token`: `outside.AUDIT` of the host's token user, with privilege separation,
`PVEAuditor` on `/`, which separation narrows to the user's own; where one of that name is there, each grant naming
it is taken away (`acl_delete`: Proxmox's token delete leaves a token's grants in `user.cfg` and warns of them on every
read), then it is deleted and made again, so that a stopped run leaves no secret good that nothing keeps and no
setting or grant of another's is taken). The read settings name that token (`status_given.settings`' `token_id`), and
the key holder keeps its secret as `audit_token@<host>`. Step 5, `store`: the store made with the passphrase
(`slot.add passphrase`) or, where it is made, opened by it (`unlock`, a passphrase that does not open it refused, the
key holder's backoff said with its seconds, and an unlock too busy to try said as busy); the machine slot made where the plan has a TPM and none is;
`keys.make`; then both tokens put (`secret.put`, `token@<host>` and `audit_token@<host>`). Step 6, `tailnet`: HTTPS
asked first, with what Serve's certificate puts in public logs (a no stops the run: the page, and every passkey with it,
needs it); then `tailscale status` read until it is neither `NoState` nor `Starting` (30 s at most), and the key,
single-use, tagged and pre-authorised, which the person pastes, hidden, asked only from a settled `NeedsLogin` with
no `HaveNodeKey`, as the guest's own step takes it: a node with a login (`Stopped`, `NeedsMachineAuth`, an ended login),
a `NoState` or `Starting` still there at the bound, and a status naming no state are each refused by name and never
given one (tailscale#19501). A hidden answer of the wrong shape, the key or either passphrase's first (`_hidden`), is
asked in the same run `ASKS` times in all, each refusal's shape shown before it is asked again (`shape`: its length
but a passphrase's, the prefix an auth key begins with, and each character its kind refuses by place, kind and code
point, never the text: X19 saw five pasted keys refused, unexplained), at the terminal alone, through `ask`'s `shown`,
in no event, record or log, since a passphrase pasted at the key's prompt would be kept by its shape (review 664's M2);
then it ends as before (`UNKEYED`, `UNTYPED`). An answer whose every refused character is a control character (an
arrow key's Esc sequence, a Tab: `_keys_alone`) takes none of those tries: it is said (`REKEYED`) and asked again
however often, since keys typed out of habit at a hidden prompt ended L43's sitting's run (card L43's third round);
Enter alone still ends the asking. `runs/ask.py` takes a
hidden answer without a bracketed paste's markers (`tui/choose.py`'s `PASTED`), which a terminal left in that mode adds around a paste;
a key typed before the question, as after a menu, is flushed by the question's change of mode. The key is sent to `tailscale up --auth-key=file:/dev/stdin` and never put on a command
line, written or kept, and no Tailscale API credential asked for; after `up` the state is settled again, and one not
`Running` is refused saying the key was given; a node joined with no tag is logged out again and refused; then Serve to the page's socket where `serve status` names none. Each step reads what is there before it acts, so a
stop at either is finished by running again (`tests/unit/test_control_handover.py`,
`tests/unit/test_control_bootstrap.py`). The `controller` scenario sends every step but the restore over the
bootstrap account's SSH as `control` sends it, on a container whose `tailscale` is the stand-in
(`tests/molecule/fake_tailscale.sh`), after the tailnet's step from the computer's own node behind the control VM's
`tailscale0`, with a stop and a refusal at each and a run again, and the two passkeys a browser's stood in through the
page's guard and WebAuthn (card L18l; [§11.3](../testing.md#113-the-playbook-scenario--just-test-system)).

Step 7, `computer` (card L18f), enrols this computer as the controller's client, and from it on the bootstrap's `ssh`
goes over the tailnet, directly whatever route the host's VMs take (through the host, whois would name the host's
node): to the first IPv4 address step 6 answers, the host key still checked as pinned by the LAN address, with no
configuration of the person's read; one that does not answer is said as this computer not reaching the control VM
over the tailnet, which it must be on as the person, its policy letting it reach port 22. First this computer's
client folder is made whole in the state folder's `controller/` (control/client/state.py's form): the device key
`key`, ed25519, made in process where it is not there; `controller.json`, naming the controller's ID
(`fleet/record.py`'s `new_id`, made once and kept), its tailnet name, and this computer's device (its host name's
first label in lowercase letters and digits, or `computer`, kept), written again at each run; and the host key filed
in `known_hosts` under that ID too, which is what the client's transport checks (`HostKeyAlias`, review 582's item
5). Then the step runs as root with the address its connection came from (`handover.PEER`, `SSH_CONNECTION`'s first
word, which sshd sets and the computer cannot, expanded by the account's shell): `tailscale whois` names the node, a
person's alone (a tagged node, or an address that is no node, is refused; control's plan refuses a computer whose
own `tailscale status` is not a person's node before anything is made, `bootstrap.noded` by guard's `own`, card L18f,
the enrolment's whois then the rule's one judge where no `tailscale` is on its PATH), and root's `device.first` on the API's
socket writes the computer's row with its key, fingerprint and node and the bridge's key file from the store (review
553's M1: `enrol.link` writes a keyless device and `device.add` needs an approver, so neither can). `device.first` is
root's alone (admission's `ROLES`). Where the same row (a computer, that key, that node, not revoked) is there it
changes nothing, a passkey signing or not, so a run again after the first passkey goes on (review 588's M1); else,
once a passkey signs, it is refused (`first.signed`). Before one, a row of the same name whose key or node changed (a
key made again, a node logged in again) is replaced, audited, and its key line with it, since no approver is there
yet to keep; another computer not revoked, a device of the name that is no computer or is revoked, and a key that is
another device's are refused. A key file not written is said with the row kept, and a run again writes it; each
refusal is said by the service's own sentence.

Then, over the tailnet as well, the `name` step (card L18i, review 596's M1) installs the release current names
again by the updater's `first` (`updater.renamed`: its record's version and repository, the machine's own signers
file) under the full name step 6 answers, so that `--name`, the passkeys' RP ID and the page's host are the tailnet's
before step 8's link is made; step 4's placeholder `<--name>.invalid` stands only until then, and step 4 run again
sends the name `controller.json` keeps (card L18j). A tailnet answer that
names no full name (MagicDNS off) is refused `UNNAMED`, what was made staying. The bridge stays step 4's placeholder,
and the owner's interface the LAN's, until the last step.

Steps 8 to 10 (card L18h) go over the tailnet as step 7, each a hand-over step. Step 8, `passkey`: where root's
`enrol.signers` (the computers whose passkeys sign, root's alone) does not name this computer, root's `enrol.link`
mints a first passkey's one-time link for the row `device.first` wrote (that row, its key kept, from its own node
only); the link and its comparison code are shown at the terminal alone beside a question (`ask`'s `shown`, in no
event, record or log, and refused where standard output is no terminal), and on a yes `approvers` waits, `WAIT_STEP`
seconds at most a call (the step reads `enrol.signers` a `PAUSE` apart; `WAIT_STEP` stays under the step's bound and,
with one call's `API_MOST`, under the ssh's), until it signs. `enrol.signers` names each computer not revoked with a
passkey not revoked once, never an agent. Step 9 waits the same way for a second signer beside this computer, the
phone added by L35c's road (`device.add`, its QR code, approved by the first passkey), saying the way only where it
is missing. Where `guest/signin`'s opener finds no browser at this computer, step 8 says beside the link the road a
person's own computer takes, `bootstrap.headless` (card L46x, `test_control_bootstrap.py`), in the question's `shown`
text, which the terminal alone shows: an SSH forward of the page's port to that computer's loopback through this one
(`ExitOnForwardFailure`, its SSH end this computer by its own host name, card L67, the placeholder `COMPUTER` where
that is no host name), never a SOCKS proxy of everything, and a Chrome of its own (its folder the device's and the
controller's, with a line to quit a Chrome open on it first, L43's finding 28) that takes the page's name to it,
so the page still sees this computer's node and its own name. The device the `computer` step answers is refused
unless it is of a device's form (`computer_device`, `keyfiles.DEVICE`), as it goes into those lines. A no (said as no wait)
and waits that end in vain are refused, what was made staying; a run again makes a
new link where no passkey signs yet. Step 10: this computer's key to the saves (`saves_key`, age's identity file, 0600)
is made in its client folder where none is (`client/saves.py`'s `ensured`), and its recipient given to root's
`saves.keep` (`service/saves.py`): where the controller keeps it, nothing changes, and the answer counts the recovery
keys kept; else a recovery key is minted, shown once the same way, and only on a yes that it is written down are both
recipients kept, audited as root, beside every recovery key kept before (a run again after `saves_key` alone was
removed: the answer says how many, which still open what is sealed); a no keeps nothing and is refused, and a keep the
controller refuses is said. Where the kept set leaves no room for the new pair under `RECIPIENTS_MOST` (four, so at
the third such run), the first call is refused `saves.keep.full`, before any recovery key is minted. Its way out
(card L35d) is the page's: under Recovery keys, `saves.kept` lists each recovery key kept by its fingerprint (the first
16 hex digits of its recipient's SHA-256) and when it was kept (`saves.kept_at`, written with `saves.recipients`), and
`saves.unkeep` removes one at its passkey's approval, in the approval's transaction, refusing a fingerprint not kept
(`saves.unkeep.unknown`), the computer's own key (`saves.unkeep.computer`) and the last recovery key
(`saves.unkeep.last`), audited with the fingerprint as its subject (`recovery:<fingerprint>`), never a key; then the
hand-over is run again. Both are the page's alone (admission's `PAGE`). A removal changes the saves sealed from then
on: a save already waiting was sealed to the key removed and still opens with it until it is collected, since the
controller holds no identity to seal it again. So does a save sealed after the removal by a destroy asked before it:
a destroy reads the keys at its ask (`verbs.py`'s `sealed` argument, stored with its approval), so one whose approval
was given after the removal (up to `TTL`, 300 s) or whose job was still running seals to the keys kept at its ask
(review 603's M1; no refusal is built). The removal's row and the keep's both name keys by fingerprint
(`saves.recipients`' row the kept keys' fingerprints, joined), never a key; a key keeps the time it was first kept,
which a removal or a keep again does not change.
Since the link and the recovery key are shown at the terminal alone, a run whose standard output is no terminal is
refused `NO_SCREEN` before anything is made (beside `NO_TERMINAL`), until the last step was sent: the fleet's record
then hands the fleet over, and a run again sends that step alone and shows nothing (card L18j;
`tests/unit/test_control_handover.py`, `tests/unit/test_control_bootstrap.py`, `tests/unit/test_control_saves.py`,
`tests/unit/test_control_passkeys.py`). A fleet with no record (`fleet.json`) is refused `UNRECORDED` before that: the
hand-over hands over the fleet `aw init` made. Before any login is asked, `machines.yml` is read (refused where it
cannot be; a machine named as a VM of the pool is refused once the pool is read, before the yes), and each host's pool
is read with the vault's token: where its mark names a controller and this computer's record names none, the run is
refused `UNLEARNT` (`_unlearnt`, review 628), nothing asked or made, naming the ways the record is brought up (the
fleet's folder copied from a computer that has it, or an `init` here that reads the pool's mark, which copies it in:
[§16.9](9-fleet.md#169-fleet--the-fleets-files-the-settings-the-secrets-and-the-fleets-mark)), never at the last
step's `MARK_REFUSED` after a control VM was made. A fleet of several hosts is handed over whole (card L19b, review 606's
M3): the control VM is made on the current host, and every other host (`reached.others`, each read as `--host` reads
it: `_place`) is signed in to as its administrator before the yes, that login kept for the last step, its privileges checked
against the calls control sends there alone (`ELSEWHERE_CALLS`: the read-only token, the pool's mark, the VMs' keys; at
a rebuild, the old control VM's host for its `onboot` write too, `CALLS_OLD`); the plan names them (`OTHER_HOSTS`). The
hosts the yes names are kept in the bootstrap's record (`hosts`), each by
its name and which Proxmox it is (the SHA-256 fingerprint its folder records for its certificate, else its API's URL),
after the yes each host's read-only token is made, and the store step gives the key holder each host's two tokens (the
vault's and the read-only one, by the host's name). A last step whose hosts are not those kept (one added by
`aw init --host` after a stop, or one under a kept name at another Proxmox) is refused `HOSTS_CHANGED`, naming each,
before any login, VM or mark: the hand-over finishes over the hosts whose tokens the key holder has (review 614's
H1, review 618's M2). A host taken out of the fleet after it was kept is left behind (`LEFT_BEHIND`, said): the
hand-over goes on without it, its pool's mark as it is and its two tokens left in the key holder (review 618's M1). A
run again before the hand-over whose hosts differ from those kept writes the fleet's export again (`EXPORT_STALE`, its
passphrase asked as for a moved one; refused as any export is where it cannot be written), so that the export holds
the hosts handed over, and the plan names a host left behind (review 618's M3). Each refusal names its host
(`LACKING`, `UNMARKED`, `LACKING_MARK`, `LOGIN_LOST`, `MARK_REFUSED`, `machines.GONE`), and `LACKING` the calls asked
there. At the last step each
host's pool mark is checked, the VMs of every host handed over (below), and, once the ssh answers, each host's mark
named in turn, the current host's first, then the record: a stop between two hosts' marks leaves the record handing
over, and a run again names the marks again, a mark naming that controller already taken as named; a host whose
login, privileges or mark is refused leaves every mark unnamed (`tests/unit/test_control_bootstrap.py`, two hosts on
the fake).
The last step, `hand` (cards L18i and L18j), goes over the tailnet too and is the bootstrap key's last ssh. Where the
controller is not marked handed over, the updater's `bridged` installs the release again under the tailnet's name with
the interface holding the control VM's LAN address as the agents' bridge and no owner's interface (review 560's L4:
the two cannot be one; from here new SSH is answered on the tailnet alone), then writes `names.HANDED` under its lock,
after which `first` is refused and a release is reached by `control --update` alone (review 560's M1); `first`'s
wait for the service's own status read is this step's and the `name` step's too: this step's words begin with its
sentence, and the `name` step's carry it after the name (card L88a). Then the
bootstrap account's sudo rule is taken out of each file that may hold it (`handover.RULES`): `--on`'s own,
`names.BOOTSTRAP_RULE`, and cloud-init's `/etc/sudoers.d/90-cloud-init-users`, where a control VM Proxmox made has it
(review 701's M2, card L83). Only that account's lines go (its rules and cloud-init's heading of them), another
account's kept; the file is put in place through a copy `visudo -cf` passed, its mode and owner kept, or removed where
no rule is left, and the step's words name each file the rule was removed from (`handover.unruled`;
`tests/unit/test_control_handover.py`). A line is a rule as sudoers reads one (`handover.a_rule`): a `#` line is a
comment but for a user ID's rule (`#1000 ...`) and an include, both kept (review 721's L2). A rule kept that still
names the account (a user list, a `User_Alias`, `Defaults:aw-bootstrap`) refuses the step, the file as it was and the
line said (`handover.NAMED_LEFT`, review 721's L3). A copy `visudo` refuses leaves the file and the key as they were,
so a run again tries again. The rule goes before the key for that reason, so a stop between the two leaves the key
and no rule: a run again then logs in and sudo wants a password, which `control` takes as the rule removed by an
earlier run (`bootstrap.RULE_GONE`, as `KEY_GONE` takes the key refused; review 721's L1), and the updater's next
start finishes the key and the expiry (`tests/unit/test_control_bootstrap.py`). Then the bootstrap account's `~/.ssh/authorized_keys` is removed and the account expired (`usermod --expiredate 1`), each again
where `names.HANDED` is there, the updater not asked; an expiry that fails is said, the key file already gone. The key
goes first (review 605's M1): under `UsePAM yes`, sshd takes the key of an expired account and PAM's account step then
ends the session with no "Permission denied", so a stop between an expiry and the key's removal would leave a run
again neither `DENIED` nor answered; a stop the other way round leaves the key refused, which a run again takes as
`KEY_GONE`. The `controller` scenario's container holds that order (card L18k): a key written back to the expired
account is taken and the session ended, `ssh` exiting 255 with nothing said. The controller finishes both by itself: the
updater, at each start where `names.HANDED` is there, removes that key file and expires the account where the shadow
file names no expiry come (`updater.closed`, said to the journal and never refusing the request;
`tests/unit/test_control_updater.py`). The VM's cloud-init `sshkeys` stay as they are: a change of its cloud-init
configuration (its address, name server, user or keys, or a Proxmox that computes another instance ID) makes the next
boot a new instance, which writes the host keys again and also the default user's keys and sudo rule, so the bootstrap
account's line comes back (review 601's M2). The expiry closes the account against that (review 602's L4): sshd's
account check (PAM's, or its own reading of the shadow file without PAM) refuses an expired account whatever key it
holds, as sudo's refuses its rule, and cloud-init, which makes a user only where it is missing, leaves the expiry as it
is (to be seen on a real Proxmox by L43's run). sshd's own configuration was weighed and not taken: the role writes
its drop-in inside `bridged`, before `names.HANDED`, so an account closed there would be closed by a run that may yet
fail, and its refusal of the key read as `KEY_GONE` by a run again with nothing marked; the key's removal and the
expiry come after the mark. The computer's copy is removed, both halves (`FORGOTTEN`; `FORGOTTEN_ON` under `--on`, which names no cloud-init, since a person's machine runs none to write the key back: card L86), once the fleet's record names the controller and
never before, so that no road leaves the hand-over with the key gone and the record not saying so.

The fleet's record carries the hand-over (card L18j, format 2, `CONTROLLED`, which `raised` writes at every
`fleet.json` the next verb reads): before the step is sent it is written handing the fleet over to the controller
`controller.json` names, with the fleet's VMs still to hand over (`handing_over`, below), and once the step answers, or its key is taken as removed,
the pool's mark names the controller first (card L18j, review 605's H1), then the record names it, the hand-over done;
the bootstrap's record keeps its VMID, plan and mark alone. The mark is the administrator's to write, so the last step
takes each host's login of the run's start, its ticket renewed (`renewed`: a ticket lasts two hours, a token's login
lasts), and signs in again only where Proxmox no longer takes it, saying so (`EXPIRED`), or where the run began at
the last step, a run again (`init_api.signed_in`, `lacking` checked on every road; a login Proxmox refuses `LOGIN_LOST`, one left `UNMARKED`, a
privilege lacking `LACKING_MARK`, each with the control VM made and the hand-over kept, which a run again finishes), reads
the pool's comment and holds it to `mark.named` before the step is sent (this fleet's mark, of none or of this
controller; another fleet's, another controller's or none at all refused `MARK_REFUSED`, nothing sent), and after the
step reads and writes it again (`pve/outside.py`'s `pool_marked`, `Pool.Audit` and `Pool.Allocate` among
`CONTROL_CALLS`), closing the login on every road. A run stopped between the mark and the record finds the mark named
and the record handing over, and `aw control` run again finishes it: it sends the last step (`KEY_GONE`) and writes both
again, which hold already for the mark. Meanwhile `aw init` and every changing verb at this computer are refused, at
each host whose mark names the controller, by `may_change`, whose sentence there (`mark.FINISHING`) names `control` run
again; a host whose mark is still none (a stop between two hosts' marks) takes them until the run again, which lists
every host's VMs again and hands over what they made before it names that host's mark (review 614's M1)
([§16.9](9-fleet.md#169-fleet--the-fleets-files-the-settings-the-secrets-and-the-fleets-mark)); `init` never copies a
mark of none over a record that names a controller. Once the record names the control VM, `aw init` at the computer is
refused before it writes anything (`engine/init.py`'s `HANDED`, card L67, X25a's F6): no vault, vault key or token
comes back to a computer the take emptied, and the sentence names the record and the control VM and, where that
control VM was retired at another computer, the import (`mode.ELSEWHERE`); its `--check` with no vault left says
that sentence in place of the vault's line, which would say init makes one (review 684's D8), and with the vault there,
as `--print-commands`, `--export`, `--import` and `--rekey`, is as at any computer (`test_aw_mixed_mark.py`). A run again
with the hand-over
under way asks nothing and first
checks that it goes to the controller `controller.json` names (`ELSEWHERE` otherwise), that `bootstrap_key` is there, is
an ed25519 key and is the key its `.pub` names, refused `UNHELD` with the hand-over kept where it is not (review 601's
M1: ssh refuses a missing or another key in the same words as a key the controller no longer takes), then goes to the
last step alone, at the name `controller.json` keeps, where ssh's own refusal of the bootstrap key (`DENIED`, on
`_sent`'s road where no answer came, `Unanswered`) is taken as the key removed (`KEY_GONE`); a refusal the controller
answered, whatever its words, and any other keeps the hand-over and the key. A run again that sends the step itself says
so (`NOW_HANDED`); `REHANDED` is for a hand-over an earlier run made. Once the record names the controller every verb
but `init`, `install` and `release` is the controller's
([§16.4](4-engine.md#164-engine--the-workflows-one-module-a-verb)'s dispatch): `aw control` with the bootstrap's options
is refused `MADE`, and any verb asked of the controller (never `init`, `install` or `control --join`) first removes a
bootstrap key a run stopped between the record and the key's removal left (`client/control.py`'s `unbootstrapped`,
said). The run's last line (`RECORDED`) says the record names the controller, every verb is asked of it, and `aw control
sync` collects the sessions a destroy saves there. Adopted machines are handed over below (card L20b; their markers
[§16.9](9-fleet.md#169-fleet--the-fleets-files-the-settings-the-secrets-and-the-fleets-mark)). `--retire` (card L25,
`control/retire.py`) is the hand-over's reverse, run at the computer, its order written so that a stop at any step is
finished by running it again and at every stop at most one party can change each VM (`N-23` section 13, point 17; X76's
order). `planned` reads where this computer's record stands: a record naming a control VM is a retire to begin (`FRESH`,
the VMs listed as the hand-over lists them); `controller: none` with the record's retire under way (J16's `retiring`)
goes on from the mark (`LISTED`); one with no list and the retired controller's client folder still there has the last
steps left (`CLOSING`); no record, a hand-over under way to a controller the record does not name (a list to the one
it names, as a rebuild leaves, is passed and dropped by the record: card L99a), an earlier retire's list still standing beside a control VM
(`EARLIER`, which that retire finishes first), no key line kept for the controller (J13a), a fresh retire of a fleet
with a Proxmox host whose fleet `settings.yml` leaves `vm_ssh_public_keys` at its default and whose controller's own
settings, read as `aw settings` reads them at its client, list no person's key either (`KEYLESS`, review 697: the
default is the computer's own `~/.ssh/id_ed25519.pub`, which a job at the controller cannot read, so the line that
lists the person's keys is named; `KEYLESS_UNREAD`, naming the take-over, where the controller's are not read; a fleet
of machines alone has no VM to key and is never asked, L43's sitting) and nothing to retire are refused, exit 1, nothing asked. `retired` then runs, each step reading before it acts, and each step before the record
kept as done in the client folder's `retire.json` (the digest of what the import opened, ruling 694; each VM keyed; the
hold): the hand-back (an export of the controller's store sealed to this computer's key) and its import; for each VM a
job of the controller's (`retire.keyed`, `control/job/keyed.py`, card L68b) gives its `sshkeys` the person's keys
(`vm_ssh_public_keys`) beside every other key they held, the fleet key's line taken out by its key (review 656) and the
fleet key left out of the person's under any comment (review 697), and where the VM runs puts each of them on the
account its fleet key is on (the helper's `keylines-add` given a person's own line, every character printable, never
one of the product's comment); a stopped VM is not started, and since no `aw` run starts a VM on the retire's list, the
person starts it in Proxmox itself and runs the retire again. Its job opens the VM's host as its grant names it: a kind
whose grant is opened with hosts (`Allowed.hosted`) takes them from its plan's `reached`, the key holder's own function
(`opening.hosted_plans`, `_target`), never a second reading of its arguments. This computer then proves its login to it,
one
not reached named and left
with its new `sshkeys`, one no longer in the pools said and left out (`GONE`). Then
the hold, which answers at once and is polled until the jobs drain (both acts passed in); from the hold on, none of
those steps is asked again, a run again included. Where the store's digest the hold answers differs from the export's,
it is exported and imported again, and the hold asked again and drained, until the digest a drained hold answers is
the one imported: the hand-back asked again holds the controller for this computer where nothing does (`jobs._admit`),
and a lift landing while it waited lets a job in that only that drain ends before the proofs (Formal #3's finding 1).
An empty `machines.yml` and none are one there, as the import reads both as `""`; a store that still changes after
`AGAIN_MOST` hand-backs taken again stops the run before any proof (`UNSETTLED`), a run again going on from the hold;
the saves are collected; a VM of the plan that no step has keyed (one a drained job
made, which a run again plans) is keyed by the held controller as the retire's own job (the card's step 2) and proved;
the VMs are listed again (`Over.listed`), a VM made while the jobs drained stopping the run before the record
(`APPEARED`), since it holds no key of the person's, for the run again to key as above; and each login is proved again,
a login not proved stopping the run before the record (`UNPROVED`). No VM goes on the record that is not keyed and
proved, or not reached and left with its new `sshkeys`. A proof is a login of its own (`runner.Target.alone`,
`ControlPath=none`, never a master's that still lives) that lists the key lines of every file `sshd` reads for the
account (`keylines.list`), and a line of a key this computer's `ssh` offers must stand in one of them
(`machines.UNOWNED`), as `keylines.only` asks before it takes a line out. Then the record (step 7): `controller: none`,
the controller kept as `retired` with its key line and every VM on the retire's list, one write; then, unless kept as
done (`marked`), as the administrator, the pool's mark rewritten to none (`fleet/mark.py`'s `unnamed`, compared first
like `named`, a mark naming none already left), and the mark it wrote copied into the record through J18's
`mark_copied`. Step 8 is this computer's alone, asking nothing of the controller: each VM on the list is proved again as
above and has the retired controller's key taken out of every file `sshd` reads for that account by J17's writer over
that listing (`machines.unkeyed`), with each key whose every line has no options and a comment naming this fleet and
that controller in the product's form (`keylines.PRODUCT`; `machines.by_record`, card L25c), found by the record's IDs
and never by a public half this computer holds, read back, and leaves the list (`Retiring.finished`); a key with a line
of another form beside such a line keeps every line, said with each one's place (`machines.MIXED`), as
`adopted.Over.undo` refuses an edited line. One not proved or reached, or a file left as it was (another's, a hard
link), stays on it and is said. No line with options is such a line, so neither the read job's line a probe key is
given (`guest/reader.py`, `restrict,command=` first) nor the hop key's forward-only line, which is on the host, is taken
by that listing. The read job's account `aw-reader` a controller made on the VM, with its rule and its one line, is
removed next by its writer's verb (`machines._reader_dropped`: the helper's `reader-drop`, read back, refusing an
`aw-reader` agent-warehouse did not make; card L93, [§16.10](10-guest.md)), and a VM where it is not removed stays on
the list, said (`UNREMOVED`; `FOREIGN_READER` for one not the product's, whose way on is to remove or rename that
account, as the retire cannot tell a person's own from one whose comment changed, review 739's L4).
Last, the gh login the controller delivered (card L21l) is taken out (`machines._gh_dropped`, card L43's finding 35):
where the marker `~/.config/agent-warehouse/gh-login` records the token gh holds for vm_user, github.com's entry is
taken out of gh's `hosts.yml` in place (`github.UNSTORE`) and the marker removed, never by `gh auth logout` and with
nothing revoked, and read back, said with `aw login <vm> --only github`; a marker whose token gh holds no longer goes
alone, a login of the person's own (another digest) stays, and a VM where it is not taken out stays on the list
(`GH_KEPT`), since the client's next configure would sign that login out as the product's own by its marker. The hop
key's line is its writer's to take out. Then the controller is told it is retired
(`told`; `retire.told`, the holding computer's alone, keeps it as retired, after which it admits no job and nothing
lifts its hold), once: a tell that fails is said, and the run goes on: where a VM is left, the run again tells it, and where
none is, the control VM is removed next, so nothing needs to (`UNTOLD_REMOVED`, review 665's L1). A VM left ends the run
there with exit 2 (`LEFT`). Only once the list is empty are the tokens made again (step 9, H-8: after the mark) and the
control VM removed (step 10), each kept as done once it is, so that a run again after it does neither again (one stopped
inside the act does it again: the tokens are made anew), and last this computer made standalone, its client folder gone.
A record writer's refusal ends the run with exit 2 and its sentence (`UNWRITTEN`). Between the record and the mark the
rule every changing run reads says the retire run again (`mark.RETIRING`), for a record keeping the mark's control VM as
retired whether its list stands or not (`mark.retires`, so a fleet with no VM is held alike; where no list names it,
`kept_retired`, the record cannot tell a retire stopped before the mark from a mark set back by hand after one finished,
and the sentences say both plainly: `RETIRED_MARK`, `mode.RETIRED_COPY`, review 665's L3), and the copy of a mark naming
that control VM into the record is refused (`mode.RETIRING`, review 537's M1) while `behind` reads it as the mark
behind; a changing run is refused a VM still on the list (`engine/fleet.py`'s `retire_refusal`), and `status` says the
retire still to finish for each host's own VMs on it (`mode.left`), so no VM is said twice. The controller's acts
(`Held`: the hand-back, the VMs' keys, the hold, the saves, the telling; at the computer `client/bridged.py`'s
`Bridged`, card L68b, each over sessions of its own, the hand-back asked through its approval, its job followed and its
save of the kind `handback` fetched to its header's size and digest but never opened, the import opening it once), the
administrator's (`Admin`: the mark, the tokens, the control VM's removal) and this computer's (`Over`: the import, the
proofs, the listing, step 8, standalone) are handed in: the administrator's are `control/retire_hosts.py`'s `Admin` and
this computer's import and standalone `control/client/handback.py`'s (card L63), and the command line
`control/retire_run.py`'s (card L25c): from a client (`client/remote.py`) and from a record at none (`bootstrap.py`),
it reads the plan (`retire.planned`), says it (at `FRESH` the VMs each host's administrator lists, before the import
gives this computer a token), has the fleet's ID typed (anything else declines, exit 1, with nothing changed: at `FRESH`
the hosts were only read), and runs `retired` over `Bridged`, `retire_hosts.Admin` and its `Here` (the `Over`: each host opened as a
run opens it once the import has filled the vault, `machines.Refused` turned `retire.Refused` so that none escapes as a
traceback, review 665's M3, and step 8's names split by the host whose pool owns them). `--retire --give-up` runs
`given_up`, `aw control rekey` reads the passphrase hidden and runs `rekeyed`, and `--lift <computer>` asks
`retire.lift` at a person's approval, as the page's Lift on its Controller screen does (review 681's M3,
`tests/unit/test_control_retire_run.py`), which shows the hold and its Lift only while a lift can be asked: no re-key
owed by a computer not revoked and the controller not told it is retired (review 717's L4); a revoked computer's
re-key, done at another computer, leaves the lift (review 723's L4). `--give-up` and `rekey` read the record and this
computer's client folder before their run, and `rekey` reads the passphrase as `unlock` does (`client/control.py`'s
`passphrase`: no core dump, a Ctrl-C or text not UTF-8 said); a refusal that stops `retired` is said at the terminal
and in the run's log (review 717's H1), as is every line the run says, the plan above its question among them
(`retire_run.shown`, the take-over's too: L43's sitting), and a controller that cannot be reached or does not hand its
store back is refused naming the take-over beside the retire run again (`bridged.UNREACHED`, `UNHANDED`), and so is a VM name two hosts' pools list, before the plan (`TWICE`), or one
pool lists twice (`TWICE_ONE`). A fleet of machines alone (card L95: no host's folder, so `bootstrap.places` with
`alone` gives none) retires the same way with no host: `retire_run.py`'s `Alone` stands for the administrators, no
pool's mark or host's token to change (each said: `UNMARKED_ALONE`, `TOKENS_ALONE`), `Here` lists no pool, the vault is
opened by the listed machines' settings (`engine/fleet.py`'s `alone_key`) and the tailnet's API by the fleet opened
with no Proxmox host (`open_machines`), and the plan says it in its own words (`PLAN_ALONE`). Wherever
`bootstrap.json` keeps the controller with no host (`control --on`'s, in any fleet: `retire_run.py`'s `_on_machine`,
review 740's H1), step 10 deletes nothing of that machine: both administrators name it with what is left there for the
person to remove (`retire_hosts.py`'s `on_machine`, `ON_MACHINE`: everything `on.py`'s plan names it changes, and the
account `aw-bootstrap` the hand-over expired), and delete its tailnet device by its node's ID as a controller's; a
hosted fleet's plan says so too (`ON_PLAN`). A `bootstrap.json` not read is taken as no such record there, so it
stops a hosted retire at step 10 alone, as before (review 742's L3). Since nothing removes that controller, nor any
controller of a fleet of machines alone, whatever its client folder keeps (a computer that joined it keeps no
`bootstrap.json`; review 742's M1), a tell that fails is owed there (`retired`'s `removes`, false): the run says so
(`UNTOLD_OWED`), and while a machine is left it ends there. Once none is, the retire asks for the controller's ID typed
as the person's word that it is gone or stopped for good (`UNTOLD_ASKED`, as the take-over's X76; review 740's M1),
since a tell can never succeed where its machine is gone or this computer's device is revoked. Typed, the word is kept
in `retire.json` (`WORD`), no run tells it again, and `ON_MACHINE` says it was not told; anything else ends the run 2
(`UNTOLD_KEPT`), its client folder kept, and a run again tells it or asks again. A hosted fleet with no `bootstrap.json`
still takes a failed tell as `UNTOLD_REMOVED` and step 10's `UNRECORDED_VM` (L25c's), but after a take-over: wherever `retire.json` keeps `taking_over`, a tell that
fails is settled by the controller's ID typed at the take-over, in any fleet (`UNTOLD_TAKEN_OVER`; card L95a): the word
is kept (`WORD`) and the run goes on, never asking again, never owing the tell and never saying it is removed next. A
hand-back voids that word (`_imported` keeps `taking_over` false beside `rekey`), since the controller answers: a
take-over refused after the ID was typed never settles a later retire's tell (review 744's M1). Step 10's tailnet API opens the
fleet's hosts where no step of the run did, as a run begun with the list empty (`Here.first`; review 742's H1).
**The take-over** (card L25d, X76; N-23 point 20). A dead controller cannot hold its fleet for a retire, so the
retire stops and names `aw init --import <export> --take-over`, `control/take_over.py`'s, which `cli/dispatch.py`'s
`BY_FLAG` routes to beside `--import` alone (rule `init.5` refuses it without; an empty `--import` beside it is
refused by `by_option` before anything is asked, review 726's L1). At the computer, never an agent's
device, at a terminal and with no `--confirm`, `--list` or `--no-prompt`, it reads the plan from the record as the
retire does (`take_over.planned`: `FRESH` where it names the controller, past its record where `retire.json` keeps
`taking_over`), and asks the controller a `hello` (`rebuilt.answering`): one that answers is refused, its line the
retire's, and one whether it answers is not known (any loss but a connection that never reached its ssh) is refused,
each with nothing asked of any machine; past its record, one that answers again names the take-over's own line
(`ANSWERS_PAST`, review 726's L3). It reads the store's passphrase hidden, says each host's address and the
certificate its API is pinned to, where the control VM is (`old_planned`: read on its host where the run reaches that
host, else the ID typed the only check that it is down), what it does and what is lost, and has the control VM's ID typed (X76: a person's
word that it is dead or its machine's owner stopped it for good, never its silence). Then, as a run of init's under
the fleet's lock, each step kept as done in `retire.json` so that a take-over stopped anywhere goes on when run again:
each host's administrator is signed in (`Here.reached`), and one that does not answer (`retire_hosts.Unanswered`) is
left behind where its name is typed at the rebuild's `LEAVE`, kept as `retire.json`'s `behind`, which every later run
of the take-over's or the retire's leaves out (`retire.behind`; its mark and token stay as they are, and the person
takes it out with `aw host <name> --remove`: review 726's M3); the control VM `bootstrap.json` keeps is read as its
host's administrator, refused while it runs and set not to start at boot before anything is imported
(`Here.kept_down`: `rebuilt.standing` and `unbooted` in `rebuilt.Words`, review 726's M4); the last scheduled
export `aw control sync` collected, sealed to this computer's saves key and carrying no wrap, is
imported (`handback.imported` with the passphrase, the export's own `fleet.json` held to the controller first by
`restore.fleet_of`, review 726's L5, its store's identity opened by the passphrase's slot,
`keys/store.py`'s `exported_identity`, the vault and the VMs' host keys filled as the retire's import fills them); the
VMs are listed as each host's administrator; the record is written first, as the retire's step 7 writes it
(`retire._recorded`: no control VM, the controller kept retired and not told, every VM on the retire's list); every
pool's mark names none (`retire.unmarked`, J18's copy into the record); each host's token is made again
(`retire_hosts.Admin.tokens`), so that the dead control VM's copies open nothing; and this computer's key goes on each
VM through Proxmox's cloud-init keys with the token made again (`engine/rekey.py`, the names typed, each VM that runs
restarted once), each host's own `init --rekey` line naming the VMs left there where one is not keyed (`--host`
where the fleet has several, review 726's L4). Every refusal of the take-over names its own line, never the retire's:
`retire.unmarked`, `retire_hosts.Admin`, `TWICE`, `TWICE_ONE` and `machines.listed` (`RELISTED_TAKING`) are given it
as `again` (review 726's M1). `init --rekey` passes a take-over's list alone (`fleet.requested`'s `past_retire`, where
`retire.json`, read as `paths.retire_record`, keeps `taking_over` for the list's controller: `rekey.taken_over`, review
726's L6), since it adds a key and takes none; a retire's list refuses it as every changing run, `RETIRE_LEFT` naming
it for a take-over's list. `aw control --retire` then finishes it as a retire past its
record: proves the login, takes the dead control VM's key out, says it was not told, keeps the tokens done, deletes the
control VM and makes the computer standalone (`tests/unit/test_control_take_over.py`, and the rekey of a VM on the
retire's list in `tests/unit/test_aw_rekey.py`), leaving the hosts left behind as they are. The fleet's own folder is this computer's, not the export's.
A fleet of machines alone (card L95a: no host's folder, so `bootstrap.places` with `alone` gives none) is taken over
the same way with no host: its parties are made before the plan is said, so that the plan is in their fleet's words
(`take_over.py`'s `Words`, `WORDS`; `Made.alone`; the question, its decline and the machines left are one sentence
each, of a controller, and `FINISHED` deletes the controller only where it is a control VM: review 744's L1), with `retire_run.py`'s `Alone` for the administrators and `Here`
over no host (`_alone_parts`, which the retire's `_alone` shares). No host is signed in to, no pool's mark or token is
changed (`UNMARKED_ALONE`, `TOKENS_ALONE`) and no key put on a machine; the controller `bootstrap.json` keeps on a
machine (`control --on`'s, in any fleet) is said as one, checked by the ID typed alone (`OLD_ON`, `OLD_ON_LEFT`), and a
fleet alone keeping no record says so of a controller (`OLD_UNKEPT_ALONE`); the import, the machines judged and the
record are as above. `aw control --retire` then finishes it as a fleet alone's retire past its record, its step 10
deleting no device where this computer keeps no record of the controller's machine or no ID of its node
(`FINISHED_ALONE`, review 744's L2; `tests/unit/test_control_take_over.py`).
**The adopted machines in a retire and a take-over** (card L25e, L26's Build; N-23 points 17 to 21, X73, X76).
`control/retire_machines.py` gives `retire_run.Here` the machines `machines.yml` lists, each reached as the owner's
account on a login of its own with the person's key and that account's sudo (`Reached`, L20d's road). Before the yes
the plan says each (`judged`, its marker read with no vault): one naming the retired controller goes on the retire's
list, one not reached goes on it unchanged, said open to that controller until a run finishes it, and any other marker
is left. The person's login is proved on each before the record (`proved`; one not reached is said and kept, the
retire's `OFF`; one whose sshd names an `AuthorizedKeysCommand` is refused as logged in, its files unshown), and the one
record lists VMs and machines alike, the machines kept in `retire.json` too (`retire.ADOPTED`). Step 8 then takes each
machine in turn (`finished`): its marker rewritten to none by the compare-and-write (`marker.swap`, the day it was
adopted kept), the retired key and every key whose lines all name this fleet and that controller in the product's form
taken out of every file `sshd` reads (`keylines.remove`, `machines.by_record`, a key with a line of another form kept
and said) with the read job's lines of this fleet naming the retired controllers the record names, never an active
one's (L84's `keylines.read_lines`: reviews 718's M1, 729's L8), and where the product's `aw-auto` is there, read from
passwd as release reads it (`release.account_made`) and never from `machines.yml`'s `automation` now (review 729's
H1), `aw-auto`'s keys made the person's (`account.exact`, the files outside its home said as deploy says them) and its
sessions of every key taken out ended (`account.end`); then, on every machine, the sessions of every key taken out
(the retired key's, the record's other keys', the read job's) on the owner's account are ended through its sudo
(`account.sessions`, the helper's `sessions-end`: card L96, review 741's L1 and L2), so no connection of a line taken
out lasts unsaid. Last, the gh login a controller delivered is taken out as a VM's is (`machines.gh_dropped`, the
rule `_gh_dropped` keeps for a VM; round 9, Formal #3's finding 2), a machine where it is not staying on the list
(`GH_KEPT`). A refusal is said and keeps the machine on the list; one every run repeats says so and what clears it
(`UNCLOSED`: the logins `sessions-end` names, to be closed first; `UNOWNED`: no `pam_loginuid`, review 741's L4). Then the marker,
the owner's lines and `aw-auto`'s keys read back (X76: a step in flight that lands after the rewrite keeps it on the
list, `LANDED`, one landing on `aw-auto`, which `account.exact` again finds and undoes, `AUTO_LANDED`, and an `aw-auto`
made there since the first read of passwd, `AUTO_MADE`, review 737's L1, which the retire again takes), and it
leaves the list. A machine whose marker another party wrote is left whole, both values said with where a line of the
retired key still stands on it, and stays on the list; a run left with such machines alone ends with J6's refusal,
exit 3, until it is taken out of `machines.yml`, when the retire again takes it off the list as a machine gone from
`machines.yml` (`retire_machines.GONE`; J16's open point; so is a machine a typed name finished, its marker none and no
line of the key left). A marker that reads as no marker (`marker.Unreadable`) is no other party's: the machine stays
on the list, exit 2.
A machine the plan left, its marker another's, is kept in `retire.json` beside the record's machines (`retire.PASSED`,
from the retire's record and the take-over's) and read in the step 8 of whichever run reaches it, the record's list
empty or not, after a take-over or a stop between the record and step 8, nothing written: a line of the retired key
standing there on the owner's account, and on `aw-auto` where passwd shows that account there (read through the
owner's sudo, `keylines.list`'s `person`), is said, or why those lines were not read, and the machine is dropped from
`retire.json` once read or said unread, the words saying the retire reads it no more (`retire_machines.LEFT_UNLISTED`;
reviews 729's M1, 737's M1 and 746's L1); one no `machines.yml` lists now is dropped unread. A run stopping in step 8
says `machines.RETIRE_STOPPED`.
**A joined computer's machines** (card L98, review 729's M2). A computer that `control --join` joined keeps a
`machines.yml` of its own, and a machine adopted at another computer of the fleet may be on the controller's alone. The
retire sends nothing before its export, as a send replaces the controller's copy whole and would drop such a machine
from it (review 748's H2, undoing 746's M2's send). The import keeps the export's `machines.yml` in `retire.json`
(`handback.opened`, `retire.Imported`'s `machines`, `retire.JOINED`), read with the fleet's VMs, the retire's plan's
or those the take-over found (review 748's L1), so a name that is also a VM is refused (`retire_machines.export_names`,
review 746's L6). No run imports that export again once `retire.EXPORTED` is kept, so one not read refuses the retire
naming `--give-up` (`JOINED_UNREAD`), and a take-over goes on without it, `JOINED` kept empty (`TAKEN_UNREAD`: review
748's L2). The staleness 746's M2 named is answered from this computer's own last send (`bootstrap.sent_last`,
`LISTING`'s `sent`): a name the export lists that that text listed and this computer's file lists no more is this
computer's removal (`retire_run.Here._removed`), judged by its marker as any, but not reached it is said and left off
the list (`retire_machines.REMOVED_HERE`), never refused. Each machine only it lists is judged right after the first
import, before the hold, as this
computer's are, by its marker (`retire_run.Here.joined`, reached at the export's entry: `retire_machines.reached`'s
`joined`, which the proof before the record passes too: review 746's H1 and M1), and judged again after the hold: one
naming the retired controller goes on the one record beside this computer's machines, one another's is left and read
after the record as above, and one not reached refuses the retire before the record, nothing changed on any machine
(`retire_machines.UNJOINED`: nothing held; list it here, its entry copied from `machines.yml` at the computer that
adopted it (review 748's L4), `deploy` filing its host key, and run again;
`UNJOINED_HELD` after the hold names `--give-up`, which lifts it). A take-over never refuses so: such a machine goes
on its list as it is, its way off said (review 746's H3). The hold answers the digest of the controller's
`machines.yml` beside the hand-back's (`service/opened.py`'s `listed_digest`, `retiring.operations`' `listed`, wired in
`service/main.py`: review 748's L3), and a
change to it alone takes the import again (`retire._changed`: review 746's L5). From then on it is a machine of the
retire's (`retire_run.Here._listed_machines`, `take_over._split`), and once this computer's `machines.yml` lists it,
it is this computer's for good (`retire.MINE` in `retire.json`): taken out again, the retire takes it off the list as
`GONE` (review 746's H2). Until then each sentence that keeps it on the list (not reached, another's marker, a line
left) names that way off (`mode.JOINED_WAY`, in the base beside `retire.json`'s two keys, `mode.JOINED` and
`mode.MINE`, since status imports nothing of `control/`). `aw status` says every machine still on the list in the
retire's one line, this computer's `machines.yml`'s and the export's (`status_inputs.listed` reads `retire.json`'s
`JOINED` of the retire under way, its controller's alone), and that way off for each one only the export's lists and
`MINE` does not name (`status_pool.Listed`, `mode.left`, `mode.joined`: card L98b, review 746's L2). The take-over
judges the machines
after the typed ID in its own words (`judged`'s `TAKING`) and lists them in its record with no rekey
(`take_over.Taken.adopted`), counting and naming them apart from the VMs it keys, and `aw control --retire` finishes
them as above (`tests/unit/test_control_retire_machines.py`).
**The retire's hold** (card L25a, X76's B1 to B3 and C3). `retire.hold` (`service/retiring.py`), admitted to a
computer's bridge alone and asking no passkey, as `machine.released` (the retire is the person's at their own computer),
keeps the asking device as the holder (the setting `retire.held`) in the one transaction that reads the jobs still open,
and audits the hold; a hold by another computer is refused `retire.elsewhere`, naming the holder. From that transaction
on, the one admission (`jobs._admit`) refuses every job `controller.held` but an export (`backup.export`), the
retire's own hand-back (`retire.handed`, which the retire asks again inside the window where the store changed) and its
key job for a VM a drained job made (`retire.keyed`, the card's step 6), each of the two where the holding computer asks
it over its bridge (review 665's H1, review 673's L1), its refusal audited alone; once told it is retired
(`retire.told`, card L68b) none, and neither a lift nor the holder's revoke lifts the hold. Nothing in flight is cancelled and nothing waits inside the answer (B2: a hold that
answered only once its jobs had ended looked like a dead controller at the client's limit): `retire.hold` and
`retire.drained`, which reads the same and writes nothing, answer at once (`retire.drained` to the holding computer
alone, another refused `retire.elsewhere`) with each open job, its kind, its state and what it locks, and the digest of
the hand-back, read from the key holder's `status` (`exported`, `keys/store.py`'s `handed`: a hash, never a value): of
the document its store would export and of the public host key it files beside it for each VM, which the export carries
(review 673's M2: a VM a drained job made, its key filed after the hand-back's export, changes it, so the retire exports
again); a digest not read, a known-hosts file the key holder cannot read among them (review 681's L1: `status` then
answers no digest and is answered all the same), refuses `retire.undigested` with the hold standing. The computer's side
(`client/hold.py`'s `held`) asks `retire.hold` once, then `retire.drained` each step until no job is open, saying each
change of the jobs it waits for, and at its deadline asks once more before deciding: drained, it asks `retire.hold` once
more, whose digest is the hold's (C3: a secret changed between the export and the hold is exported again); else the run
stops, exit 2, naming each job left with the machines it locks, the hold standing for the retire run again
(`tests/unit/test_control_retire_hold.py`). A retire given up leaves the controller held until the hold is lifted (card
L62, review 673's M4): `retire.lift`, an approved act at the page or at any computer (a passkey's, or under
`approvals_cli` typed the asking computer's own, at once, as the controller's other acts), which needs no word of the
holding computer's, names the holder whose hold it lifts, shown in its approval, and lifts nothing where another holds
(review 681's L3); revoking the holding computer lifts it in the revoke's own transaction; and a controller rebuilt from
an export taken while held comes back unheld (`restore.cleared`), each of the three but where a hand-back's release
owes a re-key (rule 5 below, card L74); each lift, the revoke's and the rebuild's too, and
each sign-in a hold cancels, is a row of the trail (review 681's L6). The retire reads its hold again (`Held.still`,
`client/hold.py`'s `still`) before the record and before the mark, and where this computer no longer holds the
controller stops, exit 2, with nothing more changed (review 681's M2); run again, it holds the controller again before a
record, and after one lists the VMs again before the mark, so that a VM the controller made since stops it (`APPEARED`).
Each hold cancels, in its transaction, each Claude sign-in waiting for a code that has not expired and is under no open
job (L25's step 2, review 673's L6), and names its machine in its answer, which the computer says: a code given then
would be refused `controller.held`, and the claude left waiting on the VM ends at its own deadline. While held, the
scheduler starts no row (`schedule.tick`), so nothing is refused or audited each minute, and a secret is neither
replaced (`secret.replace` refused `controller.held`, review 673's M5) nor taken out by a setup answer (`setup.answer`
refused `controller.held` where it would remove one, review 681's L4) or by `secret.remove` (card B8), since the retire has taken the hand-back's
digest. An answer the computer does not get (a lost session, one it cannot read) is read again once over a new session
(`retire.drained`, which writes nothing), as is any refusal but another computer's hold, none, or this computer not
admitted (review 681's M1: a hold refused `internal` may have landed), and the run stops saying what it found: the hold
standing (`STANDS`, as `retire.undigested` says), none (`UNHELD`), or that the controller may be held (`MAYBE`), never
that it did not hold where the hold stands (review 673's M3).
**The hand-back's wrap, read as an attacker would** (card L25a; `N-20` section 6, item 5, which leaves it to this
reading). The hand-back gives this computer the store's identity wrapped for its age key, so that the export it is
sealed opens every secret with no passphrase. Whoever holds that wrap and any copy of the store's ciphertexts reads
every secret the store ever sealed to that identity, every earlier export's included, so the wrap is held to these rules
before it is built. (1) The recipient is never a caller's word: the service and a bridge's caller are not trusted with a
value, and a recipient of their naming takes the fleet. The key holder wraps only for the recipient the saves are sealed
to that is this computer's, as the hand-over kept it, checked against its own device table, never a revoked device's.
(2) The wrap is made in memory into the hand-back's export alone, never written into the store's file, so that no later
export, backup or copy of the control VM carries it. (3) It is a release of every secret to one device, so it runs at a
person's approval (a passkey at the page, or `approvals_cli` typed at that computer's terminal), never on a bridge's key
alone, and is a line of the key holder's own release log. (4) For the retire's hand-back alone, which the retire makes
before the hold (X76's order: the hold's window holds only the hold and the record), the hold's digest the one compared
with the hand-back's (review 673's M1). (5) From the hand-back on, a re-key is owed: a retire given up after it, before
or after the hold, leaves the computer able to open everything sealed so far, which is its own fleet's, but nothing
sealed later is safe from a copy of the wrap, so the re-key owed is kept in `retire.json` and the store re-keyed
(`rekey`) before the controller drives the fleet again (card L74). The controller keeps its own record of the release,
never resting on the computer's word alone (review 690's M1): the key holder's `store.wrap` line of its release log
names the identity released (`identity`, the SHA-256 of the store's recipient, `Store.named`), and its `status` answers
the identity held and whether a line names it (`rekey`, true where the log cannot be read); and the service marks, in
the transaction that admits a hand-back's job, that a release is under way (`jobs.RELEASED`), naming the identity once
the key holder is read, and holds the controller for the asking computer there where none holds it (review 704's H1):
from the release's record on it admits only that retire's own jobs and an export, takes no secret and runs no schedule
(a run refused `controller.rekey` stays due), and its attention list says the hold by its state (`attention.RELEASED`,
review 710's L3): a retire under way, starting that retire's own jobs and an export until its holder finishes it or
gives it up (`RELEASED_SAID`); a re-key owed, starting an export alone, the retire's own jobs refused, until the
computer `jobs.REKEY` names runs `aw control rekey` at a person's approval (`REKEY_SAID`), or, where that computer was
revoked, until another computer of the fleet runs it, and then the lift (`REVOKED_SAID`, review 717's L3, 723's
L4); and a controller rebuilt from an export after the release, whose store is re-keyed already, so that its rebuilding computer's give-up alone lifts
the hold (the same item), so a retire stopped between the hand-back and the hold leaves nothing driven. A retire is given up by a verb of its own, `retire.given_up`, the computer's at its bridge,
with its `retire.json`'s word (`rekey`), refused `retire.elsewhere` where another computer holds the controller and
`retire.finished` once it was told it is retired: where a re-key is owed by any of the three words, the controller is
held for it (`jobs.REKEY`, the hold kept for the asking computer), and admits no job but an export (`controller.rekey`),
`retire.hold` and `retire.told` refused the same, and no secret replaced or taken out, as under a hold; else the
computer's hold is lifted and the records taken out; either way each hand-back save still waiting is removed, no
retire collecting it (review 690's M2), and the computer takes out its `retire.json`, so the retire run again begins
afresh (`retire.py`'s `given_up`). `retire.lift` is refused `controller.rekey` while the re-key
is owed, and lifts the hold and the records once it is not; a revoke of the computer the release went to, or of the
holder, hold the controller for the re-key where they would lift the hold. Every rebuild re-keys the store at its
first unlock (review 704's M1): `handover.restored` opens the export's store by the passphrase, then has root re-key
it (`rekey`) before the machine slot is made, so a rebuilt controller never runs on an identity a hand-back may have
wrapped, whichever computer rebuilds and whatever its export recorded, an export taken before the hand-back too; the
key holder's release log is in no export, so the rebuild writes the identity it is about to re-key away beside the
export's digest before the re-key and marks it done after (`rekeyed` in the key holder's folder: a rebuild run again
re-keys only where it is not done, and keeps the name the first run read, review 710's L1) and names by it a release
the export recorded unnamed. A rebuild from an export taken after a release lifts the hold it carried and is held for
the re-key by the rebuilding computer's word, the hold its own (`restore.cleared`, review 698 on L73); the rebuilding
computer lifts the hold by giving up, owing nothing more, since the store holds a new identity. The re-key is at a person's approval: `store.rekey`, an approved act at a computer's bridge (as
`secret.replace`, `approvals.Reason.SECRET`), whose run tells the key holder (`rekey.approved`) that this computer may
re-key once within two minutes; the computer then sends `rekey` with the passphrase over its input channel, straight to
the key holder (`client/bridged.py`'s `rekeyed`), which takes it only where it opens the passphrase's slot
(`unlock.refused`, the approval spent either way, a wrong passphrase counted against the passphrase's slot as an
unlock's is and the re-key refused `unlock.wait` while the slot waits, review 704's M2), seals every secret to a new identity, keeps the machine slot by the
credential systemd hands it, and logs the new identity's name; no wrap made before opens what it seals from then on.
Root's `rekey` stays root's, refused while the machine slot exists, which is why the rebuild's is made before it: after
the hand-over root has no road that carries a person's passphrase (the hand-over's steps are closed, the updater reads
no secret), so the person's re-key is the bridge's under approval, as a put is, and once re-keyed the computer gives the
retire up and takes out `retire.json`, or its word that a re-key is owed where another computer holds
(`retire.py`'s `rekeyed`, `tests/unit/test_control_rekey.py`). (6) The machine slot and GitHub's login stay out of it, as of
every export (`UNEXPORTED`). The reading is L25a's; the wrap is card L68's, built to it. At the hand-over's saves step
root keeps, beside the service's `saves.keep`, the computer's device and the recipient its saves are sealed to in the
key holder's own folder (`computer.keep`, root's alone, `keys/service.py`'s `COMPUTER`, the recipient parsed by age and
a refusal logged), the one recipient a wrap is ever sealed to (rule 1). The hand-back is a job of its own kind,
`retire.handed` (`names.RETIRE_HANDED`), started at a computer's bridge alone and on the approvals' list whatever it
asks (`approvals.py`'s `HANDBACK`, a secret's release: rule 3, its page naming every secret released and the computer it
goes to); while held it is admitted only from the holding computer, as the key job is. The service names the asking
device in its arguments (`jobs.ASKER`) and opens its grant (`Allowed.wrap`) for that device, so only the kept computer's
own ask releases (review 690's M3). `store.export` answers that grant, under the store's lock, with the store's
document, the host keys filed, and the identity sealed in memory to the kept recipient (`keys/store.py`'s
`Store.wrapped`), only where the grant's device is the kept one and the service's device table holds it as a computer
not revoked (`wrap.device`; none kept, or a kept file that is no regular file of its form, `wrap.unkept`, read without
waiting on a FIFO), and only once the release log holds its line naming the device and the recipient's fingerprint. The
job (`job/backup.py`'s `handed_back`) writes it as an export whose `keys_identity` member is the wrap, sealed to that
recipient alone, never to the saves' recipients the service gives, and leaves it as a save of its own kind
(`saves.HANDBACK`), which `control sync` and the daily pruning leave and only the retire collects (rule 2: no file but
that ciphertext holds it). What is kept, read as an attacker would: the key holder's folder holds the recipient, a
public key, and the release log its fingerprint; the service and a job see the wrap only as ciphertext to that computer;
the controller's root, which can read the key holder's memory, gains nothing it could not take before; the person at
that computer, or anyone with its saves key, opens with the hand-back every secret the store has sealed to that
identity, which is why the re-key is owed (rule 5), kept in `retire.json` (`retire.REKEY`) before the hand-back is asked
(`tests/unit/test_control_retire_wrap.py`). Rule 3's approval, the asking device and the revoked check are the service's
word (`grant.open` and the device table are the service's), so a service taken over can release with no person
approving, though only to the recipient root kept. A kept computer revoked or lost refuses every hand-back
(`wrap.device`) until another is kept, which at a controller made already is only by rebuilding it from its last
export with its control VM stopped (`control --rebuild`). A controller rebuilt from an export keeps the computer that
rebuilt it, at the restore step (card L73), never one the service names. None kept refuses the hand-back
`wrap.unkept`, whose sentence names the two roads that exist: a `control` or `control --rebuild` stopped before it kept
one is run again at the computer that ran it, and a controller made already keeps one again by that rebuild. At the
import, the hand-back's one proof
of origin is that it opens with this computer's saves key, whose recipient the service's own store keeps too
(`service/saves.py`'s `saves.recipients`), and age says nothing of who sealed: so a service taken over can hand the
import a hand-back of its own making (review 694's L7). It gains nothing by it: it can already put any secret on its own
approval word (`secret.put`) and release the wrap with no person approving (above); a host key it forges for a VM this
computer pins is compared first and refused, and one for a VM it does not pin fails the proof, which takes no key at
first use (`UNPROVED`).
**The retire's mark on every host** (card L25b, `control/retire_hosts.py`'s `unnamed`): as each host's administrator,
every pool's mark is read and compared with `fleet/mark.py`'s `unnamed` before any is written, so that a mark naming
another fleet or another control VM, or none that can be read, refuses the step with nothing written, naming that pool
and host; a comment Proxmox holds on more than one line, which the administrator's client writes on one alone, refused
the same way (review 673's L2); then each is written in order, the current host's first (`pve/outside.py`'s
`pool_marked`), and each read again: one that does not read as this fleet's mark naming none (a write lost, another's
after it) refuses the step, naming what it holds, so that the record never copies a mark no host holds; the current
host's, read again, is the mark handed back for `mark_copied`. A mark naming none already is left and said, so that a
retire stopped between two hosts finishes run again (`tests/unit/test_control_retire_hosts.py`). The controller files
the host key of a VM it made after the hand-over in its key holder's known-hosts file (`keys/relay.py`'s `kept`), and
this computer's proof checks a VM's key strictly against its own file, never taking one at first use, so such a VM is
not proved until the import files it (`UNPROVED`). Every controller's export, so the hand-back too, carries the keys the
key holder files under a VM's identity, public keys alone (`fleet/export.py`'s `vm_host_keys`, card L62: the key
holder's `store.export` answers them beside the store, `relay.filed_keys`); an adopted machine's, which its proof files
there too (card L20f), it leaves out, so that a controller holding one makes its exports and hand-back as any other
(card L99, `tests/unit/test_control_keys.py`). The import files each where none is (below), so such a VM is proved once
the hand-back is imported (`tests/unit/test_control_retire.py`).
**The retire's last acts** (card L63, `control/retire_hosts.py`'s `Admin`, `control/client/handback.py`). Each host's
administrator is signed in once for the run at the run's terminal (`signing_in`: `init_api.signed_in`, as the
bootstrap's), its login renewed before each step and asked again where it ran out (`EXPIRED`), and its privileges read
on `/` before the step's first call (`bootstrap.lacking` over `privileges.CONTROL_CALLS`: `pool_marked`'s rows for the
mark, `token_again`'s and `unaudited`'s for the tokens, `REMOVE_CALLS` on the control VM's host); a sign-in left,
refused or lacking a privilege refuses the step, what was done kept (`UNSIGNED`, `LOGIN_LOST`, `LACKING`); each of
these sentences names the run it is in, the retire's or the take-over's (`Admin`'s `run`). The tokens
(step 9): this computer's vault is opened first, so that nothing is made again where its secret cannot be sealed
(`UNVAULTED`); then on each host the token the fleet runs on (`host.yml`'s `token_user!token_id`) is made again
(`pve/outside.py`'s `token_again`, Proxmox's regenerate: its grants kept, every earlier secret, the controller's copies
with it, refused from then on), its new secret sealed at once as `token@<host>`, and the status reads' token
(`<user>!audit`, whose secret the controller alone held and no vault row keeps) deleted, each grant naming it taken
away first (`unaudited`, by `acl_delete`), one gone already said. A secret made again and not sealed is said (`UNKEPT`): runs are refused at that
host until the retire run again makes it anew. The control VM (step 10): the one `bootstrap.json` keeps is deleted at
its host as `--replan`'s removal deletes it (`bootstrap.removed`, its sentences the retire's), its protection turned off
and stopped first; one no guest of its host's now, or a guest at its VMID that carries none of its mark, is said as
gone, and no record, or a host no longer the fleet's, names it for the person. Its tailnet device is deleted by the
node's ID the tailnet step answered at the join, kept in the record (`TAILNET`), through Tailscale's API on this
computer (`engine/release.py`'s `device`, under the VM's name alone), or named for the person where none is kept. The
import: the hand-back, sealed to this computer's key to the controller's saves (`saves_key`), read by
`export.read_digested`, must be a controller's export carrying the store's identity wrapped for that key
(`keys_identity`, card L68); the store's secrets of the vault's closed list are opened with it
(`store.exported_secrets`; the store's own, the status reads' token among them, left out) and become the vault's: one of
the vault's that the hand-back lacks, a secret the controller took out (its setup takes `anthropic_api_key` out), is
taken out and named (`TAKEN_OUT`, review 689's M2), the names kept in `retire.json` (`taken_out`) before the vault's
write, so a run again after a stop there names them still (review 694's L3). The vault is made where none is, and its
key only where no vault is: a vault whose key is not found refuses with nothing written (`UNKEYED`, `importing.own_key`,
`vaultkey.make_key`). Every host key it carries is compared with this computer's pins first, whatever its type: the
known-hosts file's keys under its identity, then the vault's; one not among them refuses the import with nothing written
(`DIFFERS`, review 689's H1 and M3: a key of another type filed beside the pin would be accepted by ssh). The vault
never replaces a VM's key
([§16.9](9-fleet.md#169-fleet--the-fleets-files-the-settings-the-secrets-and-the-fleets-mark)), so the refusal names the
one way on: every key refused is kept in `retire.json` (`differed`), all named in one refusal (review 694's L5), and the
run again leaves those keys aside, this computer's pin kept and said (`LEFT_ASIDE`); another key for it is refused
again. A VM whose key did change is made again, under a new identity. Then each key not left aside is filed where the
file files none under its identity, and only then kept in the vault; a key filed there between the compare and the
filing refuses it before the vault keeps it, said with the secrets written (`UNFILED`, review 694's L1). A known-hosts
file that cannot be read at the compare is `UNREAD`, nothing written. Run again (the hand-back made again after the
hold), it writes the same. Standalone, last: the client folder goes whole (the controller's address, this computer's
keys to it and to its saves, `bootstrap.json`, `retire.json`), so a controller's export collected here opens only with
the recovery key; an agents' server registered with an agent device is named, since every run now leaves the device
aside, with `aw mcp`, which registers it again, its options the person's (`tests/unit/test_control_retire_admin.py`).
`--on <machine>` (card L20c, `control/on.py`), the controller on a machine of the person's own in place of a control VM,
is in help and the command reference since card L20i ran it whole in containers (`molecule/on/`,
[§11.3](../testing.md#113-the-playbook-scenario--just-test-system)), and refused before anything: first with any of the
control VM's options, `--rebuild` too (`ALONE`), `--name` alone taken with it; then by name (`refusal`: this computer,
which is `localhost`, `localhost.localdomain`, a loopback or unspecified IPv4 address in any form the resolver takes, or
its own host name, whole or its first label (`here`); a machine `machines.yml` lists by its name or address; a Proxmox
host of the fleet's by its folder's name or address; a controller never goes on a member of the fleet it drives);
then it installs the controller (cards L20g and L20h, `on.installed`), refused first with no terminal, with no screen
for the passkey's link but where the fleet's record hands over (`NO_SCREEN`, as `control`), with no controller's name
(`named`: `--name`'s, else the machine's first label; an address names none, `NAMELESS`; a name is a host name's one
label, `UNNAMED`), and at a fleet with Proxmox hosts where they cannot be read or a host's token has the audit token's
name (`AUDIT_TAKEN`, as `control`). Its run resolves the machine as the person's `ssh -G` does, by the fleet's `ssh_executable` (`resolved`,
`ssh/resolved.py`'s `-G` of their own `~/.ssh/config`: its IPv4 address, account and port) and refuses an alias, an
address of this computer's (one a socket binds to here, `local`) or one a listed machine's name resolves to
(`aliased`), and a record of another plan
(`second`: control `--on`'s for another machine, `ON_DIFFERS`, with its own line and the bootstrap account's removal;
a control VM's, `DIFFERS`). A fleet's record handing over goes to control's half's `rehanded` before any question, as
`control`'s does, where a name the record hands over that `machines.yml` does not list, which only a Proxmox host could
hold, is refused (`UNHOSTED_LEFT`), never dropped by `machines.split`, which has no first host to give it to. Then
`probed`, before anything is asked or made there: the machine reached by the run's route as a listed machine at its
port, strict against the key pinned for its address where one is (`KEY_DIFFERS`), else taking its key at this first
use, running `PROBE`, which says Tailscale's state and each interface that holds the address; refused where it is not
reached (`UNPROBED`), its key is no ed25519 key (`NOT_ED25519`), its Tailscale has a login (`LOGGED_IN`: the step
after would take the person's node for the controller's; one the folder's record accounts for, a run again's, goes on)
or cannot be read (`TAILNET_UNREAD`), or no one interface holds the address (`UNHELD`, the updater's own refusal). At
a fleet with Proxmox hosts, then the Proxmox part `control`'s road drives but for the VM's making (card L20h,
`on._hosted`): each host opened and its pool's mark read for another controller (`UNLEARNT`), each administrator
signed in (`SIGNING_IN`), held at every host to the last step's calls alone (`ELSEWHERE_CALLS`), the fleet tokens read
and the fleet's VMs listed, each refusal said before the yes with nothing made, and every login closed at the run's end.
Else the plan (`PLANNED`, then at a fleet with hosts `on.HOSTS` and the VMs' `HANDING_VMS`: the controller and the machine, the bootstrap account and its expiry, its host key taken at this
first connection and pinned for its address in the state folder's `known_hosts` or checked against the one pinned
there, the steps after, what it changes there and what stays as it was, below) and the yes. Then the export, written by `export.checked` and
`export.write` as the control VM's run writes it (a fleet of machines alone exports, card L71), the vault's and
`machines.yml`'s digests it was written of kept in the bootstrap's record (`_export_kept`), so that the last step
writes it no second time (review 699's M1); the bootstrap key and
the bootstrap's record (VMID 0, the machine's port kept where it is not 22, every ssh of the bootstrap's at that port,
`Plan.port`); then `enrolled`: the person's sudo password asked hidden (sent only where sudo asks one, never kept), the
guest helper's `bootstrap-make` making `names.BOOTSTRAP` with the bootstrap key alone and an expiry two days on, never
none, refusing one whose expiry has passed, closed where a hand-over closed it and expired where it ran out
([§16.10](10-guest.md)), over the Target past the probe, which checks the key it took, and that key pinned
(`bootstrap.pinned`); one not made is said (`UNENROLLED`), exit 2, and a run again goes on; one the machine stopped
answering in once the helper ran may be made (`UNSURE`), as a pin that cannot be written leaves it made. Then the store's passphrase, each host's audit token made
as `control` makes it (`on._audited`), and control's half (`_half`, card L60) at a `Where` of the fleet's hosts, none
at a fleet with none, the bootstrap's record keeping them (`_hosts_given`) and the store given each one's two tokens,
over a direct way: the release, the store, the tailnet, this computer enrolled, the
passkey, the saves and the last step as a control VM's, said as `HANDED_ON`, each of its words said of the machine and
of `control --on`'s line (`bootstrap.worded`, through `Half`'s `noun` and `again`; a login left named as one
where the run signs in to a host, `signed`; the control VM and its name said as the controller of that name on the
machine, `name`), the refusals of the fleet's hosts before the plan (`places`, `AUDIT_TAKEN`) and the questions of the store's passphrase, Serve and the auth key (`PASSPHRASE`, `HTTPS_ASKED`, `TAILNET_KEY`: card L86) worded the same. At a fleet with no host the last step says no host's sign-in and hands the adopted machines' hand-over no `pool`, so the record's line names the hand-over, never a pool's mark (card L86); and the plan names no pool's mark, Proxmox or rebuild (`said_plainly`'s `hosted`: `SECOND_ALONE`, which says plainly that nothing rebuilds a lost controller of a fleet of machines alone, since `aw init --import` reads no export without a host's folder, `NO_HOST`, and names the take-over as the way back once it is stopped for good, card L95a; `UNREACHED_ALONE`; `EXPORTING_ALONE`). Each sentence that names the adopted machines says one as one (`WEAKER_ONE`, `HANDING_ADOPTED_ONE`, `ADOPTED_UNHANDED_ONE`, `UNHOSTED_LEFT_ONE`, `STILL_ONE`, `LEFT_TO_HAND_ONE`). Each refusal once the account may
be made, and a cancel or an interrupt there, says it stays until its expiry and the command that removes it now
(`OPEN`, `removal`). What `--on` changes on the machine is the controller's accounts, folders, packages and units; the
apt sources of Tailscale and GitHub's CLI, each added only where the machine has no source of its own for its URI,
which apt then installs from, and removed again by a role that fails after adding it; `sshd`'s settings for its own two
accounts alone (`install.drop_in`'s `own`: the password and keepalive lines in the bridge's and the jump's `Match User`
blocks, none outside them), whose key lines answer only from the tailnet's ranges and the networks of the interface it
is reached on (the updater's `from=`, `_held_from`, read back without it); and Tailscale joined, a node this run did not
join never logged out (`handover.UNJOINED`). Its interfaces, its firewall (no table, `nftables` not installed, nor the
recommends of the controller's packages, since iptables', which Tailscale's depends on, is `nftables`: card L20i's run
found it; the apt repository's `python3-debian` keeps its `python3-apt`, which Ansible's apt module takes; and the
role's `ssh.socket` and `nftables.service` checks skipped), apt's upgrade settings (no `names.UNATTENDED`,
`unattended-upgrades` not installed: the person's own), its other services and `sshd`'s password settings for every
other account stay as they were, the hand-over naming no agents' bridge and, where the address is `tailscale0`'s, no
owner's interface (the updater's `OWN`, kept in the inputs). The hand-over closes the bootstrap account whole: its key files, its
sudo rule and its expiry (`handover.hand`). Every plan of `control`'s says
plainly what N-23 section 13's points 21 and 23 leave (`on.said_plainly`: never a second copy of a controller beside one
that runs, a control VM on Proxmox included, a lost one rebuilt from its export once it is stopped, which a rebuild's
own plan leaves to its own words; "only a person" is a person at a terminal, where an agent can type what is asked but
give no passkey) and, where `machines.yml` lists machines, what point 10 leaves on them: their root writes their marker;
the last step hands each over (below), one not reached staying on the list for a run again (a rebuild's plan says
instead that each is proved again once its review ends, `REPROVED`, one as one, card L99a); and a computer that never
learnt of the controller still changes one until it is handed over, nothing it holds telling it so (the plan names the
ways its record is brought up, never `control`).

The fleet's VMs on every host are handed over at the last step, before its ssh, at the computer and by the person's
key (card L19). The fleet key's public line the store step answers (`handover.stored`'s `public`) is kept in the
bootstrap's record (`fleet_key`, `UNFLEETED` where it names none), so a run again has it. The plan names the VMs the
pool's members show the fleet owns (`control/machines.py`'s `owned`, and `every` over the fleet's hosts:
`engine/fleet.py`'s `members` and `refusal`, never a reader of its own), and refuses the run before anything is made
where a member cannot be read (it may be one, `UNLISTED`), where one of them has a name the record's list cannot hold
(`fleet/machines.py`'s `name_refusal`, a dot among them, `UNNAMED`; `TWICE` for a name two of them share), or where
one not handed over yet is not running (`STILL`). It says that each one's next start by Proxmox is a new cloud-init
instance in `rekey.INSTANCE`'s words (`HANDING_VMS`: the host keys are kept only on a VM whose first deploy finished,
X42 having found them kept only with F22's drop-in a converge writes; the name is written again unchanged). After the
administrator's login and the mark's check, and before the first VM changes, the pool is listed again and the record is
written handing over to the controller with those VMs listed and the fleet key kept as that controller's (J13a's
`Controller`, so that `status` and `deploy` take its lines as the fleet's). Then each VM in turn is read as a changing
run reads it (`fleet.requested`) and, over this computer's SSH signed by the person's key (through the route's master
where one is taken), its account, the automation account where its record names one and vm_user's otherwise, given the
fleet key's line in the product's form by the helper's `keylines-add`
([§16.10](10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)); the person's own line stays, card
L19c's to take off once the controller has proved the fleet key. Then its cloud-init keys in Proxmox are set to that
same line alone, in the product's form (`guest/keylines.py`'s `product_line`, card L46n), as the administrator
(`pve/outside.py`'s `machine_keys`: read, held to its SMBIOS UUID and written with that read's digest, nothing sent
where they hold it already; `VM.Audit` and `VM.Config.Cloudinit` among `CONTROL_CALLS`), its identity (its SMBIOS UUID)
is kept in the bootstrap's record (`handed`). Then, where the bootstrap keeps the controller's probe key's line, the
same login reads the VM user's home and makes the read job's account `aw-reader` there for that user and the workspace
configure reads (`vm_projects_dir`, else `projects` in that home), through the helper's `reader-make`
(`machines._reader_made`, card L93, as configure does at a controller,
[§16.10](10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)): its sudo rule the held probe's alone,
its one key line the probe key's, `READ_MADE` said; a VM user or workspace the gate's words refuse makes none
(`READ_UNTAKEN`). Then the VM is taken off the list. `KEYED` says it, with `keylines`' own
sentences where sshd's files were defaulted or an `AuthorizedKeysCommand` stands. No step relies on that new instance to
put a key on, nor takes `sshkeys` for what a VM holds (X42's H-2: cloud-init's keys only add): the key is on the account
first. A new instance does write its own line over the account's line of a key it lists (cloud-init's
`update_authorized_keys`; X19's case 5 saw the comment go where `sshkeys` held the key bare), so `sshkeys` holds the
very line the account was given, and the line stays the fleet's. A machine's line of the fleet's key is recognised by
its comment (`keylines_read.COMMENT`) only where a line's IDs are read, and only to act on a line that has them: a
take's one reader, `adoption.strangers`, chooses by a line's comment the keys the take offers to remove (every line of
a key one of whose lines names a controller of no record's, `deploy._strangers` going by fingerprint), and spares a key
whose fingerprint is a kept key's; the adopted machines' undo keeps any other as the owner's edit.
`status` goes by the key itself, its fingerprint against the record's controllers' keys. So a line whose comment went
is never taken for a key of no fleet. A VM refused (no address, its line not added, its keys not written, its
`aw-reader` not made: `UNADDRESSED`, `UNKEYED`, `UNREAD`), or a run that stops between VMs (`STOPPED`), keeps the VMs left
listed, the mark and the record naming no controller. The mark of none lets a changing run through meanwhile (`aw
deploy` may make a VM; review 611's H1, ruled so), so every run, the first and a run again alike, lists the pool again
and adds to the record's list each VM of the fleet's neither on it nor handed over (`missing`, by identity, so a VM made
again under a handed-over name is handed over too); a VM the pool no longer holds is taken off (`GONE`). The mark and
the record are named only once a listing made after the last VM was handed over finds none missing, and only then does
the last ssh go (`tests/unit/test_control_machines.py` against the fake and F30's stand-in machines: the order, a stop,
`GONE`, the listing's refusals; `tests/unit/test_control_bootstrap.py` the last step's order, a stop after each VM and a
run again with a VM made between the runs).

The hand-over ends with the controller running the fleet by the fleet key alone (card L19c). Before the last ssh the
computer sends the export it wrote (or kept) to the import step; where the one kept is not there, or is of a vault,
hosts or a `machines.yml` other than the fleet's now (the vault's and `machines.yml`'s digests and the hosts it was
written of kept beside `export` in the bootstrap's record), it is written again first, its passphrase asked where this
run has not, and the line says so (review 645's H1 and L2, review 663's M7: the controller scans and proves each adopted
machine where its own copy of `machines.yml` says). Where the controller imported an export of the vault and
`machines.yml` as they are now (or the take's end removed the vault) and of the hosts the record holds (`imported`,
`imported_vault`, `imported_machines`), the last step answers at once, writing and importing nothing (`_imported_now`,
review 649's L4). The import step (`handover.py`'s `import`, its bytes framed after the
request's line as the restore's are) opens it through the base's one reader (`fleet/importing.py`'s `opened`,
by the export's passphrase: typed again on a run again where the controller has not imported it yet), puts the vault's
secrets, and the export's `claude_code_settings` (`handover._managed`), into the key holder's store (`secret.put`, as
root), that setting taken out of the staged `settings.yml` through the fleet's settings writer (`handover._unmanaged`,
the file removed where it holds nothing else), so the service's fleet folder keeps none of it (review 685's H2), and files each VM's host key from it for the fleet key
(`host.file`, which root may ask too), never writing the vault there. It keeps each host's hop keys of the export's
`hop_keys` member ([§16.9](9-fleet.md)) by `hopkeys.keep(home, host, keys)`, in the staged fleet folder, so that they
come in with it, owned by the service (`handover._hops_kept`, review 649's M1): a hop the export carries no key for
stays refused at the controller. The step's line names the files, then each count of secrets, VMs' host keys and hosts' hop keys that is not nought, singular for one (`handover.imported_said`, card L86). The staged record names the control VM the request names (`controller`, the ID
`controller.json` keeps), with no hand-over under way (`handover._named`, card L66): the control VM's own record names
it, as `adoption.party_of` holds a controller's record to. It then renames the export's other files into the service's
state folder's `fleet` folder, which L46a's `Fleet` reads, keeps that control VM's ID beside it (`record.SELF_FILE`,
0600, the service's: its own ID, which its jobs are handed, never read from the record alone; review 684's D1) and the
export's digest (`fleet-imported`), which a run again reads first. A folder of another fleet there is refused before
anything is put. A fleet of machines alone's export (card L71) is imported the same way: its `machines.yml` the
service's, no host's folder and no hop's key. At this computer, the adopted machines' hand-over run again
(`adopted_again`) opens such a fleet's vault by the listed machines' settings (`_alone_key`), where a fleet with hosts
opens it by the current host's.
Once the record names the controller, the computer starts one job of `machine.take` (`job/take.py`) for each VM it
handed, in turn, through the controller's API, holding the VM from its place as a deploy naming it holds it
(`verbs.placed`, review 685's L3); a take the controller refuses for no status read having landed with the VM's
address (`signins.UNPLACED`: its first read, made due by the import, may land after the takes are asked) is asked
again, said once, for `taken.PLACED_MOST` at most (`taken._placed`, card L43's third round). The refusal makes the
status read's row due at once (`main._unplaced_read`, by `Scheduler.due` as a deploy's end makes it), once a VM each
`UNPLACED_READ_EVERY` seconds by the scheduler's clock, so a take run again alone, with no other operation to make a
read due, still waits for a read that is under way (card L43's finding 32). The job reaches the VM
through `Reach.machine` as its automation account,
signing with the fleet key through the relay, and in that same reach the helper's `keylines-only` takes every other
key's line off the account ([§16.10](10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)), so the
fleet key is its only entry; vm_user's account is never so changed. Nothing is taken where sshd did not say which
files it reads, or names an `AuthorizedKeysCommand`, as no file's state then shows the fleet key alone lets in
(`keylines.Unproven`), nor where no `vm_user` is set (review 645's M2 and L1). Each job that took its VM has the
service keep that VM's identity in the fleet's folder (`fleet/taken.py`'s `taken` file), from which the controller's
deploy reads, machine by machine, whether a VM is taken (card L46d), never from job rows or a computer's record. The
computer records a VM taken only once that file holds it, read back (`taken.read`); a take the service did not keep,
as it restarted, is asked again at the next `aw control take` (review 649's L3). A VM the fleet reaches as vm_user's own
account (no `vm_automation_user`) ends settled as kept (`keys.unaccounted`): the person's key and the computer's vault
stay, the line naming that setting, and it is never asked again (M1). A VM every landed status read lists no more is
refused `machine.gone` and drops out of the count (M5). The take says each VM by its name beside its identity, the
name the bootstrap's record keeps as it was handed (`handed_names`, `taken.named`, card L67), the identity alone where
none of one line was kept. Each VM is kept in the bootstrap's record as it settled
(`taken`, `gone`, `unaccounted`); one whose job fails otherwise (the reach refused, `UNSETTLED` until card L46d wires
the hosts, no line of the fleet key on the account, a file left as it was, a release skew or a refusal said as a line)
keeps the person's key, and the hand-over says so with the line that goes on (`taken.goes_on`, naming each VM left
and `aw control take`, which runs the takes again from the first VM not settled), at its end and as its NEXT STEPS
line, and ends failed (2), as one left to hand over does (card L43's finding 32: a VM powered off at its take waited
out `PLACED_MOST` with no address and the run said nothing). `aw status` at the client says each VM the record keeps
handed and none of `taken`, `gone` or `unaccounted` (`taken.untaken`) as a line to do with the same command
(client/status.py's `UNTAKEN_TODO`). A VM the record keeps as taken is never trusted to it
(card L19c, found live at L43's sitting, where an older configure put the person's key back after the take): each
take runs its job again on it first (`taken.PROVING`), whose `keys.taken` event counts the lines it took out
(`take.REMOVED`); one that took a line out is named as taken again (`taken.RETAKEN`), one whose job fails is said
unproven (`taken.UNPROVEN`), the vault then kept and the take failed, and only one that took nothing out is said to
answer to the fleet key alone still (`taken.STILL`). Only once every VM is taken or gone is the
computer's `vault.age` removed, and only where its digest is the one the export the controller imported was written of
(`imported_vault`); its vault key goes with it only where nothing kept is opened by it: no `vault_key_file` or
`vault_key_command` names it, no `init --export --recipient` sealed an export to it (`keyed_export` in the bootstrap's
record, never its path, which a record given up keeps alone: review 649's L2), and the export kept is sealed with a passphrase (`client/taken.py`'s `unvaulted`, whose line names the VMs only where the hand-over handed one, `UNVAULTED_ALONE` and `VAULT_CHANGED_ALONE` where it handed none: card L86). F23's H3 is
lifted for the controller's configure (`wiring.automation`'s `taken`): an automation account is taken where
`common_user_passwordless_sudo` is off, as the fleet key alone then reaches it.
From then on the computer's engine refuses every change to the fleet by the mark (`fleet/mark.py`'s `may_change`): one
mode for a fleet at a time. `tests/unit/test_control_take.py` holds the import, the take's work and the computer's
turn, a stop after each VM and a run again among them.

The fleet's adopted machines are handed over at the computer too, each by the person's key, in an order safe to stop
anywhere (card L20b, `control/adopted.py`, from experiment M-4 and `N-23` section 13's points 8, 11 to 14 and 16): the
controller's two acts on a machine (`Controller`: a scan of its host key at the address it will use, and a proof) and
the computer's (`Reach`, `Over` the real one) are handed in. `control`'s last step (card L20f) runs them for every
machine `machines.yml` lists, after the VMs and the bootstrap key's closing, with the pools' marks named as the `pool`
hook (a rebuild's last step names them alone): each machine reached by the person's key as `aw init --check` reaches
it (`client/handing.py`'s `reaches`, the fleet opened with no Proxmox host, sudo's password the vault's; one that
opts in as its automation account, card L20d), and the controller's two acts as jobs this computer starts as its
client (`Relayed`, a machine not scanned yet scanned before its proof), the record naming the controller with the
machines left on its list (`bootstrap._marked`), a stop leaving each machine not yet begun unread and on the list until
a run again reads it (a first run's list holds every machine `machines.yml` lists, review 682's L5), neither scanned nor
locked once it came (`planned`'s `stop` and `handed`'s `lock`, `ADOPTED_STOPPED`; review 663's L3), its exit status
J6's (`bootstrap.adopted_over`, which says a `machines.yml` out of its shape as `ADOPTED_UNHANDED`, review 671's L1), and
a run again going on from them (the VMs' list keeps no adopted name, compared by casefold, `_vms_left`). A name the
list still holds that `machines.yml` lists no longer is taken off it and said with the way to give the machine up
(`UNLISTED_NOW`, review 671's L2); a list so left empty finishes the hand-over (`HANDED_WHOLE`). Before any of it,
where `machines.yml` is not the one the controller took last (`imported_machines` in the bootstrap's record, the digest
the import or the last send kept), the computer sends it by one call over its session, `machines.listed`, with the
file's text (`bootstrap._relisted`, review 682's M1, card L69), read once, so the digest kept is the text's: the
controller makes it its copy only where its own reader takes it against its fleet, its hosts' names and the VMs its
reads hold kept apart, and it is no more than a job is handed (`layer.EACH_MOST`; `Opened.relist`; `machines.refused`
otherwise, the reader's sentence its fact `said`, the controller's path cut to `machines.yml`), never through a link
(`machines.linked`), `machines.uncopied` where the write fails and `machines.unopened` where it holds no fleet; it
answers its digest and records the call in the audit trail either way. The computer keeps the digest only once the
answer names it, and says so (`LISTED_SENT`); a file past `EACH_MOST` is not sent (`LISTED_LARGE`). One refused, lost,
past the bound or answered in another form is said as `ADOPTED_UNHANDED`, with the controller's reason, nothing handed
over, the list and the digest as they were, so the next run again sends it again; an unchanged file sends nothing. So
a wrong address, port, user or `automation` fixed in `machines.yml`, or a machine added, reaches the scans and proofs
of the next run again, while the hand-over's list holds a machine; once it is empty, every verb a client asks of the
controller whose words name a machine (`vm_name`, the verb's own `Words`) sends it first where its digest is not the
one the controller took, whatever it lists now, so a machine taken out or renamed reaches the copy too
(`remote.relisted`, once, before the verb's own call, so `aw login pi` and `aw deploy pi` alike, a deploy's adoption at
a client (L44b) after it; never under `--check`, nor for `status` or an agents' device; a send that fails or a file the
reader refuses stops the verb, said, exit 2; reviews 693's M1 and 703's M1, M3, L4 and L7, card L44c). Admission gives
`machines.listed` to a device of kind `computer` alone (`ROLES`, `KINDS`), as `machine.released`, and asks no passkey
where it widens nothing: the file is the person's own. But a relist that adds a machine or widens one's `user`,
`automation` or `repos` gives a
party what it did not have, as `vm_user` and `--repos` under the App do, so it waits for a person's approval as
`settings.set` of `vm_user` does (review 693's M2, card L44c): `Opened.widens` reads the text and the copy with the
same reader and names each machine `controls.widened` finds wider (one the copy lists not by casefold, another user,
`automation` turned on, `repos` past the copy's or to or from the fleet's own); a text with none is the copy at once,
and one with any is asked of the approvals' list (`Reason.SETTING`, run at its asker's repeat). Its `request_id`
names one ask, never the text alone: the computer keeps it (`bootstrap.LISTING`) while that text waits, so the run
again spends the approval, and draws a new one for any other outcome or text, so a text approved once, narrowed and
sent again is asked again, never `request.reused` (review 703's H1; `LISTED_HELD` says the machines that widen
against the text the controller took last, the approval's ID and its page's link; `tests/unit/test_control_opened.py`,
`test_control_approvals.py`). The run again is the client's: the record names the controller, so
`control` with no option but the bootstrap's own (`MAKING`; a later word, `--retire`, `--replace` or `--approve` goes
on as it would), at the computer whose record hands machines over to it (`client/remote.py`'s `handing_adopted`), runs
`bootstrap.adopted_again`, the hand-over of those alone and then, the list empty, the VMs' take where the controller
imported this computer's export (a rebuild's record keeping it, `_take_kept`; `LISTED_WHOLE` alone where none was
imported). A machine the list holds
already (`adopted.Judged`'s `owed`, set at any run, a first one's or a run again's, as after a rebuild: card L99a)
stays on it until it is proved, and one whose marker names the controller already goes on it alike, at a first run
too: its key line is found and the controller's scan and proof made, which files its host key, and only then does it
come off, so one whose proof fails is on the list until proved, as `UNPROVED` says: it stays there, or goes back on
it where it was handed already and is checked at a run again (review 745's L1); one not reached stays; while the list is not
empty the computer's vault and its key stay, said (`client/taken.py`'s `LEFT_TO_HAND`, `LEFT_TO_HAND_ONE` for one machine, as `adopted.py`'s `STILL` and `STILL_ONE`), since its reaches open the
vault. The
scan is a job of `machine.scan` (`job/prove.py`: `ssh-keyscan` of the address and port the controller's own
`machines.yml` gives, the service's `Opened.listed`, its keys said in one event); the proof a job of `machine.prove`:
the host key this computer holds under the machine's name that the scan showed, filed for the fleet key under the
machine's listed identity (`host.file`, its grant's `Allowed.file`, that grant's target alone, and a listed identity
by no other grant than a proof's, as `host.unfile`; review 703's L5), then a login through the relay as the account listed, `aw-auto` where
`machines.yml` opts the machine in, J5's read of its marker and `sudo -n true`, then the read job's line (`prove.lined`,
card L84), nothing else; each locks the machine exclusively. The read job's line is the probe key's (`key.public` by
the probe key's name, `Allowed.reader`: a proof's and a deploy's grant alone) as `guest/reader.py`'s `adopted_line`
writes it, its comment the product's naming the handed record's fleet and the controller's own ID, put on the
person's account (`machines.yml`'s `user`, which the service's `Opened.listed` gives beside the account proved, with
the machine's `vm_projects_dir`) by `keylines.add_reader` through the proof's login, by `aw-auto`'s sudo where the
proof logged in as it (keylines' `person`, card L46s); its folder `vm_projects_dir`, else `~/projects` of the person's
home as `getent` gives it. It is held where it is the first of its key's lines sshd reads, else appended to the first
file with the key's other lines there taken out (an owner's change of it said); a copy commented out is the owner's
no, said in the proof's event, the machine handed over unread, and so is a person or folder the gate's words refuse
(`reader.unreadable`: root, a word not plain), which nothing reads: the controller's status says it so and never
dials it (`status_pool.UNREADER`); one not put on fails the proof, saying why. A
machine whose settings the service cannot resolve is refused its proof with why (`unresolved`), never as one with no
address. A hand-over undone after its proof takes the line out with the fleet key's (`adopted.Over.undo`). A configure at a controller (`configure.Configuring._reader`, the probe key's line
the opened host carries, `fleet.Host.reader`) puts it on again, so a release's new probe is pinned at the machine's
next deploy there; a release of the machine (`release.own_lines`, at a computer or a client) takes out every line
whose comment names the fleet and a controller the record names, as it takes the controllers' own
(`keylines.read_lines`); status names no such line among the keys no list names where its key is a probe key the
record keeps of its controller or an active one and its shape the helper's (`keys.read`: the fleet's ID, those
controllers' and their probe keys, which the held probe takes, beside the controllers' keys, J13a;
[§16.10](10-guest.md)), never by
its comment alone. The control VM's own record keeps no entry of its controller (the hand-over's import names it the
controller and writes none; the entry is the computer's record's), so there the read counts that controller's own keys
as the entry would give them: where the service's settings mark a record that names the control VM's own ID
(`record.own_id`) and keeps no entry of it (`status_given._unnamed`), the read job asks the key holder for the fleet
key's public line (`key.public`) and hands it, with its probe key's, to each host's read (`status_given.owned`), the
fleet key's beside the active controllers' keys, and on a listed machine the probe key's and the controller's ID among
the read's. Where the key holder answers no fleet key's line (a refusal, or a key holder that restarted between the
job's asks), the job says the refusal's code as an event of the run (`status_read.UNKEYED`) and that read asks no
machine's keys (`owned` takes the keys out of every block), so it names no line no list names, and never puts
`--remove-key` beside what may be the controller's own key; the next read asks again. That is the smaller of the two
ways: saying the keys unread would need a road of its own from the child to the report. A controller handed over
before this needs nothing written: its next read counts them (live check F8,
where every VM the controller made named its fleet key as one no list names, and the line's own advice, to take it
off, would have cut the controller off; `tests/unit/test_control_status_read.py`). The read logs in by that line alone: as the person's account, never `aw-auto`, the job's
agent holding the probe key and the hop's key held to the hops (above), the line's gate run with no command. A proof that fails takes out the key it filed (`host.unfile`, which a proof's grant may ask for its own
machine alone, shielded from the job's stop, and an unfile that fails passed by so that the proof's own why is said:
review 682's L1 and L2), so a machine re-keyed under its name is proved afresh; a key filed already for another
(`host.differs`, a machine handed over then re-keyed) is said with the way out that is built, `aw release` giving the
machine up with the key filed, and `aw deploy <name>` at the person's computer then adopting it again and handing it over
(`OTHER_FILED`, L44b), and one filed for another machine (`host.elsewhere`, two machines of one image) in its own sentence
(`ELSEWHERE_FILED`; review 663's M3). A machine whose sudo asks that account a password is never handed over: its proof
fails at every run,
whatever the vault holds (review 663's M6). Neither is a
hand-over step: the bootstrap account is closed at the last step, and a run again, or a client's typed name, has no
other way in than the API. `tests/unit/test_control_prove.py` holds the two works, their arguments and the computer's
side; `test_control_bootstrap.py`'s adopted case the last step through `control` and a run again through `dispatch`. `planned`, before
the yes, refuses
a record that names, or hands the fleet over to, another controller (`ELSEWHERE`, exit 1, nothing asked of any
machine) and judges each machine by its marker, read by J5's `marker.read` as the account: this fleet's with controller
none is handed over, one naming this controller is checked, and anything else is left and said in `decide_party`'s
sentence; for those two the controller's scan must show the host key this computer holds under the machine's name
(`hostkeys.kept`), or the machine is named (`UNSCANNED`, `OTHER_KEY`, `UNFILED` where this computer holds none, and
`NOT_READ` where this computer did not reach it) and changed by nobody: the scan proves reach and the host key, never
the login. A machine this computer does not reach goes on the list only where the record names no controller or lists
it already (`NOT_RELISTED` else), so a finished hand-over is not reopened. `handed` then writes the record's list
(J15's `handing_over`: every machine still to hand over, an unreached one among them and a checked one until its proof,
never one left; card L99a) with the controller's key (J13a), before the first marker and wherever the record may come to name the
controller (`bootstrap._marked`); then each machine, under its run lock (cards L20a and L20e, `lock`, by default
`locked`: each `Over`'s take with no wait; a machine another run holds, or whose take was not reached, is left
untouched and refused (3), naming whose run holds it or why, and a lock lost during a machine's hand-over stops that machine alone where it was, its failure said,
and the next goes on): (a) the controller's key line by J17's `keylines.add` (a line the owner edited found by its key and left;
a copy commented out the owner's no, which leaves the machine, says so, `DECLINED`, and takes it off the list, so the
hand-over finishes; a run again leaves it alike while the copy stands, as J17's read does not report it before the
yes; a machine whose sshd names an `AuthorizedKeysCommand`, which the retire's proof refuses as unshown, is refused
here too before its proof, its line taken out again, `COMMANDED`, by `keylines.commanded`, the one rule of both: X77a's
case b); (b) the controller's proof (its login, J5's read of the marker, `sudo -n true`, nothing else); (c) the computer,
never the controller, writes the marker naming the controller by L20's `marker.swap` with the token of the plan's own
read, the days of the marker kept only where it is this fleet's, and only then takes the machine off the list
(`bootstrap._off`, which drops the hand-over once the record names the controller with none left). A proof that fails
takes the hand-over's own line out again (`Over.undo`: only where every line of the key stands in the product's form
for this fleet and controller, so an owner's edited line stays) and leaves the marker; a checked machine keeps its
line. A marker changed since the plan (`Differs`) is left unwritten and said, and the line taken out the same way,
unless the marker, read again, names the controller now or cannot be read. Last, where a machine names the
controller, or the record does, or a mixed fleet's pool's mark was named first (`pool`, which the last step hands over only where the fleet has a Proxmox host), the record names the
controller by J18's `mark_copied` alone, which keeps the list while a machine is on it (its line says the controller
is the adopted machines' hand-over's where there is no pool); else a hand-over left with no list on a record naming no
controller is dropped (`bootstrap._dropped`), so a run that handed nothing over leaves no hand-over to anyone. The exit
status is J6's: 2 where a machine was not reached or failed, 3 where one was left, 0 only once the list is empty. At a
client, a machine's typed name, which `decide_party` answers with an adopt carried out by the controller, is that
machine's hand-over in the same order (`one`): its marker written once, with the decision's token (`any` after a read
root alone may make, root's token said first), a marker of another fleet's written with the day of the write and no
`configured` as deploy's adopt does, and the machine taken off the list where it stands there. No module of
`control/` but `adopted.py` and the retire's `retire_machines.py` (card L25e) swaps a marker, none imports `adopted.py` but those its scan names (`bootstrap.py` and
`client/handing.py`),
and none writes or removes one by the base's verbs (`tests/unit/test_aw_marker_swap.py`'s scan); J6's scan
(`tests/unit/test_aw_adoption.py`) pins each call of `_machine`, `handed` and `one` that reaches a write of
`fleet.json` with what it hands; `tests/unit/test_control_adopted.py` holds the order, M-4's table of who may change
each machine after each stop and the list at each, the refusals and the exit statuses.

A machine `machines.yml` opts in to the automation account `aw-auto` (card L20d, experiment X73,
[§16.10](10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)) is acted on as that account, so the
controller holds the account's keys, never the owner's. Card L20d builds the account and the four verbs the rest calls
through `lib/claude_vm/guest/account.py`, each as root: `exact`, the account's keys made exactly those given over every
file sshd reads for it (the hand-over's controller key alone, L20f; the person's put back beside it and proved, then the
person's alone, at L25's retire); `end`, the account's sessions of other keys ended with their logind sessions, never
the caller's own, and a session left said loudly (L20f's hand-over, from the controller's own session, so that a
connection opened before it is gone); and `make` and `drop`, which deploy and `aw release` call at the person's
computer. A dead controller's machine is taken over by L25 through the owner's `user` and its sudo, `exact` with the
person's keys and `end` of the controller's: where `user` has no sudo, only the console is left, which the opt-in's plan
says before the `y` (`account.TAKE_OVER`). The `account` scenario holds X73's five items against the built verbs
([§11.3](../testing.md#113-the-playbook-scenario--just-test-system)).

A job runs in a unit of its own: `lib/claude_vm/control/job/units.py` holds the job socket, which the service's account
alone may open and which makes one instance of the job's template a connection, and the template, run as the job's
account with no state directory of its own, the jobs' state folder out of its reach by path (`InaccessiblePaths=`). A
job's short-lived files never touch a disk: its runtime directory (`names.JOBS_RUN` and the instance, 0700, the job's
account's), on `/run`'s tmpfs, made at the unit's start and removed at its end however the job ended, a SIGKILL
included, is its home (`HOME`) and its temporary directory (`TMPDIR`); its `SHELL` is `/bin/sh` (`units.SHELL`), since
OpenSSH starts a ProxyCommand as `$SHELL -c` and the job's account's shell is `nologin` (L46a's Note); each of them
every child `Context.start` starts too, and `tempfile`'s while its work runs, so a base run's directory, the layer-1
child's generated files and Ansible's `local_tmp`, is made there with no change to the base's `mkdtemp`; it holds the
file for systemd's result too, and nothing that must outlive the job, which is in the job's folder (its record, its
events). Its shared connections alone stay in its private `/tmp` (`/tmp/cp`, short enough for a 32-character VM user,
never in the run's directory), which no other job sees. The controller's role refuses a machine whose `/run` lies on no
tmpfs (`findmnt
--target`), naming what it is. Nor does a job's memory reach a disk another way: its unit keeps no core of it or of
its children (`LimitCORE=0`, and `CoredumpFilter=0` for a core handler that ignores the limit) and gives it no swap
(`MemorySwapMax=0`). The jobs' slice is bounded, `MemoryMax=` 3072 MiB (`units.SLICE_MEMORY_MIB`), their share of
`/run` counted in it: twenty deploy jobs peaked at 2,346 MiB in X17's trial, and the bound leaves 843 MiB of the 3,915
MiB a 4 GiB VM's kernel gives (about 0.5 GiB used at idle), so a burst past the twenty ends a job, never the service or
the key holder. The job's unit takes `OOMPolicy=kill`, so the job the kernel picks goes whole with its children,
never through its stop as though cancelled, and the service says a unit that left `oom-kill`, where the job wrote no
outcome or a cancel, as stopped at the jobs' memory bound (`starter.BOUND`). Every job runs as
the one account, and `ProtectSystem=strict` leaves `/run` writable and `PrivateDevices=` the machine's `/dev/shm`, so
`/run` is read-only in each unit (`ReadOnlyPaths=`) but for its own runtime directory; every other job's is out of its
sight, an empty tmpfs over the jobs' runtime folder with its own bound back (`TemporaryFileSystem=`, `BindPaths=`),
since the one account would read them; its `/dev/shm` is its own (`TemporaryFileSystem=`); and `PrivateUsers=yes` gives
each unit a user namespace of its own, across which the kernel refuses one job's descriptors (`/proc/<pid>/fd/<n>`),
`root` and `environ`, and those of its children, to another, its
private `/tmp` and its masters there included. It does not refuse a signal: the kernel lets one through wherever the
sender's uid is the target's, so one job can signal another, and a job stopped by another's SIGTERM reads as one systemd
stopped. A uid a job (`DynamicUser=`) or `PrivatePIDs=`, from systemd 257, is L17's. Inside it every account but root
and the job's own reads as the overflow uid, the service's too, so the job compares nothing with the service's uid: the
socket admits the service alone. A watchdog that kills with SIGKILL so that no core holds a secret, and
`KillMode=mixed`, so that a stop and the runtime limit reach the job alone and run its own ladder, with a stop's bound
past the ladder's grace. The service's side is `lib/claude_vm/control/service/starter.py`, the jobs' `Starter`: it
connects, names the job with a descriptor of the job's folder, and takes the answer, the instance's name and its
invocation, as the unit that runs the job, kept in the job's folder and never parsed; a reset or an end before any
answer is a start that did not happen. The job socket is stopped only for the updater's last listing of the jobs and
its switch (below), its path then gone, which is the starter busy: admission refuses a job-starting request
`controller.busy` before it writes anything of the job, its row, its locks or its `request_id`, auditing the refusal
alone, so nothing is lost and the attention list names nothing; the refusal says to ask again in a minute and, where it
lasts, that an update was cut short, which asking for it again ends. A connect refused after the admission (the socket
stopped between the two) is a busy controller too: the job alive no longer at once, so it settles lost and its locks are
free for the start asked again. A job whose own connection breaks before its work began (the socket stopped, or the service gone, between the
accept and the start; card L15a, found live at L43's sitting) ends failed in `job/main.py`'s `UNSTARTED_SAID`, never
the bare exception: the controller's connection broke as it does while the controller switches release, nothing ran,
ask again in a minute; its end event carries `drawn.UNSTARTED`, by which the client adds the line that asks it again. The job makes every write of its own (its record, its events) through that
descriptor. A descriptor opened in the service's mount namespace is bound by no mount of the unit's, so `..` from it
reaches the jobs' folder: that folder gives the jobs' group nothing (`aw-service:aw-job` 2700, setgid so each job's
folder is made the group's; the service's chmod of a job's folder, sticky and 1770 whatever the umask, sets no setgid
bit, which its unit's `RestrictSUIDSGID=` refuses; the service, in that group, gives `inputs.json` the folder's group,
and its other files there, `unit.json` and the exit record, are its own group's), and the starter hands no folder from
a jobs' folder of another mode. So no job
reaches another's folder, by path or through its descriptor; and since each job is undumpable from its first step, which
makes its `/proc/<pid>/fd` root's, neither another job nor a child of its own lists its descriptors. Only then does the
starter open the grant the job's admitted method and arguments ask (the `jobs` row's, never a file a job can write) at
the key holder naming that unit, hand the grant's ID over, and close it where the job does not say it redeemed it; a
unit that answered and then failed its start is stopped. A job's folder is sticky, and the service reads its own files
there (`inputs.json`, `unit.json`) only as regular files of its own, off its loop, never waiting on a FIFO; what a job
writes there (its record, its events) is that job's own word, held to its form, and the record is written by a scratch
file renamed over it, never through a link. The job takes its folder and its inputs only where its own account does not
own them. A job is alive while its unit is active with the invocation it answered with, read by `systemctl show`, never
by the unit's `Result=`, which a collected unit always reads `success`; the service's own `systemctl` children are
handed no `NOTIFY_SOCKET`, nor the rest of `main.NOT_HANDED`, as a job's children are not, so its unit
(`NotifyAccess=main`) logs no refused notification of theirs (X5: 3716 lines in an hour). A cancel goes on the job's connection once the
job has redeemed its grant, one asked while the start is under way kept for that moment, so the job ends `cancelled`
(review 2026-12-24's O2: `tests/unit/test_control_job.py`), or, where the service has started again since, as a stop of
its unit while that unit still runs the job's invocation, which reaches the job as SIGTERM; every call to the key holder is
answered within a bound, and a connection a call failed on is closed. The job, `lib/claude_vm/control/job/main.py`, is
one process: it makes itself undumpable, answers, handing the service its event file and the file for systemd's result,
is told its grant and redeems it on a connection of its own, so that the key holder sees its unit, and only then may its
kind's work ask for a secret, each struck from its events. Each child its work starts has the job's home for `HOME`, and
none is `ssh`, whose children are the SSH runner's. Its events are numbered on from the last whole line of their file,
each line written whole and read at once, a torn last line ended first. A stop, the service's cancel on the connection
or systemd's SIGTERM, runs one ladder over the children its work started and those of each base run its work registered
(`runs/children.py`): SIGINT to each Ansible child's group, the grace ended as soon as none lives and no window the work
holds open (`Context.shielded`) is, or at 30 seconds, SIGTERM to the rest, the job's own masters closed with `-O exit`, then the exit record, the base's `job.json`, all well
within the unit's stop bound. A line on the connection it cannot read ends the job as failed. The record keeps each
machine's last end among the job's events, its outcome, stage and why (`machine_outcomes`, the base's shape, each why
cut at `WHY_MOST`), and, at every end and as each clone a base run records is written (`runs.Job.heed`, so that the
record a killed create leaves names the VM it sent, X5's case 1), the machines its base runs named (`machines`,
`making`, `names`, as the base's record), the clones they sent that none saw end (`cloning`) and each name they sent a clone for (`sent`), neither of
the two where a run's record lacks either, which the agents' cap reads (above), so a
deploy's failed task, said in the base's words with its message, is still read once the unit and its runtime directory
are gone. The program the stop runs,
`lib/claude_vm/control/job/exit.py`, holds no descriptor of the folder: it writes systemd's result into the file the job
handed the service, and once the unit is gone the service writes it into that record as the unit's word, whatever the
job wrote. The job could have written that file itself, so it decides nothing: a job that wrote no outcome is `failed`,
with the unit's word in its why (that it left none, where the file reads no result) and an end event, and one that wrote
an outcome keeps it, so a job its runtime limit stopped reads as cancelled by SIGTERM. A service started again since
holds no such file, and cannot ask systemd for the unit's word: the unit (`CollectMode=inactive-or-failed`) is
collected at its end, its invocation then empty and its `Result=` success whatever the end (X2). So a job that wrote no
outcome is written `lost`, with why (`starter.UNKEPT`) and when, the row's state; a job that wrote an outcome keeps it,
and a record the service already settled so (`systemd` null) is left (X5's cases 2 and 4c, review 735's M1).
The program removes no run file, since the runtime directory and the private `/tmp` go with the unit and the control
group's end takes what the job left (`tests/unit/test_control_job.py`, and `molecule/job/`, where two jobs run in their
units under a systemd of a container's).

**The update against running jobs, model-checked** (`tests/formal/ControlUpdate.tla`, run by `just formal`; the skill
that says when and how, `.claude/skills/verify-control-update/SKILL.md`). A TLA+ model holds the updater's drain and
switch, the service's admission, start, cancel and settling of a job, the job socket and its units, and each job's first
steps, each action one step of the code (one `await`, one store transaction, one `systemctl` call), quoting the lines it
stands for, which `tests/unit/test_control_update_model.py` holds to the code. TLC, pinned with its Java by SHA256 in
`tools/formal.py`, checks every interleaving of two jobs and an update, a crash of the updater and the update that
finishes its mark included, with systemd's late start of an accepted unit and without: no unit starts between the last
empty listing and the reload; a start refused busy binds nothing; a refused connect settles lost and frees its locks; a
cancel asked during a start reaches the job, and one asked before it ends the job unstarted, its lock rows freed; every
return leaves the socket listening; an update's outcome stands though its asker is restarted; every drain ends. With
L43's finding 11's and O2's fixes each reverted, the quote test named the actions the code no longer matched, and TLC
failed the model brought in step by hand. It found two in the code it was written against, both since fixed. With the
late start, a unit systemd queued at the accept, before the socket's stop, lists `inactive` and began after the last
empty listing: systemd queues an accepted connection's unit's start as a job, the unit stays `inactive` until the job
runs, and `systemctl list-units` names that job in its `JOB` column ("Pending job for the unit"), shown where any listed
unit has one, so `updater._jobs` counts an instance whose job is pending (`JOB_TYPES`), read in the same listing as its
state. And a cancel asked between the admission and `Units.start`, which finds no start under way, no connection and no
`unit.json`, was answered `"sent": false` while the job worked to its end: `Jobs.launch` now keeps a cancel asked from
its first line on (`_launching`, answered sent) and reads the job's row last before `Units.start`, for one set before it
began (a sign-in's code put first); either closes the job `cancelled`, its lock rows with it, its start never begun
(`_unstarted`). No await comes between giving up the kept cancel and `Units.start`'s `asked`, so a cancel after it is
sent once the job redeems. CI's `formal` job runs `just formal` and `just formal --breaks` on every push to `main` and
on each pull request that changes the model, its runner or a file it quotes, read from the model's own quotes
(`tools/formal.py --covers`; [CI](../ci.md)).

**Who may change the fleet's machines, model-checked** (`tests/formal/FleetOwnership.tla`, run by `just formal` beside
the update's model; the skill, `.claude/skills/verify-fleet-ownership/SKILL.md`). A second TLA+ model holds the runs of
this computer's that move the fleet between it and its controller (the hand-over's last step, `aw control take`,
`aw control sync`, `aw control --retire` and its give-up, `aw control rekey`, `aw init --import --take-over`), the
controller's scheduled export, its admission and its hold, one deploy job, and the world's faults (the control VM
stopped, a message lost, a run stopped), over the pool's mark, the records, the store, and the keys and logins on each
machine. Each action quotes the code it stands for, which `tests/unit/test_fleet_ownership_model.py` holds through the
quote reader both models' tests share (`tests/unit/formal_kit.py`). TLC checks every interleaving of two VMs and an
adopted machine, one job, one stop of each kind, one lift and one lost message against fifteen properties: at most one
party can change a machine, and at rest one can; a hand-over leaves no machine that no one may change, and a VM it
could not take fails the run by name; once the record names the controller an export follows, and sync says of one a
take-over refuses; a take-over goes on only while the control VM is kept down, and one that fails leaves the old holder
whole; no job admitted before the hold writes after the proof, and no lift lands between `still()` and the record; a
retire leaves no credential the controller delivered; the secrets stay opened; and a stopped run is finished by running
it again. With finding 29's, 32's and 35's fixes each reverted, the quote test named the actions the code no longer
matched, and TLC failed the model brought in step by hand. It found three in the code it was written against:

- Fixed: a lift between the retire's drain and the hand-back it asks again where the store changed
  (`retire._changed`) let that hand-back hold the controller again (`jobs._admit`: no holder, so it holds for the
  caller) with no drain after it, so a job admitted after the lift ran on through the proof, `still()` and the
  record. The retire now holds and drains again after each such import (above); `finding-1-reverted` holds it.
- Fixed: `retire_machines.finished` left on an adopted machine the gh login a controller's job delivered (round 9's
  gap); it now takes it out by the VMs' rule (above); `finding-2-reverted` holds it.
- Kept, by design, in the runner's `known` with the steps its counterexample takes: a hand-over stopped in its take
  is finished by `aw control take`, which `aw status` names, not by `aw control` again, which goes to the controller
  once the record names it; and a take stopped while this computer's retire holds the controller, or a take or a
  retire stopped while a give-up left a re-key owed, is refused until `aw control rekey` or a give-up lifts it. Each
  says so: `aw control` with no word, its take owed, refuses naming `aw control take` (`control.UNFINISHED_TAKE`); a
  take refused under the hold names `aw control --retire --give-up`, `aw control rekey` and
  `aw control --lift <computer>` (`taken.HELD_LIFTS`) or, a re-key owed, `aw control rekey` (`REKEY_LIFTS`); a
  retire's hand-back or hold refused for the re-key names what lifts that hold for each of its causes
  (`retire.REKEY_OWED`), and the give-up that owes the re-key names `aw control rekey` (`GIVEN_UP_OWED`).

The job's first kind of work is `credentials.renew`, `lib/claude_vm/control/job/github.py`: GitHub brokered as the owner
(decision 2 of the nine; X34). The login is gh's `hosts.yml` alone, kept in the key holder's store with the access token
and the expiry gh recorded beside it; the kind's grant gets the login, the token, a refused login's digest and the record
of deliveries, and puts those and the expiry. Under an exclusive lock on the login, a renewal writes it into the job's
own home, every child's `HOME`, its unit's runtime directory (a tmpfs no other job sees), and runs the real `gh auth
token` there, started through the job so that the ladder reaches it, with nothing
of the job's environment: `GH_CONFIG_DIR` in that home and no `XDG_` variable, so that gh's state directory,
`.local/state/gh` there, is the job's and writable for gh's `refresh.lock` (gh skips a refresh without it), and
`GH_TELEMETRY=false` (else gh leaves a telemetry sender in the unit). gh's two folders are made there where they are
not, and they alone are removed as the work ends, with their parents where nothing else is in them. gh refreshes only
within ten minutes of its recorded expiry and rewrites `hosts.yml` in place, and GitHub has rotated the chain by then,
so the login, the token and the expiry are put back, each by the store's rename, only where gh exits 0, and before the
token is delivered; both refresh tokens are struck from the job's words as soon as they are read. That window, from
gh's start to the last put, is shielded: a stop asked in it waits, within the ladder's grace (gh's own wait, 20
seconds, is shorter), until the login is kept, and the job then ends cancelled, delivering nothing; a death in it
leaves the store with a refresh token GitHub has spent, and the next renewal asks for a sign-in. A refresh ends the
token every machine holds at once, so the same job then offers the new one to gh on each running machine by layer 2's
`github-auth` step ([§16.10](10-guest.md)), as `github_token` under the method `auto` whatever the machine's own, so
that a login of the machine's own is kept and the brokered one is never signed out; a machine whose `github_auth` is
off is given nothing. Each machine's base run is registered with the job first, so that a stop's ladder reaches the
step's children, and each machine's event says what it did: took the token, kept a login of its own, off, or failed,
with its next step. The store keeps a record of the machines whose delivery of the current token ended (its SHA-256,
then their keys), and every renewal offers the token to each running machine not in it, refreshed or not, so a machine
missed by a refresh's delivery has it at the next run. A machine an agent made (`Facts.agents`, its record's
`made_by_agent`) is offered none, whatever the renewal (`Facts.left_out`), until a person signed it in. The service's
store keeps that as one fact a machine (`github.signed.<identity>` among its settings, `service/credentials.py`): a
renewal that names machines, which a person alone asks (`names`), writes it for each of them as it is asked, running
or not and whatever becomes of that renewal (`main._narrowing`); each renewal and the App's mint rows read it; and it
goes once a read of every host lists the machine no more (`main._unsigned`). The renewal reads the fleet's GitHub App opt-in (`github_app`,
below) once, through its port `opted`, first, before gh's refresh (review 632's L2: an opt-in it cannot read ends it
with nothing run), as the service read it of the controller's fleet at the job's start (below), never a machine's own
settings: while it is on, no
machine is offered the login's token, since each one's token is the App's narrowed mint and the login's would reach
every repository the owner does, and the record forgets every machine, reached or not, so that once the opt-in is off
the next renewal offers each the login's token again. Across a turn of it: once it is on, each machine keeps the
login's token until its first mint, and a renewal handed it off at its start can put the login's token over a
mint made since, until the next mint (`PERIOD`, twenty minutes); once it is off, a mint under way reads it again
just before it delivers, asked of the service then (`api.FLEET_OPTED`, the one method a job's account is admitted to
beside `hello`, answered from the service's `Fleet.approving`; `github.opted_now`, the mint's port `again`), never the
layer handed at its start, and, finding it off, delivers nothing and fails saying so, so no minted token is left over
the login's that the renewal's record holds as given. A
refusal of the spent refresh token, after which gh deletes the
credential from its copy, puts nothing of that copy back: the refused login's digest is kept, and every later renewal
ends saying to sign in to GitHub again without presenting it; a gh that fails otherwise, its copy as it was, fails the
job and keeps nothing as refused. A run with nothing to refresh and no machine to offer it to writes nothing and
delivers nothing, unless asked to deliver; its `github.renewed` event still says when the token it holds ends, which
Credentials reads (card B8). A machine's gh records no expiry for a delivered token, and its status JSON
exits 0 on a dead one, so a machine's dead token is read from gh's `state`, and its line and attention item name a
renewal that delivers, or under the opt-in a mint now (`mint_said`), never gh's own refresh, which starts a sign-in outside the controller. The first sign-in is gh's
device flow on the controller, a renewal with `signin`, its code and GitHub's page events of an observed sign-in whose
machine is the controller; it asks `read:public_key` on top of gh's own scopes, as X34's logins did, so that the
brokered chain is another login than any the owner makes with gh by hand, and the fleet's `github_login_scopes`. What a
delivered token reaches is that login's scopes over every repository the owner reaches, for at most eight hours. The
sign-in needs no VM: a person starts it from Credentials, from Set up's Connect GitHub or by `aw login --only github`
(card L8), and only once its login is kept does its `signin` event say `signed_in`, with when a VM is given the token
(`github.signed`): each running VM in the same job where the delivery reaches it, else by the next renewal, or none
where `github_auth` is off or the GitHub App mints each VM's; a VM an agent made that no person signed in has none, as
the event then says, since this sign-in names no VM and so is no person's sign-in of one. A renewal asked with `check`, which goes with no other
argument, is Credentials' Test (`lib/claude_vm/control/job/github_check.py`): under the same lock and grant it asks
github.com's API, never another address `github_projects_api_url` names, for the account of the token the login itself
holds (never the one kept beside it, which a renewal cut between its puts leaves behind), runs no gh, puts nothing in
the key holder and clears nothing, and is handed no machine, so its grant opens no host key. So no check stops or starts
the renewals: a refusal is kept only where a renewal finds one, and Setup, Credentials' pill and the renewal's row go by
it. It asks each time, whatever is kept. GitHub's answer is a `signin` event, state `works`, with the login's end and
never the account; its refusal before the token's own end, and any answer where a renewal's refusal is kept, ends the job
with state `wanted` and `refused` in the event; a token past its end fails the job saying that the next renewal asks for
a new one, or, where `github_auth` is off, that nothing renews the login, and GitHub not answering fails it saying so. What calls the renewal is the add-on's wiring (L14, L46): the scheduler's row, every five minutes (`PERIOD`, half gh's
ten, so that a tick's lateness never lets the window pass; never hourly, which left every machine without GitHub for up
to fifty minutes in eight hours), kept only where it can succeed (`main.renews`) and put again once a renewal ends, whatever its end
(`main._named`, which also makes it due at once as a sign-in ends, whatever its end, since its lock refused each renewal
due while it waited on the person, card L8): the fleet signs gh in on its VMs (`Fleet.github_auth`), and what the key holder keeps cannot be read,
or GitHub refused no login it keeps (`Names.refused`, emptied by the sign-in that keeps a new login, which changes the
key holder and not the fleet) and a login is kept or setup's GitHub way is the sign-in that keeps one; so a fleet with
`github_auth: false`, setup's App or public way, or a login GitHub refused has no renewal failing at each period (X5,
review 735's M3, 3.2.0-rc.1's live check F1), the starter's grant, what the renewal reads of the controller's fleet, and status's
lines and the attention list's items for a dead token. What it reads of the fleet is written in its inputs as the job
starts, since the fleet's home is the service's alone: each machine the newest reads that landed its host found
running, by its name and identity (`main.renewal`'s `Plan.inputs`, the service's `Fleet.renewing`, `github.Facts`,
under `renewal`), facts out of their form failing the run; the fleet's `github_login_scopes` and `github_app` are the
fleet's layer's, beside them in the same inputs, as every job's settings are (L46e). Each running machine is handed with its place (`Opened.place`, None for one the reads found no address
for; review 632's M1) and reached by the job's `Reach.machine` at that place, by its identity and name, only once
gh has run and only where it is due a delivery (`github.Running`, `github.reached`); one the reach refuses, one with no
place among them, or one reached that is another, is that machine's failed delivery, said with its next step, the
others delivered to (review 632's M2). A failed delivery, the reach's or the step's on the machine, fails the run at
its end only where a person asked for the delivery: `deliver` or `names`, as `aw login <names> --only github` and a
VM's Sign in to GitHub on the page ask. The scheduler's row and a sign-in with no VM ask neither, so their
runs succeed once the token is kept and fail only where the login does, gh's refresh or GitHub's refusal (live check
F10: one VM the controller could not reach failed a run every five minutes, each a failure in Runs and Fleet's item,
the token kept). The record is unchanged, so each run offers that VM the token again, said as its failed delivery, and
the VM's to-do is status's: its not read item where the status read cannot reach it either, else status's GitHub line,
that GitHub refused the token gh holds there, a to-do whose step is `aw login <name> --only github`, once gh there
holds no token GitHub takes, which
a refresh brings at once; a renewal that succeeds makes the status read due (`REREAD_SUCCEEDED`), a check never. The
reach keeps one hop agent per host for the
job (`reach.hop_file`), so machines on two hosts in one renewal each sign through their own host's; an agent that did
not take the hop's key is ended and its socket removed, never reused, so the next machine on that host is refused alike.
The renewal's grant gets the hop's key, and `host.key` for exactly the machines of the facts handed at its start, by
identity, fixed in the grant as the service opens it (`github.handed`, `Plan.reached`, the open's `hosts`,
`Allowed.handed`), never for every machine nor for one outside those facts. The dead token's lines are not built
(`tests/unit/test_control_github.py`, `tests/unit/test_control_opened.py`).

The New VM form's list of repositories is the kind `github.repos`, `lib/claude_vm/control/job/github_repos.py` (card B7,
decision D4), asked by a computer or the page, never an agent's device. It holds two of the store's names to get, the
controller's GitHub login's access token (`github_access`) and `github_token`, and nothing to put, sign or file, no host
and no machine: it reaches GitHub's API alone, at `github_projects_api_url`, through the proxy `network_proxy` chooses
and with `tls_ca_file`'s certificates, as a VM lists its repositories. It tries the login first, only where that address
is GitHub's own (`https://api.github.com`), since the login is github.com's; then `github_token`; then no token. A token
GitHub refuses (a 401) passes to the next, and one not kept is passed over. Each lists `github_username`'s
repositories, the account a deploy clones from, so the list offers only what a deploy can clone: private ones too where
the token is that account's own, else its public ones. Where `github_username` is empty the job fails in one line before
it asks for a secret, as a deploy refuses a list of repositories with no account to compare it with. Forks and archived
repositories are left out unless `github_projects_include_forks` or `github_projects_include_archived` asks for them, and
`github_projects_exclude`'s names are always left out. The job says one event, `github.repos`, with the names alone:
each one `github_app.NAME`'s form with no leading dot (which a VM never clones; `.` and `..` among them), at most
1000, the first by name. Beside them are whether a token was
used (`private`), how many fit before the cap (`listed`), and which token was used and which were refused, by state
(`login`, `token`, `none`), never a token's value. No address, owner, visibility or description goes in the event.
A failure other than a refused token, such as GitHub's 404 for an account it has none of, fails the job in one
line. Its end is told to no device by a push, as a key's check is not (below).

Its start answers without a job where a list is fresh (`main._listing`, beside `_taking`): where a `github.repos` job
succeeded under an hour ago (`FRESH`) by the scheduler's clock, the start answers
`{"state": "recent", "job_id", "names", "listed_at"}` from that job's event and starts nothing. Otherwise, or where that
event's names are not of the listing's form, it starts the job. Every job of the kind is admitted by `jobs._admit`
alone, so a retire's hold, a re-key or a retired controller refuses it as it refuses any other
(`tests/unit/test_control_github.py`, `tests/unit/test_control_grants.py`).

A job's work may write a file of its own into its folder, `Context.write(name, text)`, by the same atomic replace, a
name of `main.WRITTEN`'s form and never the job's record, events, inputs or unit file; and may start a child whose
standard input and output are pipes it holds (`start(..., piped=True)`).

The status read job is `lib/claude_vm/control/job/status_read.py`, of kind `names.READ_STATUS` (card L14). Its row of
the schedules is `ROW`, of no arguments, kept by `put` through the scheduler's `keep`: put only where it is missing or
its period changed. A deploy's or a destroy's job, once closed, whatever its end, makes that row due at once (the
scheduler's `due`; `main._reread`), so a VM it made or deleted is read then and not a period later (card L88, review
725's M1), as does a sign-in's completion that succeeded (`signin.complete`), so its machine is read signed in then and
status stops asking for the sign-in just made (card L21k, found live at L43's sitting); so does each start of the
service (`main._start_reread`), so a read a stop cut short between a job's close and its `_reread` is made then (review
728's L1). `due` takes the scheduler's lock, as `put` does, so a tick's start
is recorded on the row before it is made due again (review 728's L3).
No read compares against settings or digests older than the read: its operation (`operation(jobs,
fresh)`) gives every read it starts, the row's at each due time and an asker's alike, one argument, `SETTINGS`, the JSON
text of each host's settings as `fresh` works them out at that ask (the service's `Fleet` is to call
`lib/claude_vm/cli/status_given.py`'s `settings` for each host, no secret and no function in them, worked out with no
vault (card L46j: `status_inputs.load`'s `unvaulted`, each VM's block left `UNFILLED` with the inputs its secrets'
parts need, the service process never opening the vault nor reading the sealed file); a host whose settings cannot be
worked out is handed its refusal (`status_given.refused`, `UNWORKED`), which its child says as its one line; until the
controller's fleet is opened, `Unopened` refuses the read, `status.unopened`) and its deadline,
and takes none from the row or the asker; the scheduler's contract is unchanged, since a row's start is a dispatch of
that operation (a start made again after a tick that failed, its settings changed meanwhile, is refused
`request.reused`, and the row records the first start's job all the same, found by its `request_id`). Its plan holds
one resource exclusive, so a second read is refused `lock.held` while one runs; and its grant (`grant`, starter's
`grants`, `reached`) is its kind and the hosts its settings name (the key holder's `Allowed.hosted`: a host's own
secret, its audit token, for a host it was opened with alone), which the key holder's table allows the probe key, the
hop's key and each of its hosts' audit token; `status.keyed` for one of its hosts, the VMs' password's digest keyed
with that host's own token (`token@<host>`, `guest/desired.py`'s `keyed`, as configure keys it), never the password,
which the read's grant does not allow (review 653's H1); and `status.facts` for one of its hosts: which of status's
names (`lib/claude_vm/status/held.py`) the store holds, those held blank, whether the Tailscale key is an OAuth client's
secret, and the identities the fleet key's known-hosts file files a key under (`relay.filed`, the fleet's, never one
host's), each with the one public host key filed under it (`relay.known`, card L66); and `key.public`, the fleet key's
public line (`Allowed.public`), which it counts as its controller's own where the record keeps no entry of it (live
check F8, above); never a value, and another kind or another host is refused `grant.refused`
(`tests/unit/test_control_keys.py`). The job writes those host keys to a
known-hosts file of its own for the host (`status_read.KNOWN_FILE` in the job's home), which the child checks each VM's
host key in (`status_given.JOB_KNOWN`, `readers`), never the service home's file, which nothing at a controller writes;
a VM filed there is read over SSH, and one it files no key for is `status_pool.UNFILED`, with no command, since no verb
the controller runs files one (X25a's F7, `test_control_status_read.py`); the listed machines' read (`LISTED`), which
is asked no facts, checks each machine's key in a host's file of them (`status_read._listed_known`: the fleet key's
file holds the listed machines' with the VMs'), the gate's line given that file in place of the service home's, and
one filed nowhere is `UNFILED` alike, never `aw deploy <name>` (`status_pool.Listed`'s `own`; card L46s, review 684's
D2); where no host's read was handed that file, the listed read is unread, saying why (`status_read.UNFACTED`), never
each machine unfiled (review 708's L4); a VM whose key is not the one filed is
`model.FILED_CHANGED`, the key holder's, with no command alike, never the service home's file to edit, and the read
judges no alias (`readers`: aliases are each computer's, and `deploy --only ssh-config` is refused here, review 684's
D3, D4). The child takes the controller's own record of the fleet whole (`record.text`, `record.handed`), which names
the control VM (below, the import), and the control VM's own ID, which the import keeps beside the fleet's folder,
never in it (`record.SELF_FILE`, read by `record.own_id` and handed to every job as `layer.SELF`, to a deploy's as
`paths.Handed.controller`), never the record alone; and judges the pool's mark by `mark.at_control`, the one rule a
changing job's `requested` reads too (a deploy's and a destroy's), and an image job's before anything on each host
(`fleet.marked`, requested's own first step: a build or a collection changes no pool the mark does not give its control
VM, card L79), as a deploy job does before its template is read where its stage is the template's or the service hands
it a repair of the template (`verbs.Deploy`: `--only template` walks to `template.ensure` with no `requested`, and
`images.said` reads the template, reviews 702's H1 and 705's L3), never by a computer's rule: the mark and the record
both naming that ID agree; a computer's `--only template` reads no mark where its record names no controller
(`dispatch.controlled`), as the base's, a computer's mark being `requested`'s for the VM verbs (review 702's ruling); at
a controller's client it runs only as the repair a computer's deploy is offered first (card L82, below), which judges
the mark as at the control VM the client's record names (`fleet.marked`, given that ID) before the template is read;
and a client's deploy, the repair's line among them, is this deploy job;
the mark naming another control VM is `mark.THERE`, change it there; any other pair is `mark.OWN`, naming both, with no
"record is behind the pool" (X25a's F8, review 684's D1, D6, `test_aw_mixed_mark.py`). The job hands each
host's child those facts (`status_given.HELD`), the values it worked
out for the host from the layer the service handed it (`VALUES`, `Context.values`) and, where they ask sudo for a
password (`desired.asks`: `system.PASSWORDLESS` off), that keyed digest (`KEYED`, `Context.keyed`); the child fills each VM's block from the facts (`status_given.filled`,
`status_inputs.held_fields`: Remote Control wanted by `remote_control.wanted`, the step's one rule), refuses a block
left unfilled where it was handed none, and works out each VM's digest itself (`digests`). The work asks for its keys (the hop's key only where a host's route takes
its hop, `status_read.takes_hop`, as `own_hop` judges it below; a store that keeps none, one made before card L46b,
which gets it at the hand-over's next store step, refuses the get, and each such host is then `own_hop`'s one line,
never the job's end; a host whose audit token or keyed digest the key holder refuses is that host's unread line alone,
`status_read.UNGIVEN`, and a host whose settings the service could not work out is asked nothing), adds the keys to an `ssh-agent -D` that is its own child, its socket in the job's home, the hop's key held
there to each hop's host key (`ssh-add -h`, `status_read.hop_keys` and `hop_words`: the key lines the hop's settings
carry, `status_given.HOST_KEYS`, read from the fleet folder's `hop_keys` file, card L46d's `fleet/hopkeys.py`, each
written with its label and under the name ssh looks the host up by into the job's own `HOPS` file), so the agent never
signs with it at a VM, and none where none is kept, and reads each host at once through a child (`status_given`), undumpable, whose standard input
carries that host's settings and token and whose stdout is the engine's `--emit`; each machine is reached as the read
job's key (guest/reader.py, [§16.10](10-guest.md)), with no ssh configuration but the job's and its own control folder.
Where a host's VMs may be reached through it (`vm_ssh_route` `host`, or `auto`, which the engine settles by the host's
address as written, the hop's `ssh -G` reading no configuration where a person's run reads its own) and the run reads
them, the child makes the service's hop the job's own (`status_given.own_hop`, card L14a):
its socket in the job's control folder (`Context.control`, which the work hands the child beside the host's settings),
the hop's key alone (its public half, `status_read.HOP_PUBLIC` in the job's home, with `IdentitiesOnly=yes`, card
L46b), so the VMs' forced-command probe key is never a forwarding key at the host (the host takes the hop's key for a
forward alone by a line of its account's, which nothing on this base writes yet), and every line of it reading no ssh configuration (`-F none`) and checking the host's key in the job's
`HOPS` file alone (`status_given.JOB_HOPS`, handed beside the hop's key), never a home's known-hosts file; the
fleet's `hop_keys` file is written by card L19c's import, so until then a hopped read at a controller is refused, but
a host left at `auto` whose address is no tailnet one is read directly, as the engine settles it (`route.route_rule`,
review 653's M2);
every connection to a VM is then a forward of that hop and never a dial of the VM, and a hop that cannot be used is the
engine's one line about it with no VM dialled, as at a computer. A hop the job has no control folder, no hop's key or no host key for is
refused in one line (`status_given.NO_CONTROL`), naming `aw status`, its cause in that order (review 653's M1). The hop's shared connection is the job's, ended with its unit.
The child's `SHELL` is `/bin/sh` (`status_read.SHELL`), never the unit's: OpenSSH starts every ProxyCommand as
`$SHELL -c`, and the job's account's shell may be `nologin`, which runs nothing; the MCP server's runs keep the
account's own shell instead ([§7.12](../custom-code.md#712-libclaude_vmmcp--the-agents-servers-parts)), since a
person's ssh configuration may name a ProxyCommand written for it.
Each VM's `desired` digest is worked out in the child (`status_given.digests`, card L46j), for every VM of the host's
pool, from the values the job worked out from the layer and, where sudo asks, the keyed digest: none where no values,
or no digest where sudo asks, were handed; a pool the host's API
did not list (any failure of the client, its transport's among them) leaves its names out, and one the child was not
given is "not known", never a change to apply. A host's `end` line is written as `status-<host>.json`, said by a
`status.landed` event. One host never fails another's read: a read past the deadline is killed with its whole session,
and a host the child refused, or whose read ended with no report, is written as that host's document all the same, one
unread line about its Proxmox host in status's shape (`unread`, with the command that reads it instead where there is
one: `aw status`, for a host whose hop has no control folder), said by `status.unread`; the job succeeds where at least one host's
read landed and fails only where none did, and the agent is ended and its socket removed whatever happened. `Documents` reads a job's
documents for the attention list, each a regular file opened with no link followed, whole and of its host
(`tests/unit/test_control_status_read.py`). The service's assembly puts the operation, the grant, the row and
`Documents` together.

The stricter choice, the GitHub App opt-in (X15), the fleet's `github_app`, off by default, is the kind
`credentials.mint`,
`lib/claude_vm/control/job/github_app.py`: a token of the App's installation, for an hour, narrowed to one machine's
repositories, its own list (`--repos`) where it has one, else `github_projects`, less `github_projects_exclude` as
layer 2's clones take it, and never minted for a machine left with none, so that the list bounds what the machine's
credential reaches. Its grant gets the App's ID and may sign by the App's key, `github_app_key`, which it never gets:
the key holder signs the JWT itself (`sign.jwt`, RS256, its life fixed there, its issuer the App's ID, which the job
sends), and the job finds the App's installation on the account `github_username` names and exchanges the JWT for the
token with GitHub's two calls ([§16.7](7-vendors.md)), the repositories named in the request and the answer refused
unless it names exactly those. The permissions are narrowed too, and named in the request: `contents: read` and
`metadata: read`, the repositories read alone, unless the machine's record in Proxmox says `push`, when `contents` is
`write`; the answer is refused unless its permissions are exactly those asked. `push` is the owner's choice for each
machine, written by `deploy --push on` and taken back by `--push off` ([§16.4](4-engine.md)), refused to an agent, and
never a value the machine holds: a computer's configure makes the record's `vm_push` and `vm_repos`
(`configure.settings_of`), and the controller's reach the same two from the machine's place, which carries the
record's push and own repositories as status's row says them (`push`, `own_repos`; `reach.step_settings`), so a machine
with no choice made pushes nothing (X15 found a `contents: read` token's push refused 403, its clone taken). A change
of it reaches the machine's token at its next mint, as a list's does. Both calls go to the App's own API, `github_app_api_url`
(github.com's by default), a setting no agent may change, never to `github_projects_api_url`, which only lists. With no
App kept, the App not installed on that account, a repository the installation lacks, or, where push was asked, the
`contents: write` it does not grant (the two 422s told apart by a read mint of the same list, whose token is dropped),
the job fails saying which, with its next step; with the opt-in off, read through the same port `opted` before anything
else, it mints nothing and fails saying so. It offers the token to gh on that machine by the renewal's step, under the
method `auto` and marked as the App's minted token (`github_token_minted`, which nothing else sets), the machine's
base run registered first, and a failed delivery's next step is a mint now; a machine whose
`github_auth` is off is given nothing, and nothing is signed. The token and the JWT are struck from the job's words. A
mint holds a lock of its own, `github-app:<machine>`, exclusive of another mint for that machine alone, never the
machine's: the renewal's delivery takes no lock on a machine either, and a deploy or a sign-in that holds the machine
would refuse the mint at admission and leave its token to die. A later change to the list reaches the machine's
credential at its next mint, and the earlier token lives out its hour, since no revoke endpoint is ever called; under
the opt-in that change waits for a person's approval (the approvals list, below). What calls the kind is the wiring's,
as for the renewal (L46): the machine, a row for each machine under the opt-in every twenty minutes (`PERIOD`, a third
of the token's hour, so that two refused or failed mints in a row still leave a live token), and the starter's grant;
the machine is the job's reach by its identity (`reach.Machines`, below), its host's settings from the fleet's layer the
job was handed (`tests/unit/test_control_github_app.py`).

The App itself is made by GitHub's manifest flow (X15's case 1) as two jobs, so that nothing of it is put by hand and no
job waits on a person, as a sign-in is split: the start, `credentials.app`, and the complete,
`credentials.app.complete`, both `lib/claude_vm/control/job/github_manifest.py`. Each reads the fleet's settings first
and opens the client of the App's API before anything else, so that a setting it cannot use (`tls_ca_file`) ends the
start before GitHub makes anything. The start takes `digest`, the SHA-256 of a state the computer that asks makes and keeps,
`port`, that computer's loopback port GitHub's redirect comes back to, and `replace`; with no App kept, or `replace`
true, it keeps `github_app_started` in the key holder (the digest, its time and `replace`; a transient name, never
exported) and says in a `github.app` event GitHub's form, `<web>/settings/apps/new`, and the App's manifest, a private
App with its webhook off, contents to write and metadata to read, whose redirect is `http://127.0.0.1:<port>/made`;
then it ends. The state itself never reaches the controller but as the complete's input. The page is the client's,
`lib/claude_vm/control/client/app.py`: served on that computer's loopback at a path of its own, said to the person, its
one form posts the manifest to GitHub with the state, and a request not read within 10 s is answered as unread. The
owner makes the App at GitHub's page, and GitHub's redirect brings a one-time code back to the page; a redirect of
another state is refused there, its code never handed on, the first said and the rest counted, and the client waits
an hour at most, the life of GitHub's code, then says where an App made since is left. The first redirect of its state
starts the complete and puts the state with the code at the key holder as its one input (`redirect`, the two joined,
so that a code put by any other device is taken only with the state), as an API key's check is handed its key, so
neither is a job's argument or in its row; the complete takes it within 10 s, one deadline, and refuses, converting
nothing: no start, or one spent; a state whose digest is not the start's, leaving that start waiting; a start more than
an hour old; and a spend the key holder refuses. The client waits for the complete it started to its end, past its own
hour, and answers the browser and the person whatever ends it, any failure of its own call to the controller said by its
kind alone with the App to delete. It spends the start in the key holder before it converts, so that no code
completes it twice. The code is converted at the App's API, `github_app_api_url` (GitHub's web address is github.com's
for api.github.com, an Enterprise server's without its `/api/v3`, else the API's own), with no other credential, within
8 s, so that the conversion and the two puts after it end inside a stop's grace, shielded from it; the App's key, then
its ID, go into the key holder on the complete's grant, which gets the ID and the start and puts the three and nothing
else: the ID last, so that a mint finds no App until both are kept. The start's grant gets the ID and puts the start
alone. Nothing else of GitHub's answer is kept but the account it names the App's owner (its client and webhook
secrets are dropped), and neither the state, the code nor the key is in an event, a file or a sentence; the browser is
then sent to the App's install page, which the complete says too, to install it on that account (or
`github_username`'s where GitHub names none) on the repositories the machines list, saying so where the two differ,
since a private App is installed on its own account alone. A start with an App kept is refused unless it is asked to
replace it, and says so: an App deleted at GitHub, or whose key is lost, is replaced by such a start's complete, which
puts the new App's key and ID over the kept ones on the same grant, never by a device's put of the two, which the key
holder refuses. Such a start waits for the approval a secret's replace takes (reason `secret`, under the App's own
approval verb `github-app`, `approvals.APP`, naming no machine; its page titled `Replace the GitHub App?`): a passkey's,
or under `approvals_cli typed:<device>` that computer's own ask, as `secret.replace`; a start that replaces nothing and
every complete ask none, the complete only finishing a start already admitted. Both kinds are a computer's alone,
through the bridge: no agent, editor or page session asks them (card L46f,
`tests/unit/test_control_approvals.py`, `tests/unit/test_control_admission.py`); a complete whose start was not asked to replace, an App kept since, puts nothing.
Once the code is in hand, every failure ends the complete naming the App to delete at `<web>/settings/apps`, and the
browser is answered so: each refusal above, an App kept since, an API it cannot use, no input in time, a code GitHub
refuses, a conversion that fails in any way, a key the key holder does not take;
where it takes the key and refuses the ID, the key is left, never read without an ID, and the next make puts its own
over it (where an App was kept and the complete replaces it, the new key is left beside the kept App's ID, so no mint
works until a make replaces it again, and a failure of either put says to make it again with `replace`). Each job holds
the lock `github-app`, which no mint takes, for its own run alone: nothing holds it between the two. What starts the
kinds and hands them the fleet's settings is the wiring's, as for the mint; until then each refuses before anything is
read, the key holder included.

The audit trail is `lib/claude_vm/control/service/audit.py`. Every act the service admits or refuses, from the API or
from the page, is one row of the store's `audit` table, written in the act's own transaction: a job admitted, refused or
ended through the jobs' hook, a refusal of admission's, and one of an agent's request no handler wrote, in a
transaction of its own through the API's. A row holds its
sequence, its time, the asking device's row, the peer's account (the service's own for its own acts and the page's, a
peer's uid where its account has no role), the method, what it acted on, the job, the approval, the outcome (admitted, a
refusal's code, or the state the job ended in) and a detail of the service's own words: never a secret a request
carries, text a machine printed, or an address. Three triggers of the store abort an update, a delete and an insert over a row
that exists (a replace deletes with no delete trigger): they stop a bug of the service's code, not the account that
owns the file. Each row's hash is SHA-256 of the row before's hash and its own fields as canonical JSON, so a change
made outside the service's code, a raw edit of the file or a row cut by hand, leaves a chain that breaks where a row
was removed or changed; `verify` names the first such row, and a row removed from the end by the sequence SQLite keeps.
The chain is no evidence against the service's own account: the hash has no key, and that account can rewrite the
table, its sequence and every hash, after which `verify` finds nothing. The one evidence against it is journald's copy,
its `AW_SEQ` and `AW_HASH`; the scheduled export carries the store's head (below), and a `verify` anchored on the
journal's last entry is not built (card L24's Notes: the service's account reads no journal).
The trail is folded behind a checkpoint, never cut: the store's `audit_folds` keeps, for each fold, the last folded
row's sequence and hash, and only then are the rows up to it deleted, which the triggers allow of a folded row alone;
they refuse a fold of a hash that is not the row's, at or behind the last fold, of the last row, or past the store's
sent mark. The sweep folds the rows past `AUDIT_KEPT` (a year) up to that mark, never past a break (a break stops the
fold for good, since the trail is never mended, and each sweep's record says the row it stopped at; the store then
grows by every row the trail gets) and at most `FOLD_MOST` (200,000) a sweep (`audit.fold`). Nor does it fold past
the oldest row a `passkey.copied` item reads while its passkey stands, so that alarm stays until a person revokes the
passkey; the devices screen's last use of a passkey reads the trail's year alone. `breaks` and `verify` start from the newest fold's hash, so a row changed or cut after it still
breaks the chain, and a fold changed by hand breaks it at its first row; the export's head is the last row's and
verifies the same way. A fold is not signed: no key exists that the service's account does not hold, so a signature
would add nothing the hash does not; the evidence for the rows a fold replaced is journald's copy, whose `AW_HASH` at
the fold's `AW_SEQ` is the fold's hash (card L24c's Notes). That evidence lasts as long as journald keeps it, which is
by size, not age: the control VM's journald is not sized for a year of the trail beside every job's output, and the
service's account reads no journal, so nothing checks it: health's sweep record names the newest fold, and the
journal's oldest audit entry (`journalctl SYSLOG_IDENTIFIER=agent-warehouse-audit -o json | head -1`) must be at or
before that fold's `AW_SEQ` for every row to have a copy. Sizing journald for it is the control VM's (card L43).
Once an act's transaction has committed, each row past the
store's sent mark (`audit_sent`) is sent, in order, as one datagram in journald's native format to its socket (`names.JOURNAL_SOCKET`), with
exactly the fields `MESSAGE`, `PRIORITY` (5), `SYSLOG_IDENTIFIER` (`agent-warehouse-audit`), `MESSAGE_ID` (one fixed ID
for an act admitted, an approval given and a person's refusal of an approval among them (`audit.ACTED`), one for a
refusal and one for a job's end), `AW_SEQ`, `AW_HASH`, `AW_DEVICE` (the device's name),
`AW_OPERATION`, `AW_SUBJECT`, `AW_JOB` and `AW_OUTCOME`, an empty value where the row has none. journald adds the
sender's uid, pid and unit, which no client can set, and neither the service's account nor a job's can remove an entry.
Any local account can send a datagram of the same fields, a job's included, so only the service's own entries are read,
by the unit journald adds, the service's (`names.SERVICE_UNIT`):
`journalctl _SYSTEMD_UNIT=<unit> SYSLOG_IDENTIFIER=agent-warehouse-audit AW_OPERATION=<method>` answers who did what
even where the store is gone, and only those entries count. A send journald does not take
(while it restarts) stops no act: it is said to the service's log and tried again, from that row, at the next act's.
The mark moves once the socket has taken a batch, in a transaction of its own, never back, and each start sends every
row past it again, so a row written while the trail was closed, or committed in the moment before a crash, is sent at
the next start, and one sent just before a crash may be sent twice, which `AW_SEQ` tells apart; a store restored from
an export carries the export's mark, so the old controller's journal is the evidence for the rows before it
(`tests/unit/test_control_audit.py`, `tests/unit/test_control_retention.py`).

The scheduler is `lib/claude_vm/control/service/schedule.py`. What is due is data: a row of the store's `schedules`
names an operation of the API with its arguments, when it is due and its period, and the job its last start made, when
that started and ended and how. One task ticks every minute, compares each row's time with the wall clock, so that a
restart loses nothing and a suspended machine is late by a minute at most, and starts each row due as the service's own
request through the one dispatch, then records it: the job its `request_id` made, whatever the answer, or else an
operation served in process or refused as ended at once with its outcome or code; a start that raises or passes its
deadline is left due, and so is one refused `controller.busy` with no job made, its due time unmoved, so that a switch
skips no period of a row. A row overdue by many periods runs once, and is due next at the first of its periods past then,
and one due more than a period ahead, the clock stepped back, is due now; a period is a year at most; a row whose job is
still open is not started again, however many periods pass, and once its job has ended its end is recorded and the row
starts at the next tick. A start sends a `request_id` of the row's name and the time it was due
(`schedule.<name>:<due>`), so a start of an operation that makes a job, made again after a tick that failed, is answered
with the job the first one made, never a second; an operation served in process takes no `request_id`, and is served
again. A start the service's own stop cut short is no such start: its job was admitted and, its unit given no grant yet,
ends having begun nothing, and an answer with it would leave the row a whole period unstarted (two minutes for the pool
read, and up to one more for the tick that started the status read after it, so that status had no host for up to three
after an import; fifteen for the status read; a day for an image's build). So each start of the service, before it
settles the jobs its last run left open, gives each such row that job as its last start's and makes it due anew
(`Scheduler.remake`, in `main.started`), and the row starts again at the first tick that finds that job closed, once
more than it needs where the unit had its grant by then and worked on (`tests/unit/test_control_wiring.py`). The seal is
read at each tick and before each start: while the store is sealed, or while the seal cannot be read, the rows are held,
and a row due meanwhile runs once when it is released. A row is put only between ticks. `put` makes a row due at the
time it is given; `keep` puts it only where the schedules hold none of its name, or one of another operation, arguments
or period, and wakes the loop where it put it, so that the status read put as a pool read ends starts then and not at
the next minute's tick, and else leaves it as it is, so that a kind's rows put at each start of the service never move
their due times; `drop` deletes the rows whose names start with a prefix, a row's name up to a dot, but those kept (a
gone host's); `due` makes a row it holds due now, where it was due later, and wakes the loop, never making one missing.
Each waits for a tick that runs, so no operation a row starts puts, keeps or drops a row: it would wait for the lock its
own tick holds, and its start would pass its deadline at every tick. No module but the scheduler reads or writes a row
of the `schedules` table.
`scheduler.kick`, root's alone, which the kick timer (`names.KICK_TIMER`) sends a minute after each boot
(`install.KICK_AFTER_BOOT`, since the service starts on a connection alone, X5) and hourly, wakes the loop at once
(`tests/unit/test_control_schedule.py`).

With a controller the golden image rides on no deploy: `lib/claude_vm/control/job/images.py` keeps its rows through
the scheduler's `keep` and `drop`: `names.BUILD_IMAGES` each day for each host, the row named by a digest of the host's name, which is longer than a row's may be, and `names.COLLECT_IMAGES` each
hour for every host, each a job of its own, granted the change token and nothing else, a build its own host's alone and
a collection every host's, so the controller never holds root on the hypervisor; a put that is given no hosts changes
no row, so a fleet that could not be read is never taken for every host gone. Those rows and the status read's wait for the pool's
mark to name this controller (L43's fourth round, cards L19c and L66): a hand-over's import names it in the
controller's record before the computer's last step names it in the mark, so until then the service (`main.rows`,
`_marked`) keeps the row `images.POOL_ROW` alone, of kind `names.READ_POOLS` every `POOL_PERIOD` (120 s), granted as a
collection is; its job (`images.Pools`) reads each host's mark (`engine/fleet.py`'s `unnamed`), says one naming no
control VM yet, the record naming this one, as a wait (`images.UNNAMED`) and succeeds, and fails where a mark refuses
this controller otherwise. Its close where it succeeded with no wait said puts the rows at once, due now, and drops its
own; the status read's row kept is that read made already, so a start after reads no pool for it. A build alone may sign through the relay
(`Allowed.agent`), its bake's SSH to its build VM, which takes the fleet key's public line beside the person's keys
(`images.Opened.keys`, from `key.public`, below); its route
(`routes.Filing`) files the build VM's host key, taken at its first login into the run's scratch file, through the key
holder's `host.file` and logs in again, so the fleet key, held to the hosts filed, signs for it; once the build
has ended, its build VM deleted or made the template, which no login reaches, each VM it filed is taken out again
(`host.unfile`), so the file never grows with the builds. A build works
its own host alone: a host its hook opens that is not its argument fails the job, said, before anything is done. It
holds its host's base template while it runs, exclusively where that host takes the seed route, on which it may
rebuild it, and shared otherwise, as a clone holds it. It judges the template first by `engine/template.py`'s
`judged`, `compare`'s GETs, which `foreseen` judges by too, on either route, never asking whether root SSH answers:
one refused or unread, or usable with no cloud-init drive, fails the job. One to be built is built on the seed route by
`engine/template.py`'s `ensure` with nobody there, through the token's storage grant alone, and a rebuild that failed
fails the job; where the seed route lacks its grant or storage, and on the root SSH route, it is its repair, an event of
kind `template.repair` whose sentence says why within status's line and whose command is `aw init` or `aw deploy --only
template`, left to a computer and no failure. Then the golden of the key is built as the last link of a deploy builds it
([§16.4](4-engine.md)), its lines the job's events, and a golden that fails fails the job. A collection deletes the
goldens past their age and the build VMs runs left, by `engine/golden.py`'s `leftovers` and `collect`, and holds no
lock: the images' ages and records keep it apart from a build and a clone, as they keep two computers' runs apart
([§4.14](../lifecycle.md#414-the-golden-template-new-vms-clone)). An error on one host of a collection is that host's
line, and the job goes on to the next and fails at its end. Each kind's hosts are the ones the job opens
(`opening.Fleet`'s `hosts`, card L46k, below), each with the engine's run it works under, and each host's pool's mark
judged before anything there, as a changing run's is (`fleet.marked`, card L79): a mark that does not give the pool to
this control VM is that host's line in the mark's words, nothing changed on it; no route to the build VM is
given yet, so a golden that is to be built fails its job, said, until the VMs' route at a controller comes with the
deploy's (L46q) (`tests/unit/test_control_images.py`, `tests/unit/test_control_opening.py`).

The attention list is `lib/claude_vm/control/service/attention.py`, a view and never text kept: it is derived each time
it is asked from the newest succeeded status read job's documents (a read that failed or still runs is not read), each
host's report as `status --json` prints it, and from the store, which says the controller sealed, or its seal unread
(said as the key holder past its start limit, with where its remedy is, where systemd's `Result` for its socket is
`service-start-limit-hit`: `starter.limited`), and the newest job that ended of each row that started jobs, and else of each kind, where it failed or was lost, with
the command that shows its log: the service's own items, which name no VM; and from the events of the newest image build
that succeeded or failed of each host a row still names, that host's base template where its repair waits for a
computer, with the repair's command. A build's failure and repair are listed only while its host's row is, so a host
gone from the fleet takes them with it. `deploy` at a computer is offered the repair first (card L82). The service
refuses a deploy a bridge's device that is no agent's asks, where the ask says it can be offered (`verbs.OFFERED`'s
`can`, which an earlier release's client never sends, so its deploy goes to the job), whose stage builds the template
(the chain's, `--only template`, no `--check`, not listed machines alone), with `deploy.repair` (`verbs.REPAIR`) and
the item's line while the list holds its host's repair, neither dismissed nor made since its build. The deploy asked
again says what the computer did in `offered`, which the job is never handed: `left`, or `made`, which, on an ask
whose stage builds the template, marks the item made (`attention.MADE`, `Attention.made`, an audit row of the caller's
naming the host) until a newer build lists it, so no computer is asked the login again within the day, and the item
reads as dismissed meanwhile, so the page and a deploy job's line (`verbs.named`) no longer say it. The client
(`client/remote.py`'s `asked`, which asks again without `offered` where an earlier release's service does not take it)
hands the line to `client/repair.py`'s `offer`, which reads the layer the controller's jobs read, the fleet's rows and
the host's own (`settings`'s `layer`; `client/settings.py`'s `layer_of` and `layered`, read as `layer.layers` reads a
job's, this computer's client.yml beside it), so the template is judged and built by the values the controller's jobs
read, `proxmox_template_rebuild` and `proxmox_template_vmid` among them; where it cannot be read, an earlier release's
service among them, it builds nothing and says why, and a Ctrl-C there or before the login's question ends the run. At
a terminal,
on the root SSH route, it runs `deploy --only template` at the computer (`engine/deploy.py`'s `repaired`, handed those
layers), its host opened with the administrator's login typed there as its client in the vault's token's place
(`fleet/opened.py`'s `connect`), never the controller's, the pool's mark judged as at the controller its record names
(`fleet.marked`) before the template is read, and `ensure` the one judgement, which builds it over the computer's own
root SSH where it is one a build is for. A login left, no terminal, a detached run, the seed route (whose grant a client
cannot give, `engine/init.py`'s `HANDED`: the line names the host's administrator at a computer holding its root SSH)
or a refusal before the login's question asks the deploy as it is, the line said. A deploy job never offers it (Q8, card L59b): the service hands the job its
host's repairs the list holds (`verbs.REPAIRS`, `verbs.named`), and the job says the one `waiting` finds as the
template's line with its command, which names a computer, or why (`images.said`), as an agent's and the page's deploy
are told; its template stage then builds nothing (`tests/unit/test_control_verbs.py`). An item of a
document is
status's own item, each string made one line at status's limits, so its line is what `status` prints for the same state;
an item not of that shape is passed over. An item is known by its kind and its machine, a document's kind a digest of
its host, its source, its level and its sentence with its numbers taken out, so that a dismissal, a row of
`attention_marks`, holds through a change of a figure; a mark is forgotten once its item is gone, and a cause that comes
back comes back undismissed. The health record is `lib/claude_vm/control/service/health.py`, the one method `health`,
the page's, a computer's and an agent's: the release, the API's schema and the store's version, the interpreter's
SQLite, uptime, the jobs by state and the oldest open one, the scheduler's held flag and last tick, the last backup (the
newest export's end, the store copy's check, and the store's size against the export's bound), the last sweep of the
store (its time, what it removed and folded, the newest fold and the break the fold stopped at, and the size after;
`store.sweep`, kept in the store), when the newest status read ended,
sealed or not, free disk in the service's state directory, the addresses a socket listens on at `sshd`'s port by the
kernel's tables, whether a restart is pending, the key the machine slot rests on, and, from the updater's report,
whether an update was cut short (`update_pending`), which may have left the job socket stopped until the updater's next
request; a part that raises or cannot be read is null, and an agent's device is not told the oldest open job, which may
be another device's. The updater's report is asked once in 15 seconds however many calls come (`Cached`: calls at once
share one answer, and a failure is kept as none for as long), so that no device's polling starts the updater's root work
more often (reviews 465 and 467, card L18c; `tests/unit/test_control_schedule.py`).

Approvals are `lib/claude_vm/control/service/approvals.py`. A request on the list waits for a person's approval, whoever
asked: an agent asks exactly where the page or a terminal does, and can never give one. An agent's device at
`every_change` (its `approve`, given at its enrolment or by `device.set`, both behind a passkey) waits for one on each
change it asks besides, the reason `change`: a request of a verb whose run is a job (`Verb.changes`) that is no dry
run, a create and a configure of named VMs among them, a setting changed or reset (`settings.set`, an act whose list
names no reason, taken the reason `change`), and a sign-in's start (`signin.start`, held as an act, its
asker's repeat running it once approved, and a repeat of a start that ran answered as anyone's is); one at
`destructive_only`, the default, waits on the list alone. The list keys on the verb and its arguments: a destroy, a
change to the whole fleet with no names (`deploy --only configure` or `--tags` with no name), whose approval names
every machine the fleet holds, the start of a stopped VM (`--start` naming a machine that is not running, or none),
and, while the GitHub App opt-in is on, a change to the repositories a machine's token reaches: `deploy
--repos` naming a machine the fleet holds, `-`, `_` and case alike, wider than a run takes a name (a first list, for a
machine it does not hold yet, is no change), or naming none, which reaches the default VM, whichever
the fleet's `vm_default_name` or the request's own `--set` names, and is refused `approval.unnamed_list` at the ask,
since no approval is made that names none; `deploy --push on` (the reason `push`), for any machine, held or not, since
push is never a machine's default and every grant of it is the owner's, refused `approval.unnamed_list` naming none as a
list is, where `--push off`, which narrows, is never listed; a nameless `deploy --start` that gives `--repos` or
`--push on` is listed as a start, which names the default VM it reaches, so it waits for a person rather than being
refused `approval.unnamed_list`; a change to `github_projects`, which widens every
machine with no list of its own, or to `github_projects_exclude`, subtracted from every machine's list, its own
included; a change to `github_username`, which moves every mint to another account's installation; a change to
`github_app_api_url` or `tls_ca_file`, which decide whom the App's JWT is sent to, and a server that holds one mints
for every installation of the App's (each of the two also a setting of `approvals.LISTED`, waiting whatever the
opt-in says); the opt-in turned off, which hands every machine the controller's login; and the settings opened to edit. The list reads the opt-in and
the fleet's machines through the `fleet` port at the ask, and only for the rows that use them (a deploy that gives
`repos`, `push on` or `start`, and `settings`, the setting by the word's field `name`), any other row given the fleet
unread, never one whose opt-in is off: the machines are every VM the fleet's pools hold at that ask, a half-made one
included, never a document read earlier, since an unlisted request is admitted on that answer while its job acts
later, and the job refuses a first list's `--repos` for a VM that exists by the time it runs (**The base's verbs as
jobs**). Each machine's state, which a start alone reads, is the one the newest read that landed its host found
(X29), the only one the service holds, since a status read is a job's: a start of machines each found running
waits for nothing and goes on to the list's other rows, each name taken exactly as a run takes it (review 632's M4), and
one naming a machine in another state, one not found or none waits as a start, as does every start while the states are
unread; a name found on
two hosts in two states is no running one. A machine stopped since that read is never started with no approval: the
job reads its VMs again as it runs and refuses one no longer running (`verbs.STOPPED`), and is handed no start, so one
stopped after that read is left stopped (card L59c).
Until the controller's fleet is opened (the service's `Fleet`, L46) the port takes the opt-in for on and every machine named for one the fleet
holds, so such a request waits rather than passes. Each later operation on the list (releasing a machine, a credential, a device, a listed
setting, the controller's upgrade or reboot) adds its row with the card that adds the operation. Jobs ask the list through their gate before they admit: the first
ask writes the approval, an ID, the canonical operation (its method, verb and arguments, every machine's name, identity
and VMID, and the device that asked, as canonical JSON), its SHA-256 digest, a 32-byte nonce and an expiry five minutes
on, and is answered `approval.required` with the ID, the page it is approved on (`https://`, the relying party's ID,
`/approvals/` and the ID), the method and the digest, in hexadecimal, and a message that a person approves it on the
page or at a terminal and an agent cannot; a repeat of the request's `request_id` is answered with the same
approval while it waits, compared on its whole arguments, `then` among them, and with its job once it is approved. A
repeat that adds or drops `then` while the approval waits is answered `approval.then_differs`, with that approval: a
sign-in follows the job only as the approval names it, never by a second approval or a chain the person did not see,
and `signin.start` signs its machines in after. A request no person's device made, a schedule's, is
refused `approval.unattended`, never run. The challenge, SHA-256 of the nonce and the digest, is never stored:
`approval.get` gives the page the operation and fido2's options, the challenge made from the digest recomputed from the
stored operation. An approval whose asking device is revoked is unknown (`approval.unknown`) to `approval.get`,
`approval.read` and `approval.approve` alike, a job's and an act's, since each reads the approval's row joined to its
asker not revoked (`approvals._ASKED`): a revoke ends the requests its device left waiting, whichever road revoked it.
An approval marked `approved` for its asker's repeat is unknown too, to that repeat as well, once the passkey that
signed it, which its row names, is removed or that passkey's computer revoked (`approvals._SIGNED`); one already run is
not undone.
`approval.approve` takes the assertion as it arrived, a string the page relays unread, and in one
transaction of the store the check, given only that string and the approval's row, sweeps the approvals that expired
unsigned (an approval that expires leaves nothing), refuses an approval consumed or unknown, recomputes the digest from
the stored operation and refuses a row whose digest differs (else a row rewritten with its digest kept would admit the
other operation), makes the challenge from that recomputed digest, and verifies the assertion with fido2 2.3.0's
`Fido2Server` against the passkeys of the store's own computers not revoked, with user verification required, one
exact origin, `https://` and the relying party's ID, compared whole (fido2's default `verify_origin` takes another port,
a subdomain, `:443`, a trailing `/` and upper case), and `reject_cross_origin` as its `verify_top_origin`, which
refuses any `topOrigin` (the default takes one); it refuses client data whose `crossOrigin` is not false before fido2
checks it, and an assertion without both user presence and verification. A verified assertion is spent whatever
follows: from there on the approval's nonce is replaced in the same transaction, so that where the approval stays
pending the same bytes are refused for the challenge (the page asks `approval.get` again and the person touches again),
never as `counter.not_rising`. fido2 does not compare the signature counter, so the check does, after the signature: it
accepts a count that rises, or 0 where 0 is stored (a synced passkey keeps 0, and then the consumed approval and the
nonce refuse a replay), and refuses any other as `counter.not_rising`, leaving the approval pending and the stored count
as it was, with an audit row naming the passkey; the attention list shows that passkey, while it is not revoked, as one
whose count did not rise (two approvals sent out of order or a restored key do that, and so does a copy that ran ahead,
which shuts the original out): where neither of the first is so, revoke it and enrol it again. Then the counter is
stored, the job admitted through jobs' own admission under the asking device, the approval consumed and its audit row
written, all of it in the one transaction; a job that is not admitted (`lock.held`, say, or `controller.busy`) is
audited, its count stays stored and the approval stays pending under its new nonce. A start refused busy after the
admission spends the approval, which is bound to the release it was given on: the person approving is refused
`approval.spent`, which says so and asks for the request again, and an audit row of that outcome names it. The job is given what the person approved: its `inputs.json`
holds the approval's ID and the machines approved, by name, identity and VMID, beside the stored arguments, and an
approved `destroy` runs confirmed, the approved names its `confirm`; the identity and VMID are written for the job to
hold each machine to, which the destroy job does (**The base's verbs as jobs**). The device that asked reads its own
approval by its ID with `approval.read`, an ordinary argument and no audit row: while it waits, its operation, digest,
page and expiry; once given, `approved` with the job and its state, and `refused`, `approval.spent`, where the audit
row says its start spent it; once a person refused it, `refused` alone, never who; an ID never made, expired unsigned
or another device's alike `approval.unknown`, which says
nothing of which (an agent polls with it, as X22's Claude Code did, and never approves). A person's computer, the kind
that approves (`APPROVER`), reads any device's approval as its asker does, since `approval.get` already shows it every
pending one: an agent's approval read at the person's terminal was answered "never made" (card L10/L38, found live at
L43's sitting). A `destroy` that names no VM is refused `approval.unnamed` at the ask, before any passkey is asked.
`destroy` carries `confirm`, the machines' names as a person typed them: with the request from a person's device, never
from an agent's, whose approval asks the person for them; a name that differs is refused `confirm.differs`, which names
none, since a name typed is the caller's word. A destroy naming a machine the service's newest read of the host it
chose did not find is refused at the ask, from any device, by where the name is (`approvals.placing`, from
`Opened.whereabouts`): one machines.yml lists `confirm.listed`, in the words the job refuses it by
(`fleet.listed_destroy`);
else one the newest reads found on another host `confirm.elsewhere`; else `confirm.unread`, since a VM made since is
found by the read its job's end starts (card L88). Each gives the names, and all but the first the host, as facts,
which the client says (`remote._placed_said`; review 728's M1).
A person's computer's page lists the approvals that wait with `approval.list`, read-only and auditing nothing: those
pending, unexpired and of an asker not revoked, newest first and at most 50 (`approvals.LISTED_MOST`), each with when
it was asked and ends, the reason its first ask was audited with, the method, verb, names and host of the operation it
signs, decoded from its stored row, and the device that asked and its kind. It refuses one with `approval.refuse`
and no passkey, since a refusal only ends a request and can start nothing: in one transaction, refused
`controller.held` while a retire holds the controller, the approval, pending, unexpired and of an asker not revoked,
is consumed and an audit row of outcome `approval.refused` written, the refuser's device and the asker as its subject
and the refusal's `request_id` its detail, so that the same computer's refusal sent again under that ID is answered as
the first was, writing nothing; any other is `approval.unknown`. There is no state of its own and no migration: the
audit row, append-only, is read back by `EXISTS` as `approval.spent` is, so the approval is never shown or approved
again (`approval.approve` answers `approval.unknown`), its asker's `approval.read` says `refused`, and its repeat of the
request, the same method with the same arguments, is answered `approval.refused`, which starts nothing (any other
request under its ID is `request.reused`, as ever); the client's three readers, `control --approval`, an act's wait and a
verb's, each end there in one line, refused, and retention sweeps it with the other consumed approvals no job names.
The one check is untouched: a refusal only moves a pending row out of its reach.
The page reads what waits for a person in one call, `inbox.read` (card B3, `lib/claude_vm/control/service/inbox.py`),
which takes no argument, writes nothing and audits nothing: `approvals`, the caller's `approval.list` through the same
read (`Approvals.waiting`), empty for a device that is no unrevoked computer rather than refused; `waiting`, each
sign-in attempt that waits for a code by the service's clock, newest first, as its machine, its job's `job_id` and its
expiry alone, never its page, full page, port or claude's words, which `signin.read` gives (its full page and port to
its own computer alone, `jobs.OWN_ONLY`), and never one still starting or completing; `todo`, the attention list's
lines that need a person (`inbox.needs`: the problems, the to-dos, and what was not read where the line carries the
command that mends it) and no one dismissed, each in its line's fields, held to their limits already; `setup`, the name and
status of each setup task not started or with a problem; `counts`, each section's length and their total, where
`counts.approvals` stops at `approvals.LISTED_MOST` (50) as the list does, so that more may wait; and `capped`, true
when it stopped there, which the page draws as "50+". It is the page's alone, never in a review's set
(`tests/unit/test_control_approvals_life.py`, `tests/unit/test_control_inbox.py`).
`approval.get`, `approval.approve`, `approval.list` and `approval.refuse` answer a computer's page alone. A passkey is
registered for a computer alone, resident and with user verification required, at the same exact origin, and once; its registration excludes
that device's own passkeys alone, never another device's, each device being its own user (`user.id`), so a passkey
synced to the same password manager by another device never refuses it (L43's fourth round, L10's), and a place that
holds one already is said in words on the page (`ceremony.js`'s `HELD`), never as the browser's error's name. The weaker point of item 8,
approvals, in the design's review: the process that verifies is the one that serves the page, so a bug in the page's
request handling could reach the check; the check computes nothing from the page but the string it relays and the names
a person typed (`tests/unit/test_control_approvals.py`). The approvals' life, whoever asks, approves, reads or waits
through the bridge and the page, through expiry, a revoke, a passkey removed, the job socket stopped, a rebuild's
device review and `approvals_cli` changed, is one property over the real service and store
(`tests/unit/test_control_approvals_life.py`): each approval given once, by its own row's check, for the one job or act
asked, and none once its asker is revoked or the passkey that approved it for its asker's repeat is gone. fido2 comes
with the group
`control`, which `just install` syncs
([§13](../toolchain.md)), so the cases that verify run wherever the add-on lands.

**A terminal's approval (`approvals_cli`, card L33).** The controller's setting `approvals_cli` (a listed one,
`fleet/registry.py`'s `APPROVALS_CLI`) says how a person at a terminal approves: `page`, the default, where the client
says the approval's ID and its page's link, opens that page with the sign-in's opener (`guest/signin`'s, started by
`runs/children.py`'s `start_opener`) where its link is that approval's own `https` page (the link the controller gave,
whose host is not compared with anything: the client keeps no origin, and the controller is the one it signed in to
over the pinned bridge), and reads the approval with
`approval.read` every 3 s until it is given, then follows the job the approval admitted (`client/remote.py`); a Ctrl-C
there exits 130, the approval still waiting and its job started if a person approves it before it expires, an approval
expired or spent exits 1, and a connection not back in three
tries exits as failed. `typed:<device>`, a stated opt-in, names the one computer whose names typed with the request are
its approval: the gate (`Approvals.gate`, given the jobs) writes the approval and, in the transaction that writes it,
admits the job through jobs' own admission and consumes it, auditing `approved` with the subject `approvals_cli:typed`;
an act whose `RUNS` is `asker` is marked approved there and runs at once. It admits the bridge's caller alone (the
named computer's page session keeps its passkey), no agent's device, no other device, and never a device added or
revoked (`Reason.DEVICE`, `Reason.ENROL`) or a change to `approvals_cli` itself, which take a passkey under every value;
the service refuses a `typed:` naming no computer of the store with a key and not revoked (`setting.device`). `key`, a hardware key at the terminal, is X12b's and not built:
the client's typing and the service (`setting.not_built`) refuse it (`tests/unit/test_control_approvals.py`,
`tests/unit/test_control_settings.py`, `tests/unit/test_control_client.py`).

Claude's sign-in is a resource of the service's, `lib/claude_vm/control/service/signins.py`, finished from any device.
`signin.start` names a machine and, where it gives one, its host (`host`, card B6): the machines of that name are then
the opened fleet's on that host alone (`verbs.HOSTED`, as `Opened.machines` reads them), and with none a name two hosts
hold finds two and is refused as one no machine has. In one transaction of the store, once the caller is checked, it
refuses a name no machine has, or several do (`signin.no_machine`), and a machine whose attempt is still starting,
waiting or completing (`signin.taken`,
naming that attempt), each refusal audited, admits a job that holds the machine exclusively (`jobs.machine`, the lock a
sign-in's jobs take, which a job of another kind takes too where it must not run beside a sign-in) and, from its place,
the VM as a deploy naming it holds it (`verbs.placed`: `vms:<host>` shared, `vm:<host>/<name>` exclusively; card
L59c, `tests/unit/test_control_signins.py`), and writes the
attempt `starting`, all of it or none. Each of the attempt's jobs, the start's and the complete's, is given its
machine's place, the host, address and VMID the opened fleet holds for the identity resolved at admission
(`Fleet.place`, from the reads that landed), and its host's hop from the host's `host.yml` (its address, its account,
`jump` or else the host's own, and its port) and the controller's own values of this computer's rows for it, from the
service's home (`vm_ssh_route`, `vm_ssh_options`, `network_proxy` and `tls_ca_file`, review 630's M1 and M4), none of
them a secret; a machine it places nowhere, never read with an address, gone since the start or on a host whose
`host.yml` cannot be read, is refused `machine.no_address`, audited, and a mint's job is given its machine's place as
its row starts it, refused alike (card L46c). While a job holds the machine, the complete's own while it ends among
them, the start waits, `Signins.wait` seconds at most and then `lock.held`, as a code does. The job's work,
`lib/claude_vm/control/job/signin.py`, leaves claude waiting on the machine through the keeper ([§16.10](10-guest.md)),
in its transient unit as root or on 2.x's pipe, and says each state the keeper enters as a `signin` event, never the
code; the service follows that job's events alone, each held to its form (the page and the full page held whole to
claude's `PAGE_PATTERN` and its `URL`, the unit, its invocation, the start's time and the login file's identity that a
later end is judged by, under `held`), and moves the attempt only from the states that job acts in, so a late event of
the start's job never moves an attempt its complete's job holds. The link every device shows, the phone's among them, is
the page claude printed, which needs no port; the forward's port is the full page's, for a computer's forward alone. The
attempt's state is the service's record and never systemd's, since a collected unit leaves only its journal: `waiting`
with its expiry, the attempt's start by the service's own clock plus the keeper's limit on claude's whole life, rounded
down, so never later than claude's own end, and `expired` once that clock passes it, read from nothing on the machine;
`failed` with claude's words, or with its job's end where the job said nothing more; `signed_in` where the keeper said
so: claude said it signed in (its exit 0 on the pipe, its words in the unit) and the probe found its login, or the unit
ended unread and the login file changed since the start. `signin.complete` names a waiting attempt and carries its code.
It waits, `Signins.wait` seconds at most and then `lock.held`, while a job holds the machine, the start's own while it
ends among them; then one transaction admits the completing job and moves the attempt to `completing`, the service puts
the code at the key holder as that job's input (`input.put`, on a connection of its own) and starts the job, which takes
it once and hands it to the keeper's writer on standard input alone. A put that fails starts no job: the job is closed
unstarted, the attempt waits again under its start's job, and the refusal, `signin.unsent`, says the code was not sent.
Where the job was cancelled before its start began (`Jobs._unstarted`), the service takes the code off the key
holder's shelf unread (`input.drop`, the service's alone), and the complete answers the attempt `failed`, as its row is.
The code is in no row, audit row, job argument, event or log of the service's, and the API's errors never say it back. A
code claude refuses ends claude at once, and the attempt `failed` in claude's words with `signin.start` offered again; a
code posted to an attempt that is not waiting is refused `signin.not_waiting` with its state, unsent, and no job waits
on a person. A computer and the page start and complete an attempt; an agent starts one and never completes it.
`signin.read` answers an attempt by its ID as every device shows it (`signin.unknown` for none), to whoever may start
one, an agent only an attempt its own start began, as it follows only its own jobs; to the computer whose own start
began a waiting attempt held in its unit it adds the full page and its callback's port, which no other device, no agent
and not the page reads: a `signin` event's held attempt is relayed with them struck (`jobs.withheld`), by `job.follow`,
`aw logs <job>` and the page's stream alike, to anyone but the person's computer whose own start the job is
(`jobs._whole`) (card L21k). `signin.complete` takes, beside a code, the address a client's browser came back to,
`http://localhost:<port>/callback?` and a query, one word: its job holds it to the attempt's own callback
(`keeper.callback`, the port and the full page's `state`), refusing any other before the machine is reached, and the
keeper sends it from the machine to claude's callback on its loopback (`keeper.returned`: `RETURNER`, the address on
standard input alone, claude's redirect not followed, and no proxy the environment names taken, so that the code never
leaves the machine), its watch of claude's end as a computer's forward has it started first, so that it holds claude's
output before the return where its ssh is in place first, and the attempt is judged by the login file where claude had
ended by then; an attempt waiting on the pipe, not in a unit, is sent nothing. `signin.cancel` ends a waiting attempt's
claude by a job of its own, `signin.cancel` the kind, granted the hop key alone as the start's and the complete's are,
which the keeper's end runs ([§16.10](10-guest.md)): the attempt stays `waiting` under that job, whose `signin` event
alone moves it on from `waiting` (`cancelled`, or `failed` with why), and an attempt not waiting is refused
`signin.not_waiting` (card L21e). A computer and the page cancel one, an agent never. `Signins.then` wraps only a
job-starting operation whose verb names machines (else `ValueError`): the operation takes `then: signin`, refused at
once (`<method>.then:value`, an argument's error) where the request names no machine or an empty list, and once its job
has succeeded starts an attempt for each machine it names, with nothing held between the two, a repeated request's chain
watched once. A VM the job made is in no status read that landed before it ended, so the chain asks again
(`signins.CHAINED_EVERY` apart, `CHAINED_MOST` at most) until the read the deploy's close makes due (`main._reread`)
lands it, a start refused for no address asked again; while it waits, and once a machine is never found or its start is
refused, the run's sign-in card says so (`Signins.chained`, `FINDING`, `UNSTARTED`) with the `aw login` line that
starts one (card L37, found live at L43's sitting, where the chain found nothing and said nothing). `then` is what follows a job and never its argument (`jobs.owned`): the job's row, its inputs and a
repeat's comparison with a job hold the arguments without it, while a request that waits for an approval keeps it in the
operation the person approves, under its digest, and the job `approval.approve` starts is followed as the request's own
would have been, an attempt started for its machines as the device that asked, never the one that approved. Once the job
is approved, a repeat that adds `then` is answered with the job and starts the sign-in, as a direct create's repeat
does: that grants nothing, since `signin.start` is on no approval list and every device that may ask a create may start
a sign-in itself. Which machine a job reaches and how (its address, the fleet key, the sudo password) is the work's
`reach`, which the cards that give the controller its fleet fill (`tests/unit/test_control_signins.py`).

The service's entry is `lib/claude_vm/control/service/main.py`, one process started as `--name <the control VM's full
name> --release <its release>`. It makes no socket of its own: it takes the API's and the page's from systemd by their
socket units' names (`LISTEN_PID`, `LISTEN_FDS`, `LISTEN_FDNAMES`), each a stream socket of the file system and
nothing else handed, since `uvicorn --uds` would make the page's socket and then set it to 0666. On one event loop
it serves the API's JSON-RPC on the first and the page's application on the second through uvicorn, with h11 alone, no
WebSocket, no lifespan, no proxy headers taken and its own signal handling left to the service, sends `READY=1` once
both listen, and at SIGTERM says `STOPPING=1` and ends the page's streams as the stop begins, so a page left open
costs the stop no grace, then closes both sockets without removing either path. A part that cannot start (a socket
handed that is none, a store it cannot use, an account the controller's role did not make) is said in one line, and
the service exits 1. One function composes the service's parts (the
store, the audit trail, the key holder's side, the jobs and their units, the scheduler, the health record, the API and
admission), which the cards that wire more into it extend. It also makes each kind's operation and joins each kind's
grant, the sign-ins (start and complete, their attempts heard again by `recover` at each start), the approvals and
the attention list, whose marks are forgotten after each status read that succeeded with every host landed, and at
the start where the newest read that succeeded did, or none has, so a host unread keeps its machines' dismissals across
a restart too (L46). It refuses to start where an operation starts a kind
the job's table (`job/main.py`'s `WORK`) has no work for, or `granting` no grant, so a kind left out is said at the
start, never by a job. The start puts the rows through the scheduler's `keep`, and again each time the `Fleet` says it
may have changed (its `changed`, which suspends until then and raises nothing, awaited by a task of the service's
own, never a tick's operation, each round a second long at least, so a change said at once or a fault neither ends
the watch nor holds the loop): with the fleet's
hosts read, the renewal's, and the status read's and each host's images' where there is a host, an empty fleet
dropping them; with the machines the App's opt-in mints for read, one mint row each (`github.mint.` and twelve hex
digits of the identity's SHA-256), and `drop` removes a machine gone, never with a list it could not read; a machine an
agent made has a row only once a person signed it in (`Facts.left_out`, the one fact above), and the renewal that did
says the App mints for it and succeeds, needing no login kept; after the
rows, the key files are sent again where either differs from what the store and the fleet's addresses make, so an
editor's jump line follows a machine's new address. The service's `Fleet` (its hosts, each host's settings for a
status read worked out at the ask, the machines a request names, the opt-in and machines the approvals list reads at
each ask, the identities the App mints for, the seed route, a machine's address, its changes) is `Unopened` where the
controller holds no fleet, which puts no row, refuses a status read (`status.unopened`), gives an editor no machine
and reads the fleet as unread, so each request the approvals list names waits for a person. Where the fleet's home on
the controller (the service's state folder, `names.SERVICE_STATE`, as a home: its `fleet` folder, which the hand-over's
import is to write, L19c) holds a fleet's record this program reads (`fleet/record.py`'s `read`; one of a newer format
is said by name on the service's log), the service reads it as `lib/claude_vm/control/service/opened.py`'s `Opened`,
which answers as `Unopened` until then and opens at the change the record makes, with no restart: the hosts (each folder
whose name is a host's) and the fleet's settings by the base's readers of a home (`fleet/hosts.py`,
`overrides.resolve`), a host whose settings cannot be read taken as seeded, so its base template is held exclusively;
and the machines, each by its identity in the engine's form (`agent-warehouse-<SMBIOS UUID>`, `fleet.Target.identity`,
never a bare UUID), its VMID, state and address, only from a document that landed a read: of the newest reads that
succeeded, the newest that landed each host the newest read asked, a host no read landed this time keeping the machines
it had, a machine that came with no address keeping its last, and one the read that landed its host says unread (its
node down, its configuration unread: an `unread` line by its name or `VMID <n>`) kept with its address and no state
(`""`), never an older read's `running` (review 632's M3), so an address is `None` only where its machine is gone (a
read that landed its host lists it no more, or its host left the home). The machines
are held before the service's start sends the key files, the first time from each of the LOOKBACK newest reads (eight,
two hours at the read's period) that landed each host, whichever hosts the newest asked, the oldest first: a start keeps
the last address any of them gave, and a host or machine none of them landed is gone after a restart. A request's
machines are those it names, whole, of the host the service named for its run where it named one, a change to the whole
fleet's every machine found there, and a nameless deploy's the default VM (`vm_default_name`), which it acts on (review
632's L1), each as these reads found it, so one a job has just made is a request's once the read its end makes due has
landed (card L88); the approvals list is given
the opt-in and the machines unread, since its machines are a pool's at the ask, never a document read earlier, with
each machine's state by its name; a renewal is handed each machine found running (`Fleet.renewing`), its scopes and
opt-in the layer's; the App mints for every machine found while the opt-in is on. A status read is given each host's
settings as `fresh` works them out with no vault (card L46j). Its `changed` returns once the home's files or the newest read that
succeeded differ from what it last saw, counted from the fleet's making, having held the machines again; what it saw
is kept only once they are held, and a key files' fault after a change is said as the start says it
(`tests/unit/test_control_opened.py`). The job's `Reach` is a machine by its identity, refused where the name asked is
not its, as a layer-2 step context; the fleet's `github_app` for a mint and a deploy; and the hosts opened.
The machine, a sign-in's and a mint's, is `lib/claude_vm/control/job/reach.py`'s `Machines` (card L46c): its place
(host, name, address, VMID, its record's automation account, own repositories and push, and hop) is the job's
`place` argument, refused where there
is none or the name asked is another; its key is the one `host.key` gives for its identity, written as the job's own
known-hosts line under the identity (`HostKeyAlias`), checked strictly and never taken at first use, so a machine made
again at that address under its name is refused at ssh, nothing signed for it (review 512's M2), and one with no key
filed is refused before anything is started; its host's settings (`reach.Hosted`) are `reach.layered`'s (card L46d): the
machine's settings from the fleet's layer the job was handed (`Context.values` of its host and name, a machine's own
rows its own), port 22, a pool VM's, and the account it logs in as, the one the fleet key is on, worked out by L19's
hand-over's one function (`control/machines.py`'s `fleet_account`): the automation account the machine's record names
(status's row `automation`, carried in the place), else `vm_user`, a job handed no layer refused in its own words. Where
that is the automation account, the steps are `vm_user`'s (the step context's `person`): each command not as root goes
through the machine's `sudo -n -u <vm_user> -H`, a root one through root's sudo of the command as given, never of the
`-u` form (review 647's H1-R: `step.Context.run`), and a step names the account it acts as (`Context.account`), never the
one logged in as; a sign-in's helper as root alone, in
its unit as `vm_user`, and the reach asks the machine once, before any step, that the account may (`sudo -n -u <vm_user>
true`), refusing it where sudo says it may not and naming what is missing: card L20d's account (`aw-auto`) is granted
it, as a VM's `vm_automation_user` is root without a password; where ssh did not reach the machine, the refusal says
so in ssh's words and names no card (`reach.UNREACHED`, review 647's L1). The controller's jobs run the system's `ssh`, never a
`ssh_executable` of a computer's own. The hop's host keys are the place's lines (`hop_keys`), never a path: the
controller keeps the Proxmox hosts' SSH host keys in its fleet's folder (`fleet/hopkeys.py`, `hop_keys`, one line a key
under the host's fleet name, never an address, read back from the lines whose first field is that name alone, never
a pattern's or a list's), which the import writes from the export (`handover._hops_kept`, card L19c): a host the
export carries no key for has none there, so its hopped reach at a controller is refused; the service hands a place its host's alone; the job writes them in its own `hop-hosts` file, which the hop's ssh checks the host against and
the agent holds the hop's key to, and the key holder's known-hosts file, a VM's identities alone (L46b), is never read
for a host. The hop's key, which the sign-in, mint and renewal kinds now get, is given to an `ssh-agent -D` of the job's
own, held to the
hop's host key (`ssh-add -h`, `status_read.hop_words`), and offered alone (`IdentitiesOnly=yes`) on every line of the
hop (`route.hop_settings` with its known-hosts file, `-F none`), each of which names that agent (`IdentityAgent`), the
machine's own line taking the relay through `IdentityAgent` and every ssh's `SSH_AUTH_SOCK` the relay, a deploy's
alike (review 696's L-A), so the hop's agent never signs at the machine, nor at a jump of the machine's own, and the
fleet key never at the host (a person's own `IdentityAgent` among the place's `vm_ssh_options` put aside); the route
is the place's `vm_ssh_route`, by route.py's rule on the hop's address, and a direct one takes no hop and asks no
hop's key; the place's `network_proxy` and
`tls_ca_file` are the step's; the hop is the machine's `ProxyCommand` (`Connections.target_for`), and root on it is
`sudo -n` alone, no password granted. A sign-in's grant names the machine's identity, as a mint's does. A deploy and a
destroy reach their VMs on the host a job opens, below (`tests/unit/test_control_reach.py`).

**A host opened in a job** (card L46k, `lib/claude_vm/control/job/opening.py`'s `Fleet`, the production reach's
`opened` and `hosts`): a deploy's, a destroy's and the images' kinds' Proxmox host is opened as a computer's run opens it
(`engine/fleet.py`'s `open_for_run`, the same `connect`), from what the service hands every job beside the layer and from
the key holder, never a vault: no `vault.age` and no vault's key is read at a controller. The service hands the
fleet's files a host is opened from (`control/layer.py`'s `files`, the job's input `fleet_files`): `fleet.json`'s record,
and each host's `host.yml` as its reader takes it (address, API port, the token's user and ID, the SSH account, port
and jump, `made`) with its anchor's certificates, a host whose files cannot be read none; none of them is a secret, and
they are past the layer's bound refused as it is. The job writes them, each by its own writer (`record.write`,
`hosts.write`), into a fleet's home of its own in its home (`fleet`), which goes with the job; a run's files go there
(its jobs, its locks, the known-hosts files under the job's `HOME`, a template's `made` in `host.yml`), never to the
controller's fleet folder, but for what a service verb keeps: the identities the hand-over keeps (`taken`), and a VM's
host key the key holder files (`host.file`), a deploy job's at its first use (card L59, on the route L59b settles):
the key of a VM the run made is taken at its step 8 and filed so, and the run never refuses that VM for a key
it does not file (`fleet.requested`'s `made`; review 676). The run's settings are the layer's (`Context.values`, the run's own
values over them): its `--set` words are each held to the secrets of the job's map first, as at a computer
(`overrides.run_values`), so none reaches the run's record. The vault's map holds the rows of the vault's list
(`fleet/secrets.py`) the kind's grant allows alone, a host's own of the host opened, each the key holder's
(`secret.get`); one it keeps no value of is left out, and one it refuses fails the opening, naming the entry. No
vault's key is opened at a controller, so a write of the engine's that needs one keeps nothing and says why in a line of
its own (`fleet.Host`'s `unvaulted`): `engine/fleet_keys.py`'s `replace` (a listed machine's, `deploy.py`), and `keep`
where no key holder is given; `deploy.py`'s and `init_machines.py`'s `_vaulted` find none. A deploy's host carries
its key holder in the vault's place (`Host.held`, card L59, built by `opening._held`, which asks it from the run's
worker threads): `fleet_keys.taken` files the keys it hands of the VMs the run reaches, and `keep` files a new VM's
key with it. A VM the job makes is reached by the fleet key alone, so the host of a kind that makes VMs (a deploy, an
image build) carries the fleet key's public line in `Host.keys` (and `images.Opened.keys`), which the job asks the key
holder for as it opens the host (`key.public`, where its grant holds `Allowed.public`, opened into `Host.keys` by
`opening.public`; the status read holds it too but opens no host through `opening`, card L81), never the key, and writes
in the product's form naming the record's fleet and controller, as the hand-over does (`keylines.product_line`, review
711's L2): create's settings call puts it into a new VM's first boot's keys after `vm_ssh_public_keys`, a key they
hold already skipped by its fingerprint (`guest.keys.besides`), and so does a repair's, and a golden image's build VM,
a deploy's own or an image build's, takes it as well; `create.reachable` counts it, so a VM is made there with no
console password in the vault (the `controller` scenario's deploy, card L59d). Another kind's host carries none and
never asks (`opening.public` reads the line for a kind that makes VMs alone); a refusal fails the opening, naming the line and its code. The host is the one the job's grant names (the
verbs' `hosted`, a build's `host`), any of the fleet's for a grant of every host's (a collection, which opens each);
another is refused before anything is asked. The engine's run it works under is a base run of the job's own in its fleet
home's `jobs/`, beside the locks it takes there (`runs/attached.py`'s `held`: a run's `Context` whose end is the job's
ladder's), registered by the kind, with its run directory (`rundir.make`, in the unit's runtime folder, removed at the
job's end, card L59b). Its route to the VMs is the one `routes.settle` settles for the host (`Host.held`, card L59b):
`vm_ssh_route` the controller's own for that host (client.yml's `hosts` map, `layer.own`'s `hosts`; refused as a job's
`--set`), by route.py's rule on `host.yml`'s address as written, no ssh configuration read (`routes._at_controller`);
direct takes no hop and asks no hop's key; through the host, the hop the key holder makes (`Held.hop`, `opening._hop`):
the deploy's grant gets the hop's key (`store.HOP_KEY`, Q7), asked only then, once a control directory, and only once a
VM of the run takes the hop: none for a run of listed machines alone, nor while its VMs bring a jump of their own
(`Route.unmade`, review 696's M-A), put in an `ssh-agent -D` of the job's own held to the hop's host key
(`reach.hopped`, as a sign-in's), its host keys the lines the service hands with `host.yml` (`layer.HOP_KEYS`,
`fleet/hopkeys.py`), at `host.yml`'s address, port and jump (else `ssh_user`); every line of the hop's reads no ssh
configuration (`-F none`), offers its key alone and signs by that agent (`route.hop_settings`' `agent`,
`IdentityAgent`), while a VM's own line signs through the relay, as a sign-in's. An agent whose `ssh-add` failed, or
whose ask was cancelled first, is ended and its socket removed, so a later ask starts another and is never handed one
that holds no key. Its shared connections are in the job's own control directory (`Held.control`, `units.CONTROL`,
`/tmp/cp`), where `Job._masters` closes each at the job's end. The image build's route stays none
(`images.Opened.route`). A deploy job at a controller makes a VM through to its provision's end
(`tests/unit/test_control_opening.py`, `tests/unit/test_aw_routes.py`). An unopened host of a collection is that
host's line (`images.Unopened`), the
hosts opened before an opening that raises closed. Production opens the images' kinds', a deploy's and a destroy's hosts
so, each read that would find nothing in the job's home handed or refused, each with the card that built it (review
661): the listed-machine check (`fleet.listed_refusal`, `fleet.listed_names`, destroy's
`listed_of`: its text handed; L58, L46r); the alias file `_hold` reads for the names another host's VMs
hold (L58); deploy's `_elsewhere` and `_hold` on every other host, whose token the grant does not give (L58, which
refuses a deploy whose other hosts are unread); destroy's `_elsewhere` and the Tailscale siblings it feeds
(`release.tailscale_sibling_labels`), read from the service's reads it hands (`layer.VMS`), a host unread keeping the
device (L46r); the host keys
(L58 refuses a VM whose key the job lacks,
L59 hands and files them); the settings files the engine reads at `host.home` (`overrides.resolve`: `routes.own_options`,
configure's adopted machines, `fleet.listed_names`; L58); and the GitHub App's opt-in, which production's deploy asks
as it runs (`github.opted_now`, L58). Card L46q's first part hands the VMs a
take job left with the fleet key alone (`layer.TAKEN`, `fleet/taken.py`), which the opened host carries (`Host.taken`,
none at a computer): configure lifts the automation account's refusal while sudo asks a password
(`wiring.automation`'s `taken`) for a machine whose identity is among them alone, decided per machine, never for the
fleet (Q9; review 649's L5; `tests/unit/test_control_verbs.py`, `tests/unit/test_aw_desired.py`). Card L58 switches deploy
on: the job's fleet home carries what the service hands in place of the files it lacks (`paths.Handed`, made by
`opening.home`): `machines.yml`'s text (`layer.LISTED`, or why the service could not read the file, `layer.UNLISTED`),
which `machines.load` reads in its place, so `fleet.listed`, `listed_names` and `listed_of` see it and nothing writes the
file; the managed SSH config's text (`layer.ALIASES`), which `Layout.origins` reads; the layers from the fleet's layer
and the controller's rows (`Context.layers`), which `overrides.read` gives in place of the settings files; and the hosts
whose files the service could not read. A computer's home is handed nothing, and each reads its file as ever. What a job
still cannot read refuses the deploy, naming it: a name no alias places, where the fleet has another host, which the job
cannot ask or whose files were not handed (`fleet.UNASKED`, decided before the host is opened too); and a VM of the
pool whose host key the job's known-hosts file lacks once the key holder handed what it holds, but one the run made
(`fleet.UNFILED`)
(`tests/unit/test_control_opening.py`, `tests/unit/test_control_layer.py`). Card L59 hands the job the host keys: the
service opens a deploy's grant with the identities of the VMs it names, as its newest read found them on the deploy's
host (`verbs.named`, `Fleet.machines`, a nameless deploy's default VM by its run's `--set vm_default_name` over the
host's, as the job reads it; in the job's inputs as `named_vms`; `verbs.reached`; `Allowed.handed`), so `host.key`
answers for those alone and one the run did not name is refused (`grant.refused`), and no job learns which keys are
filed. The run's worker threads ask the key holder over the job's one connection, one ask at a time (`Keys.ask`'s
lock, review 683). `fleet._unfiled` asks the key holder for the keys the job's known-hosts file lacks (`fleet_keys.taken`)
before it refuses a VM whose key is still lacking: one the service's read did not find, or whose key the controller
never filed, or a VM a stopped run made before its step 8 filed its key. One the service's newest read of the host
did not find (`Handed.vms`) is refused `fleet.UNREAD`, which says to ask again once the read its maker's end starts has
landed; any other `fleet.UNFILED`, whose way out at a controlled fleet is the VM destroyed from a terminal or an agent
with `--set destroy_release=false --set destroy_save_sessions=false` (the page's Delete sends no settings), since a
release and a save reach it by its key and a destroy with either on is refused alike, then deployed again (card L88,
review 728's H1, review 733's L1). Its not-read-yet words are `schema/words.py`'s `NOT_YET_READ`, which the ask's
`confirm.unread` and the client say too, and a listed machine's refusal is `LISTED_DESTROY`, at the ask as in the job
(review 733's L3).
A VM the deploy makes is to have the key its first use took filed with the key holder (`host.file`) by the route a
job settles (`routes.Filing`, wrapped once, the build's too), so the fleet key signs for it through the relay. Unless
the login made again succeeds, a key filed so is taken back out (`host.unfile`, which a deploy's grant may ask only of a
key it filed itself, `Grant.filed`, recorded once the line is written, before the agent's load): where that login fails
again, where the filing was refused or went unanswered (an ask past `HELD_SECONDS` is cancelled, and the take-back waits
for the filing's answer), and where the run is stopped meanwhile, the take-back shielded from the stop's cancel; a key
the key holder had filed before is never taken back. Where the take-back cannot run, the key stays filed for that VM
though no login with it succeeded, and a later job that names the VM is handed it: a key holder that refuses or does
not answer it (after a login that failed, the run fails saying so), the job's connection to it lost, or the job's
process killed. A key the key holder files otherwise under that identity is never put in its place
mid-run (Q6): the VM fails, naming it (`create.DIFFERS`), nothing filed. `vm_password`, one secret for every VM, is
asked of the key holder only by a deploy that reaches the VMs it names, at configure's sudo and in create's cloud-init,
`--check`'s reads of them among them: a template's or aliases' stage never asks it, and is handed no VM's key
(`verbs.reaches_none`, `opening._left`); narrowing the grant by the VMs' identities would add nothing (`tests/unit/test_aw_fleet_keys.py`, `tests/unit/test_control_relay.py`, `tests/unit/test_control_verbs.py`). The App's making
(`credentials.app` and `credentials.app.complete`) is wired as
two jobs, each its grant, work and plan, their settings the fleet's layer the job was handed; a computer is admitted to
both and a replace waits for a secret's approval (card L46f). The word that asks them from a computer is `aw control app
[--replace]` (`client/app.py`'s `asked`, card L46h): it asks the start with its page's port and its state's digest,
waiting for the replace's approval as `control`'s words wait, follows the job to its form and manifest, serves its page,
asks the complete and hands it the state and GitHub's code as its one `redirect` input on the key holder's input
channel, then follows it to its end and says its sentence; a start or complete that ends otherwise is said in its job's
words, and `--replace` without `app` is refused, nothing asked (`tests/unit/test_control_github_app.py`). The start's
session is closed once the start is asked, so the complete, asked after the person was at GitHub, connects afresh
(review 639's M2). Once GitHub made the App, every failure of the word's own, and every end of the complete's job whose
own words do not, names it at `<web>/settings/apps` by what the complete holds: no App kept where it was refused or
answered with no job, or its input was refused or never reached the input channel (`UNKEPT`, `UNHANDED`), and not known
here from the input's put on (`UNKNOWN`), `aw control app` then said as the command that says which (`AGAIN`: a start
where one is kept fails `KEPT`); the start's own failures say no App is made, and its job's ends are said in the job's
words (review 639's M3, review 643's M1). A Ctrl-C in either follow, or a job of either followed to a cancelled end,
exits 130 (`EXITS["cancelled"]`, as `remote.py`'s `EXIT_OF` gives a cancelled job), said by `STOPPED` before the
complete's input is put and by `HANDED_STOPPED`, which names the App, from then on; in the replace's approval wait it is
`control`'s own sentence (review 639's M1). A controller of another schema met by a follow is said in its own sentence,
once. Neither the vault nor a machine's identity is on the controller: a host's settings for the read and a machine's
resolved settings come with that fleet (`tests/unit/test_control_wiring.py`). The key holder keeps the device table in
memory only, so the
service gives it the devices not revoked (`devices.set`; it reads a device absent as revoked, so the table never grows
with the revoked) on every connection it makes to it, holds one connection open from its
start and makes another after the key holder ends one, so a key holder started again is given the table at once; a
revoke the key holder was not told within its bound is followed by the table on a connection of its own
(`lib/claude_vm/control/service/holder.py`). A device may have no SSH key, a phone that only uses the page, and is then
left out of the key files; a device that uses the page has its tailnet node's stable ID, which only a `computer` may
have (a phone is one), unique among the devices not revoked, so a revoked phone's node can be enrolled again
(`tests/unit/test_control_service.py`, `tests/unit/test_control_store.py`).

The page's shell is `lib/claude_vm/control/service/page/`. The guard is plain ASGI middleware around the whole
application: a request is admitted only where it holds one `X-Forwarded-For`, an address, and one `X-Forwarded-Host`,
the control VM's name, as Serve sends them, and `tailscale whois --json` for that address, run as a child within a
bound, names a node of a person's (a tagged node, `tagged-devices`, or one with no login is refused) whose stable ID
is a device's not revoked, looked up at every request, so a revoke holds at once; a node no device holds is admitted to
a live one-time link's own paths alone (L35c, above). Only a clear answer is kept 60
seconds, a node or `peer not found`; any other failure is asked again at the next request. Every
answer, a refusal too, carries the policy headers (a content security policy of the page's own origin with Trusted
Types required and one policy of them allowed, `page-worker`, by which the page registers its worker; `nosniff`; the
referrer sent to the page's own origin alone, `same-origin`, since under `no-referrer` a form the browser posts by
itself sends `Origin: null`, which the check below refuses; the opener and resource policies of the same origin,
passkeys to the page alone, `no-store`). A session is a random token in a `__Host-` cookie (`Secure`, `HttpOnly`, `SameSite=Strict`,
`Path=/`, twelve hours), stored by its SHA-256 with its device and the node it was made from, and a request is its
session's only from that node, its device being that node's. Sign out ends it in the store and clears the cookie, by
JSON or by the shell's form (an empty form-encoded `POST /signout`, answered 303 to `/signin`). Beside it,
`__Host-aw-view` keeps a device's view of the shell for a year, with the same flags: whether commands are shown and
the theme (auto, light or dark), one of six values such as `on.dark`, and nothing of who the device is. It is read
strictly, from the request's own `Cookie` header with no unquoting, any other value being the default (off, auto) and
never drawn, and only the server writes it, at `POST /view` (a session's form of one switch, the other kept as the
cookie holds it, under the check below), which goes back to the page's own path, a screen drawn as a POST's answer
its own GET, where the page routes it and to `/` otherwise (`shell.BACK`: a path of the page's own with no dot
segment, never `//`, and a query that may hold `/`, `:`, `,` and `@`, as a typed search's does); a view is no act on
the fleet, so it calls no method and writes no audit row. A POST is taken only with the exact `Origin`, `https://`
and the name, and `Sec-Fetch-Site: same-origin`, and its own content type; nothing changes on a GET; a body is at most
64 KiB. Every method the page asks is served by `Api.dispatch` under the session's caller, so admission's refusals and
their audit rows hold for the page as for the socket. A value posted for the key holder, a secret or a job's input, is
handed to its `secret.put` or `input.put` only where the key holder's own table of methods by device kind gives the
session's device that method (the service reaches the key holder under its own role, so the key holder's check by kind
never runs for the page), and kept in no row, log line or audit row: the act's row names the secret, its value never;
a refusal is answered in the API's error shape, and a failure's type name given to the service's fault line. A secret
posted to `/secret` (its name, its value and a request ID; card L21j) is put only at the repeat that spends
`secret.replace`'s approval of that entry, which a script asks first with no value (`/call/secret.replace`, the same
request ID): a value of another kind than its entry's is refused `secret.value` before anything is spent, and one
posted under a request ID whose approval is not approved (never asked, still waiting, or spent) is refused
`secret.unapproved` and makes no approval; empty, or under a name no fleet secret has, nothing is put, and every
refusal drops the value. The spend's audit row names the entry, never the value. A job's
events stream as server-sent events written by hand from the follower in the same process, admitted as `job.follow`
is: a retry, numbered frames, a heartbeat every 15 seconds as a real event, and the job's end with its state, resumed
from the browser's `Last-Event-ID`, or else the query's `after`. A stream is held under its device as the bridge's
connections are, so a revoke ends it at once; it asks for its session again at each heartbeat and ends, with no end of
the job's, once the session no longer admits it (an expiry); and a device holds at most 8 at once, the next refused
with 429, so one device's tabs never take uvicorn's 64 connections from the rest. One Jinja2 environment serves
every template, autoescape on whatever a template's name and an undefined value an error, and no template marks a value
safe or puts one in a script, a style, an event or style attribute or a URL but as one whole call of a path maker the
environment holds, each of which makes a path of the page's own, or a fragment of the shell's icons (`icon_href`, from
its closed set), or refuses with `ValueError`; the scan reads every template the environment loads and the makers from
the environment itself (`tests/unit/test_control_page.py`).

Every page module draws through one helper, `app.render`. A screen's template extends `shell.html`, and `render` builds
it a `Shell` (`page/shell.py`: the nav item the screen is under and the session's device, as the guard found it; the
view, set on the root as `data-theme` and on the body as `data-cmd`, which shows each `.ifcmd` line with no script; the
session's time left by the page's clock, which the footer says, marked a warning under 15 minutes; and the count of
jobs open that a device asked for, a person's or an agent's (`device` of `job.list`), so that what the schedule starts
by itself, a status read, a renewal or an export, moves no count, `job.list` read as the caller only where it may read it, and, while a rebuild's review is
owed, not read at all, so that no refusal is written, as `/control` reads; the sidebar says it as "N running" in the
accent, its dot pulsing only where motion is not reduced, and the rail and the tabs as a bare count, hidden at 0, and
`shell.js` counts again with each of its reads of the Inbox's count (below) and as a run the page follows ends; and the
count of what waits for a person, `inbox.read`'s `counts.total` but its setup tasks (the approvals, sign-ins waiting and lines to do; the
setup tasks left are listed on `/inbox` but never counted, as they leave only once done), "N+" where `capped`, "99+"
past 99, read as the caller under the same rule, waited on at most `Page.tally_wait` (0.5 s) so that a key holder slow
to answer the attention list's and setup's asks holds no page (past it the badge is drawn hidden and the poll fills it
in), and on `/inbox` taken from that screen's own read rather than read twice, drawn as a badge on the Inbox item,
after Fleet, hidden at 0; with `shell.js`, a shown page asks
`/call/inbox.read` again every `Page.poll` seconds (30, drawn on the body as `data-poll`) and at once on being shown
again, not while hidden, writing the count as text and leaving it as it was on any error, so a refusal never zeroes it;
under a review there is no badge and no poll); a bare
page (`signin`, `unlock`, `enrol`, `offline`, an approval's page) extends `base.html` itself and is drawn with no
`Shell` built and nothing read, in the theme the view cookie names (but the offline page, which the worker keeps, in
the system's), and a one-time link's page stays its own document. The shell is one markup in three
shapes, by width alone: below 768 px a top bar, the tabs Fleet, Inbox, New VM, Runs and More at the foot, More a sheet (a
`popover`, no script) holding the rest; from 768 px a 64 px rail of icons, each item's words hidden but its name and its
tooltip (a `title`); from 1024 px a 232 px sidebar with the words, the Manage group (Settings, Hosts, Credentials,
Controller, Setup, All operations) and the footer: the Show commands switch, the theme, who is signed in and for how
long, and Sign out, which below 1024 px are in More (the rail's More from 768 px). Main's first item is Search, with
⌘K beside its words in the sidebar and its icon in the rail, and the phone's top bar holds a search icon; both link
`/search`, and so does every road with no script. `/search?q=` (`page/search.py`) finds the machines whose name or host
holds `q`, the Delete of each deletable one, the operations `/operations` lists and the fleet-wide settings whose name,
group or description holds it, at most 8 a group, each linked by its screen's own maker (`settings_path` links a
setting as `/settings?q=<name>`); `q` is one line of at most 64 characters, clipped, and goes into no log line or audit
row. Asked with `Accept: application/json`, it answers the same groups as JSON. It lists only what the session may ask
now: `status` and `settings` are read only where the caller is admitted to them and, while a review is owed, where the
review holds them, as the running count is, so a search writes no refusal; Delete is offered only where `destroy` is
admitted, and goes to the delete screen, whose typed names and approval stay. With `palette.js`, ⌘K or Ctrl-K, `/`
where the focus is in no field, or the sidebar's Search opens the palette, a `<dialog>`: what is typed is asked of
`/search` as JSON, debounced, a newer ask aborting the older, each row cloned from a `<template>` with its words as text
and its link set only where it is a path of the page's own; ↑ and ↓ choose, Enter follows the row chosen (with none
chosen, the form goes to `/search`), Escape closes it with the focus given back, and from 1024 px the chosen
operation's line shows beside the list behind Show commands (`tests/unit/test_control_search.py`). The switches are
forms; with `shell.js` they post by `fetch` and redraw at once, with no reload, each post after the one before, so the
cookie keeps the last press the page shows; one the controller does not keep flips back, More closing to say so. On a
phone a Manage screen, and `/search`, marks More current. Where the fleet has two hosts or more, the shell carries them
and the scope the request's `?host=` names, held to one of them (`Shell.hosts`, `Shell.scope`): the sidebar's button
and, on the fleet, a chip in the phone's top bar open the scope, a popover outside the navigations listing All hosts
and each host by `fleet_path(host)`, the one shown marked; with one host there is no scope control. It has a skip link
to the main region, two navigations named apart (Main, the sidebar and rail, and Tabs), the screen's own item marked
`aria-current`, an inline sprite of the icons, and no `<details>` of its own (a screen may fold its own sections in
`main`: `/settings`' groups and editors, `/control`'s cards and Advanced, `/setup`'s tasks, `/operations`' two
groups, a run's output, a credential's Replace); it links only what the page routes
(`tests/unit/test_control_shell.py`, `test_control_screens.py`).

On a phone (card L41, the hosting plan's 17.5) the page is one column below 768 px, scrolls sideways at no width from
360 px, keeps a control at 44 px each way below 768 px (from there at least 24 px, for a computer's pointer: a button
36 px, a small one 32 and Copy 28), a control the keyboard reaches clear of the phone's top bar and tabs, and a text
field's text at 16 px, and is installable: `base.html` links a
manifest, `static/manifest.webmanifest`, standalone, its scope and start the whole page, with two icons, and
`static/ceremony.js` registers one service worker, `static/sw.js`, served with `Service-Worker-Allowed: /` (the script
URL passes through the `page-worker` policy, which takes that one URL alone). The worker keeps two answers, the offline
page, `/offline`, which says the control VM cannot be reached, and the stylesheet; a page loaded fails over to that
page alone, whose Try again reloads the screen asked for, and the worker keeps nothing else: never a fleet document, a
run or a ceremony's answer. Its cache is named, as `sw.js` is served, by the SHA-256 of the stylesheet and the offline
page's templates (`ceremony.worker`), so a release that changes either has each installed page install afresh. The
browser job, `tests/browser/`, holds each of these in a real Chromium
([Testing § the browser job](../../development/testing.md#the-browser-job)).

The page's ceremonies are `lib/claude_vm/control/service/passkeys.py`, served by `page/ceremony.py` with one stylesheet
and one ES module of the page's own, every assertion checked by the approvals' one check above, in the process that
serves the page. A first passkey comes by a one-time link: `enrol.link`, root's alone and only while no computer holds
a passkey, names a device and a tailnet node's stable ID and writes the device, a computer with no SSH key and that
node, before the phone opens it, so the guard admits that node, to `/enrol` and the static files alone until its
passkey is enrolled; the device goes with its last link where that link expires or ends unused (a name another
node's, no computer's, or revoked is `device.taken`, a node another live device's `node.taken`). The row
`device.first` wrote is taken as it is, its key kept (card L18h); having a key it is not pending, so its node reaches
`/signin` as well as `/enrol` and is sent there from the rest, with no passkey to sign in with until it enrols one. The link carries 128 random bits in its
fragment, never sent in a request line or a `Referer`; the store keeps their SHA-256, the device, a comparison code of
six letters from an alphabet with no look-alikes, shown on the computer and the page, five attempts and ten minutes.
Each open of the link counts an attempt, the fifth refused before a registration is made, and an open from another
node is refused `enrol.node`, as a registration that is not verified is refused and counted; the passkey is
registered, resident and with user verification required, and the link spent in the transaction that stores it, and
the device's session made after, so the link enrols once. A person who sees another code ends the link from the
page. A prompt the browser refuses or the person cancels leaves the link as it was, and the page offers *Start again*,
which opens the same link again, an attempt counted. Every other path answers a device still pending 403 with why and
what to do, a fresh link first (`ceremony.PENDING`); a fresh one-time link of a phone's or a computer's, above, admits its node to that
link's paths while the link lives, and its open from that node with the right token ends the pending device (a device
of that node with no SSH key, passkey or session) and its links in the transaction that writes the new one, audited
`join.replaced` with the new device and the node on the row of the device that asked for the link, so a cancelled
prompt is mended by a fresh link with nothing swept by hand; another node's pending device is untouched. A device's ID
is never taken again (`devices.id` is `AUTOINCREMENT`), so an ended device's audit rows never read as another's (card L35e, `tests/unit/test_control_join.py`). A sign-in begins a ceremony of the node's own device: a 32-byte challenge held in the process five minutes,
never stored, bound to its purpose, device and node and spent at its first answer, at most four held a device, the
options naming that device's passkeys alone, its assertion verified, its counter kept and the session made in one
transaction; each outcome is audited, a ceremony unknown or a device with no passkey too. The unlock asks the passkey again in the same way, then hands the passphrase to the key holder's `unlock` for
a session's device whose kind may unlock, kept in no row, log line or audit row; the key holder's answer is audited,
a failure to reach it as `internal`. `device.revoke` is the page's alone and
waits on the approval list as a listed job does: the transaction that consumes the approval refuses the last
computer holding a passkey (`device.last`, so the fleet keeps a device that can approve) and marks the device revoked,
so two approved at once never leave none, and the approvals that device asked are unknown from then on; then
admission's revoke above ends the device's connections and streams,
its sessions no longer admit it and the key files are written again, which ends an editor's forwards through the jump
(the updater's `keyfiles`, below). A revoke whose key files or key holder were not
told is audited and answered `device.unwritten`, the device revoked all the same. A computer's revoke takes that
device alone: the editor devices it enrolled stay live, their forwards through the jump too, and the page's note on
revoking says to revoke each of them as well where its key went with the computer (card L21n). The weaker point of item 13, the revoke in the design's review: a login by the device's SSH key stops at the
key files' rewrite, not at a look-up of the store at each login, so a revoke whose rewrite fails leaves that key's
line until the next write succeeds (`tests/unit/test_control_passkeys.py`).

The fleet's screens, `/` and `/vm/<host>/<name>`, are `page/screens.py` over two templates. Each is served to a
session's caller alone, and reads the fleet as that caller through `Api.dispatch` of `status`, the operation `status` at
a client asks, so the page and the terminal read the same newest documents of the status read jobs and admission holds
for both; and the attention list's items that no document said (the store sealed, a job that failed, a copied passkey, a
template's repair), undismissed. Opening a screen starts no read, and no method of the page's starts `status.read`
itself (open point 16, settled by card B1): the page asks for a read now with `status.refresh`, which takes no argument
and answers in one store read. While a read job is open it answers `running` with that job's `job_id`; where the newest
read, whatever its end, ended under 60 seconds ago, by the scheduler's clock, it answers `recent` with that job,
whichever device asked for it or the schedule started it; otherwise it makes the read's row of the schedules due now
through `Scheduler.due`, the one way the service hastens that row (as a take's wait for an unplaced machine and a
deploy's end do), unless a start of the row is open by then, and answers `due`. It starts no job and waits for none: the
scheduler's next tick starts the read, admitted and audited by the jobs' one admission as any scheduled read is, and the
page follows it through `job.list` and the next `status` answer. Under a retire's hold the tick starts nothing, and
while a re-key is owed, or once the controller is retired, the jobs' admission refuses the read at each tick: the row is
made due all the same and the answer is still `due`, but no read starts until the hold or the re-key ends, and on a
retired controller none does. A controller whose schedules hold no read's row yet, before its fleet's marks name it,
refuses `status.unscheduled`. The ask writes no audit row of its own, as `scheduler.kick` writes none; it is the page's
alone, and not admitted during a rebuilt controller's device review (`tests/unit/test_control_status_read.py`). Each
host's group, and each machine, says how long ago its document was read in status's own words (`Read 2 m ago`, `Tried`
where its Proxmox host was not read) beside the time itself, amber once the next read is past due (the schedule's
period, a tick and a read's longest deadline) or where the time is to come, and nothing is drawn as current. Where the
newest read did not read a host, its group and its machines say so, with that read's own lines of the host from the
attention list; a newer read that failed whole is said, with `aw logs` for it, beside the older documents, and where
none ever succeeded its lines are the hosts'. A VM status does not read over SSH has its sign-ins said as not read for
its state. Every value a machine or Proxmox supplied is one line of plain text the template engine escapes; each next
step's command is shown as said, and offered with Copy only where the one check reads it as an `aw` line whole and the
printer writes it the same, the host given as the host's flag as status prints it; the `code` line is the printer's, and
the link to a machine's Remote Control session is the constant list in the Claude app, drawn where Remote Control runs,
never a URL a machine printed. A link that holds a value is a whole `machine_path(host, name)`, the environment's one
maker of such a path, which holds both to their patterns and makes each one segment, and the scan refuses any other
(`tests/unit/test_control_screens.py`, `tests/unit/test_control_page.py`).

The fleet (card S1) is a heading with the count of machines and hosts and the newest read's age, Refresh where
`status.refresh` is admitted, and New VM; what needs you, under the Inbox's own count (`shell.needing`, of the read the
badge draws, and with each of `shell.js`'s reads of it; hidden at 0) with a link to the Inbox, which lists all of it:
of the machines' lines the ones the Inbox counts (`inbox.needs`, undismissed), what is wrong with each and then its
steps, three at most (the first alone on a phone), each with its button or Copy. A machine's "unread" line that carries
no command is counted nowhere, since it asks no step of a person: it stands over its host's table; then a table per host, cards below
768 px from the same markup: each VM's state, its time up, CPU and memory as meters and its disk's size, each said as at the
read (`cpu`, `mem`, `uptime` and `maxdisk` of the document, never drawn as current, and none for a VM that does not
run), its sign-ins as a dot and the vendor's word, its suggested step and its menu; and a line per host of its room,
`capacity.rooms` as `/hosts` reads it. A VM's menu, a popover anchored to its button by CSS alone from 768 px where the
browser anchors one (a sheet on a phone, centred elsewhere), on the side of the button with more room and no taller
than that room, scrolling inside itself, its ID made of the loop's indexes and never a name, holds
the sign-ins to Claude, GitHub and Tailscale (GitHub's left out where the settings hand its login to no machine: the
App's opt-in or `github_auth` off; a link to Credentials, never a button, where the key holder says it keeps no
GitHub login or only one GitHub refused, as `main.renews` drops the renewal then and the controller is signed in there), Configure again, Restart Remote Control, Dry run, Start for a stopped VM of the
fleet's, Open on your computer (the `code` line, Copy) and Delete…, each item's line behind Show commands. A line is
run from the page only on a road read back from that line, and only where the session is admitted to its method,
otherwise it keeps its Copy: a deploy whose values are names, host, only, tags, check and start alone posts them to its
operation's form (`/operations/deploy`, where Start waits for its approval as any deploy does), and a login of one VM
with `--only` posts `signin` and a `request_id` to `POST /vm/<host>/<name>`, which takes those two fields exactly,
asks `signin.start` with the machine and its host for Claude, `tailscale.start` with the machine, or GitHub's renewal
delivered to the running VMs of that name, and answers 303 to the run, or the machine's page at 422 with the refusal's
words. GitHub's and Tailscale's lines never carry `--host`, which the controller's login refuses them, so where two
hosts hold a VM's name its menu leaves both out and keeps Claude's. Only the items the session is offered are drawn,
and every line names its host where the fleet has two hosts or more, read or not. `POST /refresh`,
with no field, asks `status.refresh` and answers 303 to the read's run, or to the fleet; with `shell.js` Refresh asks
it by `/call`, asks again every 2 s while the answer is `due` (two minutes at most, and not while the page is hidden),
follows the read's events to their end and draws the fleet again, and draws at once where the answer is `recent`. A
stream cut before the read's end, or silent for 35 s (`stream.js`, the one rule of a silent stream, a run's screen's
too), is no end: what runs is asked again. What it waits for is said in the page's header, over no button, and Runs'
count holds the read followed, though the schedule starts it. `?host=` holds the fleet to one of its hosts, and says so where no read
of that host has landed yet; any other value shows them all (`tests/unit/test_control_screens.py`, `tests/unit/test_control_shell.py`).

A VM's page (card S2), `/vm/<host>/<name>`, is the same read of `status` drawn whole for one machine: a crumb to the
fleet and its host's (`fleet_path`), its name, state, host, VM ID, time up and the read's age; Open in Claude where
Remote Control runs, and the same menu as its row's. Its next steps are its warnings and then its steps, each sentence
with its button on the same roads as the fleet's (a deploy to `/operations/deploy`, a sign-in to `POST
/vm/<host>/<name>`), only where the session is admitted to the method, else Copy, the line under it behind Show
commands; a line with no road keeps Copy alone. Beside them from 1024 px, under them before: Open it (the constant
link to the Claude app's list where Remote Control runs, else a disabled button and, in words beside it, why; the
`code` line with Copy), its sign-ins one row per provider with the menu's sign-in for each, and its CPU and memory as
meters and its disk's size, each at the read. About says its host, VM ID, when its document says it was made
(`created`, a date and how long ago, no device), its size, its repositories (its own list, `own_repos`, else the
fleet's `github_projects`, linked to that setting), and its document's read. Recent runs are `logs` asked through
`Api.dispatch` as the session's caller with `machine` and `host`, its filter of the jobs whose arguments name that
machine and host, drawn as the runs' list draws them, five at most and newest first, each linked to its run by
`run_path`; the filter keeps the verbs' jobs alone, so a sign-in or a status read is no recent run, and the section is
drawn only where the caller is admitted to `logs`. On a phone the page is one column under three in-page links,
Overview, Runs and About, which hide nothing, with a bar above the tabs holding the first step's button and the menu's;
it folds nothing in a `details`. Its forms post only to `/operations/deploy`, `/vm/<host>/<name>` and `/delete`
(`tests/unit/test_control_screens.py`, `tests/browser/test_page_on_a_phone.py`).

`/inbox` (card S6, `page/inbox.py`) draws `inbox.read`, the page's one read of what waits (above): Approvals, each
titled by its operation (an agent's typed delete as the agent asking), its asker's device and kind and its minutes left,
with Review to its approval's page and Refuse posting to its refusal behind a dialog; Waiting for you, each sign-in by
its machine and minutes left, with Open to its start's run (the waiting item's `job_id`); To do, each line's machine,
linked where it is in the fleet, its words and its road, S1's `screens.road` on the line's `--host` or the fleet's one
host, or else a Copy of its command; and Setup, each task left with Set up to `/setup`; a section with nothing is left
out, and with nothing at all it says that nothing needs you. Under it, the reading device's notifications switch, the
one form `/setup` draws (`taskform.html`), posting to `/setup`. While a rebuild's review is owed, which `inbox.read` is
outside, it reads `approval.list` alone, as the caller through `shell.read` so that no refusal is written, and draws
Approvals alone, with no switch (`tests/unit/test_control_inbox.py`).

The controller's page, `/control`, is `page/control.py` over one template, served to a session's caller alone, as the
screens are, and read as that caller through `Api.dispatch`: the health record, three reads of the page's own in
`lib/claude_vm/control/service/controls.py`, each a method of admission's `PAGE` alone, and a fourth, `saves.kept`
(`lib/claude_vm/control/service/saves.py`, `PAGE`'s alone too: each recovery key's fingerprint and when it was kept,
drawn under Passkeys and recovery with a Remove button for `saves.unkeep`): `device.list` (the devices not
revoked with each editor's machines, the session's own named, the passkeys not removed with when each last signed
in or approved, and the agents' cap: `agents_vm_cap`, each name it counts and those only ended creates count, each
drawn with a Free button for `agents.free`), `audit.list` (the newest 50 rows of the sign-ins, unlocks, enrolments, revokes, approvals, refusals of an approval and the
controller's acts, an ask of a method not admitted left out; the count of those refused in the last day, a revoke, an
enrolment or an editor's machines whose key file was not written counted done, not refused, and so is a person's
refusal of an approval (`audit.ACTED`), whose outcome names the refusal it ends the request with; and, apart, the day's
audited refusals of the guard, the day's asks not admitted by device, and the parts of the key files left out now, as
L8's writer would make them, each drawn as one line) and `job.list` (the jobs open now, each with its ID). Under a
sub line of the release, the up time and whether the store is unlocked ("not read" where health did not say, as for
Restart's summary), and the health card with its warnings, Unlock
and a retire hold's Lift, the page draws four cards, two columns from 1024 px: Devices, a table of each device's name,
its kind (a computer with no SSH key is a phone, the one rule `/setup`'s approvers read), which one is the session's
own, and when its newest page session began (`seen_at`, the start of the newest one the store keeps; none once it
signs out or the session is swept), with Revoke and
Add a device, folded in place; Passkeys and recovery, one card; Running now, each job's row linked to its run's screen
by `run_path`, called only on an ID `_job` has held to a job's pattern, so a malformed one is drawn with no link; and
the trail. Last, Advanced, one `<details>` drawn folded, holds the agents' cap, the retire hold and the restart, each
a one-line summary ("2 of 3 allowed", "none", "not needed") over its form and its note. An agent's ask of a method
not admitted is audited once a minute for each device and method at most, 1024 kept, as the guard's refusals are. A read that fails is said and
its part drawn empty; the rest of the page is drawn. Every act it offers is posted to `/call` and runs only behind a
passkey's approval, as the page's module drives it: it asks with a fresh `request_id`, takes `approval.required`'s
approval through `approval.get` and the passkey to `approval.approve`, and asks again with the same `request_id` where
the approval answers `approved`. `controller.reboot` and `device.add` run at that repeat (`asker`), `device.revoke`,
`passkey.remove`, `saves.unkeep`, `device.machines` and `agents.free` at the approval (`approval`); each first ask writes its pending
approval and its audit row, and changes nothing else. `passkey.remove` marks a passkey of a device not revoked removed, in the approval's transaction, refusing the
last that approves (`passkey.last`), so two removals approved at once leave one; the device's sessions stay open, and
the page says to revoke the device to end them. The restart's answer waits for the updater, which waits for the jobs
running, up to an hour: the page says so while it waits, and gives a refusal in the updater's own words. `device.machines`
sets the machines an editor device holds, a comma-separated list of VM names, at most 64, and has L8's writer write
both key files, so the editor gets a jump line for each machine with a known address and none without; a writer that
fails is audited and answered `machines.unwritten`, the machines kept for the next rewrite. `device.add` of an agent
or an editor shows no link, only the field its key is pasted in, its token filled, and gives it with the key to
`device.enrol`, which the asking computer's own session alone may spend; of a phone or a computer it shows the one-time
link, its QR code and its comparison code, and the new device opens it itself (L35c, above): the one road by which a
second phone or a new computer, with its own passkey and its own client's state folder, comes in. The guard's refusals are audited (operation `page`, outcome `page.host`, `page.node` or `page.device`, with the
node where one was named), once a minute for each reason and node and at most 1024 kept, so a stranger's requests
cannot fill the store. Both weaker points of the design's review are said on the page where each bears: beside every
act, that the passkey's approval is checked by the same service that serves the page (item 8); beside the revoke, that
the device's connections to the controller and its sessions end at once and its next login fails once its key file is
rewritten (item 13). Beside the revoke and an editor's machines it also says that an editor's forwards through the jump
end with that rewrite (`tests/unit/test_control_controller_page.py`).

The first run's second leg is the hosting plan's task list, `lib/claude_vm/control/service/setup.py`, served at `/setup`
by `page/tasks.py`: GitHub, how Claude signs in, the VM defaults, notifications and the first VM, each changeable later.
Above them it reads `device.list`: while fewer than two devices hold a passkey it says a second approver is missing
and links `/control?add=phone#add`, the controller's Add a device with A phone chosen and its Devices drawn open, or,
where the one is a phone (a device with no SSH key), a computer missing and `/control?add=computer#add`; once there are
two it names the phones among them, else the others (L46w,
`tests/unit/test_control_setup.py`).
The VM defaults are the fleet's own settings (`vm_cores`, `vm_memory_mb`, `vm_disk_size`, `github_projects` and
Remote Control's `claude_code_remote_control_permission_mode`, each field's default and choices the registry's), written
through `settings.set` under the session's caller, so its checks, its audit and the approval a listed or widening one
waits for hold as at a terminal, the form's request kept so that saving again repeats an approved one; a value the form
drew left as it was (the kept one, or the default where none is kept) is no change and asks nothing. The mode's row has
no choices yet, so the page holds a mode to one word of letters, at most 32, and Claude Code checks it at the VM; it is
asked only where VMs sign in to Claude, since an API key turns Remote Control off. A save of the form that leaves
nothing waiting or refused is marked by `setup.answer` as `setup.defaults` with no answer, audited, and the task is
Completed once that mark or any of its settings is kept. Every other answer, which no setting holds, is kept by `setup.answer` in the store's settings as `setup.<task>`, held to that task's
own choices, a secret's shape refused in any field and never said back, a refusal audited as the answer is; its readers
are cards still to come: GitHub's and Claude's ways the deploy at a controller (L46a); notifications' answer is read by
the service's notices (below). `setup.tasks`
works out each status at every read (Not started, In progress, Completed, Cannot start yet, There is a problem) from
those, the key holder's names and the logins it says GitHub refused, never a value, the machines the newest status
documents list, and whether the controller sends notifications, which it does only with its signing key (below), so
that task cannot start without one. GitHub's, never answered, is Completed where the key holder keeps a login, and a
problem where GitHub refused it, since a person may have signed the controller in elsewhere (card L8); a save of its
sign-in way with no login kept, or one GitHub refused, keeps the answer and then starts that sign-in, a
`credentials.renew` with `signin` and no name, and goes to its run's page (`setup.unsigned`), a start refused said on
the task, with a link to the run that holds the lock where one does (`runs.holding`), as Credentials says it. A task
that needs another carries that one's reason. Both methods are the page's alone, since no verb at a terminal asks them.
An API key a choice on `/setup` needs is checked first: the page starts a job of `apikey.check`
(`lib/claude_vm/control/job/apikey.py`, the page's method alone, its grant none of the store's secrets) with no
argument but its request, hands the key to the key holder as that job's input, audited as `input.put`, and waits for
the job's one event; the job takes it, asks Anthropic's API once for its list of models (which costs nothing and names
no model) and says accepted, refused (a 401 or a 403) or unchecked (any other answer, or none), never the API's own
words; a key not accepted, unchecked too, is said so and neither the answer nor the key is kept. The job opens the API
as a mint opens GitHub's, through the proxy `network_proxy` chooses and with `tls_ca_file`'s certificates: at a
controller the controller's own values of both, which the service hands each job beside the fleet's layer (L46e). An accepted key goes to the key holder's `secret.put`
once its answer is kept and `secret.replace`'s approval of `anthropic_api_key` is spent (card L21j: a page session is
opened only by a passkey's enrolment or sign-in, so `/setup` always has a passkey to approve with): the form's first
save of a key asks the approval under the form's request and drops the key, saying it waits; once approved, the key
pasted and saved again under the same request is checked, its answer kept, the approval spent and the key put. It goes
into no row, argument or event; a key with another
secret's shape is refused unsaid, never checked. The check is `/setup`'s alone: the page's own `POST /secret` and a
computer's `vault anthropic_api_key` through the bridge keep a key unchecked. A way that leaves the key behind takes it
out through the key holder's `secret.remove`, the service's alone and for that one name, audited, so the key never
outranks each VM's own sign-in unseen; where the key holder does not take it out, the task says the key still outranks
it. The list starts no job: it reads what the controller holds, and the first VM's task leads to `/new`. The first leg
stays questions at a terminal, and `control` has no `--page`. Where the store did not open by itself, the fleet's screen
draws the unlock card at its top, the ceremony `/unlock` serves, its machines faded and each document read before the
service started said to be from before the restart; a key holder that does not answer leaves the attention list's notice
in its place (`tests/unit/test_control_setup.py`).

Deleting, and the page an approval is given on, are `page/deleting.py` over two templates. `/delete` names the machines
of one host by `names` (comma-separated, each held to its pattern) and `host`, a link a template makes only with
`delete_path(name, host)`, the environment's second maker of a path that holds a value, which the scan admits by name as
it does `machine_path`; a machine's screen links to it for a VM, never an adopted machine, which is released, and only
where the session is offered `destroy`. A VM's page (card S8) also holds the same form in `<dialog id="delete">`, one
partial both pages include (`templates/deleteform.html`) over the facts `deleting.asking` gives both, its own fresh
`request_id`; its Delete is the link to `/delete`, marked `data-dialog="delete"`, so with the page's script
`static/dialog.js` opens the dialog in its place (a sheet the screen's height on a phone, Cancel and Continue held to
its foot, Cancel and Escape closing it with the focus back on what opened it, or on the menu's button where the menu's
Delete… did), and with none the link goes to `/delete`; the dialog's form posts to `/delete` as the screen's does, and
the page's `ceremony` is `delete` where it draws one, so the same script keeps Continue off. It reads
the fleet as the screens do and draws each machine with its host, VM ID and state, what goes with it as the settings
make it (saved first and released unless the host's `destroy_save_sessions` or `destroy_release` is off, the page
reading neither), the field the names are typed in above them, and the `aw destroy` line; a name no newest document
holds, one on two hosts, an adopted machine or names on two hosts are said and asked no further. Its form, posted with
the page's origin and a `request_id` the screen drew, so a reload asks the same approval, is `destroy` through
`Api.dispatch` as the session's caller with the names as typed for `confirm`, and the service's `approval.required`
sends the browser to `/approvals/<id>`; any other answer is said above whatever stops the deletion, and a job started
(the form resent once approved) is said with no form. The script keeps Continue off until the names typed are the
machines' (commas, `-` and `_` alike, as `approvals.differs` compares them), which the service checks again. That page,
the link an approval's answer names, so the one a terminal's request and an agent's end at too (a browser with no
session is sent to `/signin#/approvals/<id>`, whose script opens that approval once signed in, L33), draws it as
`approval.get` answers the session's caller - each machine's name, VM ID and identity, the device that asked and its
kind, for a verb's own job (`destroy`, `deploy`) its `aw` line whole, printed from the verb's own fields alone (the host
the service's `hosted` where the request named none), and those arguments listed, the line too where it cannot be
printed, never the method alone; for an act of the service's own (verb `approvals.ACTS`: `device.revoke`, `device.add`,
`controller.update`, `controller.reboot`, `settings.set`, `passkey.remove`, `saves.unkeep`, `device.machines`, `agents.free`; one the
page has no title
for is `Approve <method>?`) no `aw` line, a title naming the act and every argument stored but the service's own (a
setting's name and value, a device, a version, a kind); for a destroy, what it does to the sessions and the releases
(each `--set` of `destroy_save_sessions`, `destroy_release` and `destroy_allow_unrecorded` as `overrides.run_values`
reads it, the host's settings otherwise, `--take-over`, and where the run refuses the `--set` words, that it deletes
nothing), the digest and the expiry - and where a destroy carries no typed names, an agent's, asks them in a field
beside the passkey's button and says so there (`confirm.needed` otherwise). Its script asks `approval.get` for the
options at each touch, so a fresh challenge after a refusal, and posts the assertion as the browser made it and the
names as typed to `approval.approve` through `/call`, the API's one dispatch: no handler of the page's reads, re-encodes
or computes anything the check reads (`tests/unit/test_control_delete_screens.py`). An approval no longer waiting is
said as given already, refused, ended, never made, or asked or approved by a device or passkey since revoked or removed
(404), a fault of the service's as 503. Beside Approve with passkey (card S7) the page draws Refuse, which asks no
passkey: a form posted to `/approvals/<id>/refuse`, a path a template makes only with `refuse_path`, with a
`request_id` the page draws fresh each time. Its route answers a caller with no session 401, takes the post only with
the page's exact Origin and `Sec-Fetch-Site` and its one field (403 and 400 otherwise), holds the ID to an approval's
before it asks anything (404), and asks `approval.refuse` with that `request_id` as the session's caller through
`Api.dispatch`, so the same post sent again is answered as the first was. Its answer draws the refused state: nothing
ran, the device that asked is told it was refused, and the facts `approval.get` gave just before, with no button; a
refusal the service gives is drawn as the approval's page draws it (404 not waiting, 403, 503, any other 409 with its
words, a retire's hold among them). A refused approval is never shown again: `approval.get` then answers
`approval.unknown`, so its page says it no longer waits, and the passkey's road finds nothing to approve. With the
page's script, `static/dialog.js` turns Refuse's click into its dialog's `showModal()` (an element marked
`data-dialog="<id>"` opens `<dialog id="<id>">`, its focus inside and given back on close), whose own submit button,
"Refuse this request", posts the same form; with none, Refuse posts at once. On a phone Refuse and Approve with
passkey are one bar held to the bottom of the screen. An approval no person refuses ends unsigned at its expiry. Each
machine's row says its state as the newest status read had it, with that read's age, or `not read` where
no one machine of the read has its name and VM ID (`deleting.now_state`), so a deploy that would start a stopped VM is
seen as one; the state changes, so it is shown beside what the approval signs, never in it (card L38/L10, found live at
L43's sitting).

A new VM and the runs, `/new`, `/runs` and `/runs/<id>`, are `page/runs.py` over three templates and one script,
`static/runs.js`, each served to a session's caller alone and acting as that caller through `Api.dispatch`, so the page
adds no method of its own. The form is written by hand and held before the fact by the `deploy` operation itself, asked
with `validate_only` as each field changes: a value off its pattern is said under its field in the pattern's own words,
a host the fleet has not under the host, a lock another job holds above the form, and Create waits while any is said;
the command the form makes is shown as the printer writes it, with Copy, its `--host` left out where the fleet has one
host, as in its menus' lines. New VM (card S3) takes its name as `aw deploy` takes its words (`habits.names`, imported
where it is asked): `a_b` is made `a-b`, and said so, and a word that comes
to two names is refused under Name ("one VM at a time"), the deploy never asked for half of it, as is a stage of deploy
(`habits.STAGES`), which `aw deploy` at no terminal refuses (`habits.stage`): neither draws a line. The name is said
free on the chosen host, or there by that host's newest read (folded by `patterns.named_vm`), which Create configures
at its own size: a taken name is no refusal, and the form then asks no size, as a deploy never resizes, the check
saying so (`held`) and the summary and Size with it. Each host is a
card with its room at its read, CPU threads and memory free of its nodes' totals and the read's age, from one `status`
read through `capacity.rooms` on opening and from `validate_only`'s `capacity` block at each check, never drawn as
now. Size is the host's settings (no flag, the default), two larger presets (4 cores, 8 GiB, 64 GiB; 8, 16, 128) or
Custom, whose three fields CSS shows by `:has()`; a `size` off those four is a 400, and one with none is Custom, as a
form posted before S3 was. `deploy.too_large` is said under Size, in the node's totals, never what is free. The
repositories are the list `github.repos` makes (card B7): the script asks it, draws a list under its hour at once and
otherwise follows its job's stream to the list's event, or follows a list's job already running that the form names
(the newest admitted or running that `logs` lists to the caller) and starts none. Each name is held to `--repos`'s own
pattern again and drawn as a checkbox by property and `textContent`, at most `MOST`, with "Listed N min ago", ticked at
first as the default a deploy with no `--repos` clones: `github_projects`' names, read from `settings` as the caller,
or every name where the controller keeps none. A name typed before the list came that it lacks is a ticked box of its
own, marked typed, so it is seen and can be unticked. The boxes carry no field: the ticked names are the one `repos`
field, held by `validate_only` and by the create as typed text is, and drawn again uncut. Ticks that are the default
leave `--repos` out; any other set is exactly those, all of them as well where `github_projects` names some, since the
list is `github_username`'s whole. None ticked leaves `--repos` out too, as `--repos` cannot ask to clone none, and
the words under the list and the summary say the default is cloned. The page cannot read the GitHub App's opt-in
(`settings` gives the store's rows, not the fleet's layer), so the list is offered there too, as `aw deploy --repos` is,
and the words under it say that a deploy naming repositories may wait for an approval where the App is on. A list that fails for want of `github_username` says that the fleet names no GitHub account, with
that setting's link, not a fault of the page's; any other failure says why, and with no script or no list the typed
field stays, the road with no script. The plan beside it is the stages a whole deploy declares at a controller
(`deploy.CHAIN`, with no editor's stage and no quiet one, the golden template's said as where golden images are on),
with no time, and "Sign in to Claude" while its box is ticked, when the command bar adds that run's own line,
`aw login <name> --only claude --host <host>`, beside the deploy's, Copy taking both. The bar shows from 768 px
whatever Show commands says, and on a phone with it. From 1024 px the form is two columns, the plan, the line and
Create kept in view; on a phone Size and Repositories are a sheet behind a summary's Change, and Create stays above
the tabs. `validate_only` of an ask that may create a
VM on a host (the whole chain or `--only provision`, not listed machines alone) carries the host's room, `capacity`
(`service/capacity.py`, the one reader `/hosts` draws from too, whose `stored` beside `rooms` reads the same
document's storage rows, template and count of the VMs not the fleet's, each string one line and a row with a figure
not a finite number left out, and adds nothing to the room a validation carries): its newest status document's nodes read, each with
its CPU threads, memory and memory in use, their sums, the most threads and the most memory a node of them has, and
the node a new VM is made on (`proxmox_node`, the template's) with `fits`. It is refused `deploy.too_large`, naming
the host, that node and its threads and memory, where the size, `--cores` and `--memory`, else the host's `vm_cores`
and `vm_memory_mb` as its jobs read them, is past either of that node's: what it has in all, never what is free now.
That is the job's own rule (`create.too_large` on the template's node), not the most any node of the host has, so the
page says before anything starts what the job would refuse, and nothing else. No document of the host adds no room. A document whose template's node is not read
(another node of a cluster may be, under the token's Sys.Audit there) carries the room with `fits` and `node` null and
refuses nothing, as the job goes ahead where it cannot read that node; and a start is judged by its job's own read,
as at a computer (`main._sizing`, a wrapper of the operation, outside `Jobs._asked`; card B5). The host list is the fleet's hosts the `deploy` ask reads
itself (`Page.hosts`, the same `hosts` `verbs.operation` is handed), never the status read's report, whose hosts
hold the listed machines' section `machines`: that sorted first, so the form opened on it and Create with its
defaults was refused `deploy.host_unknown` (card L37, found live at L43's sitting). The page refuses nothing itself: a form with no
name is `deploy`'s default VM, refused by `deploy` only where a sign-in is to follow. Create asks `deploy` alone, with
the form's own `request_id` and `then: signin` while its box is ticked (the default): its admission refuses what
`validate_only` said, a lock held in the same words, and answers a repeat of the request with its own job though that
job still holds the lock, so a second tap or a reload while the create runs reaches that run; its answer is a 303 to the
run's screen. A refusal that is the request's own, its `request_id` taken already with other arguments
(`request.reused`) or its approval asked with another `then` (`approval.then_differs`), draws the form again with a
fresh `request_id`, said to be sent as a new request. A create that waits for a person's approval is said so, with a
link to the approval's page, a whole `approval_path(id)`, the page the approval is given on. `/runs` lists what `logs`
answers, newest first, a command drawn only for a kind that is a verb (`logs` also says each verb's host and machines,
and keeps one machine's or host's runs alone where asked, above): each row is titled by its kind and machines and says
its host, the device that asked (or the controller) and its age. Its filters, All, Running (admitted, running or
cancelling), Failed and Mine (the caller's device's), are a view of those rows alone, which the screen says are kept
from the newest `LISTED_MOST` the controller lists, so they widen nothing `logs` keeps from the caller; `?host=` asks
`logs` for that host's runs, and a show or host off its set or pattern is ignored. Each filter's link is a whole
`runs_path(show, host)`. At 1024 px and wider, with the script, a row chosen opens its run beside the list, one at a
time: the run's screen drawn from a template by the same script, the stream and timers of the one before closed, the
row marked `aria-current`; narrower or with no script each row is a link. A run's screen is one job the caller may
follow, under the title of its row: its kind in plain words (a GitHub renewal's by what its arguments ask: a sign-in, a
check or a renewal) and the machines it names, which `titles.py` alone makes,
for the attention list's line of a job that failed and the controller's page as well (the title `run.declared` gives is
the terminal's). Its link is a whole `run_path(id)`, a maker of a path beside `machine_path` and `delete_path`, which
holds the ID to a job's pattern. The script draws the run from its stream through `textContent`
alone: the steps `run.declared` lists, each marked as its `stage` events say, the line now running and the last lines of
its output. A step the run skipped says so; one it never began is said not run once the run's own `end` event says it
succeeded (a deploy at a controller runs no sign-in), and stays as it was at any other end. How long ago the run started
goes on from the age the server drew. It counts the named heartbeat (`hb`, every 15 s) and opens the stream again from its own cursor after 35 s
without an event or a beat, as the page comes back to the front (`visibilitychange`, `pageshow`) and after an error, so
a phone that slept takes up where it left, none lost or doubled. Cancel is drawn only while the job is admitted or
running. The server draws the steps first, from the events `logs` of the job answers, by the rule the script redraws
them by (`runs.steps`): a step's time is its outcome's event's less the first of its events with none, and none is
drawn while it runs or where a time is missing, not a finite number or out of order, so a screen with no script says
the same as one with it. A run cancelled with no event written, closed before its start, says it was cancelled before it started. A
create that succeeded ends with a Ready card for each machine it made whose sign-in, where it had one, is signed in:
the `aw code` line, with Copy, and a link to the machine's page where its host is known. The same screen reads, from `/runs/<id>/signins`, the sign-in attempts the create started or the job acted on,
the newest of each machine, so the create, the sign-in card and its paste field are one screen with no further tap:
three taps, New VM, Create and the sign-in's link, reach claude.ai. The link is drawn only where it is the page claude
printed and opens in a new tab, the run's screen staying where it was; beside the paste field the card says to paste the
code within `claude_signin_code_seconds` of Claude showing it (120 by default, at most 300: Claude took a code at 119 s
and refused one at 308 s), as the controller keeps it (`settings.whole`; a change waits for an approval, as every guard
setting's does), and the attempt's own `expires_at` stays how long the link works. The `aw login` and `aw code` lines
the card offers name the machine's host by the create's rule: none in a fleet of one host; in a fleet of several, the
host the create named, or, for a sign-in started on its own, the one host of the fleet whose status holds the machine,
and no line where that cannot be told. Only the chain's own starts are drawn as the create's: `signin.start` refuses a
client's `request_id` in the chain's form, `signin:<job>:<n>`. A paste is held to the code's form, `<code>#<state>`, in
the script and again by `signin.complete`, before anything reaches claude, which ends an attempt at the first code it
refuses; a refused code leaves the attempt `failed` with claude's own words and Start a new sign-in offered, and one whose job
ended before claude answered says so in the service's own words, never as claude's (`tests/unit/test_control_runs.py`).

Notifications (card L42) are `service/notices.py` over `service/push.py`. Each device turns them on or off for itself
(card B4, the owner's decision D3): `/setup`'s notifications task, drawn on `/inbox` too as the same form posting to
`/setup` (card S6), is the reading device's own, its answer kept as
`setup.notifications.<the device's row ID>` in the store's `settings`, so Not now on one device leaves every other
device's as it was, and no answer is off; the fleet's one answer of before, `setup.notifications`, is never read.
A device is told only while its own answer is on, it is not revoked and it holds a subscription, the store sealed or
not: no secret of the key holder's is read. Three things are told. A run a device started that ends (each state
`jobs.settle` closes it in, through `Jobs.ended`, a run cancelled before its start among them) while no page of that
device's holds the run's stream is told to that device. A sign-in attempt that first waits (starting to waiting, once
its move is committed; never again on a retry after a code it refused) is told to the device of the attempt's job where
that is a computer (a revoked one told nothing), and to every computer not revoked whose own answer is on where it is an
agent's or no device's (no computer of its own to tell), under the same rule of the page that shows it. An approval
asked (a new one that waits, once its row is committed; never a re-ask) is told to every other computer, the asker
never: at most one push of an asker's in 60 seconds of the service's clock (`ASKED_EVERY`, kept in memory), an ask
within them told nothing, and an ask told to no one starting no such wait. A refusal (`approval.refuse`) tells
no one: the asker's client reads it at its next ask. A run of the scheduler's (no device), a key's check
(`apikey.check`), a repositories list (`github.repos`), a revoked device or one with no subscription is told nothing,
and a push says fixed words alone (a run's end the words of its state: A run is done, failed, was cancelled,
declined, lost; an approval or a sign-in waiting words of its own), opens a page of the control VM's, the run's or the
approval's, and is tagged by the run's or the approval's ID, never a word of the run, a machine, the approval's
operation or its reason: WebKit's declarative push, `{"web_push": 8030, "notification": {title, navigate, tag,
lang}}`, which the iPhone shows with no worker's code (experiment X18). `push.py`, about 120 lines over `cryptography`,
makes the one request: the message, at most the 3,993 octets every push service takes (RFC 8291 section 4, a body of
4,096), encrypted as RFC 8291 has it in RFC 8188's `aes128gcm` as one record with a fresh salt and a fresh sender's key,
and signed by RFC 8292's VAPID, an ES256 token for the endpoint's origin, 12 hours long, its contact the controller's
own URL, with a TTL of 12 hours, urgency high and the run's ID as its topic and its tag, so a run's notice is replaced
by none but its own; `tests/unit/test_control_push.py` holds it to those RFCs' own examples byte for byte and decrypts
each request a stand-in push service records. The service sends each push itself (open point 17, chosen on
2026-12-24: no second unit, no relay), by `push.sent` over the vendors' one transport ([§16.7](7-vendors.md)), verified against the
vendors' certificates: one POST to the endpoint, its body given whole with its length, no redirect followed (a 3xx is
`push.Unsent`, said: one would hand the VAPID token, good for 12 hours, to another origin), every step of the call within
20 seconds, the answer read for its status alone, and the whole send waited for 30 seconds at most. The endpoint is held
by `push.held` both at `push.subscribe` and at the send: an https URL on port 443 (no port named, no user, no fragment)
of a known Web Push service's host, `fcm.googleapis.com` (Google's) or a host under `.push.apple.com` (Apple's, whose
endpoints are on `web.push.apple.com`), `.push.services.mozilla.com` (Mozilla's) or `.notify.windows.com`
(Microsoft's), each matched on a whole label; at the send a refusal is said in its own words (an endpoint that is not
https, on a port of its own, naming a user, of no push service this controller sends to) and nothing is connected. A
Hypothesis property in `tests/unit/test_control_push.py` holds the list through `push.sent` itself, the lookup its
connection makes recorded and refused: each service's endpoint is sent to, and of its look-alikes (a suffix, a user, a
port, an IP literal, IDN, case, percent-encoding, a backslash, another scheme, an overlong form) one is sent to only
where a browser could have been handed it by one of these services, its host alone looked up, on 443, under a VAPID
token for that origin, and `push.subscribe` keeps exactly what the send takes; the approval's push and the sign-in's,
each reading its endpoint from the store, look up exactly the hosts the send takes. So
the service, which the firewall's table holds only on input, makes outbound HTTPS connections to those hosts alone; its
unit denies no address family or IP, and none is opened for this. The signing key is a credential of the service's
unit, `agent-warehouse-push` by `ImportCredential=` (no separate unit for notifications), which `main.signing` reads
from the unit's credentials folder; with none, or one that is there but cannot be read or is no P-256 private key,
no push is made and it is said once on the service's standard error; `main.run` hands `parts` the sender exactly
where it read a key, so `Notices.on`, `setup.tasks`' Turn on and the page's public key follow the credential. The
controller's role makes it (`install.plan`'s `push`, run as root by the release's Python, `python -I -m
claude_vm.control.service.push`) where `names.PUSH_CREDENTIAL` is not, and never replaces one, since every device's
subscription is bound to its public half: a new P-256 key, sealed by `systemd-creds encrypt --with-key=host` under its
name, written beside the credential and renamed onto it, so a run stopped part way leaves none. It rests on the host's
key file alone, never the TPM, so the service's unit needs no device policy for it (the machine slot's `DeviceAllow=`,
below), and a `vzdump` of the control VM, which holds its TPM's state and leaves its disk out, holds nothing that opens
it. A credential that stops decrypting (the host's key file lost) fails the service's start on systemd 255's system
manager (243/CREDENTIALS), as the machine slot's does: take `names.PUSH_CREDENTIAL` out and run the role again, and each
device turns notifications on again. The role makes it before the units start, so a service started by this role
reads it; one already running reads a key made later at its next restart. Where both are given, a save of `/setup`'s
notifications with Turn on chosen asks
the system's permission in its tap, subscribes through the page's push manager (`window.pushManager`, WebKit's
declarative one, or the worker's) with the controller's public key and sends the subscription with `push.subscribe` (the
page's alone, admission `PAGE`), which keeps one subscription for the caller's device in place of the last, its endpoint
one `push.held` holds and its keys a P-256 point and a
16-octet secret, else `push.subscription`, audited either way; the answer is kept after it. A save with Not now
chosen takes the browser's own subscription out (`unsubscribe()`) and then the device's kept one, with
`push.unsubscribe` (the page's alone, admission `PAGE`), which deletes the caller's device's row and no other, audited;
the answer is kept after it, so a later Turn on subscribes again. The page's worker shows a push that reaches it (a
browser with no declarative push, Chrome's) as its notification, its title, tag and page, and a click on one opens
that page only where it is the control VM's own origin, the fleet's page otherwise, never a page of another site's;
the worker imports no script and writes to no sink. `tests/unit/test_control_push.py` holds each trigger, the asker's
60 seconds on the service's clock and a Hypothesis property over what each sends, and
`tests/browser/test_push_on_a_phone.py` the worker's push and click in Chromium. A push the push service
answers 404 or 410 takes that device's subscription out, and no other; any other answer but a 2xx (a refused VAPID key's
403, a 429, a 5xx), a send that fails or one past its 30 seconds is said on the service's standard error with its job
and the status or the refusal's words where there are some, and keeps the subscription. A run's page closes its stream as it is hidden and opens
it again from its cursor as it is shown, so the stream a page holds is the service's word that the run is in view.

The fleet-wide screens, `/settings`, `/hosts` and `/credentials`, are `page/fleetwide.py`, and All operations,
`/operations`, is `page/operations.py`; each is served to a session's caller alone and asks the service through
`Api.dispatch` as that caller. `/settings` lists the fleet-wide settings the controller keeps (`settings`), by registry
group under its label (`fleetwide.GROUPS`, a label for every group a fleet-wide row is in), a secret's row never, and
none, nor its search, where the read failed. Find a setting is a GET of `/settings?q=`, the text held to one
line of 64 characters, kept in its field's escaped value and, as any page's own address, in the view forms' `back`,
which `shell.back` holds to a path of the page's own; in no log line or audit row. Changed only (`changed=1`) keeps
the settings the controller holds a value of: the page reads `settings` with no arguments and filters its answer
itself, a row kept where the text is in its name, its group's label or its description, case-folded; with scripts on,
typing hides the rows drawn that don't match and opens each group that keeps one, its count hidden, with no request.
Each row's editor is a `<details name="edit">`, so opening one closes the one open, and a row whose change was
refused, or waits for its passkey, is drawn open with its group. It changes or resets one through `settings.set`: a
setting of the approval list answers 202, and the page's script asks the passkey in place and sends the same request again, with the
request ID it made for that send, which runs once; a save draws the page again. A value with the shape of a secret is
refused as the operation refuses it, never said back. `/hosts` draws a card per host from the status read jobs' newest
documents, each figure as of that document's age, as the fleet's screens do: its machines and how many VMs there are
not the fleet's, a meter per storage row with the fleet's own share of it, its threads, CPU and memory
(`capacity.rooms`), and its template with how long ago it was built, worked out from `built` at the page's clock,
never the report's `built_ago`, which was its age at the read (`capacity.stored`). It has no switch of a chosen host,
which a client of a controller keeps none of; adding a host is `init`'s line at the computer, its address and name
placeholders, so it has no Copy. `/credentials` says each secret
of the vault's list, a host's for each host read, set or not set by `Holder.held`, not known where the key holder is
sealed or silent, never a value. A secret of the fleet's is replaced only behind a passkey: `secret.replace`
(`service/credentials.py`, the page's and a computer's, reason `secret`) asks the approval for the entry, never
the value, which the script sends only once it is approved, at the asker's repeat that spends it (the approval's page
titles it `Replace the secret <entry>?`), and the page hands it to `secret.put` as the shell above does and says it kept
in place; an empty value never asks, one of another kind than its entry's is said not taken before the approval is
spent, and one sent under a request whose approval is not approved and unspent is refused and makes none (card L21j),
as on `/secret`; a host's API token has no road at the controller and says so. Each row also carries what jobs already
said of its credential (`fleetwide.health`, card B8), states and dates alone, no value read from the key holder or
anywhere: each host's audit token (`audit_token@<host>`, a row of its own beside the host's token) `read` at its
newest document's time where that document was read, `refused` where its unread line is Proxmox's refusal of the token
(`status/model.py`'s `TOKEN_REFUSED`), there or in a read failed since; GitHub's login (`github_login`, a row where the
key holder keeps it, or says it keeps none and the caller may sign the controller in) `ends` when the newest
`credentials.renew` job's `github.renewed` event, or its check's, says, and `refused` where the key holder keeps
GitHub's refusal of it (`Names.refused`) or the newest check found it refused, which the key holder keeps nothing of:
that refusal stands over each renewal since that names the same end, as it refreshed nothing and GitHub was not asked,
until a refresh or a sign-in gives the login a new end or a check finds it taken
(`listing.renewal`, which reads those jobs' events files as `logs` does, a `Page` callback; a date gh wrote that is no
real date is `unchecked`); every other, the hosts'
change tokens among them, `unchecked`. Each row draws that as its pill (`fleetwide.credentials`, card S10): Working
where read, or where GitHub's login ends later (the controller renews its eight-hour token itself, so an end hours away
is never a warning), Ended where that end is past, Refused where refused, and else, by what the key holder keeps, Set,
Not set or Not known, or Not checked for an audit token or the login, which a job checks and none has yet; Last
checked is that job's time as an age at the page's clock, Not checked where none said. A row's Test is drawn only where
the session's caller may ask its method now (`shell.may`): a host's audit token posts `/refresh` (`status.refresh`,
which reads every host), and GitHub's login, where the key holder keeps it, posts `do=test` to `/credentials`, a
`credentials.renew` with `check`, which asks GitHub whether it still takes the login and renews and delivers nothing
(card L8), and goes to its run's page. GitHub's row alone also signs the controller in, by `do=signin`, a
`credentials.renew` with `signin` and no name, under a request ID of its own: Sign in beside Test where no login is kept
or GitHub refuses it, and Sign in again under Details where GitHub takes it. Its run's page draws the sign-in's card
from the run's `signin` events (`runs.js`, since no attempt of `service/signins.py` holds it): the code with Copy and a
link to GitHub's device page alone while it waits, then how it ended, and for a login GitHub refuses a link to
Credentials; Refresh goes to the run's
page where a read runs or just ran, else to Fleet, the read made due. No other row has one: a kept key cannot be checked
by a service handed none, and the GitHub token and a host's change token have no road. A secret the key holder lets go
(`REMOVABLE`) is taken out by the service's `secret.remove` (`credentials.removal`, the page's and a computer's, never
an agent's, reason `secret`): a name outside
`REMOVABLE` is refused `secret.kept` before any approval is made; else its approval is asked for the name alone, and
the asker's repeat that spends it asks the key holder's own method of the same name, which admits the service's role
alone (`holder.remove`), refused `controller.held` under a retire's hold, `secret.unset` where nothing is set, and
`secret.unremoved` where the key holder did not take it out; each spend writes one audit row whose detail names the
road, `page` or `computer`, beside the spend's own `admitted` row, which carries the approval and no detail, and
setup's removal of the key, which carries neither. On the page, Remove is drawn on a row of `REMOVABLE` the key holder
keeps, where the caller may ask `secret.remove` and the device's kind may put, behind a confirming dialog: its form
posts `do=remove` to `/credentials`, which dispatches `secret.remove` with the form's request ID and answers 202 with
the approval, the script asking the passkey and sending the same request again, which removes it and draws the page
again; with no script the 202 page says it waits. `/operations` lists
each operation of a verb of the persons' the caller may ask now (while a rebuild's review is owed, only those of the
review, so that no row it lists dispatches to a refusal), marked where the approval list may hold it, linked to its
screen written by hand (`destroy`'s the fleet's, where each machine has its Delete) or else its form generated from the
verb's JSON Schema (`mcp_backend`'s), posted through the same dispatch: a job's answer goes to its run's page, a read's
answer and its line are drawn, with the script on as off, and a listed one waits for its approval; and each verb barred
from the page (`admission.BARRED`) as its line at the computer. Each field of every verb is written by hand, generated,
or left out with a reason (`operations.outcomes`). With Show commands on, a form shows the line it stands for, by the
printer, as it is filled in: its placeholders where no value is given, free text masked; Copy is offered only for a
whole line, which parses back to the call it stands for. A line printed from values the service holds says each `--set`
whose setting's row is `public` (never a secret: a public key, a node's name) whole (`operations.line`); no screen
prints such a line yet, the page's forms taking `--set` from the person (`tests/unit/test_control_fleetwide.py`).

The updater is `lib/claude_vm/control/updater/updater.py`, root's one program the service may ask: systemd hands it each
connection to the updater's socket (`names.UPDATER_SOCKET`), and it answers only a peer the kernel says runs as the
service's account (`SO_PEERCRED`). From that connection it reads one JSON line, a request of five (`update` to a release
by its tag, `reboot`, `restart` of the service, `report`, and `keyfiles`, below), and answers one, its refusals in words of
its own that never copy the request. It runs on the distribution's `python3 -I -S`, never a release's environment, so a broken release
cannot break the program that replaces it: it imports the standard library alone and reads `names.py` by its path, in
the folder above its own; for `keyfiles` alone, through its check, also the package `claude_vm` (below). A release is checked as the base's `install` checks one ([§16.3](3-cli.md)): a fresh clone of
the tag with no hook run and nothing checked out, its HEAD the tag's commit, and the tag an annotated one with an SSH
signature, by a key the root-owned signers file (`names.SIGNERS`, the updater's own and writable by no other) allows
under git's namespace, under the name it was signed with, since `git verify-tag` alone passes an older signed tag under
a newer name; git's other verifiers are pinned to one that refuses. Only then is the tree checked out and renamed into a
folder of its own under `names.RELEASES`. What root then runs the signature covers only through the release's
`uv.lock`: `uv`, its wheel for the machine fetched over HTTPS and held to the lock's SHA-256; the Python 3.14 uv
installs under `names.PYTHONS` and the group `control`'s packages, held by `--locked` to the lock's hashes; and the
release's own Python, which says where its store is and at which format. uv leaves its lock of the environment
(`.venv/.lock`) writable by every account (X21, uv 0.13.13), which would refuse the next update at its walk of the
running release (below): so the updater removes it once the sync is done, and walks the release it built as it walks a
kept one before root runs anything of it for its record (uv's `--compile-bytecode` has run its interpreter, which
reads nothing another may write). uv leaves the Pythons' folder's and its cache's locks so too, which
root runs nothing of and no walk reads. So the releases' folder, a kept release, the
Pythons' folder and uv's cache (`names.UV_CACHE`) must each be root's alone, writable by no other, or nothing of them is
used. The release's record, release.json, is written last, so a folder with no record is no release. Before anything
is switched, the release's own Python reads its `plan` (of its `install.py`, below), for the inputs the role keeps in
`names.INPUTS` (every input of `plan` but the release, systemd's version and the file system `/run` lies on, the
control VM's name among them), the systemd that runs and `/run`'s file system, which the updater reads from the
kernel's table of mounts as the role reads it with `findmnt`; a plan that cannot be read, or names a unit, a file of
the tree or a folder out of its form, refuses the update. So does a plan that differs from the one the running
release's own Python makes for the same release from the same inputs in anything but what an update applies, the
units' texts and the tree's and the restarts' lists (`updater.differs`): its files, folders, accounts, groups,
packages, repositories (each vendored key by its SHA-256, which the role checks before it writes the key) or the
units it starts, the `.pth`, the signers file, a unit's or a tree file's path or mode, or a unit it drops. Those are
the role's alone, so the refusal names them and the release that runs on, before the mark and with nothing changed
(no road past the hand-over installs a whole release yet: review 560's M1, L18c's and L22's), and an update
never leaves a controller half on a release; a release this update fetched is removed. The running release must be
root's alone too, as root runs it for its plan, and walked so before its Python runs: each release's Python lies in
the release or in the Pythons' folder, each folder down to it root's alone. A version that is no release tag, the
running one's included, is refused, as no order places it. The link `names.CURRENT` is switched by one rename, and the
plan applied, once every folder written into and every file read is root's alone, each file root's and written beside
the old one by one rename where it differs: the tree's files from the release's `lib/`, the `claude_vm.pth` in its
environment, its signers file where the release is newer than the one before (a step back to a kept release trusts no
key the newer one retired), then every unit, with a daemon-reload where
systemd holds an older text of one. Then each unit that runs from the release, and OpenSSH's agent, whose process
started before its unit was written is restarted by one `try-restart`, the agent first, by the role's own rule (below):
one that was stopped stays so, and none is stopped, which would empty the key holder's descriptor store. A request
waits, or is refused, while an instance of `names.JOB_UNIT` is in any state but inactive or failed, asked again before
the switch with the job socket (`names.JOB_SOCKET_UNIT`) stopped for that last listing alone: where a job still runs
then, the socket is started again and the jobs waited for with it open, a start meanwhile admitted, then stopped and
listed again, all within `WAIT`, which an update that never drains ends at, refused with the socket started and nothing
marked. A request without `wait` (the service's carry it; the scenario's does not) waits so for the service's own
status read alone, `READ_WAIT` at most, at both looks, and says so first in its answer in one sentence, the seconds
added up, as `first` does (card L88a, `updater._waits`, `updater._waited`); any other job refuses it at once.
`patch`'s second look waits the same way without saying so. Found idle, it stays stopped until the plan's
units are reloaded and restarted, and is started again however the
update ends, a failure too: a job started between that last listing and the reload would run the older release's code
and then, after its stop, the newer one's `ExecStopPost` (X21). A job that runs is untouched by the socket's stop; a
start meanwhile is refused as a busy controller (above), never for longer than the switch. A start that fails is said
after the update's own failure, never in its place, and after a switch that succeeded as the socket's alone, its mark
removed first. The socket is stopped after the mark, so a crash before its start leaves a mark, which health shows,
and every request the updater carries out under its lock starts the socket first, so the next one ends that. One
request runs at a time (a lock in the releases' folder). A version older than the one that runs is
taken only where it is the release kept: two are kept, the one that runs and the one before. Going back to it, where the
store has since moved to a format that release does not read, stops the service and both its sockets in one call, puts
back the store's copy at that format, which the store made before it migrated, switches, applies the plan, then starts
them again and restarts the rest. Each step leaves a release on a store it takes, its own or an older one, which it
migrates forward at its start: never a release on a store newer than it reads. The store and its copy must be the
service's account's, one link each, and its folder is that account's, so root does it by descriptors alone, never
through a link: refused while the store's journal stands, a write cut short that only the store's own release rolls
back; the folder and both files opened without following one, a copy an earlier crash left removed (a regular file of
that form alone), the new file made 0600, given the store's owner and mode, filled and synced, then one rename. With no
such copy it is refused, since writes made under the new format would be lost; where the stop, the put-back or the
switch fails, the units are started again, the release that ran on its store, the mark removed where it is this run's
and kept where a crash's, whose plan is not yet applied; where the plan fails they are started and the mark is kept, so
the next update finishes it. The prune that follows a switch keeps the release switched to, the
one before, and any release a unit file of the product's still names a folder of, so it never takes the folder a unit
runs from. An update marks itself in the releases' folder before it stops or switches anything and removes the mark once
started; `report` says whether a mark stands. A crash at any step leaves a release on a store it takes, but a service
runs again to ask only once something starts the units: where the updater alone dies between its stop and its start,
nothing of the updater's own does, only a reboot, which starts the sockets, or what L17's units add. The next `update`,
of the release a crash left running or of the one it was going to, finishes the mark, never "nothing to do", and
sweeps a copy a crash left either way (`tests/unit/test_control_updater.py`, the `controller` scenario's two updates).
`keyfiles` takes the service's lines for
the bridge's and the jump's key files, both and no other path, in one line of a mebibyte at most where the other four
take 4096 bytes. Every line is held to its one form by `check` of `lib/claude_vm/control/service/keyfiles.py`, read by
its path from the folder above the updater's as `names.py` is, and for this request alone, so a check that cannot be
read stops no update. The check imports `claude_vm`, `claude_vm.control` and their `names.py` by `sys.path`, from the
tree four folders above its own real path, so the installed tree is `claude_vm/control/` with `names.py`, `updater/`,
`service/` and both `__init__.py` files: root reads it only once each folder from that tree's top down to the check's,
and the check and the three files it imports, are root's alone, writable by no other, and then reads their source
alone, as it reads `names.py`: no bytecode is read or written (`sys.pycache_prefix` at a path that cannot exist). One
line out of form refuses the whole, nothing written. Each file whose text, owner, group or mode differs is then made
beside it, the jump's first, in a folder root's alone, root's, the group of the account that logs in with it (the
bridge's, the jump's) and 0640, set before one rename and never a temporary file's 0600; a file already so is left. A
write that fails between the two leaves the bridge's file old, never the jump's, whose line has no second gate (admission
refuses a revoked device's attach), and the answer names the files written. One write of the key files runs at a time, by a lock in their folder, never the
releases': a second request at once is refused, never run twice, and an update under way holds no revoke's rewrite
back. Each lock is a file of its folder that only root may open (0600, root's), never the folder itself, which any
account that may read it could lock (`tests/unit/test_control_updater.py`).

A rewrite ends no session of `sshd`'s (experiment X10's A2), and a session's `permitopen` is the line its login read, so
one left open after its key's line loses an address could still open a forward there, whichever machine it forwards to
now. So, under the same lock, the updater reads the jump's file it replaces, and once the new one is written (or renamed
into place before a later step failed), `lost` of the check's module names the keys whose line forwards to an address
the new line does not, or which have no line now: a revoke, an editor's machines narrowed, an address changed, and a
machine whose address the fleet could not give at that rewrite, which then ends every forward of each editor that holds
it. A key's first line of the jump's shape is read whole, in its one form or not, as `sshd` reads it; a key with no
fingerprint (not base64) is passed over. It then ends every session of the jump's logged in with such a key, by its own
pid: a session is a process all of whose uids are the jump's account's, whose parent is root's alone, both running the
same OpenSSH server program of a fixed list (`sshd`, or `sshd-session` from 9.8); its key is the fingerprint of the
newest `Accepted publickey for aw-jump` line, whole, that journald holds of this boot from that parent, root's
(`_UID=0`), and logged since the parent started (its start in `/proc`, less the time the host was suspended), which
`sshd` logs before it starts the session's process. A parent with no such line (journald dropped or has not yet written
it, or cannot be read) leaves its session unread: counted, never ended. The session's process is held by a pidfd,
checked again, and sent `SIGTERM`, never a process found by its name alone; an end that fails is tried again at each
look, then counted. It looks a second apart, twice, and then again while a login of such a key has no process of its own
yet (a root `sshd` under the listener that is no process's parent: its PAM session step still runs), ten looks at most,
within the service's wait. The editor's other forwards end with it; its client may open again those to the machines it
still holds, which the new line allows, and one that does not reconnect leaves them closed. The answer gives the
sessions ended by each key's fingerprint, how many sessions' keys could not be read and how many ends failed, in a
refusal too; the service audits each as a row of the device that holds that fingerprint, revoked or not (`jump.ended`),
the unread and the failed as one row each (`jump.unread`, `jump.missed`), never a key or an address
(`tests/unit/test_control_updater.py`, `tests/unit/test_control_keyfiles.py`, the `controller` scenario's jump case).

The controller's upkeep is `lib/claude_vm/control/upkeep.py`, the text of each file the controller's role writes for it,
and the updater's `patch`. **The interpreter** is patched by a weekly timer (`names.PATCH_TIMER`, randomised by six
hours, caught up after a boot) whose one-shot unit runs the updater with `patch`: once no job runs it takes the
releases' lock and runs the running release's own `uv python upgrade 3.14`, so the environment, made against `3.14`'s
minor link, follows the patch with no rebuild. A patch newer than that `uv` knows comes in uv's own downloads file,
published as `python-downloads.json` at a tag `python-<date>` of the release's repository, signed and checked as a
release is (a fresh clone, `git verify-tag` against `names.SIGNERS`, the tag's own name); the newest such tag is taken,
each of its builds must name a SHA-256 of 64 hex digits and an HTTPS address, since uv installs a build with none
unchecked, and the file is handed to that `uv` with `--python-downloads-json-url` in a second upgrade, run after the
plain one. The file replaces uv's own list, and uv never moves down, so an old tag stops no patch the release's `uv`
knows. The maintainer publishes such a tag on an orphan commit that holds the file alone, never on a commit of `main`
(the file map would refuse the file there, and each controller's clone would fetch the whole tree), and the file names a
build for every architecture a controller runs, since a controller whose build it lacks takes nothing from it. uv runs
with `UV_PYTHON_INSTALL_BIN=0`, in the updater's environment too, so no link is written in root's home. A running
service keeps its patch until it is restarted (the children it starts already run the new one), and needrestart does not
see a patch: `report`'s `restart` names the product's active units whose main process, read from `/proc/<pid>/exe`, runs
a patch under `names.PYTHONS` the minor link no longer points to, and those that `needrestart -b` lists
(`NEEDRESTART-SVC`) as running a library an update replaced. A job's instance is never named there: a job runs its patch
and its libraries until it ends, and its next start takes the new ones. **The system** patches itself by
unattended-upgrades as Ubuntu ships it, from the security origins, with the periodic runs on and no automatic reboot
(`names.UNATTENDED`), but on a machine of the person's own, whose upgrades stay the person's (`install.MACHINE_WIDE`); needrestart's one line (`names.NEEDRESTART_OVERRIDE`, in `names.NEEDRESTART`) leaves every unit of
the product to the product, a job's instance among them, since its restart would end the job or seal the store. **The
firewall** is one nftables table of the product's own (`names.TABLE`), in one file (`names.FIREWALL`) that declares,
deletes and defines it in one transaction, so a second load replaces it; its unit (`names.FIREWALL_UNIT`), before the
network, checks the file with `nft -c` before each load and on stop deletes that table alone. Nothing loads it through
`nftables.service`, whose start and stop flush every table, Tailscale's chains too, which `tailscaled` does not put
back. Input is dropped but for loopback; established and related traffic, which lets in ICMP's errors (unreachable, too
big, time exceeded, parameter problem) for every flow the controller has; SSH and echo of both families on `tailscale0`
and on the one interface the owner may name; IPv6's neighbour solicitations and advertisements on every interface, which
conntrack does not track; and router advertisements, multicast listener queries and WireGuard's port on every interface
but the agents' bridge. No other ICMP type is taken, so nothing answers on the bridge (no echo, no timestamp, no
listener report) and no agent there gives the controller a route. Tailscale's own chains never touch the table, nor its
restart, and Serve needs no rule, its traffic taken in `tailscaled`'s netstack before any kernel hook. `report` says
whether the table is loaded, by nft's word, and `"none"` where no firewall is installed by design (no `names.FIREWALL`,
on a machine not the product's own, control `--on`'s), so that a missing table is never taken for one; the health record carries that,
the units to restart and whether an update was cut short from the updater's report, asked on its socket (`tests/unit/test_control_upkeep.py`,
`test_control_updater.py`).

The controller's install is `lib/claude_vm/control/install.py`, plain data the controller's role, `roles/controller/`,
applies through its one lookup: nothing of it is written in the role. It first reads the file system `/run` is on
(`findmnt`), and the plan refuses, naming it, where that is no tmpfs, since a job's runtime directory is there. The
packages (the TPM's three libraries,
`nftables`, `needrestart`, `polkitd`, `openssh-server`, Tailscale and `gh` from their apt repositories, each with a
vendored key the base's roles hold too); the five accounts and their groups as `names.py` gives them, each home `/`, the
bridge's shell `/bin/sh`, which runs its forced command; every folder root's alone, but the jobs' folder,
`aw-service:aw-job` 2700 as the starter asks; the tree the updater reads its check and `names.py` from, under
`names.TREE`, root's alone, copied from the release, with the bridge's forced program, which a wrapper runs under
`python3 -I -S`; a `claude_vm.pth` in the release's environment, which holds no package of its own (`package = false`);
the signers file; `sshd`'s drop-in, with no `AuthorizedKeysCommand`, the bridge's and the jump's key files and blocks,
checked by `sshd -t` and then asserted per account by `sshd -T -C user=...`, as `sshd` will apply it; the upkeep's
files; the ARP setting on the agents' bridge; the polkit rule that lets the service stop a job's unit alone; and every
unit of `names.UNITS`, each socket named for the program that takes it by `LISTEN_FDNAMES`. Each apply reads the
machine, never what its run wrote, so a run that stops part way is finished by the next (review 523). The firewall's
reload runs every time, loading its file into the table in one transaction, as a start does nothing to the active
oneshot, and is reported changed where the loaded table changed; `sshd`'s runs every time too, reported changed where
`sshd` last started or reloaded before its drop-in's write, as it shows no configuration it holds. Systemd's units are
reloaded where it holds an older text of one (`NeedDaemonReload=yes`), and the ARP setting is applied where the bridge
holds another. A service whose process started before its unit's write is restarted where it runs, never stopped:
OpenSSH's agent first, then the service and the key holder, which run from the release, so the key holder's descriptor
store is kept. The key holder is `PartOf=` the agent, so any restart of the agent, the role's, a crash's or one by
hand, restarts it after and it loads the key again, and a stop of the agent stops it too. The agent's unit counts as
started only once its socket exists, since the key holder loads into it at its own start. A changed socket unit, and a `ListenAddress` `controller_listen` adds, apply at the next boot: the role
restarts no socket, which would drop the connections the service holds, and Ubuntu's `sshd-socket-generator` carries
`ListenAddress` to `ssh.socket` only at a daemon-reload and a restart of the socket; the kick resets the service and its
sockets before it starts them (X31); a job's unit takes `PrivatePIDs=yes` on systemd 257 and later. The role's variables
are no fleet setting: `lib/claude_vm/fleet/passthrough.py` leaves the add-on's roles out of its table (`ADD_ON`), and
its page is generated beside the base's. The role writes every input of the plan but the release, systemd's version
and the file system `/run` lies on, which the role reads at install and the updater at each update, into
`names.INPUTS`, from which the updater applies four parts of the plan after each switch (above): its units, the tree,
the `.pth` and the signers file. The rest of the plan, its files, folders, accounts, groups, packages, repositories
and the units it starts, is the role's alone, run by `control`, and the updater refuses a release that changes it, the
form of an applied part, or drops a unit, before its mark. What the role's apt tasks write is the plan's too: the
package that manages a repository, each repository's component and architecture, and its key's SHA-256
(`tests/unit/test_control_install.py`, `tests/unit/test_control_updater.py`, the `controller` scenario).

The key holder is `lib/claude_vm/control/keys/service.py`, one process behind the key holder's socket, framed as the API
is (one JSON-RPC 2.0 request a line, at most 262,144 bytes), with an error table of its own that never says the input
back. A verb is admitted by the peer's account, read when the connection is accepted: the service may unlock, put a
secret, put an input, drop a job's inputs (`input.drop`), say a device's put approved (`secret.approved`), ask the state, lock, give the devices, revoke
one, and open a grant for one job (its ID, its kind, its target and its unit) or end one, and say a computer's
re-key approved (`rekey.approved`, card L74); the bridge may unlock, put a secret, put an input and, a computer's once
approved, re-key; root may add and remove a
slot, re-key, ask the state, unlock, put a secret, and make the keys the hand-over makes (`keys.make`, card L18c: the fleet key, the probe key and the hop's key, each made in the key holder where the store keeps none, never again,
its public line alone answered and the fleet key loaded in the agent); and none of the service's or the bridge's verbs answers with a
value. The bridge's first line on the
socket is its attach, as on the API but by the device's name alone (the bridge's account can read the key file, so its
fingerprint would add nothing), never answered: the device it states must be one the service gave the key holder
(`devices.set`, at the service's start, and `device.revoke`, from a hook admission's revoke calls before the key file is
rewritten, the rewrite made whether or not the hook raises), known and not revoked, or the connection is closed, and
nothing is read before it; the device's kind narrows the three verbs (a computer all three, an agent an input alone, an
editor none), and a revoke, or a device left out, closes its connections; a bridge's put (card L21j) is taken only once
the service has said a passkey approved that entry for that device, once, within `APPROVED_LIFE` (two minutes), and is
otherwise refused `secret.unapproved` (a refused write's line of the release log, as any), the approval spent only
once its name and value are checked, the log opened and the store held, so a value of the wrong kind or a log that
cannot be written spends nothing; a put or an unlock checks its peer again once
it holds the store, and an unlock once more after its passphrase opens the identity and before the identity is held, so
nothing lands after a revoke. What a person types on a device, the bridge relays to the key holder, never through the
service; a value posted to the service's own page reaches it through the service's `secret.put` and `input.put`. Either
road is a device's, and a device's put or removal (each one that is neither a grant's nor root's) names a secret of the
vault's closed list for the whole fleet, or is refused `secret.device` with nothing written: the key holder's own
entries (the fleet key, the probe key, the hop's key, each host's audit token, the GitHub sign-in's and the App's) and a host's own
token are written only by its own roads, root's (card L18c: `keys.make`, which makes the fleet key, the probe key and the hop's key,
and the hand-over's puts, the only writer of a host's token) and a job's grant (the GitHub sign-in's renewal, the App's
make), so no enrolled device replaces the fleet key. Each write of no grant's (a device's put or removal, root's put or
`keys.make`), admitted or refused, is a line of the release log with the role, the device the bridge attached (none for
the service's, whose audit row names the page's device, and root's), the name, the version and the refusal, never the
value: the name where the store keeps it, a host's row alone (`token@`) where the host is not of the host's pattern,
else none, so that a value typed as a name is logged only where it is of a host's form after a host's row. The log is
opened and checked before the store is touched, for these writes and a grant's put alike, and a line is noted for each
entry as it is put (`keys.make`'s two keys each), so a write that cannot be logged is refused with nothing written, and
one refused after an entry landed (`keys.make` whose agent takes no key) still names it. An agent's refused write is
a line once a minute for its device and method at most (`api.SAID_EVERY`, `api.KEPT_MOST` kept), as the service audits
it, so a loop of refusals cannot fill the log (review 587's L4); a person's device's is a line each time. A job's
account may only redeem a grant, and only from the unit `grant.open` named, an instance of the job's template as the
system manager names a socket's per-connection instance (which instance runs which job is the service's to say): the
peer's control group, found by its pid as the connection is accepted in the `cgroup.procs` of each unit under the jobs
slice, never in `/proc/<pid>/cgroup`, which the key holder's `ProtectProc=invisible` hides from it (experiment X13), is
compared whole with that unit's path under the jobs slice as the system manager makes it, so another job's unit, or a
user manager's unit of the same name, is refused.
A grant is redeemed once, on the job's own connection, never a socket the service opens and passes on, since a socket's
peer is the account that connected; the service ends one never redeemed. On that connection the job gets the names its
kind and target allow (the status read job's kind: the audit token of any host, the probe key and the hop's key, a table of
data in the module), takes an input once, and, where its kind allows, puts a secret, has a JWT signed or takes the store's
ciphertext, or reads a fleet's setting the store keeps (`setting.get`, `claude_code_settings` for a deploy: card
L59c), or reads the fleet key's public line (`key.public`, `Allowed.public`: a deploy's and an image build's, which
make VMs, and the status read's, which counts it as its controller's own, below; a line of the release log by the key's
name and version; card L81, live check F8), or files a VM's host
key or takes one out (`host.file` and `host.unfile`, below), or reads the one filed
under its target or one of the machines its grant was opened with (`host.key`, below). The grant ends with the
connection, and what is left on the input shelf for its job (held in memory, each input with a life of ten minutes) is
dropped. Every release, every refusal on a grant (an unknown verb too, logged without its name), each grant's open,
redeem and close and each write of no grant's is a line of the release log, an append-only file of JSON lines in the key
holder's state directory, a regular file at 0600 opened without following a link (any other is refused, and nothing is
released), with the time, a digest of the grant (never its ID, which is a capability until redeemed), the job, the kind,
the name, the version and the verb, never a value. Wrong unlocks are counted per slot in a file, each doubling the wait
from one second to fifteen minutes, so a restart keeps the wait; unlocks run one at a time, an unlock asked during the
wait is refused without being tried, and a count of no form is the longest wait. age refuses at once, before it tries
the passphrase, a slot whose scrypt work factor is more than four past what it measures the computer opens at that
moment, from a scrypt of about a millisecond that load stretches, so a loaded controller once refused the right
passphrase as wrong and counted it (review 686's L-2): such a refusal is tried again (`fleet/sealed.py`'s
`by_passphrase`, shared with the export's), and where every try was refused so it is `unlock.busy`, said as busy and
counted as no attempt; at the key holder's start a machine slot refused so leaves the store sealed, as one that does not
open. The store is
`lib/claude_vm/control/keys/store.py`: one JSON document, each secret its own age ciphertext of its name, version and
value, sealed to the store's own recipient (the public half of a key of its own, never the vault's), kept in clear so a
put works while sealed: the one module that keeps a public half, on the owner's answer of 2026-12-07
(`tests/unit/test_aw_fleet_sealed.py`'s scan names it and counts its uses). The recipient is never printed, logged or
sent in an answer, an export (`store.export`, the grant's `export`) sending the document without it, without the
machine slot, which is this VM's TPM's alone, and without GitHub's login with its refresh state (`UNEXPORTED`), which
a controller made again asks afresh. A writer of the file, the key holder's account or root,
which the key holder already trusts, could while it is sealed replace a value, put an older value or slot back (a
rollback is a replace), or change the recipient so that the puts after are sealed to a key of its own; it reads no value
put before, and the next unlock finds a changed recipient and says so as the store tampered with, never as a wrong
passphrase, and counts nothing. A put that would take the document past 1 MiB is refused. A ciphertext moved to another
name or version is never released; the identity is wrapped by each slot's secret in the same document, so a re-key,
which seals every secret again and keeps the passphrase's slot alone, is one atomic write (root's refused while the
machine slot exists, below). Its names are the vault's
closed list and the add-on's own, the audit token, the probe key and the hop's key; age, the names' checks and the atomic write are the
base's ([§16.9](9-fleet.md)) (`tests/unit/test_control_keys.py`).

**The authorization checked whole** (`tests/unit/test_control_grants.py`; the skill that says when and how to run it,
`.claude/skills/verify-control-grants/SKILL.md`). One spec written by hand says which seats may ask for each method of
the service's API (root, a job, a device the bridge attached by its kind, the page), and, for each kind of job, the
names its grant may get, put, sign with and read as settings, the rest of what it may do, and how its hosts are given:
every host, its plan's `reached`, its target, or none. The test holds the real code to it over a bounded domain (three
hosts, the controller's own name among them, the listed machines' place, two devices), every case run through the
service's own `Jobs.launch` and the starter's grant, the key holder's `_granted` and the job's `opening.Fleet.opened`,
none of it a model: `admission.table` admits each method to exactly the spec's seats; the hosts a job opens are the
hosts its grant names; the key holder releases a name only where its kind lists it, and a host's own entry and
status's facts only for those hosts; and `opening.hosted_plans` names exactly the kinds `GRANTS` marks hosted, each
with the service's own plan. It caught L43's finding 27 (a retire's key job refused its machine's host) when that fix
was reverted.

The machine slot, `lib/claude_vm/control/keys/slots.py`, lets the key holder open the store at its start with no person:
a slot whose secret, 32 random bytes, systemd hands the key holder's unit as a credential. Root makes it while the store
is unsealed: `systemd-creds encrypt` seals the secret to the host's key file and, wherever the kernel's TPM device
(`/dev/tpmrm0`) is there and `has-tpm2` says `+driver` and `+libraries`, to the TPM too (`--with-key=host+tpm2
--tpm2-pcrs=`: no PCR bound, where systemd 255 would bind PCR 7 by default). It is never `auto` and never judged by
`has-tpm2`'s exit status: on a VM without UEFI firmware, as the control VM is, `has-tpm2` says `partial` and exits 1
with a working TPM, and `auto` then seals to the host's key alone without a word (experiment X33). A TPM whose libraries
are missing is refused, never sealed past; with no TPM the slot rests on the host's key file alone. The key is read back
from the credential's header (its first 16 bytes name the key's type), and a credential on another key than the one
named is refused, one on the TPM alone above all: the slot is never sealed to the TPM without the host's key file
(`/var/lib/systemd/credential.secret`, on the control VM's disk), so the TPM's state alone opens nothing. That is what
keeps the slot out of a backup: Proxmox takes no `backup=0` on `tpmstate0` (PVE 9.2, experiment X19's case 6), so every
`vzdump` of the control VM holds its TPM's state (a SeaBIOS VM, it has no `efidisk0`), and its disk, `backup=0`, is
left out. Then the
slot goes into the store, the key is recorded in a root's file the health record reads
(`none` where no slot is made) and, last, a drop-in of the key holder's unit names the credential in
`ImportCredential=`, which finds it by name in systemd's credential store, so the drop-in exists only while the slot and
the credential do; a removal takes the drop-in out first and the credential last. Where the slot rests on the TPM the
drop-in also has `DeviceAllow=/dev/tpmrm0 rw`: systemd decrypts a credential in the unit's cgroup, under its device
policy, which `PrivateDevices=yes` closes, so without it every start of the key holder after the slot is sealed fails
(`/dev/tpmrm0: Operation not permitted`, status 243/CREDENTIALS: X19's fourth bug, on systemd 255), an update's restart
and a reboot alike. The device policy is all it opens: the unit keeps `PrivateDevices=yes` and its whole sandbox, whose
private `/dev` holds no TPM, so the key holder itself cannot open it (read on systemd 255 with a device the policy
closes, 2026-12-21: refused at the credential's read with 243 alone, read with `DeviceAllow=`, and absent from the
unit's `/dev`). The floor is the control VM's image, Ubuntu 24.04 with systemd 255: `ImportCredential=` is
systemd 254's, and on 250 to 253 a slot would be made that its key holder never reads, which nothing refuses, since no
release on the product's path runs one. A make that fails takes out what it
wrote, the slot included, and tells systemd again once the drop-in is out; one where a slot is there is refused. A
credential that no longer decrypts (the VM's TPM state or the host's key lost) was passed over by `ImportCredential=`
in a user's manager on systemd 259, the key holder starting sealed, for the passphrase; under systemd 255's system
manager it fails the unit's start (status 243/CREDENTIALS, read on a lane, 2026-12-21), as `LoadCredentialEncrypted=`
would, until systemd's start limit, which the page's fleet screen says with the guide's way out: the attention list's
`keys.limited`, read from the key holder's socket, whose `Result` is then `service-start-limit-hit` while the service's
stays at its last failure's (`exit-code`), read on systemd 255 (review 658's H1). The key holder refuses root's re-key while the machine slot exists
(`slot.machine`), since root's re-key keeps the passphrase's slot alone: root takes the slot out, re-keys and makes it
again. A computer's re-key, at a person's approval (§16.11's rule 5), keeps the machine slot, wrapped again by the
credential systemd hands the key holder, and is refused `slot.machine` where none is handed that opens it.
At its start the key holder opens the store by the machine slot where the credential is in its credentials folder, and
otherwise by the identity systemd hands back from the unit's descriptor store: under "ask me after every restart" (no
machine slot) the key holder, once unsealed, keeps its identity there, a sealed memory file sent on the unit's notify
socket, and takes it out at a lock or once a machine slot exists, so a restart of its own needs no person, and a unit
that failed, whose store systemd empties, does. A lock that cannot take it out is answered with an error (`store.kept`),
the store sealed but its identity still systemd's for the next start. Under the machine slot a lock lasts until the key
holder's next start, which opens the store again by the slot (`tests/unit/test_control_slots.py`).

The fleet key lives in OpenSSH's own agent, run under the key holder's account behind a socket no other account reaches,
and a job reaches it only as signatures, through the relay, `lib/claude_vm/control/keys/relay.py`: the key holder's
second listener, on the agent socket the job's unit names as its `SSH_AUTH_SOCK`. The relay holds no key and does no
cryptography. It reads a length, capped at 256 KiB, and a type; forwards request identities, sign request and two
extensions, the session bind `ssh` sends and `query`, to the agent, on a connection of its own for each caller; and
answers anything else, an add, a remove or a lock above all, with failure. It forwards nothing while the store is
sealed, whatever the agent still holds, and nothing but to a peer of the job's account from its own unit under the jobs
slice, found as a redeem finds it, while that unit holds a redeemed grant of a kind that may sign (`Allowed.agent`; the
status read job's may not, its probe key being its own agent's). Where the kernel gives the peer's pidfd
(`SO_PEERPIDFD`, Linux 6.5), a peer whose process ended before its unit was read is no unit's, so a pid reused in
between names none. Each signature and extension is a line of the release log with the unit, the grant, the key's
fingerprint and, for a signature, the fingerprint of the host key its hostbound request names, written before the
agent's answer is sent on: a log that cannot be written sends nothing on and is a fault. A refused connection is one
line, its refused messages counted in it. Each connection's handler is held by the relay until it ends
(`Relay.handling`): asyncio keeps a task only weakly, and once a caller has sent its end, a handler waiting on the
agent's answer is reached from nothing but itself, so a garbage collection would end it mid-request, sending nothing
and saying no fault (`tests/unit/test_control_relay.py`). The service's API and the key holder's first listener hold
theirs the same way (`Api.handling`, `Holder.handling`; `tests/unit/test_control_api.py`,
`tests/unit/test_control_keys.py`), and uvicorn holds each of the page's requests in its own server state. The key,
the store's `fleet_ssh_key`, goes to the agent on `ssh-add -q -`'s
standard input, in a session of its own with no terminal: at an unlock, at a start that opens the store, at a put of the
key while unsealed, and at the service's `agent.load`; an agent that holds another key is emptied first. It is held to
one `-h` for each host filed in the key holder's own known-hosts file, `known_hosts` in its state directory, which no
job's account can write, read without blocking or following a link and only as a regular file of the key holder's or
root's (a wildcard loads nothing, and a second add replaces the first's hosts), and is not loaded while no host is
filed. A host is filed there by the key holder's `host.file`, never a job's write: on
the grant of a kind that files (`Allowed.file`: a build, a deploy and an adopted machine's proof), a machine's host key
under its identity (a VM's, `checks.HOST_KEY_ALIAS_RE`, or a listed machine's, `runner.LISTED_IDENTITY`: card L20f) at
the file's end (`relay.file`), once, the same key again no change, another key for
that identity refused `host.differs` and that key under another identity `host.elsewhere`, nothing written, so one
key is one VM's and no key is ever replaced; a name of any other form, a Proxmox host's above all, is refused, which
keeps a host's name out of the file. That name is not what keeps the fleet key off a Proxmox host: OpenSSH's agent
matches a destination by its host key alone (`ssh-add -h` turns each name into the keys filed under it), so the
agent would sign wherever a filed key answers, whatever name it was filed under. The fleet key is kept off a Proxmox
host because no host's account takes it: the host's forward-only line names the hop's key alone, never the fleet
key, a rule for every card that writes it (L18, L46c, L46d). Every filing that is not refused, the key filed now or
before, gives the agent the fleet key again before the answer, so a filing whose load failed loads on its next try,
and is a line of the release log naming the host and the key's fingerprint. `host.unfile`, on the grant of a kind
that may (`Allowed.unfile`: a build, a destroy, and a proof for its own listed machine alone), or of one that filed
that identity itself in this job (`Grant.filed`, recorded by `host.file` once the line is written: a deploy's first
use, above), takes an identity out (`relay.unfile`, the file written whole in its place at 0600) and gives the agent
the key again for the hosts left, a line of the release log
too; OpenSSH's agent takes at most 1,024 hosts for a key, so a VM gone is taken out. `host.released`, the service's
alone and on no grant, takes a listed machine's identity out the same way once a client released it (card L44, above),
sealed or not, a line of the release log naming the service's role; with no agent, nothing is filed and it says so. A VM whose host key changes
under the same identity is refused `host.differs` here: the card that reaches it (L46d) files the new key after a
person's yes, as `hostkeys.replace` does at a computer. `host.key`, on the grant of a kind that signs (`Allowed.agent`)
and for the identity its grant names alone, or one its grant was opened with where its kind is handed machines
(`Allowed.handed`, the renewal's: the open's `hosts`, comma-separated identities, 1,024 at most, refused `arguments` to
another kind), gives the key filed under it (`relay.kept`), a line of the release log, and none filed is `host.unfiled`:
a job's ssh checks its machine's key against that key, under the identity, and never takes one at first use (card L46c).
A lock empties the agent with `ssh-add -D` (SIGUSR1 kills OpenSSH 9.6's agent), and so does every start that comes up
sealed, since the agent outlives a key holder that failed; a lock that cannot empty it still seals the store and answers
`agent.kept`, and an unlock whose agent did not take the key answers `unlock.unloaded`
(`tests/unit/test_control_relay.py`).
