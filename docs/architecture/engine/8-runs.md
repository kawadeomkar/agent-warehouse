# 16.8 `runs/` — a run's record and text log, the locks, a detached run

`lib/claude_vm/runs/` is where a run goes: its one record and its text log, the kernel's file locks the run holds, the
run's end on a signal, a run detached as the same program in a session of its own, and the run as a person reads it,
from the stages its verb declares and the events it emits, drawn as the repository's tasks' runs are. It imports
`schema/`, the printer of a command among it for the line that cancels a run, and `fleet/`, and nothing of `cli/`,
`engine/` or `control/`, and no pydantic.

**A job: `job.py`.** Every run is a job, at a terminal or detached. `create(jobs_dir, verb, command, host, machines,
starter, attached)` makes `jobs/<id>/` in the state folder (`paths.jobs_dir`), with any folder above it that is
missing, at mode 0700, the jobs folder through `fleet/files.py` (16.9), refused where a link stands in its place, the ID
sixteen hex digits as the MCP server's jobs have. Before anything else is written it opens the
job's `lock` (0600) and takes `flock(LOCK_EX)` on it; then it writes `job.json` (0600). The descriptor stays open for
the life of the process that made the job, and, as Python opens every descriptor, no child inherits it: the kernel lets
the lock go when that process ends, however it ends, so nothing is ever left to clear. Every value is checked before
anything is made, and the module is the standard library alone, with `store`, `text`, `secret`, the patterns and the
fleet's folders (`fleet/files.py`).

| Field of `job.json` | Holds |
|---|---|
| `id`, `verb`, `command` | The job's ID, the verb, and the command as typed, with no secret |
| `inputs` | The run's resolved inputs, a typed `--set` value among them; a deploy's `names`, the VMs it was given, as given |
| `starter` | What started it: `{"kind": "terminal"}`, `{"kind": "detach"}`, or `{"kind": "mcp", "server": <id>}`, that server's own ID |
| `host`, `machines` | The host the run is on, and the machines it names, by identity |
| `making` | The machines it is making that have no identity yet, each by its stand-in key with the name a person chose, until its join |
| `names` | The name of each machine, by its identity, `{identity: name}`: given with `machines` at `create`, or joined from `making`, which the join keeps there |
| `locks` | The names of the locks it holds |
| `attached` | Whether it runs at a terminal |
| `pid`, `started` | Its process and when it started: information for a person and for a machine's `job` line, never read to decide a state |
| `stop` | A stop asked for, `{"by", "at"}` |
| `directory`, `log` | The run's short-lived directory, and its plain-text log |
| `unlogged` | Why a run given a `LOG_DIR` keeps no log: whatever kept the run from holding that folder or opening its log there (a link, another home's, a folder moved or replaced while it was held, an error of the file system such as a folder it may not enter), written only then |
| `waiting` | What it waits for, such as a page in the browser, or nothing |
| `cloning` | Each clone a deploy sends, by the VM's name, `{"vmid", "node", "source", "upid", "at"}`: the new VMID, its node and the source's VMID written before the clone is sent, its UPID once its call answers (`""` before), and when it was first written; taken out where Proxmox refused the clone, so that nothing was made, or once the run saw its end; what finds the clone of a run that no longer runs (16.4) |
| `sent` | The name of each clone a deploy sent, whatever its end, once: written as the run sees its end or settles its lost answer (`uncloned(..., sent=True)`), or as a later clone of the same name replaces its entry unseen ended, never where Proxmox refused it; what a controller's job counts a name on the agents' cap by (16.11) |
| `next` | NEXT STEPS, records `{machine, matter, line}`, a line removed once nothing is left |
| `machine_outcomes` | Each machine's outcome, the stage it reached, and why |
| `outcome`, `exit`, `ended`, `why` | At the end: `succeeded`, `failed`, `cancelled` or `declined` (the person's answer ended it, never a failure), the exit status, when, and why |

`update(**fields)` reads the record, merges the fields and replaces it whole with `store.replace` under the record's
short lock (`locks.short`, below), so the run and another process recording a stop lose neither change; `cloning(name, vmid=, node=,
source=, upid=)` writes one clone's entry the same way, by the run that made the job alone, keeping the time of its first write
for the same VMID, and refusing a value of no clone's form; `uncloned(name, vmid, sent=)` takes it out where it names
that VMID, keeping the name in `sent` where the clone was sent; each `heed(heeder)` given is called after either
write, its error the write's, raised as `Unheard` (a controller's job carries the clones into its own record at once,
16.11; a create whose clone's first write fails so takes the clone out of the run's record again and sends nothing). A name `FIELDS` lacks is refused, and so are `cloning`
and `sent` (`OWN_WRITER`), which only those two write,
and so are `id`, `pid` and `started` (`CREATED`), which only `create` writes: `cancel` signals the recorded pid only
while the job's lock is held, which holds only while nothing else writes it. Only `create` writes a record from
nothing. A change reads the record strictly: where it is gone (the job dropped) or is no record (it does not parse, is
not a mapping, is nested past what Python's parser takes, or is a directory), `Gone` is raised and nothing is written;
any other error of the read (a descriptor limit, a disk's error, NFS's `ESTALE`) is raised as itself, so that `Gone` is
said only of a record that is gone or damaged, never of a run whose record is whole. A reader is never refused: `read`
gives `{}` for a record it cannot read, and `listed` passes over it. The record has no schema of its own and no event
file beside it: `events.jsonl` is the add-on's.

**The states are derived, never stored.** `state(job)` reads `running` while the job's lock is held, which a
`LOCK_SH | LOCK_NB` attempt on the file finds (let go at once where it was taken), and `cancelling` while it is held and
a stop is recorded; the outcome where the record has one; and `lost` where it has none and the lock is free: a run
killed outright, or one that ended without saying how. **Only a lock file that is gone is free**: `lock_held(job)`, the
lock's own answer, which a stop waits on since `state` reads a written outcome whatever the lock, takes
`FileNotFoundError` and `NotADirectoryError` for a free lock and raises any other error of its probe as itself (a
descriptor limit, the file's or the folder's mode, a disk's error), and so does `state`: read as free, a living run read
`lost`, and another process could act on that. A refusal at the locks says that error in its sentence. Where the record
is gone (not written yet, or the job dropped) there is no state: `state` is `None`, no such job, as `find` says,
whatever the lock, so a job read through a handle taken before its drop is, from the record's unlink on, neither
`running` with an empty record nor `lost`, which a test holds with the drop made by another process. A record that is
there and cannot be read is read as `{}`. It asks the lock before it reads the record: a run writes its outcome before
it ends, so a lock found free means any outcome is already there, and a run that ends just after its record is read
reads `running`, never `lost`, which a test holds. A job the reading process made itself is read from what it holds,
never by a probe of its own lock: on Linux a probe would read the same, since a `flock` belongs to its open file
description there (experiment 40, NFSv3 and NFSv4.2 among its filesystems), but on macOS's NFS a second descriptor of a
lock file the process holds is granted the lock, and its close lets the run's go (experiment 40's macOS half, X40a); a
test counts the opens of the lock file while every question of the run's own job is asked, through any handle. No module of `runs/` keeps a pid to decide a state, reads a
process's start or reads the process table for one, which a scan in the test holds.

**Events.** `emit(kind, machine, text, **data)` hands one event, with its time, to each listener the run registered
with `listen` (the text log and the live view), in order and in the run's own process: each hears it whatever one
before it raised, and the first error is raised once the last has heard, so that a view whose terminal has gone never
keeps the run's end from its log. The kinds are `stage`, `step`,
`report`, `waiting`, `next`, `join` and `end`; another is refused, `child` among them, since a child the run started is
its registry's (`children.py`). Every string an event carries goes through
`text.plain_text`, and a `Secret` anywhere in one is refused before anything is written or heard. The job holds the
run's redaction list: every secret the run opens is added to it (`redact`, a `Secret` alone, each once; `redacted` is
the list), and every string of an event, its text, its data and their keys, is struck of each of them
(`secret.struck_all`), before and after it is made plain, so that neither the record nor a listener has one; layer 1's
child is struck of the same list ([§16.10](10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)). `tests/unit/test_aw_job.py` holds it. What an agent and
`logs` read is also kept in the record: a `waiting` (empty text: nothing), a `next` with its `matter` (an empty line
removes it), a machine's `end` with its outcome and the stage its last `stage` event named, and the run's `end` (no
machine) with its outcome and exit status, each kept once every listener has heard it, whatever one raised: a reader
that finds a wait in the record finds its line in the text log already, so an offset read after it is past the wait's
own line. The run remembers an event (a machine's end among them, which an end at once reads to end each machine left
unended) only once the record has kept it, so an end at once that cuts the record's write leaves the machine to that
end; and a machine whose end the record holds is given no second by it, so the record loses no machine's end
and never has one replaced. A machine that begins a stage after its end (a whole deploy's VM, from its provision to its
configure) has that end taken back, from the run and the record, so the next end is its own. A listener's error is raised over the record's own where both fail, the write's its
cause. Only the process that made a job emits its events, listens to them or drops
it.

**A machine not yet made.** A machine is named by its identity, which a VM the run is making has not until its clone
gives it its SMBIOS UUID. Until then the run names it by a stand-in key, `job.stand_in()`: `making:` and sixteen hex
digits, a form no identity (`agent-warehouse-<SMBIOS UUID>`) and no VM's name (which has no colon) takes, so it is never
taken for either. Its first event carries the name a person chose (`name=`), as an identity's first event does, and the
record keeps it in `making`, the stand-in with that name, so that a run killed before the clone, read by `logs` or an
agent, says what it was making, and `machines` keeps identities alone (`create` refuses a stand-in there). One `join`
event, its machine the identity and its text the stand-in, joins the two: the identity joins `machines`, the stand-in
leaves `making` and its name is kept under the identity in `names`, so that a view made after the join, `logs` or an
agent still says the VM by its name, and what the record keeps under the stand-in moves to the identity, in its place:
its outcome in `machine_outcomes`, its lines of `next` where they stood among the other machines', and the run's
`waiting` where it is the machine's, a section's wait among them. From then on the stand-in names nothing. Refused before anything is written or heard: a stand-in's first event with no name; an event that names a
stand-in joined already; a join with no identity, or a stand-in for one; a join of a key that is no stand-in, of a
stand-in joined already, or of one the run is not making; and a join to an identity the run has named before, given or
in an event, which would make two machines one.

**Reading and dropping.** `find(jobs_dir, job_id)` takes only what the pattern `job_id` holds, sixteen hex digits,
and `listed(jobs_dir)` gives every job newest first. Each passes over a folder whose `job.json` is not there yet, or is gone, and a job that vanishes
while it is read is never an error. `find` reads strictly, as `pathlib` did before Python 3.14: no record is one that is
not there (no such file, a folder that is no directory, a loop of links) or is no file, and any other error of its look,
a folder whose mode forbids it among them, is raised as itself, where 3.14's `Path.is_file()` takes every error for no
file and a refusal at the locks would say the holder was starting or ending; `listed` never refuses. A run refused at
its locks leaves no job, and its drop never fails the refusal it
comes before: `drop(job)` removes `job.json` first, under the record's short lock as every change is, so a writer that holds the
record (a `cancel` recording a stop) lands its change before it and one that comes after is refused, and readers pass
over the folder from then on; then it closes the lock; then it removes the folder, leaving what it cannot remove, since
a folder with no record is no job. Removed while the lock file is still open, the file would be renamed `.nfsXXXX` on
NFS and the folder would stay. `drop` returns `None` where no record of the job is left, and otherwise one line that
says where the record is left and why, for the refusal to say: a record left whole is a job that reads `lost` for good,
a run that never ran. Only a record already gone is no error of the unlink's, and whether one is left is read after the
folder's removal. `tests/unit/test_aw_job.py` holds it all, each state made by a run in a child process: a SIGKILL
reads `lost` with nothing written after it, a child that outlives its killed run holds no lock, and the record is
unlinked while the drop holds the record's short lock.

**The text log: `textlog.py`.** Each run writes one plain-text log, a listener of its job's events registered before the
live view: `<LOG_DIR>/<stamp>-<verb>[-<part>].log`, the stamp the run's start (`YYYYMMDD-HHMMSS`, as `tools/run-logged`
names its logs), the verb a row of the table whose run is a job, and the part one of the values of a pattern that is no
machine's (deploy's `--only`, login's `--only`) or `check`, so that no word a person typed as a name becomes a file's
(`name`). The folder is made where it is missing and kept at mode 0700; the file is made new at 0600, never through a
link, and a second run of a verb in the same second takes the next free name (`-2.log`). Its first line names the job
and its command; then each event is one line a line of its text (none for a NEXT STEPS line taken away, a `next` with
no text), with its time, its kind, its machine by its name (the
record's `names` and `making`, a first event's `name`, a join's: never a stand-in where a name is known; a join says the
identity it joins) and what it carries; and a line of the program's own for what the ladder keeps off the terminal (the
loop's own reports: `attached.py`'s `_unsaid`). Each line is written whole with one `os.write`, so it is on disk through
any end of the process, `os._exit` and a kill among them; the descriptor is no child's. A log that cannot be made or
written is said once on standard error, and the run goes on without it: the listener never raises. The record's `log`
names the file. Where it goes (`logs(home, run)`): `LOG_DIR` as the environment gives it (`RunWords`), a relative one
from the folder the run started in; `LOG_DIR` empty, no text log for a run at a terminal and the job's own folder for a
detached one, which nobody could follow otherwise; not set, a checkout's `.logs/` where the fleet's home is the
checkout's own, as the justfile has it, and the state folder's `logs/` for the installed program and for a home
`AGENT_WAREHOUSE_HOME` names, a test's among them. A `LOG_DIR` given that lies in another home's places is refused
(`paths.another_home`, by the file system's identity, a `..` after a link read as the kernel reads it: the installed
program's config, state or data folder, for a run whose home is not that program's, the deepest place that holds it
deciding), so that a checkout's run never writes in that program's `state/logs/` nor prunes its logs there: it is
refused as a link is, below, in one sentence that names this fleet's own logs folder, the record's `unlogged` keeps
that sentence, and the run goes on with no log. The folder is decided once, where it is used: `runs.run` holds it
(textlog's `_kept`) just before the prune, not when the run's words are read. It is made where it is missing, opened
as a folder itself (`O_DIRECTORY | O_NOFOLLOW`), and then its real path is read and held again to be no other home's
and to be the folder opened (`os.path.samestat`), so that a folder linked or swapped meanwhile, by a second process of
the same account among others, is refused too. From there the descriptor is the folder: the prune reads and removes
through it (`scandir` and `dir_fd`), never by a path; the log is opened through it, and the folder is then held again
to be at its real path, so that the record's `log` never names a file elsewhere; and the log is taken out through it
where its job is gone. So the folder held is the one folder the prune and the log both go to. Wherever the run gives up
on a `LOG_DIR` it was given, when it is held or when the log is opened, the record's `unlogged` says why, and the
descriptor is closed on every road. `runs.run` opens the log once the run's
locks are taken, after the prune, and closes it once the run has ended; a run whose ladder never began, and so left no
job, leaves no log either.

**The prune: `prune.py`.** When a run that writes a log starts, `prune(log_dir, jobs_dir, retention)` deletes what is
older than `LOG_RETENTION_DAYS` (14 where it is not set; a value that is no whole number prunes nothing and says so), as
`find -mtime +<days>` counts it, and three kinds of thing alone: a file at `LOG_DIR`'s top named as a log is
(`LOG_NAME`, `[0-9]*-*.log`), never a link, and only where `LOG_DIR` is itself a folder: `runs.run` holds it to
be one (textlog's `_kept`, never a link, never another home's) before the prune, and a `LOG_DIR` that is a link or
another home's has nothing in it pruned and the run no log, its jobs pruned still; a job's folder, named by a job's ID,
a directory and never a link, whose lock is free (`lock_held`), aged by its end, else its record's last change (a run
killed outright), else the folder's own (a folder a drop could not empty, which has no record), the age read first and
the lock only of a job old enough, so another run's `create`, whose lock is taken without waiting, never meets the
prune's; and the short-lived directory that job's run left (`rundir.py`'s, which nothing else removes once its run was
killed), only where the record names one of its form, `aw-run-<that job's ID>-…`, a directory, this account's. A job
whose lock is held is a run that lives and is never pruned, whatever its age; one whose lock cannot be read is said by
its ID and kept, never read as free. A log is read and removed through the descriptor of `LOG_DIR`'s folder (the
run's, or one the prune opens as a folder itself where it is given a path alone), the jobs folder is walked only where
it is a folder of its own, never a link, and a job's folder is held, before it goes, to be a folder of its own and an
entry of the jobs folder by its real path (`_inside`), and a run's directory to be of its job's name and this account's, so the vault's
key file, `client.yml` and the fleet's folder, which lie outside every one of them, are never reached, whatever a record
says. 2.x's MCP server pruned its own jobs at a fixed 14 days; this prune is the engine's.

**`just clean`: `prune.clean`.** With no part, `just clean` runs `tools/clean_state.py`, which removes what can be
made again of the fleet's state folder (the ruling V2-2): every ended job whose folder last changed a minute ago or
more (`FLOOR`), whatever its end, by the prune's own reading of a job (one whose lock is held is a run that lives and is
kept), and the status cache. It names each folder by `paths` (`jobs_dir`, `status_cache`), never by a pattern, and
walks or removes each only where it is a folder of its own, never a link, inside the state folder by its real path,
and nothing where the state folder itself is a link: what is a link is said and kept, and nothing is reached through
it. It does it all inside `locks.exclusive(state, "just clean")`, so a run that holds the fleet's lock refuses the
whole of it, nothing removed. A run that starts meanwhile keeps its job: `create` makes its folder before the run takes
any lock, so the folder has changed within the floor and is never asked for its lock (the prune's age guard, for a
clean that reads no age of days); a run that locks is then refused at the fleet's lock, and a `deploy --check`, which
takes none, is kept by its own job's lock once the floor is past. A locks folder that is a link refuses the whole of
it in one line, nothing removed. It never removes `locks/`, whose files stay the same files, the vault's key files (the checkout's
`.aw/vault-key` and the data folder's `vault-key`), `client.yml` or the fleet's folder, which cannot be made again;
the recipe's search for `__pycache__` folders never enters `.aw/`. A home that is not known yet has nothing removed.
`tests/unit/test_justfile.py::test_clean_removes_what_can_be_made_again_and_never_the_key_files_client_yml_or_the_fleet`
`test_a_run_started_while_clean_removes_the_jobs_is_refused` and
`test_clean_walks_no_link_below_the_state_folder_and_keeps_a_job_made_a_moment_ago` hold it.

**`logs`: `listing.py`.** The handler of `logs`, which loads no pydantic, Ansible, asyncio, workflow or MCP module
(`tests/unit/test_aw_cli_imports.py`). With no job, every job newest first (`listed`): its ID, its state (`state`), its
start, how long it ran or has run, its command and its log's path; a lost job is said so, its record never written,
and where any row is lost, one line under the table says what a lost job may have left (`job.py`'s `LOST_LISTED`).
A terminal that says 0 columns, a pseudo-terminal whose size was never set, is read as no width.
At a terminal the command is cut to what the other columns leave it, the table its width, its whole form the log's first
line; through a pipe, which the agents' server reads, nothing is cut. With a job, its text log as written, each line
made plain, and for a lost job after it the one sentence a lost job is said in, wherever it is read (`job.py`'s `LOST`,
which `cancel`, the follow's end and the agents' server say too): its run ended without saying how, nothing is left to
stop, and its machines may have been changed after it was lost. `--save` says where it is already, since a run's log is
written as it goes. With `--follow`, the log and then each line added, read as the file grows, until the job's lock is
free, and then whatever the file gained, since a run writes its end before its lock goes; then its outcome, and each
machine's by its name (`names`, and `making` for one not yet made). Ctrl-C ends the follow, says the job goes on and
exits 130. A job with no log is said so, with why: its run's `LOG_DIR` empty, or refused as its record's `unlogged`
says; its follow waits for its end all the same. A job whose lock cannot be read is
said so, never as `lost`. Before any job is read, a fleet's record whose jobs store is newer than this program reads is
refused by name (`record.refuse_newer`). `tests/unit/test_aw_logs.py` holds the log, the prune and `logs`.

**`cancel`: `stop.py`.** The handler of `cancel`, which takes no lock and loads no pydantic, Ansible, asyncio, workflow
or MCP module (`tests/unit/test_aw_cli_imports.py`). With a job's ID it stops that job; with none, the one job that runs
(`running` or `cancelling`), its line naming the job's command and what started it (`started at a terminal`, `started
detached`, `started by an agents' server`), since it may be another's than the person's; where several run a refusal
that lists each with the line that stops it, and where none runs a sentence that says so, exit 0. A word that is no
job's ID is refused before any job is read, in a job's own words (`check.py`'s `NO_JOB`, `logs`'s too): the ID's form,
an example, and `aw logs`, never the word. A job that has ended is said so, and one that is lost in `LOST`, exit 0,
their records left as they were (no sweep: C5 is not built). An ID of no job, and a job dropped between its find and its
stop (`Gone`, its
record gone), are no such job; a `Gone` of a living run whose record is damaged is said as a record that cannot be read,
never as no such job; an error of the lock's is said as itself. A job is stopped only while its run lives, which is what
says its recorded `pid` is its run's (`CREATED`), and whether it is stopped is decided inside the change of the record
that writes the stop, under the lock the run writes its own end under: no stop is written where the record has an
outcome, names no usable pid (an integer above 1) or the job's lock is free, nor where a stop is recorded already (a
Ctrl-C's, an earlier cancel's), which is kept, as the ladder's Ctrl-C keeps one. The stop is the record's `stop` with
`by` (`cancel`), `at`, and where it came from: `terminal`, the first of the cancel's standard streams that is a terminal
(none where none is), and `pid`, the cancel's own. Where none is written and none was there, the job is said as it is
then: ended, lost, or, a record that names no process to stop, refused. Then the tree under the run is read
(`proc.snapshot`), the job's state is asked again, so that a run that wrote its end meanwhile is said ended and never
signalled, and SIGINT is sent to the run's group where the run leads one (a detached run leads its session; a run at a
terminal leads the job a shell with job control gave it, so that a pipe's other end has it too, as at a terminal's
Ctrl-C), and to its process alone where it does not, so that no signal of a cancel's, the SIGKILL below too, reaches the
group of a shell it runs under, or the cancel's own. A run that cannot be signalled (a process of another user's) has
its stop taken back, and is refused. The run takes it as a Ctrl-C at its terminal (the ladder, `attached.py`, below):
once where no stop came before, and again, which ends it at once, where one did, which `cancel` then says in place of
the grace: the job is stopping already, and its second Ctrl-C ends it now, with everything it started (a second
`cancel`, or a `cancel` after a Ctrl-C at its terminal, is a Ctrl-C twice). `cancel` then waits for the job's lock to be
free for the ladder's grace and its settle, 35 seconds (`GRACE` and `SETTLE`, held equal to `attached.STOP_GRACE` and
`attached.SETTLE`), so that the ladder's own end of its grace, which ends what still runs and waits its settle for it,
comes first, and says the job's state and exit. Where the run still lives it says so and sends it a second SIGINT, by
the same rule, which the ladder takes as a second Ctrl-C and ends at once from the signal's handler: the tree under it
ended but what it meant to outlive it (`children.outlive`'s `outliving`, `aw code`'s editor), its end written,
`cancelled`, `Ctrl-C twice` (`Ctrl-C` where the body had ended first, as the ladder's row says), its terminal put
back, even where its loop is blocked, since the first Ctrl-C is the loop's to take; where the record's stop is a
cancel's, the why says so in place of a Ctrl-C nobody typed: `stopped by aw cancel`, or `stopped by aw cancel, then
ended at once by a second` (`attached.BY_A_CANCEL`). Where the run has written its end
and is closing still, its state its outcome, it is sent nothing more and has
`SETTLE` more to close, as the ladder's own end of its grace and the cancel's wait end together. Only where the lock is
still held `SETTLE` after that does it say so, with what it was sent (`KILLED` after a second Ctrl-C, `CLOSING` after an
end written), and end the run with everything under it by SIGKILL: the run is stopped first (SIGSTOP), so that it starts
nothing more, then what is under it is ended, with what the read before the signal remembered, so that what left its
tree meanwhile is ended too (`proc.end_under`, which spares the run's group and the cancel's, where `proc.end` would end
every group in the tree, a shell's too, and `proc.end_left` never signals a tree's root), and last the run by the
SIGINT's rule, its group where it leads one and its process alone where it does not, sent whatever came before it; the
cancel's own SIGINT, SIGTERM and SIGHUP (`proc.HELD`) and SIGQUIT (a `Ctrl-\`) are held from before the SIGSTOP until
after that SIGKILL, so that no end of the cancel leaves the run stopped for good, holding its locks (blocked and put
back by `_signal`'s own call, the block inside the `try` that puts the mask back and no loop in that `try`'s own frame,
whose backward jump Python 3.14's exception table can leave out, as `proc.py`'s own holds are, so that a handler raising
anywhere in the hold leaves none of them blocked; `tests/unit/test_aw_signal_holds.py`); the lock still held says the
pid is the run's.
Then it waits `SETTLE` more for the lock: a SIGKILL from outside the run cannot know what it meant to outlive it, so it
is kept for a run whose handler cannot run. A run that ignores SIGINT ends so, and so does a run a person stopped
(SIGSTOP, a Ctrl-Z), which takes no signal but SIGKILL until it is continued: each then reads `lost`. A Ctrl-C of the
cancel's own ends its wait, says the line that follows the job and exits 130. The run's `why` stays its ladder's,
`Ctrl-C`; its `stop` says the cancel. `tests/unit/test_aw_cancel.py` holds it.

**A run's children: `children.py`.** Every process a run starts carries the job's marker, `AGENT_WAREHOUSE_JOB`, the
name the MCP server's jobs set, with the job's ID: whatever reads it matches the ID, never the name alone. `start` gives it
whatever environment it is handed; `unmarked(env)` takes it away, for the two kinds of child that must not carry it,
which no end of the run reaches: a shared SSH master, which other runs may ride after this one ends, and a child meant
to outlive its run. Only the process that made a job marks a child with it, and a run carries no marker of its own: one
it inherited (a run started from an agent's job, or from a terminal of an editor a run opened) is unset by the launcher
(`aw`, in a checkout or a release), and dropped by the program at its start however it was started (16.3): it runs
itself again once without it, its pid kept, so that its own environment, as the system shows it and an end by marker
reads it, holds none (the installed launcher, `~/.local/bin/aw`, unsets none), then takes it out of `os.environ`, so
the children a run starts outside `start` - the
`ssh` that `route.py` runs for the hop and `ssh -G`, the `ps` that `proc.py` runs for the tree - carry none.
`start(job, argv, own, env, stdin, stdout, stderr, kind, *, pass_fds=(), cwd=None)` is the one way the engine starts a
child that ends with its run, the SSH runner's `ssh` children among them, a coroutine over asyncio's own, in the folder
`cwd` names, an absolute path (a relative one is refused before anything starts), or else where the run is:

- `own` is `group`, a process group of its own, so that the terminal's Ctrl-C reaches the run alone; or `session`, a
  session of its own, its standard input `/dev/null`. Standard input is always named, and never the run's own
  descriptor 0: a child in a group of its own that read the terminal would be stopped, and one in a session of its own
  would take what the person types.
- The child gets the marker whatever environment it is handed, and a master loses it. Before it runs, every signal a
  handler can be given is put back to its default and none is blocked: a process starts with what its parent ignored
  still ignored, a run started under `nohup` or with `&` ignores SIGINT, and Python ignores SIGPIPE. That is a
  `preexec_fn`, which Python runs in a child forked beside the run's threads, before its exec, where a lock another
  thread held at the fork stays held for good: so it calls `signal.signal` and `signal.pthread_sigmask` alone, two
  system calls each that take no lock, and nothing else, no import, log or file, which a test holds; Python makes the
  forking thread the child's main thread, so `signal.signal` works there whatever thread forked. A handler of the run's
  is still set there until its default is back, and a signal that reaches the child first runs it: the ladder's
  handler returns at once in any process but the run's, so nothing of the run's end runs in such a child, and the
  terminal hold's Ctrl-Z does too (`lib/claude_vm/tui/live_region.py`), so a run with a live region never stops such
  a child in its own group, where no shell's `fg` would go on with it.
- Every descriptor is closed in the child but its standard streams and those `pass_fds` names, which is how a pipe is
  handed over on purpose. A descriptor of one of the run's locks, or any duplicate of one (the same file), is refused
  with the lock's name before anything starts, a standard stream given as `None`, which the child inherits from the
  run, among them: the kernel lets a lock go only once every descriptor of it is closed, so a child that held one would
  keep it past its run's end. The locks are read from `HOLDERS`, one function of each module of `runs/` that takes a
  lock, which gives the files it holds them by, each by the identity read as it was opened, from copies of its
  registries: a short lock is let go on a worker thread (`asyncio.to_thread`), where `HOLD` holds nothing, so the check
  never `fstat`s a lock's number, which may be closed under it or opened again for the child's own pipe. No lock guards
  the registries, since one taken in a block's release on the run's thread could be left held by an end at once
  (`test_aw_locks.py`, `test_aw_whole.py`).
- The kinds are `ssh`, the SSH runner's bounded and held children, a forward among them; `ansible`, layer 1's
  `ansible-playbook`; `program`, a program of the computer's own that ends with the run (`rsync`); and `master`.

The children a run started are kept by kind, in memory, for the run's end (`attached.py`): `start` enters each, with its
program's name, and `live(job, kind)` gives those still running, in the order they started. A master is entered
nowhere, since no run ever ends one. A cancel that comes while asyncio makes the child is put off: asyncio takes it
while it connects the child's pipes by killing the child alone and reaping it, which leaves what the child forked
meanwhile (`ssh`'s `ProxyCommand`) in a group with no leader, for good. So `start` waits for the child through it
(`_waited`), ends its group as the SSH runner ends a cancelled call's, its second signal included
([§16.6](6-ssh.md#166-ssh--the-runner-over-openssh)), enters nothing, and raises the last cancel, as asyncio did: the
same exception, count and message, so a bound whose block ends at `start` still comes out a `TimeoutError`
(`test_aw_children.py::test_a_cancel_while_asyncio_makes_a_child_ends_its_group_and_comes_out_of_start`).
**A run's end ends `ssh`, `ansible` and `program` children, and nothing else.**

**A child meant to outlive its run**, the editor or a page's opener, is `outlive(job, argv, env)`'s, the kind
`outliving`: unmarked, in a session of its own, so that the terminal neither stops it nor hangs it up, the signals at
their defaults, its standard streams `/dev/null` and nothing else open; entered in no registry, so the run's end neither
waits for it nor ends it; and left out, with what is under it, of every tree the ladder remembers and ends
(`outliving()`). It is started by `subprocess` itself, never through asyncio, whose transport kills a child it still
holds once the transport is closed or collected. Nothing ends it; a caller that wants its status polls it. **A detached
run** is `start_detached(argv, env, answer, *, pass_fds=())`'s, the one child of a run started before any job exists, by the starter of
`--detach` (`detached.py`, below): unmarked, since it makes its own job and marks its own children, in a session of its
own, its standard input `/dev/null`, the signals at their defaults, its standard output and error both `answer`, the
pipe its starter reads, and nothing else open but `pass_fds`, the agents' server's descriptor where the starter was
handed one, at its number (given on to `_in_a_session`, which starts it, `outlive`'s child, a guard and a read, and refuses
a lock's descriptor among its standard streams and `pass_fds` by the lock's name before anything starts);
entered in no registry, since it is no child of a run's. **A guard** is `start_guard(argv, env, end)`'s, a child that
outlives its starter however that ends, SIGKILL included: unmarked, in a session of its own, so that no terminal stops
it, hangs it up or reaches it with a Ctrl-C, its standard input `end`, the read end of a pipe whose write end its starter
alone holds, which the kernel closes when the starter is gone, its standard output and error `/dev/null`, the signals at
their defaults and nothing else open, a lock's descriptor refused; in no registry. `aw vault`'s is the one ([§16.9](9-fleet.md#169-fleet--the-fleets-files-the-settings-the-secrets-and-the-fleets-mark)).
**A read** that no run starts, `aw install --newer`'s (`cli/newer.py`, 16.3) or a host's of `aw status`
(`cli/status.py`, 16.3), is `start_read(argv, env, cwd, given=None)`'s: unmarked, in a session of its own, so that no
terminal stops it, hangs it up or reaches it with a Ctrl-C, and a question it asks there fails at once in its own words,
its standard input `/dev/null` or `given`, a pipe's read end, its standard output and error each a pipe of its own, the
signals at their defaults and nothing else open, a lock's descriptor refused; in no registry. Its caller waits for it
within a limit and ends its tree with `proc.end` where it does not end in time or the caller is stopped, holding the
Ctrl-C and the signals it takes as one blocked while it starts, so that none comes between the start and the `try` that
ends it. `aw status` sets its reads no limit of its own: each request and each connection of a host's read has one, so
the read ends by itself, and a person waiting on it, or the agents' server, ends the run sooner.

**A child the terminal stopped.** `watched(job)` gives the job's children still running and, beside them, `route.py`'s
`ssh` still running in a process group of its own (`route.leading`: the hop's and its `ssh -G`, which the new engine
starts there with its signals at their defaults, as `start` puts them, and `start` never starts), each as a child of kind `ssh`: the children of this process a question at the
terminal can stop. `asking(job)` gives those of them that the terminal has stopped, with the signal: SIGTTIN, for a
child in a group of its own, or of its group (the `ssh` of a person's own `ProxyJump`, which `BatchMode` does not
reach), that read the terminal to ask a question there, a passphrase or a second factor, or `git`'s or `sudo`'s; or
SIGTTOU, for one that changed its settings or wrote to it to ask, as OpenSSH's `readpassphrase` turns the echo off
before it reads, which stops an `ssh` in the terminal's background before any read. It reads each with
`stopped_by(pid)`, which reaps nothing and takes no stop: on Linux `waitid` with `WNOWAIT`; on macOS the child's own
record, `proc_pidinfo`'s `PROC_PIDTBSDINFO` (`PROC_PIDTBSDINFO`, 3: its state, stopped where it is `SSTOP`, 4, and
the stop's signal, the kernel's `p_xstat`), kept only where the record's pid is the one asked for and its parent is
this process, since there asyncio's watcher may take a stop from `waitid` (below, "A child the terminal stopped"). A
child stopped for any other reason is not one. `route.leading` is read as one copy,
taking no lock: the run's watch reads it in the run's thread every `ASKING_POLL`, and a Ctrl-Z's or a kill's handler
runs in that thread wherever it is, inside that read too, and reads it again for the tree's end (`children.opening`);
a lock taken there waited for the lock its own thread held, for good, its machine's lock held (C39). So nothing the
ladder's handler reaches at a SIGHUP or a SIGTERM to remember the tree - its own hold of the
interrupts (`_held`), `children.opening`, `children.outliving`, the process table's read - takes a lock its own thread
may hold, which `tests/unit/test_aw_children.py` holds with the signal raised inside route.py's lock.

Nothing is written to a file, and nothing reads the process table. `tests/unit/test_aw_children.py` holds it, with real
children that report what they were given (on Linux, a program that is not Python shows the kernel's own masks of the
signals ignored and blocked), and holds four rules by scans of the new engine's code: a child process is started only
through this module or by a starter `STARTERS` names with why - the person's editor (`fleet/editor.py`), the
vault's key command (`fleet/vaultkey.py`), `aw mcp`'s checks (`engine/mcp.py`), the agents' server's runs
(`cli/mcp_runs.py`), and the helper's own commands on a machine (`guest/helper/`) - by any of Python's ways, `posix`'s, a browser's opener, the standard library's own starts of
`file` in `platform.architecture()` and of `uname -p` in `platform.processor()`, `platform.platform()` and
`platform.uname()`, of `ldconfig` in `ctypes.util.find_library`, of `ip` in `uuid.getnode` and `uuid.uuid1`, a pager
in `pydoc`, `imaplib.IMAP4_stream`'s command, `ensurepip` and `venv`, and a module or an attribute asked for by its
name among them (the standard library's starts it lists, not every one there is); `close_fds` is never anything but `True`; no process is forked
without an exec (`os.fork`,
`os.forkpty`, `pty.fork`, `posix`'s, a `fork` start method or context, or one named by a variable), since a forked child
keeps every lock until it execs - but for the two helper modules `FORKERS` names, programs for a machine that hold
no lock (`claude_sessions_info`'s pool of readers and the probe's child that becomes the machine's user); and `pass_fds` and `set_inheritable(..., True)` appear only where the test's
`HANDING` names (`start`, `_in_a_session` and `start_detached` here, `detached.py`'s `detach`, the agents' server's
`started`, `_started` and `_child` in `cli/mcp_runs.py`, layer 1's `_child` in `guest/layer1.py`), and a function there
that takes a descriptor to hand on takes it as `pass_fds` by its name alone, so that a `pass_fds` that `outlive` or
`start_guard` gave, or a new caller of `start`, `start_detached` or the server's `_started` or `_child` gave, would be
found, and one set as a string, a mapping's key, a subscript or `setdefault`'s, is found too; `detach` takes none, but
hands on what `handing` finds in its environment, a pipe's write end, never a lock; and nothing else makes a descriptor inheritable (`os.dup2`, `F_SETFD`, `F_DUPFD`, `os.pipe2`). A syntax-tree test holds what a
forked child runs before its exec to `signal`'s two calls.

**This computer's own ID: `computer.py`.** `own(state)` gives the ID the state folder keeps in `computer`, sixteen hex
digits, made and written there (`fleet/files.py`) under its short lock where it keeps none, so that two runs that
begin at once keep one; `read(state)` gives it, "" where none is kept, and writes nothing, which is how `status` reads
it. A file of that name that holds no ID is refused, for a person to remove. It names this computer on each line a run
leaves on a machine (16.4's `claims.py`); a cleanup that removes the state folder makes the next run's ID another.

**A run's short-lived directory: `rundir.py`.** A run's generated files, the layer-1 child's configuration, its
inventory and its variables, go in one directory of the run's own, and so does a machine's first use's scratch
known-hosts file (`ssh/connections.py`). `make(job)` makes it with `tempfile.mkdtemp` under the per-user temporary
directory (`tempfile.gettempdir()`: the first of `TMPDIR`, `TEMP` and `TMP` that names a directory it can write in,
else `/tmp`, `/var/tmp` or `/usr/tmp`, and at last the folder the run started in), at mode 0700 whatever the umask,
named `aw-run-`, the job's ID, a dash and mkdtemp's letters, and writes its path into the job's record as `directory`;
where the record cannot take it, the job dropped, the directory is removed again. It is never made inside
`XDG_RUNTIME_DIR`, compared by the real paths of both: systemd removes that directory at the person's last logout,
which a detached run outlives where no session of the person holds it (a run started in a session keeps that session
closing, and the directory with it), so where the temporary directory lies inside it, the run's goes in `/tmp`; macOS
has no such directory. The ID
in the name tells which job left a directory, and is in the command line of every child that reads a file there.
`made(job)` gives it back to the process that made it, and `path_for(job, name)` the path of one plain file name there,
each writing nothing: the module makes and removes
the directory and writes no file in it. Only the process that made a job makes its directory, one a run, or names a
file in it. `remove(job)` deletes the directory with what it holds, says whether anything was left, and is safe to
call twice: only the process that made the directory removes it, even once its job is dropped, and what it could not
remove it tries again at the same path, whatever the record says by then; a call for a job another process made is
refused, as `make` and `path_for` refuse one, so that another process deletes nothing whatever the job's lock and
record say: a living run's directory is its own, and one a killed run left is no other run's to judge. No secret is
ever written there: a secret travels on standard input or stays in memory. No socket is made there but layer 1's
password socket while its child runs, which goes in a folder of the run's own under `/tmp` where its path there would be
too long for a socket ([§16.10](10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)); a shared
connection lives in the one control directory. `tests/unit/test_aw_rundir.py` holds it, with a scan that finds
no write in the module, by any of the codebase's ways (`store.replace`, a copy, a link, a rename, a folder made).

**The locks: `locks.py`.** Two runs are kept apart by the kernel's file locks, `flock` on files of the state folder's
`locks/` (`paths.locks_dir`, made through `fleet/files.py`, never a link), each opened in this module alone at mode
0600, never through a link, and kept open for as long as it is held. As Python opens every descriptor, no child
inherits one, and `children.start` refuses one by its name (`HOLDERS` reads `locks_held`). The kernel lets a lock go when its process ends, however it ends, so nothing is
ever released by hand and nothing is left to clear; no pid and no process's start is read to decide a lock. That rests
on one rule: **a lock file is never removed**, nor `locks/`, nor the state folder that holds it, and every cleanup keeps
`locks/`, a few empty files. A `flock` is held on the file, not on its name: once a file is unlinked under its holder,
the next run makes a new one of the same name and takes the same lock beside the first, so two runs would act on one
machine. Nothing in `runs/` removes one of `locks/`. The one lock file outside `locks/` is a folder's (`folder_held`,
its `FOLDER_LOCK` made in the folder, never through a link at either, for init --import's staging folder, which a sweep
of the next import takes out only where none holds it): it goes with its folder, removed by its holder alone, the
import's own removal or the ladder's of the run's `own_dir` (`runs.Draft`), and the folder's name `mkdtemp` never makes
again while it is there, so no run takes a lock beside its holder's.

| Lock file | Taken |
|---|---|
| `fleet` | Shared by a run that names machines; exclusively by a run that names none, by every run under `run_lock: fleet`, and by `exclusive` |
| `machine-<host>@<name>` | Exclusively, one for each machine a run names: `<host>` is the Proxmox host's name, or `machines` for an adopted machine, which `hosts/model.py`'s `RESERVED` keeps from every host; `@` is in neither name's pattern. A host and a name exist before the VM does, so a run that makes `alpha` and one that configures it take one lock, from before the VM exists to its deletion. The name is folded to lower case, so `Alpha` and `alpha` are one lock on every disk, as they are on macOS's: it only ever refuses more |
| a short section, `<word>-<host>` | Waited for, by `section`: `nextid-<host>`, the next free VMID asked of the host with the clone sent onto it, exclusively; `template-<host>`, the host's template, exclusively around a build or a rebuild and shared around a clone, a golden template's build VM's among them (a golden past its age, which no run clones, is deleted under none). Their words are `lock_sets.py`'s, and no other is taken |

`take(job, kind, machines, policy)` takes a run's locks once, for the job this process made: the kind is `machines`
(the fleet's lock shared and each machine's, or with no machine named the fleet's exclusively), `fleet` (the fleet's
exclusively, whatever is named) or `none`, as `lock_sets.locks_for` works it out from the table; the machines are
`(host, name)` pairs, a machine named twice taken once; the policy is the setting `run_lock`'s, `machine` or `fleet`,
under which every run that takes a lock takes the fleet's exclusively, as 2.x's one lock was (`policy_of` holds it to the
two). Nothing waits: each lock is tried with `LOCK_NB`, and all or none: on the first refused, what was taken is let go
and `Held` is raised. They are tried in the order of the files' names, whatever order the machines were given in, **so
that of two runs over overlapping machines one always goes on**: the run refused at a lock was refused by a holder that
is past it, so a chain of refusals ends in a run that went on, where `deploy a,b` beside `deploy b,a`, each in its own
order, would each take its first machine and both be refused at their second. A test starts the two with a pause after
the first lock and finds one through every time. A run writes its job's ID into each file it holds exclusively, one
line at offset 0 by one `pwrite`, never truncated, since on NFS a truncate costs about 3 ms a lock (experiment 40); a
reader takes the first line and believes it only for a job that still runs by its own lock and names the lock in its
record, the names of the locks a run holds being written into its record (`fleet:shared`,
`machine-pve@alpha:exclusive`). So a refusal names the holder's job, its command, when it started, and the line that
cancels it, printed by the printer:

    error: alpha on pve is held by job 3f2a9c4d5e6b7a80, `aw deploy alpha`, started Sun Nov 8 14:02:10 2026 UTC: `aw cancel 3f2a9c4d5e6b7a80` stops it

A refusal never fails on what it reads: where the holder's record cannot be read, names a job that is starting or
ending (one refused a moment later under all or none, which experiment 40 met in up to 13% of its refusals), or gives a
start no clock can say (not finite, or out of the platform's range), it says the lock "is held by a run that is
starting or ending: try again". The fleet's lock held shared, refused to a run that needs the whole fleet, names no one
holder: runs on machines of this fleet are under way, and `aw logs` lists them.

`exclusive(state, command)` is for a verb that is no run but must have the fleet to itself for one write, `host <name>`
and `vault --rotate`, for `just clean`'s part of the state folder (`prune.clean`), and for the whole of an `install` that writes no job into the fleet, since the fleet keeps its
jobs in another format than the program writes (16.3, 16.9): it takes the fleet's lock exclusively without waiting, writes the command as typed in place of a
job's ID, for a person who reads the file, refuses with `Held` where any run holds the fleet's lock, and lets it go at
the block's end. A refusal never names that command: the record stays after the write ends, and the fleet's lock is
also held for microseconds by a holder that writes no record of its own (a run in the moment before it writes its
job's ID), so a run refused while the fleet is held with no running job named is told that
"the fleet is held for one write, or by a run that is starting or ending: try again", with no line to cancel it.

`section(ctx, name, shared=False, machine=None)` is an asynchronous context for one short section: it takes the
section's lock and, where another run holds it, waits, with a `waiting` event that names the section (and the machine
it is about, or the whole run), and once the lock is taken clears that wait alone: the clear names the section, and
the record clears only a wait of that section and that machine, never another machine's or a later one's. The wait ends
once the run is stopping (`asyncio.CancelledError`), and is cleared the same way however it ends, so that no wait of a
run stopped, or of one machine of several, stays in the record through the stop's grace. Since it ends at the stop, a
section is entered outside any shield: a Ctrl-C sets the run's stop inside a shield too, and would end the wait the
shield was there to outlast. The lock is let go when the
block ends, however it ends, a block that raises among them. **The sections nest one way: `nextid` outside
`template`** (the next free VMID taken, then the template's section shared around the clone inside it), never the
other way round: they have no time limit, and two runs that nested them in opposite orders would each wait for the
other until a person stopped one. **A process enters a section by one entry of its own** before its file's lock, so
the file's lock only ever stands between processes (below): its shared entries share one hold, the first opening the
file and taking its lock shared, each later one counted in, by the same descriptor, and the last one out closing it;
an exclusive entry waits for the count to reach 0, and a shared one for an exclusive entry, or for a first one still
waiting for another run. So two tasks of one run go through a section one after the other where either is exclusive,
and side by side where both are shared: the clones of one run from one template go side by side, and no clone waits
for another of its run inside `nextid`, where every other run's create on the host would wait as long. A clone waits
inside `nextid` only for a build of the template, which holds it exclusively: another run's, in the sections' order; a
run's own template stage, `deploy`'s first link, ends before its first clone. A task that enters a section it already
holds counts in where both entries are shared, and otherwise waits for itself, with no limit but the run's stop. A wait
behind another run's lock says "waiting for another run to leave" the section, and one behind an entry of its own
process, another task's or its own, "waiting for this run to leave" it. It
waits by trying again every 20 ms, since a thread blocked in `flock` cannot be
cancelled, so the sections keep no queue: a stream of clones can keep a template's build waiting, which the sections'
shortness makes acceptable.

**A short write's lock: `short`.** `short(state, target)` is the lock of one read and write of a file: the settings and
`client.yml` (`fleet/overrides.py`), a host's `host.yml` and its anchor (`fleet/hosts.py`, and `host --remove`'s
removal of its folder), `fleet.json` and the vault beside it (`fleet/record.py`, `fleet/sealed.py`, which take the one
lock of `fleet.json`), the managed SSH config and the person's own (`engine/aliases.py`), the known-hosts file
(`ssh/hostkeys.py`), this computer's ID (`computer.py`) and a job's record (`job.py`). It is a regular lock file of its
own in `locks/`, `short-<digest>`, the digest of the target's real path, opened as every lock file is (0600, never
through a link), taken exclusively and waited for, with an in-process lock for it first, so that two threads of one
process go one after the other; never a file beside its target, so nothing new is made in `~/.ssh` or a person's
folders, and `locks/` is made where a first `init` has none yet. A thread that holds one and asks it again is refused.
The lock is the fleet's: two fleets on one computer that write one file under `~/.ssh` do not share it. A reader,
`hosts.py`'s `Layout.state`, asks it with `reading=True`, which makes nothing: where no write has made its lock file
yet it reads without it, as it would read after a write that was stopped part way, and init's refusal of a home that
is a link still comes with nothing written.
`store.py` writes a file whole and takes no lock of its own: a flock on a folder, which macOS's NFS takes and keeps
nothing by (X40a), is no lock of the engine's.

**What differs within one process.** On macOS's NFS (NFSv3 over loopback, experiment 40's macOS half, X40a) a `flock`
is a lock of the whole process, not of its open file description: a second open of a lock file the process holds is
granted it again, the close of any descriptor of that file lets the process's lock go, and a `flock` on a folder
returns without an error and holds nothing. Between processes every lock held, and on APFS, home and case-sensitive,
nothing differed from Linux. So three rules hold on every system, each with its test: **a process never opens a lock
file it holds a second time** (the files it holds are kept by their identity, read by a `stat`, never an open: a probe
of one, `job.py`'s `lock_held` and `state` on its own job among them, answers from what it
holds, a second take of one is refused, and its holder's record is read through the descriptor that holds it); **a
section's entry in the process before its file's lock** (one entry, its shared tasks counted in, above); and **no
short write locks a folder** (`short`, above).
On NFS a lock call can also stall for the server's grace period after its lock service restarts, `LOCK_NB`
included (X40a's c01, inferred from its timing): "nothing waits" holds once the server is in step.
`tests/unit/test_aw_locks.py` holds it,
each run a child process of the test: two runs on two machines go side by side, a second on one machine is refused
naming the first, a run that makes `alpha` and one that configures it take one lock, and so do `Alpha` and `alpha`;
twenty runs at once on one machine let exactly one through, two runs over the same two machines given in opposite
orders never both refuse, a holder killed with SIGKILL holds nothing, the sections wait, end their wait on a stop, clear
only their own and are let go when their block raises, two tasks of one run go through a section one after the other
exclusively and side by side shared, a build of the run waiting for both clones and a clone for the build, the last
clone out letting the lock go (under a `flock` that takes a held file again, as macOS's NFS does), two clones of one
run in create's own clone follow side by side while another run finds `nextid` free,
a lock the test's process holds is never opened
again by a probe, a read or a second take, each short write waits while another process holds its short lock, two
writers under one, in two processes or two threads, keep both changes, and `take` of twenty machines beside 400 lock
files stays under a tenth of a second; with scans that the module keeps no pid, removes, moves or copies over no file, never truncates a record in any spelling and names a machine's lock from its host and name alone, that only it and `job.py` take a
`flock` (by any import of it) or a POSIX lock, and only it names the locks' folder (by `paths`' names, the literal
`locks` or a constant of a module's own that holds it), that no module of the new engine removes the state folder or
the locks' folder, which hold every lock file (a `Home`'s `state` among them, and a remover by any name the module
has for it), that nothing of the new engine asks `F_GETLK`, which does not see a `flock` on Linux, and that no module
of the new engine but `cli/before.py` and `schema/words.py` names `RUN_LOCK` or `ATTENDED` in code.

**Each verb's locks: `lock_sets.py`.** Which locks a run of a verb takes is a column of the table of verbs (16.2,
`locks`), one of four words: three are the kinds `take` acts on (`KINDS`), and `words` says the kind is worked out from
the words given, by the function of this module that has the verb's name (`BY_WORDS`). `locks_for(verb, values)` reads
the verb's row and returns its kind, from the verb's values as the dispatch hands them, and `runs.run` hands it to
`take` with the machines the draft names, in the words' order:

| Verb | Kind |
|---|---|
| `code`, `destroy`, `release` | `machines` |
| `init` (every mode), `install` | `fleet` |
| `deploy` | `words`: `--check`, a dry run of configuration, takes `none`; any other run `machines`. So `deploy --only template`, which names no machine, takes the fleet's lock exclusively and is refused while any run lives, as 2.x's one lock refused it; a `deploy <name>` that finds while it runs that it must rebuild the template takes no more lock of a run for it, and waits in the template's section instead |
| `host` | `words`: a host named, to switch to it or to remove it, `fleet`; the list, `none` |
| `vault` | `words`: `--rotate`, `fleet`, so that no run writes the vault under the key it read before a rotation; the list, a put, a removal and the editor, `none` |
| `login` | `words`: names, `machines`; none, the report, which reads every machine and writes on none, `none` |
| `status`, `logs`, `settings` (a read or a write), `help`, `cancel`, `mcp` | `none` |

The jobs of kind `none`, `deploy --check` and a bare `login`, write nothing on a machine or in the fleet's files (the other verbs of
that kind are no jobs, and a `settings` write is a short write under its short lock): it holds neither a machine's
lock nor the fleet's, so a run that holds them is not kept from it. So `--check` takes neither
`--take-over` nor `--remove-key`, each of which writes on a machine (16.2's `deploy.13`), as it takes no `--only`.

`host` and `vault` are no runs (the table's `changes`): where their kind is `fleet`, their own handler holds the fleet's
lock for its one write through `exclusive`, and makes no job; `runs.run` refuses a verb whose run is no job before
anything is made. `control` is the add-on's, and adds its row with the fleet's lock when it is built. The two sections
are named here once, `nextid` and `template` (`SECTIONS`, in the order they nest), and `section_name(word, host)` gives
the file a run passes to `locks.section`; `section` takes no other word. The other short sections, each write of the
managed SSH config, of the known-hosts file, of the overrides and of the vault under their short lock (`short`), are
why `settings` and a vault's put take no lock of a run. No word of the command line makes a run take no lock.
There is no desk: two runs that sign in at once go side by side, since a port another run holds makes Claude's forward
fall back to the paste, two pages open in two tabs, and a device code copied over another is also printed at
the terminal. `tests/unit/test_aw_lock_sets.py` holds the table of every verb and its kind, a function for every `words`
row and a row for every function, `locks_for` over each verb's words, `vault --rotate` and `host <name>` refused through
`exclusive` while a run holds the fleet's lock, `deploy --only template` refused while a run lives and `deploy --check`
going on beside one, the writes under a short lock going on beside a run and waiting for each other, and that the
table holds no `control` and no word for a run that takes no lock.

**A run, and its end: `run` and `attached.py`.** `runs.run(draft, body)` is the one entry a verb whose run is a job
calls, at a terminal or detached, and refuses any other verb before anything is made: it makes the job its `Draft`
describes (`create`'s arguments), which takes the job's own lock, makes the run's directory, takes the locks the table
gives the verb (`lock_sets.locks_for` over the draft's `values`, which are always given, then `take` with
`lock_machines` and `lock_policy`), and hands the job to `attached.run(job, body)`. A run whose locks are refused, or
whose directory cannot be made, drops its job, as a run that never began, and where the drop leaves the record the refusal's sentence, or the
error's note, says where. From before the job is made until the ladder's handlers are set, the signals the ladder takes
are held off and then given to it, so that a Ctrl-C, a hangup or a kill in that window ends the run as the ladder says,
never leaving a job that reads `lost` (held as the cancel's hold is, above, so that a raise in it leaves none blocked); a ladder that cannot be built (its loop not made) drops its job and removes its
directory the same way. `attached.run` runs the body, a coroutine function, in the command's own process on one
`asyncio` loop, and gives it a `Context`: the job, for the SSH runner and `children.start`; `cancelled`, an event a
workflow checks between its steps or waits on; `stopping`, a `threading.Event` set with it and whenever the run is to
end, which a blocking call in a thread is handed to stop on (the Proxmox client's `follow`, [§16.5](5-pve.md#165-pve--the-typed-proxmox-client-and-the-one-table-of-privileges)), and a phase in a
shield is not; `shield(reason)`, for a phase that cannot be cancelled, such as a deletion already sent; `typed(fd)`, a
question's read; `emit`; `done(status)`, after which a Ctrl-C, once or twice, a SIGHUP or a detached run's limit stops what the
body still does and the record says what that status does, the process still dying of the SIGHUP, while a SIGTERM or a
SIGQUIT is recorded as the table says, but for one after a SIGHUP, since the first signal from outside is the one the run takes (a deploy's golden template, [§16.4](4-engine.md#164-engine--the-workflows-one-module-a-verb); an
install's switch, [§16.3](3-cli.md#163-cli--the-aw-program)); `live(kind)`, the children it still holds; and the run's directory. Its handlers take SIGINT,
SIGTERM, SIGHUP and SIGQUIT (a `Ctrl-\`), but one ignored on the way in, as `nohup` or a shell's `&` leaves one, which
stays ignored. The ladder:

| The end | What happens | The record | The process |
|---|---|---|---|
| Ctrl-C, once | `cancelled` and `stopping` set; the tree under the run remembered with `proc.snapshot`, the interrupts held off while the table is read; the stop recorded, `{"by": "terminal", "at": …}`, so the job reads `cancelling` through its grace (one a `cancel` recorded is kept); SIGINT to each Ansible child's group, but one started inside a shield still up, which gets it once that shield is done, since the line says the phase finishes first; a line on standard error that the run is stopping, or that it stops once the shielded phase is finished, and that a step under way on a machine may still finish there, begun, where the record's stop is a cancel's, by who stopped it, `stopped by aw cancel from <its terminal>` (its pid where it had none), and ended by what ends it now, Ctrl-C again at a terminal and `aw cancel <id>` again for a detached run, which has none; a question up ended there. Where an Ansible child ran at the Ctrl-C, once none lives and no shield is up, the rest of the tree (an `ssh` step, a forward, a held child) is ended, since none holds anything a graceful end would save, and the body goes on to its own end (a run with no Ansible child, such as `install`'s `uv`, is left to its body's own stop of what it started); once the body and every child it started have ended, what is left is ended at once; 30 seconds after the Ctrl-C (`STOP_GRACE`, the MCP server's jobs' grace) whatever still runs is ended and the body cancelled, but a shielded phase is waited for | `cancelled`, `Ctrl-C`; `stopped by aw cancel` where a cancel's stop is recorded (`attached.BY_A_CANCEL`) | exits 130 |
| Ctrl-C, twice | the tree ended at once from the signal's handler itself, then `Abandoned`, a `KeyboardInterrupt`, raised there while the loop runs, so that a step stuck in it cannot hold the end. One that comes once the body has ended, as a person's second soon after the first finds it at a wait the stop ends at once and sends nothing for (the guest agent's, `tests/unit/test_aw_create.py`), ends what is left of the tree and nothing more: the run's end is the first Ctrl-C's, each machine's its own | `cancelled`, `Ctrl-C twice`; `Ctrl-C` where the body had ended first; where a cancel's stop is recorded, `stopped by aw cancel, then ended at once by a second` (`stopped by aw cancel` where the body had ended first) | exits 130 |
| SIGHUP or SIGTERM | the tree ended with that signal from the handler, as above; what ignores it is killed after five seconds (`SETTLE`), after a Ctrl-C too, never at the Ctrl-C's grace | `cancelled`, the signal's name, exit 128 and its number, over a Ctrl-C that came first; for a detached run (`away`), `ended by <signal> from outside (the session it was started in ended, or a kill)`, in its log too | its handler put back to the default, and dies of it |
| SIGQUIT (a `Ctrl-\`) | as SIGTERM, what was typed and not read thrown away first, as at a Ctrl-C; the tree ended with SIGTERM, never SIGQUIT, whose default writes a core | `cancelled`, `SIGQUIT`, exit 131, said from outside for a detached run as above | dies of it, its core limit set to none first (`RLIMIT_CORE`) |
| An error the body did not handle | the tree ended | `failed`, the error | the error raised again |
| The body returns | what it still holds of its children ended | `succeeded` for 0, `cancelled` for 130, else `failed` with the status, or `declined` with the status and why where the body said so by `decline(why)` (destroy's no): an exit status alone never makes it | exits with the status |
| The body's own end at the loop's close, once it has returned: a KeyboardInterrupt or SystemExit out of an asynchronous generator's `finally` or a task it left behind | the close's other step still run | where the body returned 0 or nothing, the first such end read as the body's own raise of it is: `cancelled`, `Ctrl-C`, exit 130 for a KeyboardInterrupt; for a SystemExit, its code as the status the body returns. Where it returned any other status, that status's end, as the row above, the late end dropped | exits with the record's exit, a call's thread still running or not |
| SIGKILL | nothing | none: the job reads `lost` once its lock is free | killed |
| A detached run's limit (`limit`, below) | as SIGTERM: the tree ended with SIGTERM, what ignores it killed after `SETTLE`, the body cancelled; a line says the limit came. Where a stop was asked first (a Ctrl-C's, a cancel's), its grace ends there instead, and the stop stays the run's end | `failed`, `the limit: run_detached_limit's <limit> came`, exit 2; each machine begun and not ended `failed` at its stage | exits 2, as a failed run does |

On every path but SIGKILL, every child of the registry has ended or been ended before the loop closes, since asyncio
kills an `ansible-playbook` it still holds when its loop closes and leaves the playbook's detached task workers running;
the body's asynchronous generators still suspended are closed, for `SETTLE` seconds at most, so that one whose `finally`
does not return holds the run no longer; the run's directory is removed; for a run cancelled, each machine its events
gave a stage and no end has one, `cancelled` at that stage (`attached.UNENDED`, from `job.unended()`), since Ctrl-C
twice, a SIGTERM or a SIGHUP raises `Abandoned` wherever the loop's thread is and a machine's own handler may never
run, and one that has an end, a runner's (`fleet_run.py`) or its body's, is never given a second; the exit record is
written, which has the live view say the run's last words, with the signals held off and then taken as notes only, so
that a late one changes nothing but what the process dies of; and last the terminal's settings are put back as the run
found them, its echo among them: where anything changed them, drained (`TCSADRAIN`), so that the terminal has read those
words first, and for a run a Ctrl-C or the ladder stopped flushed (`TCSAFLUSH`) whatever they are, so that what was
typed meanwhile and not read is thrown away, never left for the shell. Each change only while the run is the terminal's
foreground, SIGTTOU held off, so that a run a shell put in the background leaves the shell's settings and is not stopped
by its own end; a run started in the background reads none to put back. Each Ctrl-C and `Ctrl-\` the ladder handles
throws away what was typed and not read yet (`live_region.discard_typed`, SIGTTOU held off, only while the run is the
terminal's foreground), as the terminal's own key does where `NOFLSH` is off, since the live region and a line keep what
the terminal has not written at one. A Ctrl-Z is no end of the ladder's: the terminal's hold takes it, below. "The tree"
is everything under the run's process, ended by `proc.end_under(pid, remembered, signum, marked=…)`, which signals
every process under a process, what was remembered of it, by each one's start, and each process that carries the
job's mark (`children.MARKER`), which finds a worker whose parent exited before the end, each with what is under it and
their groups, and never the process, its group or the caller's, nor the group of a process above the caller as the
table lists it, so that the end never stops or kills itself or what started it: 2.x's `end` signalled the root too,
which here is the run. The environments are read once an end, at its first read: from `/proc` just before the table
on Linux, one in its exec read again a moment ([§16.10](10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2))
and so in the table however young,
and on macOS in
the table's own `ps` (`-E`), so an end costs no `ps` more for the mark. An end with SIGKILL remembers nothing, since
nothing it signals lives on for a later end to find: it stops what it found (SIGSTOP), reads the table again for what
was forked or left meanwhile, until a read finds nothing new or one cannot be made, then kills, so a task worker
forked between a read and the kill goes too; the stop goes to each process a read named, never to a group, since a
group's stop also reaches a member no read named, which can leave the group as the stop goes out (a `setsid`) and stay
stopped for good where no later read names it for the kill. So each read also names every member of a group the kill
signals, by the group `ps` lists beside each process, with what is under it, each then stopped and killed by its own
pid even where it leaves the group after the read (a root's children once it has exited above all, under it no more,
which would otherwise run through the rounds and could `setsid` out of the kill); after `proc.ROUNDS` reads, what the
last found is killed unstopped. The stop, the reads and the kill run on a thread of their own, started before
anything is stopped, which runs no handler, so no handler's raise in the caller leaves a process stopped. Whichever
of the two claims the end first ends it, once:
where that thread cannot start (a task limit a fork storm reaches), or a raise in the caller comes before the thread
has claimed it, nothing is stopped and the kill goes out from the caller; what the thread raises is raised in the
caller after the kill. SIGQUIT is held off meanwhile, since its default would end the caller between the stop and the
kill. On macOS a word of
a process's arguments that is the mark reads as carrying it too, `ps -E` printing the environment after them: the
value is the job's own and random, so a process whose arguments name it was handed it by the run. One with a signal
the tree may outlive remembers it first and stops nothing, since a stopped process could take no grace. The cancel's
last kill (`stop.py`'s `_killed`) passes the mark too. A shared SSH master
daemonises out of the
tree, so no end reaches it, and its open, while it runs - a machine's, `ensure`'s, or the hop's, `route.py`'s - is left
out of what is remembered (`children.opening`), since the master it leaves keeps its `ProxyCommand` in the open's group;
a second Ctrl-C during an open ends that open, and the master it was making. A child meant to outlive the run
(`children.outliving`, the editor, a page's opener) is left out of both, of what is remembered and of what is ended,
with what is under it: no end of the run reaches it. No child subreaper and no systemd scope are adopted, since under a
subreaper one run's end would cut another run's connection through the host. The ladder is built against stand-ins;
experiment 37 tried it with a real Ansible child mid-task, a real `ssh` step and a forward, on Linux and on macOS, and
the trials of `tests/unit/test_aw_trials.py` try the built run the same way (and the locks with several processes, for
experiment 40). The ladder ends everything it started on the computer at every end but `kill -9`, so no watcher and no
supervisor stands beside it; after a `kill -9` layer 1's child ends its own play at its next event, the pipe's reader
gone ([§16.10](10-guest.md#1610-guest--the-helper-the-system-layers-inputs-layer-2)). What it does not end is a far end: the task in flight runs to its end on the machine (no
later task begins), an `ssh` step's command until its own limit ends it there
([§16.6](6-ssh.md#166-ssh--the-runner-over-openssh)). A closed window sends SIGHUP twice
under zsh, the kernel's and the shell's, a few milliseconds apart, and once under bash 3.2; the second is taken as
nothing. `proc`'s table never lists the `ps` that read it, which has ended by the time the table is read and whose pid
another process may have.

**The handler imports nothing, and takes note of an end before it does anything else.** A signal's handler runs in the
run's thread between two of its steps, wherever it is, an import among them: a SIGTERM that came while the watch first
imported `route.py` once ran the handler inside that import, its read of the tree imported `route.py` again, found it
half made and failed, and the run, whose body waited on a call in a thread, never ended (C16's trials; 39 of 200 such
ends in C17's probe on a lane). So the modules the handler runs (`proc` and `route`) are imported as the ladder is
made, before any handler is set; an end at once sets what it ends by and schedules the run's wake
before it reads the tree; and a tree that cannot be read or ended is said at the run's end, never raised out of the
handler.

**A child the terminal stopped.** While the run lives it looks, every 0.2 seconds, for a child the terminal has stopped
(`children.asking`): one in a group of its own, `route.py`'s `ssh` among them, that asked a question at the terminal,
which a run never answers and where it would wait, stopped and silent, holding its step until the run's end. A stop at
the terminal stops the reader's whole process group, so a reader in such a child's group, as the jump's `ssh` of a
person's `ProxyJump` is, stops the child too. What the watch sees is the run's own children and `route.py`'s `ssh`,
read by `children.stopped_by`: a program that made a group of its own under one of them stops alone, its parent
waiting on it, and is no child of the run's for that read, so it is not seen. Nothing the engine starts makes such a
reader, but a program of the person's own ssh configuration may, since the runner reads `~/.ssh/config`: a
`ProxyCommand` under GNU `timeout` without `--foreground`, which makes a group of its own to signal its command's. Its
step then waits in silence until its own bound ends it (the runner's 20 seconds to say anything, `route.py`'s 5 to
20) or a Ctrl-C does, and fails as a silence, not as a question with its remedy; once its parent is ended, the kernel
ends the reader's orphaned group with it. The run never reads the process table to find one: the process table, the one way to see it,
says no signal, so it cannot tell a terminal's stop from a person's SIGSTOP and would end what a person paused; and it
would read every process there is, each 0.8 seconds, through every run at a terminal with an `ssh` child. If a program
the engine runs ever makes such a reader, the look comes back with that program as its test. Each child seen is said at
once on standard error, in one line that names its program, the leader of the group the terminal stopped, which is
what the read sees (the runner's `ssh`, for a question the `ssh` of its jump asked inside its group), and the question
it may be (a passphrase, a host key to accept, a password); what to do is said only where that program is `ssh`: hold
the key in an agent (`ssh-add`), give a `ProxyJump` of the person's own what it asks for in its own settings, or
connect through it once by hand to accept its host key. It is ended with what is under it and its group, within a
second; the step that waited on it sees it killed, its machine's failure. Giving such a question the terminal, so that
it reaches the person, is the owner's to ask for.

On macOS the watch reads each child's own record, never `waitid`. There asyncio, with no pidfd, watches each child
`start` made from a thread of its own (`_ThreadedChildWatcher`). From 3.14.7 that thread waits for the child's end
with `waitid(WEXITED | WNOWAIT)`, leaving the reap to the loop, and macOS wakes that call on a stop too; 3.14.6's and
3.13's wait with `waitpid(pid, 0)`, which no stop wakes, and reap in the thread. On 3.14.10 the thread then takes the
stop with `waitid(WSTOPPED | WNOHANG)`, which has no `WNOWAIT`, and waits again: from then no `waitid` reads the stop,
though the child stays stopped. The child's record still says it is stopped, and by which signal, until a SIGCONT, and
no wait takes that. On 3.14.7, 3.14.8 and 3.14.9 the thread instead hands the loop's thread a reap at the stop,
`waitpid(pid, 0)`, which holds the loop until the child ends (C43's CI run: no beat of the loop for the 5 seconds
until the test's watchdog killed the child): no look, no bound's timer, and a first Ctrl-C's stop would wait on that
loop. uv's managed Python for `3.14` is one of them wherever uv knows no later 3.14 (0.13.5, the lock's, knows 3.14.9
at most), so `just install` makes such an environment on macOS. There `start` makes the loop's watcher, once and only
where it is asyncio's threaded one, `StopTakingWatcher` (`children.watching`, `HOLDS_THE_LOOP_AT_A_STOP`): a thread
for each child waits as 3.14.7's does, takes a stop or a continue that wakes it, as 3.14.10's does, waits again, and
hands the loop the reap of a child that has ended, so the loop runs on and the reap stays the loop's, as `ssh/`'s
`_caught` needs ([§16.6](6-ssh.md#166-ssh--the-runner-over-openssh)). The releases are fixed: nothing of asyncio's that
the watcher relies on changes under them. On Linux asyncio watches through a pidfd and takes nothing.
`tests/unit/test_aw_children.py` holds each: the loop's beats while a child is stopped, the watcher's ends, and where
`start` installs it.

**Nothing holds the process once its record is written.** The engine's blocking calls (`asyncio.to_thread`, a
`run_in_executor` of the default) run on the ladder's own executor, the loop's default: each call on a daemon thread of
its own, and never joined, nor known to the interpreter's exit, which joins a `ThreadPoolExecutor`'s threads and would
hold a cancelled run's process for the rest of a call, up to `follow`'s ten minutes. Where one of them is still in a
call once the record is written and the terminal put back, or any thread Python would wait for at its exit, the process
ends at once: its streams flushed, an error the body did not handle said as Python says one it ends on, then `os._exit`
with the status. A line the printer would not write, its `Unwritten`, which `cli/main.py` then never sees, is said as
`main.py` says it, in one line, the code's own fault (`printer.own_fault`), never a traceback, and the status is 1
(16.2, 16.3).

**No thread that starts a program blocks a signal.** (The live region's spinner, which starts none, holds the interrupts
off from its start, as `proc.py` says.) A process forked from a thread starts with that thread's signal mask, which
stays through `exec`, so a program a call in a thread starts with `subprocess` - `route.py`'s `ssh`, the hop's shared
master among them, which outlives the run, or a vendor's tool - would take no Ctrl-C, hangup or kill with SIGINT,
SIGTERM or SIGHUP blocked. So each of the executor's calls runs with no signal blocked, whatever its maker held (a
thread starts with its maker's mask, which the run's thread blocks while it holds the interrupts), and so does every
program it starts; `children.start` and `outlive` clear the mask in their children all the same. A signal the kernel
hands another thread still runs its handler in the run's thread, wherever that is; so while the run reads the process
table and signals what it leads to, and while it takes its outcome and writes its record, it holds the interrupts off
(`_held`): blocked in the run's thread, and the handler, which a signal handed another thread still runs there, only
takes note; once the outermost hold ends, each signal noted is handled as it came, and a hold inside another hands on
nothing. The hold is real whatever thread is alive, a body's own pool and asyncio's watcher thread on macOS among them.
No hold runs the loop: the close's loop, which ends the watch and closes the body's generators, runs unheld, so no code
of the body's runs with the interrupts blocked and nothing it starts takes them so; a second Ctrl-C there ends the tree,
and a SIGTERM or SIGHUP is what the run dies of, as anywhere else.

**A question.** `typed(fd)` reads what the person types on the loop (`add_reader`), never in a thread, which would hold
the process as above: a line in a terminal's cooked mode, a key in raw mode. It reads from a terminal, a pipe or a
socket: any other descriptor, a regular file or `/dev/null` as standard input is in a detached run, an agent's job or
under `< file`, is refused before anything waits, in a sentence of `aw`'s own, since Linux's epoll cannot wait on it,
and macOS's kqueue refuses `/dev/null` and would wait for good on a file read to its end. A terminal whose other end has
gone is refused on Linux, where it is no terminal any more, and read as its end, `b""`, on macOS, where it still is;
a question is asked only where standard input is a terminal (C11), so neither reaches a person. While it waits a
question is up, and the
first Ctrl-C ends the run there, its read raising `asyncio.CancelledError` as the run stops, so one Ctrl-C at a prompt
ends the run with 130 rather than leaving it to wait for an answer through the grace; the line that the run is stopping
then begins on a line of its own. A prompt that reads the terminal raw, where Ctrl-C is a byte, sends the run SIGINT for
it. No question is begun once the run is stopping, and one descriptor is read for one question at a time. The run's
questions, a line, a menu or a hidden answer, are built on it. The ladder's handlers are `signal.signal`'s and the loop
has no wakeup, so a Ctrl-C whose handler is due as the loop's wait begins runs at the loop's next wake: the watch's,
every `ASKING_POLL` (0.2 s) while the run lives, its look for a child the terminal stopped ended by an error or not (a
look that fails is said at the end and not made again). A verb that is no run (`aw vault`, `aw host --remove`,
`aw settings edit`, deploy's question where no menu is drawn) reads its answer with `tui/typed.py`'s `read`, through its
`line` at a terminal, in the main thread with Python's own Ctrl-C armed: it waits in a select of `STEP` (0.05 s), again
till the line comes, so that a Ctrl-C due as a wait begins, which a `readline` would take only once a line was typed, is
taken within it. It sets no wakeup and opens no descriptor, so a raise anywhere in it leaves nothing behind.

**What Python and asyncio say.** While the ladder runs, an `Abandoned` that Python drops where it cannot raise one (a
fork's hook) is dropped unsaid (`sys.unraisablehook`, Python's own again once the run has returned), since the run's
end is taken by its wake, and the loop's exception handler keeps the loop's own reports of what the ladder ended or
left - a task destroyed pending, a callback a cut left half done, a body's own callback - off the person's terminal (the
run's text log takes them once there is one). An error of the ladder's own callbacks, a Ctrl-C's stop, the grace's end
or the wake, is never handed it: each says its own at once, in one line of `aw`'s own. Work that will not take its
cancel, still pending once the run has settled, gets one line of `aw`'s own. CPython skips the `finally` around a
loop when a signal's handler raises at the loop's backward jump (on 3.14 for a loop, a `for` as a `while`, whose body
ends in an `if`, the jump from its false branch, asyncio's `run_forever` among them; on 3.13 for `while <condition>:`
too), so an `Abandoned` raised there left the loop
marked running, its close skipped: the drive's next `run_until_complete` was refused ("This event loop is already
running"), then the loop's close, and the run exited 1 with no summary and no end in its record, a Ctrl-Z there
followed by `kill %1` or a `Ctrl-\` there among the ways in (C45). So the drive (`_drive`) closes a loop a raise left
marked running as `run_forever` would have (`_run_forever_cleanup`) before it runs it again;
`tests/unit/test_aw_attached.py`'s ways out of a run hold it with a `run_forever` whose close a raise skips. The
product's own cleanups are kept off such an edge (C56): a loop whose frame a `try`'s `except` or `finally` or a `with`'s
exit holds, where a raise there would leave something behind (a lock held, a child running, the token's delete line
unsaid, a terminal raw), is a function of its own that the `try` calls, so that a raise in it comes out at the call,
which the table covers (`engine/init.py`'s `_ran_of` in the y's phase, `ssh/runner.py`'s `_read_out`, and the others).
Python 3.13, the floor CI runs, has a hole of its own: it leaves out the back edge of a `while <cond>:` loop, an `else`
or none, which 3.14 covers, so `route.py`'s `_run`, `ssh/connections.py`'s `_child`, `runs/ask.py`'s `_line` and the
others whose cleanup such a loop held have it in a function of their own too (`_watched`, `_typed`).
`tests/unit/test_aw_back_edges.py` scans every code object of `lib/claude_vm/` for a backward jump the table leaves out
whose loop such a handler covers, a comprehension's own handler handing on to it included, and names each place that
leaves nothing behind with why (a handler that catches no `KeyboardInterrupt`, a descriptor the process's end closes, a
thread of its own, the machine's helper, `runs.run`'s hold of `TAKEN`, a loop whose signals only set an event), with
how many on 3.13.17 and on 3.14.9; on any
Python a place more fails, and a place fewer fails on the patch release a count was read on and is said on any other (a
later patch may cover an edge).
The sweep of `tests/unit/raises.py` holds the three places where a raise left most behind: `status/reach.py`'s
`end_all`, now inside `proc.py`'s hold, `status/hosts.py`'s reads of every host, and the y's phase of init. Since a mask
is a thread's own, a process whose main thread takes `proc.py`'s hold (`aw status`, the parts' engine)
starts every other thread with the interrupts held off and keeps them so (status's pools and readers, the parts' poller,
the live region's spinner), and a program such a thread starts unblocks them before its `exec` (`proc.unheld`). The run
here takes `proc.py`'s hold too, but its threads that start a program block nothing, as said above: its ladder's
`_held` holds whatever thread a signal is handed to.

**An end at once in the run's thread.** The ladder raises its `Abandoned` wherever the run's thread is when its handler
runs, and on 3.14 a `with` calls its `__enter__` at a point where Python runs one, before the `with`'s exit is armed
(3.13's `BEFORE_WITH` has no such point): a lock taken there was never given back, its next take waited for good, and a
second Ctrl-C there left the run hung, its terminal raw and no end in its record (`TextLog._write`, a record write's
short lock, a section, the run's `stopping` event). So the run's thread takes every lock of its own that is not
reentrant inside the hold (`runs/whole.py`): the ladder's handler hands its `Abandoned` to `HOLD.end_at_once`, which
raises it at once outside a hold and inside one keeps it for the outermost hold's end, once what the hold holds is let
go; a hold in another thread holds nothing, since no handler runs there. The text log's lock, a call's hand-over to its
thread (`_Threads.submit`'s guard and count), a short lock (its in-process lock, its file's descriptor and `flock`,
through the caller's whole `with`), a section's entry and its descriptor's open and `flock`, and the `stopping` event's
lock, set at a first Ctrl-C's stop and at an end at once's wake, are taken so, and a shared entry's count; a section
gives all back with no call before the descriptor's `os.close`, its count lowered, deletions and tests alone, where
Python runs no handler, its entry one of this process's in `_ENTERED` by its file's real path. Two reentrant locks are
taken outside the hold: the display's (`runs/live.py`) and a call's `Future`'s condition, which asyncio takes as it
hands a call to its thread. One an end at once leaves held, the run's thread takes again, so its end is still written;
it blocks only other threads, the spinner, a daemon never joined, and a call's thread, which the run's end leaves to
`_end_now`'s exit once the record is written. A hold around them would wrap every take of the display's, the region's
among them, and asyncio's own hand-over, and buy nothing the run's end waits on. The ladder's own hold counts itself
before it blocks the signals and puts the mask back before it counts itself out. The terminal's hold
(`tui/live_region.py`'s `uninterrupted`) notes each handler before it swaps it, in a loop that ends in no `if`, and puts
them back in a loop run again while one is left. A second end at once while the drive closes the loop is taken as the
first is: the close closes a loop a raise left marked running before it closes it, the drive cleans a stale mark inside
the `try` that catches the raise, and an end at once out of the close's end of the watch or of the loop's close is let
go there, so the other still runs and the run is always recorded, its exit the one its outcome gives. A body's own
KeyboardInterrupt or SystemExit out of either (an asynchronous generator's `finally` as the loop closes, a task it left
behind as the watch's end runs the loop) is kept, the first of them, the other step still run, and, where the body
returned 0 or nothing, read as the body's own raise of it would be: the record says it, and the process ends with the
record's exit, where a call is still in a thread too, so `aw job` and the shell read one exit. A failure the body
returned, as its own raise or an end the run took first, stays the run's end over it, so a late `SystemExit(0)` never
records a failed run `succeeded`, nor a late KeyboardInterrupt a Ctrl-C nobody typed.
A body's cancel of the close's own wait (a `finally` that cancels every task) is
let go as an error there is: the loop is closed and the run recorded. `tests/unit/test_aw_whole.py` raises in each of these at each point where Python runs a handler, one point a
call (`tests/unit/raises.py`), and holds that nothing is left held, the mask and the handlers put back, and the raise
come out; `tests/unit/test_aw_attached.py` holds it at a pseudo-terminal with, for each lock, a stand-in whose
`__enter__` takes it and then sends the second Ctrl-C, with a SIGTERM in the drive's clean of a loop left marked
running, with an `Abandoned` out of each step of the close before the record, and with a body's own KeyboardInterrupt
and SystemExit in an asynchronous generator's `finally` at the loop's close, a `SystemExit(0)` there after a body that
returned 2, a cancel of every task there, and a SystemExit out of the watch's end before a KeyboardInterrupt out of the
loop's close.

`tests/unit/test_aw_attached.py` holds it, with runs in child processes whose bodies start four stand-in Ansible
children (one that ends on SIGINT, one that ignores it, one with a grandchild in a session of its own, one that records
each signal it gets, with when, and ends on none): every way out but SIGKILL, a body's own `KeyboardInterrupt`,
`SystemExit` and `CancelledError` among them, leaves its exit record, its status, the signals each child got, and
nothing running, read once the run has ended and before the test's own cleanup; the ways walk every signal whose handler
is the ladder's as a running body finds them and every outcome. Ctrl-C twice ends the tree from the handler while the
body holds the loop; a call in a thread holds the process no longer than the ladder takes, on a daemon thread that
blocks no signal, a program it starts (`route.py`'s `ssh`) with none blocked, made by the run's thread as it is or while
it holds the signals off (as the program reads its own mask, and on Linux its `SigBlk`), and ended by a SIGTERM; a
SIGTERM the kernel hands that thread while the table is read is handled after the read, a SIGTERM and then a SIGHUP
there in the order they came, one noted in a hold inside another only once the outer hold has ended the tree, and one
during the record of a Ctrl-C's run only after its record, which still says the Ctrl-C; a call in a thread handed
`stopping` has it within a moment of a first Ctrl-C and of a SIGTERM, and at the close of a body that returned; the
close runs a body's generator unheld, a program its `finally` starts with no signal blocked, and for `SETTLE` at most;
an Ansible child started in a shield has its SIGINT once the shield is done, the phase held on a file the test removes;
a SIGTERM after a Ctrl-C whose body returned ends the run within `SETTLE`, recorded as itself; one Ctrl-C at a question
ends the run at a pseudo-terminal, cooked or raw, a question on `/dev/null` or a regular file is refused in `aw`'s own
words, and a second question on a descriptor while the first waits is refused; a ladder that cannot be built leaves no
job; a record that cannot be written is said; asyncio's reports stay off the terminal, an error of the ladder's own
callbacks is said in `aw`'s own words, and Python's unraisable hook is back once the run has returned; the grace, the
stop recorded, one a cancel recorded first kept, a shielded phase, a signal ignored on the way in, and the echo at a
pseudo-terminal after each end; a page's opener meant to outlive the run alive and unmarked after each end; and a child
that asks a question at a pseudo-terminal said within a second, named, given `ssh`'s remedies only where it is `ssh`,
and ended, its run ending with its body's own status: one that reads it (SIGTTIN), an `ssh` that turns the echo off
first as `readpassphrase` does (SIGTTOU), and `route.py`'s `ssh`; and a run at a pseudo-terminal, its terminal its
controlling one, whose child of kind `ssh`, in a group of its own in the run's session, asks nothing for three seconds
starts no `ps`, counted by a stand-in first on its `PATH`.

**A detached run: `detached.py`.** `--detach` is the parser's for every verb whose row says `changes` (16.3), `deploy`,
`login`, `code`, `destroy`, `release`, `init` and `install`, and this module serves them all alike, with nothing of one
verb's: a verb the table marks changing is detachable with no change here. There is no supervisor (T5): the run is the
same program in a session of its own, which makes its own job, takes its own locks, writes its own record and keeps its
own limit.

- **The starter.** The command is parsed, held by the one check, and refused at once where it would be refused, by
  `cli/main.py` and `cli/dispatch.py` as any command is, a fleet that is not there among it; then the dispatch hands it
  to `start(program, verb, run, values, env)` in place of the verb's handler, which builds the run's command
  (`argv_of`: this Python under `-I`, the program by the path `main` was handed, and the printer's words of the same
  values with the run's own `-v` and `--set`, after `--detached-run` and, where it was given, `--attended 1`) and starts
  it through `children.start_detached` (above). Its environment is the caller's, with the program as it was started
  handed on (`printer.handed()`, `AGENT_WAREHOUSE_STARTED_AS`), so that the lines the run prints say it: the run is the
  person's own command, as it would be at their terminal, so the proxy's variables (`HTTPS_PROXY`, `ALL_PROXY`,
  `NO_PROXY` and their lower-case forms) reach it, the one place a proxy that needs a user and a password is given,
  since `network_proxy` refuses one (16.9); the allow list of the MCP server (`lib/claude_vm/mcp/environment.py`)
  stays that server's own. `detach(argv, env)` then reads the pipe for `STARTING` seconds (60): each line the run says
  before it is under way is said again on the starter's standard error as it came, made plain, so that a refusal at its
  locks (which leaves no job), a refusal of its handler's and a line the printer would not write are all said; the line
  `started <job id>` ends the read, and the starter prints the job's ID, then `aw logs <id> --follow` and
  `aw cancel <id>`, each a whole line of the printer's printed by itself, and exits 0. On Linux, where logind ends a
  session's processes when the session ends (its `KillUserProcesses`, asked with `busctl` as a read no run starts,
  `ASKED_WITHIN` 5 seconds at most) and `/proc/self/cgroup` puts the starter in a session's scope
  (`session-<id>.scope`),
  which the run, its child, is in too, it says one line more on its standard error once the run is under way
  (`at_the_session_s_end`): this computer ends a session's processes when the session ends, so this run ends when you
  log out or this SSH session closes. logind is asked before the run is started, so a Ctrl-C while it is asked starts
  no run, and the starter says `the detached run was not started` and exits 130; `busctl` is ended on any end of its
  wait. Where logind does not, does not answer, or the starter is in no session's scope, and on macOS, nothing is
  added. The agents' server puts what the starter said on its standard error, this line among it, made plain, after
  the first line of its run tool's result (`mcp_runs.told`).
  That is all of it (experiment 58, the owner's choice (a)): no systemd scope, no linger, no second way to start
  a run. The run is started by
  `sys.executable`, the environment's `bin/python`, which names uv's minor link of 3.14, so it runs on the patch the
  link names then and keeps it for its life; a Python child it starts later takes the patch the link names then, so
  after `uv python upgrade 3.14` (16.3, `install`'s step 6) one run may span two patches of 3.14, which is safe, one set
  of packages and one ABI, and never across a patch's removal, which nothing in the product does (X20a). A run that ends before it is
  under way ends the starter with its own status, 1 where it said nothing and ended otherwise; with no `started` in
  time, or at a Ctrl-C of the starter's, the run is ended with everything under it (`proc.end`, never its group
  alone), and the starter says so and exits 1, or 130.
- **The run.** `--detached-run` has the dispatch call `begin()` before the handler, and the handler's run goes through
  `runs.run` as any run does, which reads `running()`: the job is made with the starter `starter()` gives and
  `attached` false, whatever the verb gave, once what the verb gives `runs.Draft` as `ready` holds: the vault's key's
  place and mode (`engine/fleet.py`'s `key_ready`, `vaultkey.usable`: the place `open` would take, refused where there
  is none, or its file is no file or is open to another account, nothing of it read and no command run), so that the
  starter says such a refusal, exit 1, and no job is made (experiment 44's P1); the starter: `detach`, or
  `{"kind": "mcp", "server": <id>}` where the agents' server
  named itself in `AGENT_WAREHOUSE_MCP_SERVER`, a job's ID's sixteen hex digits, which `begin()` takes out of the
  environment, with the session's folder the server named in `AGENT_WAREHOUSE_MCP_FOLDER` (16.3's `started.py`), so
  that no child of the run carries either and a value of another form is no server's, and then names the
  program `aw` (`printer.started_as(None)`), so that the record's command and each line the run prints are the
  printer's own form, as a terminal's are, never the program's path; where that server
  also named `AGENT_WAREHOUSE_MCP_CODE`, the write end of a pipe it holds the read end of, which the starter hands on
  where it is one (`handing`: a pipe's write end open past the standard streams, with a server named) and drops from
  the run's environment otherwise, `begin()` takes it out too, closes it to every child and makes it non-blocking, and
  `handed()` is then the run's one writer of a line on it (16.4's GitHub `show`), `Unhanded` where it does not take the
  line whole (the server gone), and GitHub's wait for it says `handed` in the record: the one-time code goes nowhere
else, but under `login_desktop` to the clipboard (card I8); its locks are taken by the run itself
  (C6), so a second run on its machine is refused while it lives and proceeds once it has ended; its text log is opened
  (16.8's text log: `LOG_DIR`'s, or the job's own folder where `LOG_DIR` is empty or the verb gave none), the prune's
  lines said before it, on the pipe; and then `under_way(job)` writes `started <id>` on a line of its own (a newline
  first, which ends a line said without one, so that it never hides the word) and points its standard output and
  error at that log, or `/dev/null` where it has none, so that nothing it says from then on reaches its starter, and a
  starter that has gone is no reason to stop. The live view it draws writes to that log as to any stream that is no
  terminal. From there it runs with no terminal: it asks nothing and takes each question's safe answer (`ask.py`), it
  never changes a terminal's settings, so the echo of a shell it was started from stays the shell's, and it signs in and
  opens pages only where `--attended 1` was given (16.3). It outlives its starter, the terminal its starter ran at, an
  MCP server and an SSH session, but on Linux where logind ends a session's processes, as its starter said; no logout
  is promised. `cancel` stops it as Ctrl-C stops a run at a terminal; a SIGHUP, SIGTERM or SIGQUIT is said as one from
  outside, its record's why and its log's `ended by SIGHUP from outside (the session it was started in ended, or a
  kill)`; a SIGKILL leaves no exit record, and the job reads `lost` once its lock is free.
- **The limit.** The setting `run_detached_limit`, in minutes, 120 by the owner's decision and 0 for none, which a
  verb gives `runs.Draft` as seconds (`limit_of`; `detached_limit` defaults to the setting's default, so a verb that
  gives none is held to 120 minutes), which the run counts itself on the loop's monotonic clock from its ladder's start
  (`attached.run(..., limit=)`):
  `clock_gettime(CLOCK_MONOTONIC)` on Linux and `mach_absolute_time()` on macOS, neither of which counts a time the
  computer slept, so the limit counts time awake only, as experiment 61's interim found across a closed lid. The tests
  hold, with no real sleep, that ten hours on every clock a sleep moves on do not bring the limit and that it comes
  with those clocks held still, which a limit read from them at any interval would not; and, by the source, that the
  limit's one timer is the loop's `call_later` and the loop's clock `time.monotonic` (a relative timer on
  `CLOCK_BOOTTIME` no test without a sleep tells apart). That a real sleep is not counted, and that the limit does not
  come early on waking, experiment 61's night leg showed (eleven sleeps, 32,174 s asleep: a 180 s limit came 180.6 s
  awake after its start, nine hours by the wall). So the record keeps no time of day the run ends by: one written from
  the computer's clock would read a live run as overdue after a sleep. At it the run stops as at a SIGTERM and its
  record says `failed`, the limit as why (the ladder's table above). A run at a terminal has no limit.

**A run over several machines: `fleet_run.py`.** `each(context, machines, body, most, names=...)` starts `body(machine)`
for each machine, by the key its events name it by (its identity, or a VM's stand-in until its join), never more than
`most` at once: the setting `run_forks`, 20 by default as `forks` in the repository's `ansible.cfg`, which `--set run_forks=30`
changes for one run, and which the verb passes. Experiment 62 kept 20 for a laptop driving a fleet, layer 1's form A
unchanged, with two behaviours to weigh, not faults: a machine whose remote task hangs holds its turn until layer 1's
quiet limit of 3,600 s, and after a Ctrl-C that machine's ssh master stays until its remote task ends. The machines
begin in the order given, each as soon as another ends. A
machine's failure, an `Exception` its body raised, is caught and recorded, and ends no other machine; a body that raises
`asyncio.CancelledError` by itself, as a section's wait the run's stop ended does, is that machine cancelled. Once the
run is cancelled (`context.cancelled`), no machine begins: each left is recorded cancelled, "not begun", and those under
way end by their own steps. Where the runner itself is cancelled, at the stop's grace's end or by an enclosing group's
or a timeout's cancel with no stop set, or its own record fails, no machine begins after it, every machine still under
way is cancelled and waited for before it returns or raises, as an `asyncio.TaskGroup` does, so that nothing of the run,
a question among it, runs on past the loop's end. Each machine's end is one `end` event the runner alone emits, with its
outcome and its why (what the body returned where it went well, the error's sentence where it failed); its stage is the
record's rule's, the stage the machine's own last `stage` event named since the job was made, moved to its identity by a
join (`job.py`): what the record keeps in `machine_outcomes`, and what `each` returns, by the machine's key at its end.
A body that emits an end of its own is refused as its error, the machine failed and saying so: the listeners hear the
body's end and then the runner's, and the record keeps the runner's. The body emits its own stages, the first of a
stand-in with its name and before any section for it, and its join; a stand-in's end carries its name (`names`, refused
before anything begins where one is missing), so that one cancelled before its body began is still said and kept by
name. A machine named twice, or a bound under one, is refused before anything begins. `one_at_a_time` is the same with a
bound of one, for the sign-ins, and `status` gives the run's exit status from the outcomes: 0 only where every machine
succeeded, 130 where those that did not were all cancelled, else 1, a machine failed or `declined` (C38's outcome, a
person's answer, which exits 1 as a run declined does) or one it does not know. Whether layer 1 over a fleet is one
Ansible child a machine or one child over every machine, and the bound's default, are experiment 62's (C18).
`deploy`'s provision and configure run their VMs on it (`create.provisioned`, `configure.configure`, 16.4), the bound
read by `engine/fleet.py`'s `forks`.
`tests/unit/test_aw_fleet_run.py` holds it: thirty machines never more than twenty at once and every free turn taken,
and a bound given as five holds five; one that fails leaves twenty-nine done, none of them cut short, and the run
failed; a cancel lets no machine begin, those under way finishing, at a real Ctrl-C too, the run's record then
`cancelled` with every machine's outcome; the runner's task cancelled at each turn of the loop with no stop set lets no
machine begin after it; the runner cancelled, or its own record refused, cancels and waits for every machine before it
raises, the error as itself; the exit record holds thirty outcomes, each with the stage it reached, one reached before
the runner ran among them; a body's own end refused, the machine failed; a stand-in's end kept under its identity once
joined, and by its name where it never began; one at a time never two at once; the exit status from each mix of
outcomes, `declined` among them; and what is refused before anything begins.

**A run as a person reads it: `stages.py` and `model.py`.** A verb declares what its run is made of, and its workstream
writes the declaration: `Declared(title, stages)`, each `Stage` with a key, which the run's events name, the label a
person reads, its `Step`s (each a key and a label), whether its work is each machine's (its rows mark each machine; the
template's and the golden template's are the host's and mark none), and whether it is quiet (counted, and drawn only
once something in it failed). Keys are lower-case words joined by hyphens; a stage declares every step its events may
name, or none. Pure data. A run declares the steps it may run, as its options leave them (destroy's, login's and
configure's `declared`), and a declared step a machine passes over by what the run reads of it ends skipped where the
run decides it, with no begin, so that a step is drawn to come only while the run may still run it (card C60): a run
never leaves a step it passed over drawn as one still to come. `stages.DEPLOY` is `deploy`'s, with 2.x's labels
(`lib/claude_vm/run/recipes.py`): template,
provision, configure, SSH aliases, sign in (Claude, GitHub, Tailscale), editor (the window's ten steps), a quiet
finish, golden template.

`model.Run(declared, now, machines)` takes each event of the run in its own process, `feed(event, now)`, the time given
by its caller, so nothing in it reads a clock, a file or the terminal, and nothing is kept between two processes; it
imports nothing of `tui/`, which draws it. A machine is keyed by its identity (`agent-warehouse-<SMBIOS UUID>`), as
`job.json`'s `machines`, a machine's `end` and layer 1's step events name it: one key for every event of a machine. The
name a person chose rides beside it, as an event's `name` (layer 1's steps carry it) or as the run's machines given as a
mapping of identity to name; the model keeps each identity's name (`names`, `name(machine)`), and a drawer says the name
wherever it says a machine. Every emitter passes the identity: an event whose machine is the name the run keeps for
another key, or whose `name` is another key of the run's, is refused, so one machine is never two rows drawn under one
name. A VM the run is making has its row from its first event all the same, as `tui/run.py` draws each VM by its name
from the start: its events name it by its stand-in key, the first of them with its `name` (or the run's machines given
with it and its name), and the `join` event moves everything the model keeps under the stand-in to the identity, in its
place (`JOINED`): the machine's row in `machines`, its name, its part in every stage and step with their times and
outcomes so far, the order its end came in (`_Book.ends`, which says what of every machine's it reads), the stage it
reached, its waits, its reports, its failures, its outcome, its latest line and its NEXT STEPS lines. So the identity's
events go on where the stand-in's left off, a failure said before the join is not said again at the machine's failed end
after it (B2's rule and the end's "nothing of it failed" read a failure's machine), and nothing drawn changes: one row,
before and after. From then on the stand-in is no key of the run's. The events it reads, their text plain as `emit`
makes it (a tab, a line break and Unicode's format characters stay, and a drawer makes them visible):

| Event | What the model makes of it |
|---|---|
| `stage`, its text a stage's key | No `outcome`: the stage begins. `outcome` done, skipped or failed (with `why`): it ends, and so does whatever of its steps is still open for it |
| `step`, its text a step's key, `stage` its stage | Begins or ends that step as a stage does (one that ends skipped with no begin is passed over, `Part.passed`); its start begins its stage where that had not begun for its machine, never one that has ended for it (its failure and its time kept) |
| `step` that names no stage | A line of a machine's work (each of layer 1's events): kept as that machine's latest line, beginning and ending nothing |
| `report` | Kept whole, in order, to be printed above the region |
| `waiting` | Opens the wait of its machine and its `section`, in place of one open; an empty text ends that wait alone |
| `next` | A line of NEXT STEPS for its machine and `matter`; an empty line removes it |
| `join`, its machine the identity, its text the stand-in | Everything kept under the stand-in is kept under the identity from then on, each in its place (`JOINED`); the stand-in names nothing more |
| `end` | With a machine: its outcome, the stage it reached (`stage`, else its own last `stage` event, as the job's record keeps it), why, and what of it is open ends (done, failed, stopped). With none: the run's end; everything open ends, done where the run succeeded and stopped where it failed, was cancelled or declined, and no event is taken after it; a declined end says no failure |

A `stage` or a `step` is for one machine, or with no machine for every machine of the run: a machine with no part of its
own in a stage or a step reads every machine's part where that began before the machine's own end, by the order the
events came in, so a machine that has ended takes no part in a stage begun after it; its own begin while that part runs
takes the part's start, so its time in the stage goes on. A stage that ended reads failed for a machine where a step of
it failed for that machine, and for the run where one did for any: the failure wins. A wait for the person
is one with no section (a short section's wait, `locks.section`'s, is never for the person); a wait also ends when its
machine ends, at the cancel (`cancel(now)`, when a person stops the run: nobody is asked any more) and at the run's end.
So a clear of one machine's wait, or of a wait with no section, never ends another machine's or a section's, where the
job's record keeps one wait for the whole run. No count of tasks is guessed: a stage or a step is done when its event
says so, and one still open at the run's end is done where the run succeeded and stopped where it failed or was
cancelled: cut short, never failed, since what failed said so itself. An event of a stage the declaration lacks, of a
step its stage does not declare, of a kind the job lacks, an ending other than done, skipped or failed, a NEXT STEPS
line with no matter, a name that is no str, a machine named by the name the run keeps for another key or a name that is
another key, a stand-in's first event with no name (and a stand-in given with none), an event that names a stand-in
joined already, a join with no identity or a stand-in for one, a join of a key that is no stand-in, of a stand-in joined
already or of one the run does not know, a join to an identity the run keeps anything for (two machines would be one
row), and anything after the run's end are refused before anything is kept, the order of the events counted included.
`tests/unit/test_aw_run_join.py` holds the stand-in and its join: a run that makes a VM, its events under the stand-in
from the first, the join, then the identity's, read as one row with its parts, its times and one outcome, equal at each
event to the same run keyed by the identity from its first event; each thing the join moves, in its place among another
machine's, a join to an identity kept in any one of them refused, each refusal leaving the model as it was; the record
across the join, at each event the record of the run keyed by the identity, the VM's name kept in `names`, a section's
wait moved and a stand-in's nameless first wait refused; and the live view through it, nothing drawn twice, its refusal
line and its `-v` lines saying the VM by its name.

What a drawer reads: `state(stage, step)` (to come, running, waiting, done, skipped, failed, stopped), `mark(machine,
stage, step)` and `marks(stage, step)` (each machine's, none for a stage that is not each machine's), `running()` and
`running_stage()`, `seconds(now, stage, step, machine)`, the waits (`waiting()`, `waiting_for_you()`, `waited(now, ...)`
for the person's time), `reports`, `failures` (each said once: a step that ended failed; a stage that ended failed for a
machine with no failure of it said for that machine, or for every machine where none of it was said or where it cut
short a part still open; a machine that ended failed with nothing of it failed before, or where its end cut short a
step still open or a stage in which no failure was said for it; and the run's own `why`, where it ended failed with
nothing failed before or where it cut short a part still open; so a machine that ends failed only because of a failure
already said, a step's of the stage it is in among them, says nothing twice, nor does a run that fails only because its
machines did, with nothing left open), `outcomes` (each machine's), the run's `outcome`, `exit` and `why`, `latest`,
`names` and `name(machine)`, and `next_steps()`: NEXT STEPS by machine, by the name a person chose as `run/next_steps.py` orders by
VM name, the run's own first, then by matter in its order, each line once, through
`lib/claude_vm/run/next_steps.py` as it stands.
`tests/unit/test_aw_run_model.py` holds it with canned runs (one machine, three, one failing in configure, one waiting for
a sign-in, one cancelled), each event's effect, every refusal leaving the model as it was, a run fed by a job's own
`emit`, and each rule above with a test of its own.

**The run drawn: `view.py`.** `View(run, started_at=..., title, log, host, check)` draws the model as the repository's tasks' runs are
drawn, with `tui/screen.py` alone: its lines, palette and cut, and the marks, a report's and a failure's lines, a
report's first sentence and a summary's head and parts (`MARKS`, `report_lines`, `failure_lines`, `first_sentence`,
`cut_head`, `flow`), which `tui/run.py` draws those runs with from there too. `tui/run.py` draws `run/`'s model of
Ansible's tasks, whose counts, bars and windows of tasks the new model has not, so no base class is shared, and an
import of `view.py` loads neither it nor `run/`'s model (`run/model.py`, `run/recipes.py`):
`tests/unit/test_aw_run_view.py` holds it in a fresh interpreter. It gives `frame(now, cols, rows, glyph, color)`: the header (the run's title,
its host beside a second, the clock it started, a dry run), every stage drawn but a quiet one where nothing failed, each
row its mark, its label and its time at the right edge and, where the run has two machines or more and the work is each
machine's, each machine's mark (`alpha ✓ · beta ⠴ · gamma ○`, or their count where they do not fit; a machine that has
ended is to come, `○`, in a stage begun after its end); under the running
stage its steps, and under the stage or step under way each machine's latest line of work (`latest`, where `tui/run.py`'s
window of tasks stood) and each wait for another run's section, with the time since; a wait for you on the stage's row
(a run drawn as its steps, on its step's, the step's label first), with what to do in a few words, whose and since
when, so that it fits 80 columns with one machine: the words the terminal's seam handed for that machine's next wait
for you (`hand`), their first two (`enter <code>`) whole wherever the label and the clock leave room for them (the
stage's label padded less where they need it, down to one space), else what the run waits for, its machine's name it
leads with left out, cut; a long name is cut before those first two, and the clock never; folded to the height as `tui/run.py`'s (the steps to come, then the stages to
come, on a line each); a run of one stage drawn as its steps; and a footer (the run's clock, the stage or step it is at,
waiting for you, stopping once a person stopped it, the log). `title_text(now)` says where the run is, waiting for you, or
how it ended (done, failed, stopped, declined), with no percentage, since nothing counts tasks. `ended_lines(now)` gives a line as
each step (but one passed over, `Progress.passed`: every part of it ended skipped with no begin) and stage ends, and
as each wait begins, for output that is no terminal, in its columns and the order they
happened: a stage of each machine's work is said once every machine of the run is through it or ended (or the run is
over), so a fleet whose machines reach a stage one after another says it once; a wait is said once, with its stage and
step, whose and what it waits for, a wait for you said so (`⏸ sign in / Claude ... waiting for you · alpha: Approve the
sign-in in your browser`), a short section's in its own words. `above(cols, color, waits=)` gives what is said above
the region since its last call, in the order said: each report whole, under its machine, wrapped and never cut, each
failure with where, whose, why and the log, the run's own among them, and with `waits` (where a region is drawn) each
wait for you once, as it opens, whole, under its machine as a report is, its page on a line of its own where its
event carried one; its end says nothing there, its outcome being the step's. The wait a question opens is not said
(`asking`, which `Live.aside` sets): the question is on the screen. `hand(machine, line, doing, cols, color)` is the
terminal's seam: the line said above now as a report is, and `doing` the words of that machine's next wait for you,
which no event, record or log holds. `summary(now, cols, color, next_steps)` gives how the run
ended (done; done with the machines that failed; failed, and where, with the run's own why in place of the clock where
it failed of its own error; stopped, and where; or `declined · <time>`, a run the person declined, its head alone, as
with no ✗ and no failed count), each stage's mark and time with each machine's mark and its steps' times and your time in
them (but a step passed over, which did nothing: drawn `–` while the run went on, it is said in neither), what it
never reached, each machine's reports a line each (the run's own under THIS MACHINE) but what NEXT STEPS
says whole, and the totals; NEXT STEPS itself is the caller's to print after it, as a run of the repository's prints it. No line of a
frame or a summary is wider than `cols - 1`. A machine is said by the name a person chose (the model's `name`), never by
its identity, wherever a machine is said: the title, the marks, a line of work, a wait, a report's head, a failure's
whose and the summary's headings. What the events said is made visible before it is drawn, as every
report: a wait's words, a line of work and a name one line (`text.one_line`: no line break, tab, control or format
character), and each line of a report or a failure visible (`text.visible_text`), its tabs expanded and its blank first
and last lines dropped. Nothing in it prints, reads a clock, a file or the terminal: the caller, the live view, prints
what it gets. Provision's row says no VM ID or address: nothing declared carries them, and the
run's report that the machine is up says its address above and under the machine in the summary.
`tests/unit/test_aw_run_view.py` holds it with canned runs, each timed as the matching run of
`tests/unit/test_run_view.py` and compared with it row for row where the two have the same stages, at every width and
with `tests/unit/vt.py`, which counts no line wrapped at 80 or 100 columns, and each rule above with a test of its own.

**The live view: `live.py`.** A run draws itself, in its own process, from the events it emits: no event file, and no
other process redraws it (following a run from another terminal reads its text log). `Live(job, declared, stream)`, made
in the run's thread once its job exists, listens to the job's events, feeds each to the model at its own clock
(`time.monotonic()`, never the event's wall-clock time) and says the run in one of three ways, decided at its start.
Where the stream is a terminal that can take the region (`live_region.can_draw`), the view's frame is drawn on the
stream through the one live region every live output shares (`tui/live_region.py`'s `LiveRegion`, given a small
`Display` of its own, as the status engine gives it one: a lock, `display()` and the two prompt methods, which refuse,
since a run's questions are asked by a module of their own that steps the region aside): redrawn after each event and
ten times a second for the spinner, the terminal's title saying where the run is, the echo off while it draws and at a
Ctrl-C what the terminal has not read yet kept (`NOFLSH`), where it would throw away a line said above or part of a
frame (keys typed unseen before it are thrown away all the same, by the ladder's Ctrl-C), and for a question the
terminal's settings put back exactly as found; at the run's end `NOFLSH` alone kept on until its summary and NEXT STEPS
are said, and then the settings exactly as found (`LiveRegion.finish(kept=True)`, then `release()`), so that a Ctrl-C
the terminal has not read them by throws none of them away. Each change of the settings is made only while the run is
the terminal's foreground, SIGTTOU held off (`live_region.change` and `put_back`), so that a run a shell put in the
background leaves the shell's settings and is not stopped again by one; and each change back with the run's signals
held off till it is made (`live_region.uninterrupted`), so that a second Ctrl-C, a SIGTERM, a SIGHUP, a Ctrl-Z or a
`Ctrl-\` never leaves it half made. A Ctrl-Z while the region draws (SIGTSTP, at its default) is taken by the
terminal's hold (`live_region`'s `_Hold`): the region erased and none drawn, the settings put back as found and what was
typed unseen thrown away with them (`TCSAFLUSH`), and then the stop; once the run goes on (SIGCONT, a shell's `fg`) the
mode made again and the region drawn below the shell's lines. A `Ctrl-\` while it draws is the ladder's, as SIGTERM;
where its default is in place instead, the hold does the same as at a Ctrl-Z before the quit. A Ctrl-Z or a `Ctrl-\`
held off while the settings go back is raised at its default once they are back, what was typed unseen thrown away
first (`uninterrupted`), as the region's `NOFLSH` kept it from the terminal's own key. What is
said above (`View.above`: each report whole, each failure, each wait for you as it opens) printed above the region
after each event; what a flow hands the terminal's seam (`live.hand(job, machine, line, doing)`: the line said above
the region whole, kept while a question is up, and the region's words for that machine's next wait, the run's
region alone, never an event; `False` where no region is drawn, and the caller says the line as it did, so lines and
`-v` are as they were) - GitHub's device flow hands the line with its code, the page and the count, and `enter
<code> at github.com/login/device` for the region's line (`guest/signin/github.py`'s `DOING`), which a frame, never
the text log, shows; and while it
draws, standard error said above the region too, a whole line at a time, so that the ladder's `stopping` line at a
Ctrl-C, or a warning, never lands inside the region (`live.py`'s `_Above`, whose encoding is the real stream's, read
when asked: a property where typeshed's `TextIOBase` declares an attribute, so the type gate's finding on it is
ignored). Where the stream is no terminal, what is said above and a line as
each step and stage ends (`View.ended_lines`); where it is the run's own text log, as a detached run's standard output
is, what is said above is not, nor each event under `-v`, since the log holds each as its line already. With any `-v`
(`RunWords.verbosity`), each event as one line, its kind,
machine, text and data (`streamed`), and nothing drawn, as any `-v` gives the stream. At the run's own end (the
`end` event with no machine, which `attached.py` emits last, before it puts the terminal back as the run found it, so
that a question that ended with the settings changed leaves them so only until then) the region goes and the echo
comes back, standard error is the run's own again, and the summary is printed with NEXT STEPS after it, whole, in
the `#` block every run ends with (`text.banner`, in the palette's yellow); with `-v`, NEXT STEPS alone. A wait for you
that begins rings the bell, and so does the end. A person's stop (the run's `Context.cancelled`, which the first Ctrl-C
sets and no event carries) reaches the model at the next event or frame (`Run.cancel`), so the footer says the run is
stopping. An event the model refuses (an undeclared step, a malformed end) is said in one line on standard error and
left out: the run goes on, and every listener after the view still hears it. That line and each line under `-v` say a
machine by its name, as the frame does (the model's name for its key, a join's by the stand-in it joins, else the
`name` the event carries), never by its key, a stand-in or an identity, but where no name is known; a join's text, the
stand-in, is never said. Nothing in `runs/` writes an escape
sequence or reads the terminal itself: the region, the palette, the title and the echo are `tui/`'s. The model's
machines are the job's own, `job.json`'s `machines`, by identity, the key every event of a machine names, each with the
name a person chose where the caller gives it (`names`): the record's `machines` keeps identities alone, with their
names in its `names`, and the view says a machine
by its name. A row is keyed by the machine's identity, or, for a VM the run is making, by its stand-in key until its
join: drawn by its name from its first event (from `job.json`'s `making` where the view is made after that event, and
from its `names` where it is made after the join), and
the join changes nothing drawn, one row before and after, the identity's events going on in it. A job has one view: a
second is refused (`RuntimeError`), the first keeping it. What the view says in the run's thread, each event's lines and
standard error's lines above the region, is said whole, a Ctrl-C, a SIGTERM, a SIGHUP, a Ctrl-Z and a `Ctrl-\` held
off meanwhile and each delivered once it is said (`live_region.uninterrupted`, which also holds each of the region's
writes and its count of
the lines drawn): the ladder raises from its handler wherever the run's thread is, and a frame drawn but not counted
would be left above the summary, an erase not counted would wipe lines said above it, and
a line counted as said but not written would be lost. Once a write to the stream fails nothing more is written there,
and a stream whose pipe is broken (`aw … | head -1`) is pointed at `/dev/null`, so that Python's flush at the exit
succeeds and the run ends with its own status. A question at the run's terminal finds the run's view by the job its
`Context` carries, `Live.of(context.job)` (None for a run with no view), and asks inside `with view.aside():`, which
steps the region aside as it does for a prompt: erased and paused, the echo on; after, the echo off again and the region
drawn once the run has worked half a second more. `tests/unit/test_aw_live.py` holds it at a pseudo-terminal, a run made
by `runs.run` in a child process emitting a canned run: each redraw one write, no line wrapped at 80 or 100 columns, the
echo off while it draws and back after a return, a Ctrl-C, a SIGTERM and a SIGHUP, the terminal's settings then those it
had before the run, a report and a failure said above and left there, the stopping line above the region and the footer
saying so, the summary and then NEXT STEPS once; 300 reports said above with nobody reading and a Ctrl-C typed before
the terminal has read any, each still on the screen; a SIGTERM or a SIGHUP at a random moment while events flow, no
frame's remains left and no line said above lost; a
question asked aside, and one that ends with the echo and the line mode off, the terminal as found after the run but
`PENDIN`, which macOS's kernel sets as the line mode comes back on and only a read clears; piped, a line as each step ends, and into a reader that leaves after the first line, the run's
own status; with `-v`, each event a line; in its own process, with a clock of its own, that what a run says off a
terminal is exactly what the view gives after each event, a refused event said once with the run going on, a person's
stop reaching the model, what an event says and standard error's lines said whole with a signal meanwhile delivered
after, a second view refused, a stream gone written no more, and nothing said after the end; and by a scan, that no
module of `runs/` names an escape sequence or `/dev/tty`.

**A question: `ask.py`.** `await ask(context, question, default, choices, hidden, machine=..., enter=...)` asks the
person at the run's terminal, from a verb's body on the run's loop. Every question has a default, the safe answer it takes where it is
not answered, and one without cannot be built (`Question` refuses it, with whatever else is malformed: no words, a
hidden question with choices, a default that is none of the choices, a hidden answer's default that is no `Secret`). It
gives back the default itself where nothing was answered (Enter, the end of the input, Esc at the menu, no terminal),
and otherwise the line typed, the value of the choice picked, or for a hidden answer a `Secret`. It asks only where the
standard input the command was given is a terminal whose foreground the run is (`terminal()`, which a verb that asks,
`init`, decides by too before its run draws anything): anything else (`/dev/null`, a pipe, a file, a run sent to the
background, a detached run, an agent's job) is nobody to ask, and the default is taken, with one line on standard error
that says the question was not asked and what it took; `--attended` changes nothing here. Either way the loop is
given a turn first, so that a report already put on it (`call_soon_threadsafe`, from a thread or just before) is said
before the question or that line, not after it (card L53).
At the terminal, one question at a time (one asked while another is up, by two machines' work at once, waits till that
one has ended), the live view steps aside (`Live.aside`, below), a `waiting` event says what the run waits for, the
keys typed before the question was there are flushed, the question is written to standard output and the answer read,
every read through `Context.typed`, on the loop and never in a thread, so one Ctrl-C there ends the run; never from the
process's controlling terminal opened by its name, and never through `getpass`. Then an empty `waiting` event ends that
wait alone, and a `step` event, a line of the machine's work, says what was answered: the line, the choice's words, or
of a hidden answer only that one was given. A line is read in the terminal's cooked mode with its echo on, and at a
Ctrl-C keeps what the terminal has not read yet (`NOFLSH`), where the terminal would throw away the echo of what was
typed and leave the question's line saying `^C` where `192^C` was typed; a hidden answer the same with the echo off and
without `NOFLSH`: with nothing typed on the screen to keep, each signal key throws away what was typed, as it would;
either question's line is ended wherever the person's Enter did not end it on the
screen, however its read ends (a hidden answer, the end of the input, a Ctrl-C, a SIGTERM), so that what the view kept
while it was up is said from a line of its own; a choice is `tui/choose.py`'s menu where the terminal can draw it
(`choose.can_choose`), picked with the arrow keys through `choose.asked`. **A menu opens on the answer that changes
nothing**, which Enter and Esc then both are: its default, or, where that is none of its choices, "leave it for later",
which the menu adds. Only a question given `enter`, the choice Enter alone takes, opens elsewhere, and Esc is its
default all the same: the only node, storage or bridge the host reports, `none` as the VPN, and GitHub's sign-in right
after Claude's. A line under each menu's question says what Enter and Esc do, a choice's own words
quoted; typed, Enter is what it is at the menu.
The menu's keys are read as a read on the loop gives them (`choose.split` cuts them as `choose.ask` reads them one at a
time), and raw, where Ctrl-C is a byte:
the terminal's settings, its signal keys among them, are put back first and the run is then sent SIGINT, as for a
Ctrl-C anywhere else; where the menu cannot be drawn, the choice is typed, a number, a value or its words, asked once
more where it is none of them, and taken as Enter after a second. A choice's words and its note are one line of
plain text (`Choice`, through `text.one_line`), as the question's own words are: a node, a storage, a bridge or a
machine's name comes from Proxmox or a machine and may hold an escape sequence or a newline, which the menu would
otherwise write to the terminal as it is; the value is given back as it was given. The terminal's settings are put back
as found once each question ends, however it ends, and each change of them, the question's mode and the change back, is
`TCSAFLUSH`'s, as `getpass` makes it: the keys typed before are flushed by the change that sets the mode, never one
typed between a flush and the change, and what was typed at the question and not read (the rest of a paste, the line
after a token, the part of a line a Ctrl-C kept) is discarded by the change back, never left in the terminal's input for
the shell to run once the run has ended. The question's line is ended before the change back, in the question's mode,
whose `NOFLSH` keeps it at a Ctrl-C, and the menu's words above it are written once its raw mode is set, where a Ctrl-C
is a key (`choose.asked`'s `above`); the change back is made with the run's signals held off till it is made
(`live_region.put_back`, inside `uninterrupted`), so that a second Ctrl-C, a SIGTERM, a SIGHUP, a Ctrl-Z or a `Ctrl-\`
ends or stops the run once it is made, never half way, and only while the run is the terminal's foreground, SIGTTOU held
off (`live_region._unstopped`, held and put back by the C call itself, so that a handler raising anywhere in the hold
leaves no signal blocked in the thread for the programs it starts after), while the question's mode
is made at once, where a run in the background waits for the terminal (SIGTTOU), as a question needs it. A run the
ladder stopped puts the settings back once more at its end, what is unread discarded. Before that, on the main thread,
the run's end takes back each terminal a thread of the run lent a child and has not yet given back, lent till it has
(`attached.lent`, the
vault key's command of [§16.9](9-fleet.md#169-fleet--the-fleets-files-the-settings-the-secrets-and-the-fleets-mark)),
its foreground and settings as the lender found them, so that a run ended while that thread is still in its call never
leaves the terminal to the ended child's group; the settings a stopped run then puts back discard what was typed at the
child, as the lender's own give-back does. A Ctrl-Z at a question (SIGTSTP,
at its default) is taken by the terminal's hold as the region's is: the settings put back as found and what was typed
and not read thrown away with them (`TCSAFLUSH`), and then the stop, so that nothing typed reaches the shell's line or
its history; once the run goes on in the foreground (`fg`) the question's mode is made again and its words written again
below the shell's lines, where the answer is typed afresh (`change`'s `back`); a run the shell goes on with in the
background (`bg`) stops at the question till it is the foreground: once it goes on, the hold's own Ctrl-Z raises
SIGTTOU at its default from Python, in a loop (`_once_foreground`), and never leaves the stop to the terminal inside the
change, whose stop the kernel would make again at each SIGCONT without coming back to Python where another thread took
the signals; before each stop it waits a moment (`ENDING_GRACE`), for a kill another of the run's threads took to reach
the ladder, and looks again whether the run is the foreground. A run whose parent is not in its session, its group maybe
orphaned with its shell gone, is never stopped there, since Linux throws that stop away and the question would loop for
good: the change fails with `EIO`, as the kernel's own change fails there. The SIGCONT's own handler never stops the
run: Python runs a handler still due at the first line of another's, so a kill's SIGCONT can come there before its
SIGTERM's handler has done anything. A run the shell ends while it is stopped, at a Ctrl-Z or after `bg` (`kill %1`:
SIGTERM, then SIGCONT), ends at once: the kill's handler raises the end through the stop, and the ladder's end tells the
hold it waits for the terminal no more (`live_region.ending`), so that an end that raises nothing, the run already
closing, stops the question no more either. A `Ctrl-\` is the ladder's, as SIGTERM, what was typed thrown away first.
The edges: at the menu, whose raw mode makes them keys, a
Ctrl-Z and a
`Ctrl-\` are keys it has no use for, and the menu goes on; a key between two questions, or while the region is aside
and no question is up yet, is the terminal's own. A change that a signal interrupts is made again
(`live_region.set_terminal`, which the region's own switch
of the echo uses too): `TCSAFLUSH` and `TCSADRAIN` wait for the output to drain, and a signal whose handler raises
nothing, the run's first Ctrl-C or a resize, ends that wait with `EINTR`.

The live view steps aside for a question as the view's paragraph above says, `Live.of(context.job)` and `with
view.aside():` (`LiveRegion.aside`: erased and paused, the echo on; after, the echo off and nothing drawn for half a
second, `live_region.SETTLE_SECONDS`, so questions one after another show no frame between them). Beside the region,
`aside` keeps what the view would say meanwhile - its lines above the region, the lines of standard error it says above
the region (a line of the ladder's, a warning), and the line of an event it refuses - each with the stream it goes to,
and says them once the question ends, however it ends, in the order they came (and at the run's end, before the
summary, where a second Ctrl-C ends the run with the question still up), so that nothing lands inside the question;
while it is up the terminal's title says the run waits for you, and the wait it opens rings the bell only where the
person has had nothing to answer for `QUIET_SECONDS` (ten seconds, since the view began, the last bell or the last
answer), as a prompt rings it.
`tests/unit/test_aw_ask.py` holds it at a pseudo-terminal, a run made by `runs.run` in a child process asking through a
live view: a yes or no picked with the arrow keys, a choice typed and picked at a terminal that cannot draw the menu, a
choice whose words and note hold an OSC, an erase of the screen, a colour and a newline drawn as plain text (the
screen read back with `tests/unit/vt.py`), two questions asked at once from two tasks, the second drawn only once the
first is answered, a report, a line on standard error and an event the view refuses, each said while a question is up,
shown after it and never on its line, and so when a Ctrl-C or a SIGTERM cuts the question short, the question's line
ended where it was cut and what was typed on it kept there (`192^C`, the keys and the Ctrl-C in one write too) and never
left in the terminal's input, however a run ends the terminal's settings those it had before the run; from an
interactive shell (`harness._in_a_shell`), a line and a hidden answer half typed and then a Ctrl-Z (`fg` bringing the
question back in its mode, its words written again), a `Ctrl-\` or a Ctrl-C, what was typed never on the shell's line
or in its history, and a Ctrl-Z there and then `kill %1` or `kill -HUP %1`, or `bg` and then `kill %1`, the run
ended at once, of the signal, and its lock free for the next; a line, a hidden answer whose characters reach
neither the screen, the record nor
the run's events, two lines pasted at a line and at a hidden answer, the second never left in the terminal's input once
the run has ended, the region gone while a question is up and back after it, Enter taking the default, Ctrl-C at a
line, a hidden answer and the menu ending the run, keys typed before the question not taken as its answer, the run's
summary and 150 lines of NEXT STEPS said with nobody reading and then keys typed unseen and a Ctrl-C, every line on the
screen and the keys never left for the shell, and from an interactive shell keys typed unseen there and a Ctrl-Z in
place of the Ctrl-C, never on the shell's line or in its history, and keys typed while a stopped run winds down never
left either; with
standard input on `/dev/null`, the default at once and the line that says so; and in its own process, every refusal of
`Question`, a question with no default among them, a choice's words and note made plain, two questions asked at once
taking turns, how the menu's keys are cut, what is typed at the menu after its answer never left, a question and the
menu putting the terminal back through an `EINTR`, each change `TCSAFLUSH`'s, a line's mode with `NOFLSH` and a hidden
answer's without, and the settings put back exactly as found, a question's own words written while its mode is up, a
signal landing as a
question ends delivered once its line is ended and the settings are back, a question a shell puts in the background
making no change of the settings there, what the view says kept while a question
is up, a refused event's line among it, or said before the summary where the run's end cuts the question short, and the
bell rung only after a quiet while. `tests/unit/test_live_region.py` holds the region's own switch of the echo to the
same through an `EINTR`, `NOFLSH` beside the echo while it draws and the settings back exactly as found, `NOFLSH` kept
at a run's end till `release()`, a Ctrl-C throwing away what was typed unseen and handing the signal on, no change and
no settings read in the background, a question going on in the background letting an end another thread took land
before its change and stopped there by the hold's Ctrl-Z alone, never by the SIGCONT's handler, stopping no more once
the end came at its first stop, never stopped where its parent is not in its session (`EIO`) nor once it is the
foreground after the wait, a signal landing as the settings go back delivered once they are, a Ctrl-Z coming back to
them, a Ctrl-Z and a `Ctrl-\` at their default taken while it draws - the region erased, the settings put back
as found and what was typed unseen thrown away before the stop or the quit, the mode again after a stop - a handler of
the program's own left in place, the handlers the hold took put back where it ends with the signals held off (a
question's end), and from an interactive shell, nothing typed unseen left on its line or in its history at either, and
300 lines said above the region with nobody reading and then a Ctrl-C, none of them lost;
`tests/unit/test_aw_attached.py` a run started in the background reading no settings to put back, a `Ctrl-\` ending
the run as a SIGTERM does, the tree ended with SIGTERM and the run dying of SIGQUIT, and an end that raises nothing, the
run already closing, still telling the terminal's hold it waits no more. In every in-process test on
Linux, a draining change of a pseudo-terminal's settings made with output unread at its master and nothing reading it
fails the test (`tests/unit/conftest.py`'s `drainwatch`), as macOS would wait there for good, an end of input typed in
a canonical mode echoed as the `^D` macOS echoes for it and Linux does not; off Linux it notes nothing, since
`FIONREAD` on a master there counts what its slave has not read, never the slave's output.
