# 16.10 `guest/` — the helper, the system layer's inputs, layer 2

`lib/claude_vm/guest/` is where what the engine does inside a machine goes: the helper, which is sent to the machine
at each use, and the inputs of the system layer, which Ansible converges as a child with built-in modules
only, and layer 2, the rest of the work, in plain code. It imports `ssh/`, `schema/`, `fleet/` and `runs/` (the one
starter of a child, and the run's directory), and of `vendors/` the verified downloads, the vendored keys, the proxy's
choice and the trust's refusal, which layer 2's install of Claude Code reads its release by, and the one transport,
which layer 2's clones read GitHub's published SSH host keys by; nothing of `engine/`, `cli/` or `control/`, and no pydantic. A plugin
of that Ansible child is the one code of the new engine that imports `ansible`. It lives under `guest/ansible/`, where
the child's own configuration names it.

**The helper, sent on standard input.** The helper is one Python program for a machine's own `python3`, held to Python
3.10 and to the standard library: each use sends it whole on the machine's standard input (an installed copy is the
add-on's, below).
`lib/claude_vm/guest/bundle.py`'s `script(entry, asked)` packs its sources into one text, each defined in memory under
the module name it is imported by, and ends with a call of the dispatcher, `lib/claude_vm/guest/helper/main.py` (`helper
<verb> [words]`), handed the verb, its words and what it is asked, as JSON inside the text and never on a command line.
The text has a marked end (`frame`): a newline, then a line of its own, `MARK` and the script's length in bytes, then
that many bytes. The command line holds the bootstrap alone (`command()`: `/usr/bin/python3 -I -B -c` and `BOOTSTRAP`),
which first prints `STARTED`, a line of its own, so that its caller knows the machine's Python ran (and that `sudo` let
it); then reads standard input a line at a time up to the mark's line, reads exactly the length it says, and executes
that. What comes before the mark's line, a password's line that `sudo -S` was handed and left there, is read and
dropped, never executed or said back: the mark's line is the whole of a line, and such a line holds a newline only at
its end. What comes after the script is the verb's own standard input, which it reads on from where the bootstrap
stopped (`sys.stdin.buffer`), never compiled with the script; no whole script is one line on standard error and exit
status 2, nothing executed. A machine's Python older than the helper's floor, 3.10 (`FLOOR`, the Python
`tests/unit/test_aw_guest_helper.py` runs the script on), is refused by the script's first lines (`FLOOR_REFUSAL`,
written as every Python 3 parses it, and the bootstrap's and the installed program's reads as every Python from 3.4,
the first to take `-I` and `re.fullmatch`), before any source is compiled, since a source of 3.10's syntax fails a 3.9's
parser and a name it lacks fails only when a verb reaches it: one document, the version as three numbers and nothing
else (`{"python": [3, 9, 6]}`), and exit status 3 (`BELOW`); the installed program refuses alike. `remote.py`'s
`helper`, which every caller reaches the machine through, says it as a `NotRun` naming the floor and the version
("its Python is 3.9.6, older than the helper's floor, Python 3.10"), the version said only where it is three whole
numbers, each under 1000, below the floor; status's own probe (`reach.probe_script`) carries the same refusal, read
back by `remote.below`, so `aw status` says the floor too (card J8a). Its verbs are `probe`, status's probe unchanged, with its fixed list of reads, and
`clones` (`lib/claude_vm/guest/helper/clones.py`), the checkouts' writer of layer 2's clones, and `export`
(`lib/claude_vm/guest/helper/export.py`), a save's list of the account's Claude Code sessions, both below, and
`present` (`lib/claude_vm/guest/helper/present.py`), layer 1's states read for configure's decision, below, and the
add-on's `signin-start`, `signin-complete`, `signin-end` and `signin-watch` (`lib/claude_vm/guest/helper/signin.py`),
Claude's sign-in kept waiting on the machine, below, four verbs with their own exit status as the marker's are; and
`claude_sessions_info`, `claude_sessions_copy`, `git_checkouts_info`, `claude_config_info`, `claude_config_carry`,
`git_sync_info` and `git_sync_apply`, the modules of `guest/helper/` by those names, each run by its own `main` against `lib/claude_vm/guest/helper/basic.py`, a stand-in of
Ansible's `AnsibleModule` packed as `ansible.module_utils.basic` (its parameters from what the verb was asked, at the
spec's defaults, refused as Ansible refuses an unknown, a missing or two exclusive ones; `run_command`; `warn`; and
`exit_json` or `fail_json`, one JSON document, exit 0 or 1; an exception `main` raises is one document naming its
type, and the module and line of the last frame it left in the sources the script packs for the verb (its `module`
and `line`, never the standard library's frame below), never its text, exit 1, which the handoff's failure says as
`raising <type> at line <n> of <module>` where the module is a dotted name and the line a whole
number; `run_command` given standard input and answering bytes where Ansible's does), for `aw code`'s handoff, its
carry and its repository sync
([§16.4](4-engine.md#164-engine--the-workflows-one-module-a-verb)); each script packs
its own verb's sources alone (`sources(verb)`, `OWN` naming a verb of the helper's own files, `MODULES` one of the helper's
modules with the module_utils it imports), so that the probe's,
which `aw status`'s rule holds to reads, carries no writer, and a verb whose module the script does not carry is
refused. A verb it does not know, a word too many or an ask that is not a JSON object is one line on standard error and
exit status 2, nothing run. The sources are read by `sources()` and `installed()` alone, through `_files()`, every one
from `guest/helper/` (card K28a moved the probe's three files and the modules there from `playbooks/`), found from the
package's own place, never the working directory; the modules keep their names `ansible.module_utils.<name>` on the
machine. The script defines
`ansible` and `ansible.module_utils` as empty modules, each source put in `sys.modules` before the one that imports it,
so that the probe's own imports resolve on a machine with no Ansible. `aw status` bundles the same three files
with `lib/claude_vm/status/reach.py`'s `probe_script`, which this module neither changes nor imports:
the two print the same document for the same ask. The floor is held by a run, not
a parser's flag: `tests/unit/test_aw_guest_helper.py` runs the script on a Python 3.10 (`python:3.10-slim` under docker
where it is pulled, as on a lane, or a `python3.10` of the computer's, the test skipped where neither is), which
compiles every carried file with its own parser, finds each import in its own standard library, runs the probe and hands
a verb what follows the script; and ruff's rules that would write past 3.10 (UP017, B905) are kept off the helper's
folder, which `lib/**`'s `py313` would otherwise reach; and since a run reaches no more than it runs, Pyrefly reads
the helper's files the type gate holds at 3.10 too (`tests/unit/test_aw_types.py`), where a later Python's name read
inside a function no test runs fails. The rule `aw status` rests on is held over the whole bundle at run time:
the script started by a test-only bootstrap that first sets an audit hook (PEP 578), every program its Python
starts one of `ALLOWED`'s reads or `git_checkouts.py`'s, every file opened without a flag that writes, no file-system
write, no socket made, connected or looked up through, no signal sent and no library loaded (`ctypes`); beside it,
statically, each carried file starts a program only in the functions named with what each starts, those the probe never
reaches among them (`process_argv`, `running_claude`, `overwrites`), and reaches past the machine's files and programs
(a socket, a signal, `ctypes`, by module or `os.kill`) only in the functions named likewise: `alive`'s `os.kill(pid, 0)`
alone, called by `running_claude` alone. Each call is read as it is spelt and as what a name an import bound stands for,
so `from os import kill as k` then `k(pid, 0)` is `os.kill`'s, and no import names a module of them or a name from one.
The audit runs as the test's user, so the probe's root branch - a fork of itself, as root, that becomes the machine's
user for the user's reads (`setgroups`, `setgid`, `setuid`) - never runs under it: that branch is held by the static
rule alone, which names `probe` as starting no program but that fork. The same file holds the script against the
stand-in VMs and through the SSH runner to a stand-in machine, with the sources' syntax and imports and the scan of what
names the folder.

**The helper installed** (card F9, the add-on's: its one use is the reader's key pinned to `probe`, L14).
`lib/claude_vm/guest/bundle.py`'s `installed()` is every verb's sources as one program (`VERBS`), a shebang of the
machine's `python3 -IB` before them: run as `python3 -I -B /usr/local/lib/agent-warehouse/helper <verb>` (`INSTALLED`;
`command(python, installed, verb)`), it prints `STARTED`, reads the frame `entry(words, asked)` makes - the words and
the ask as one JSON document - as `BOOTSTRAP` reads a script, a password's line before it dropped, and hands the verb on
its command line and that document to the dispatcher; it executes nothing it reads, so a key forced to `sudo -n <it>
probe` runs `probe` alone. No verb, a second word on the command line or no whole entry is one line on standard error
and exit status 2. The system play installs it under common's part: the folder `/usr/local/lib/agent-warehouse` and the
file, root's, mode 0755, its content the text of the file `lib/claude_vm/guest/system.py`'s `variables` writes beside
the play's variables, read whole by the play's one lookup of it (`system_helper`, its path, in `NAMES` beside
`lib/claude_vm/guest/wiring.py`'s; a `LOOKUPS` entry), never the text itself in the variables, whose writer would refuse
it wherever a secret of the run is a word of it, and never shown by `--diff`; `guest/desired.py`'s `version()` holds the
files it is made from (`bundle.installed_from()`) and its row of the play reads the file and the folder, so a release
whose helper differs, or a file changed on the machine, runs layer 1, which replaces it. `remote.helper` and
`states.read` take the run's `Installed` (path, digest, owner: `remote.Installed()`, the release's own), made once for
the run like its `Password`: on the first call for a machine it reads, as the machine's user, `READ_INSTALLED`'s line -
the file's SHA-256 where it and its folder are root's and no group or other may write them, and every folder above up to
`/` is root's and no group or other may write it but under the sticky bit, each by `lstat`, so no link is followed and
none but root may swap a folder after the read; `missing` or `not held` - and runs the installed program where that is
this release's digest, under `sudo -n` as before for a root read, within the call's one `limits.seconds`; anywhere else
it sends the script, said once by a `step` event (`helper: sent`, why: not there, not this release's, not root's alone,
not read). No workflow of 3.0 hands an `Installed`: the base sends the helper as it always does, and the add-on's reader
is its caller. The read is a session of its own, so an `Installed` never serves a key with a forced command, whose
command replaces whatever the session asks: L14's key forced to the installed program runs that program and no read
(L14's Note). A machine configured by 3.0 has no file, and is sent the script until base-next's first configure installs
it; an adopted machine never has it (decision 8): its profile sets the play's own option `system_install_helper` false,
which leaves both tasks out, so it is sent the script. `tests/unit/test_aw_guest_remote.py` holds the read on a
configured stand-in, once a run, and each refusal; `tests/unit/test_aw_guest_helper.py` the program; `molecule/system/`
its owner, mode, digest and replacement.

**The read job's key** (card L14, X23b; `lib/claude_vm/guest/reader.py`). The status read job reaches a machine by a
key that reads and runs nothing else. On an adopted machine, which holds no installed helper, the key's line in the
account's `authorized_keys` is `restrict,command="exec /usr/bin/python3 -I -B -c '<gate>' <account> <projects
folder>"` (`adopted_line`): the gate (`code(pins)`) refuses a command after the host (`SSH_ORIGINAL_COMMAND`) and a
terminal, reads `<length>\n` and then that many bytes, within `BOUND` and a `SECONDS` alarm, and runs them only where
their SHA-256 is one it pins: the release's pinned probe, `bundle.pinned()` (`pinned_digest()`), whose words are the
line's and whose input comes after it. Each refusal is one line, `aw-gate: refused: <why>`, and exit status 3, nothing
run. On a VM the line is `restrict`, its shell refusing a command after the host, then `exec /usr/bin/sudo -n
/usr/bin/python3 -I -B /usr/local/lib/agent-warehouse/helper probe <account> <folder>` (`vm_line`), which the one
sudoers rule `sudoers()` allows in plain words, no digest. Either probe is the held one,
`lib/claude_vm/guest/helper/held.py`: the account and the folder from its words, every path fixed there as status's
own defaults (`hold`), and from its input only `TAKEN`'s nine - booleans, a timeout of 1 to 20, at most 64 public
keys of any type status lists (`KEY_TYPE`, `guest/keys.py`'s) for the list and as many for the controllers (card J13a),
apt's cached answer, Remote Control's unit by the name the settings give, held to a unit name's pattern (`UNIT_NAME`)
and only read, and the read job's `read`: the fleet's ID, the controllers' and their probe keys (card L84) - anything
else refused before
anything is read, in one line and exit status 2, so the key reads no file its words and input do not name. The pinned
script reads its input inside that refusal (`held.run`), under an alarm of `INSTALLED_SECONDS`, and the probe's run is
under one of `RUN_MOST`, past its longest read. The installed program takes the probe's two words alone as the held
probe (`HELD_ARGV`), and reads what comes before its frame within `BEFORE_MOST` and the frame within `ENTRY_MOST`, under
an alarm of `INSTALLED_SECONDS`. `status/reach.py` sends a reader's machine `ssh -T` with no command, its input
`reader.sent(...)`: the pinned script framed by its length then the nine inputs, or the installed program's frame of
them. A controller writes an adopted machine's line on the person's account at its proof in the hand-over, and again
at each configure it runs (card L84, [§16.11](11-control.md)): `keylines.add_reader` sends `keylines-add` with `reader`
true, which takes only the line `adopted_line` writes for the account asked: the gate's own text (its digest held
with the pins taken out, `GATE`), the product's comment after the key. It holds the line where it is the first of its
key's lines sshd reads; else it takes the key's other lines out of the first file and appends it there, saying how many
of those were no read job's line (`narrowed`, an owner's change, which the proof and configure say); a copy commented
out is the owner's no. A release, and a hand-over undone after the proof (`adopted.Over.undo`), take it out by its
comment (`keylines.read_lines`). Status names none of them among the keys no list names by its key and shape, never
its comment: a line whose key is a probe key the fleet's record keeps of its controller or an active one
(`records.Controller.reader`, kept from the store step's answer, `bootstrap.probe_line`), in the exact shape the helper
takes (`keylines_read.read_line`, the pins alone varying), naming that fleet and controller; any other line that copies
its comment is named (`status_probe.authorized`). The keys are read, held or not, only where status asks them (its
access section). An account or folder the gate's words refuse (root, a word not plain)
is no machine to read: the proof and configure say so and hand it over, or leave it, unread. Until a machine's next deploy at the
controller the gate refuses a newer probe, and status says one line, `not read: the read job's key on
<name> pins another release's probe`, naming `aw deploy <name>` (`status/model.py`'s `UNPINNED`). `tests/unit/test_aw_guest_reader.py` holds the gate's exit paths, the held
probe's refusals, the lines and the reach; `test_aw_guest_helper.py` the installed program's bound and limit;
`test_aw_keylines.py` the line's add and its finding for a release.

**What a VM a controller makes holds for the read** (card L93, X5's find 9). A controller's configure of a VM, once its
home is read, makes the read job's account on it (`configure.Configuring._vm_reader`, `guest/account.py`'s `reader`):
the helper's `reader-make` as root through layer 1's login, which makes `aw-reader` as `account-make` makes `aw-auto`
(below), its rule `sudoers()` of the VM user and the workspace alone and its keys exactly the probe key's `vm_line`, the
probe key's public line the one the host carries (`fleet.Host.reader`, card L84). The helper cannot import
`guest/reader.py` on a VM, so it writes the rule and the line itself (`reader_rule`, `reader_line`), held to them word
for word; it refuses to make `aw-reader` with no rule given (its `Named` is not `wide`), and takes the rule as read only
where `sudo -l -U aw-reader` lists that one grant and no other (`granted`, review 730's L1). Each configure there makes
it whole again, so a VM user or workspace that changed is pinned anew. The hand-over makes it too
(`control/machines.py`'s `_reader_made`, after the fleet key's line and the cloud-init keys), with the probe key's line
the bootstrap's record keeps (`bootstrap.probe_line`) and the workspace configure reads (`vm_projects_dir`, else
`projects` in the VM user's home from `getent`), so a VM handed over is read from the controller's first read (review
730's M1); one not made stops the hand-over at that VM (`UNREAD`), which control run again goes on from. The retire
removes it (`machines._reader_dropped`, step 8, [§16.11](11-control.md)): the helper's `reader-drop`, `account-drop`'s removal
of `aw-reader` (its rule and keys first, then the account, read back), refusing one agent-warehouse did not make. A VM's
first boot cannot carry them: Proxmox's cloud-init makes one account, `ciuser`, with the keys `sshkeys` gives it, and
anything more would be a snippet file on a storage, which Proxmox's API does not upload. Where the gate's words refuse
the user or the folder, configure and the hand-over say so (`READ_UNTAKEN`) and the VM stays unread; where `reader-make`
is refused, configure fails the VM (`UNREAD_LINE`, naming `aw-reader`). Status at a controller reads a VM as `aw-reader`
(`cli/status_given.py`'s `readers`), and a refusal of the read job's key is said as `not read: it refused the
controller's read job's key as aw-reader`, its way the configure that makes the account, never `vm_user` or
`vm_ssh_public_keys`; where the gate's words refuse the VM user or `vm_projects_dir` (the VM block's `projects_dir`,
which `status/found.py`'s `ssh_found` keeps in a refused read's part, a relative one refused as configure refuses it),
it says no configure makes the account there (`status/model.py`'s `READ_UNTAKEN`, review 730's L2, 739's L1), and a listed machine's names its own account, the
configure that puts its line on again and a copy commented out, the owner's no, which that configure leaves
(`READ_DENIED`). `tests/unit/test_aw_made_vm_read.py` holds the verbs, the engine's asks, configure's step and status's lines;
`test_control_reader_account.py` the hand-over's and step 8's; `test_aw_configure.py` the whole configure at a
controller; the `controller` scenario its deployed VM read inside, then `reader-drop`, on a real `sshd` and `sudo`.

**A helper verb run on a machine.** `lib/claude_vm/guest/remote.py`'s `helper(job, target, verb, words, ...)` is the one
way the engine sends a program to a machine: it sends the script, or, where the run's `Installed` is usable, runs
the installed program given the verb and sends its entry; then `stdin`, the verb's own input, after its
marked end, over the SSH runner ([§16.6](6-ssh.md#166-ssh--the-runner-over-openssh)), under the runner's limits (`limits.seconds` the call's whole time, a
second session's and the parse of the answer included), and at most `LINES` (4096) lines where the limits set no bound
on them; so no word of the verb's, nothing it is asked and nothing of its input is ever on the argument list of the
`ssh` child. As root (the default) it goes through `/usr/bin/sudo` by its path, under `/usr/bin/env LC_ALL=C` so that
sudo's words are its own: `sudo -n` first, and only where that is refused for want of a password - a line of its
standard error that is sudo's `sudo: a password is required` or sudo-rs's `interactive authentication is required`,
Ubuntu's sudo from 25.10, under either name it says itself by - and the run's `Password` gives one, a `Secret`, a second
session with `sudo -S -p ''`, held ([§16.6](6-ssh.md#166-ssh--the-runner-over-openssh)'s `hold`), started by `/bin/sh` saying first the process it then becomes, sudo
(`PROCESS`, `exec`): the password's line alone, then nothing until the bootstrap's line says the program runs, within
the time to say anything and two seconds (`REFUSAL_GRACE`) before the call's end, where standard input is closed so that
sudo says its own refusal in time, and only then the script and the verb's input. No line of the script is ever read by
sudo as a password. **A wrong password costs one failure and ends the call at once** (card J22, from X77's point 5):
sudo 1.9 says `Sorry, try again.` on its standard error after a wrong password and asks again (sudo-rs says
`Authentication failed, try again.`, `ASKED_AGAIN`), and its second read is a second failure where PAM counts them
(pam_faillock) however it ends - the input's end, SIGTERM, SIGHUP and SIGINT each count it, measured on Ubuntu 24.04's
sudo 1.9.15 and pam 1.5.3, where an SSH login does not clear the count, so a second wrong run would lock an account at
`deny=3`. So where that line comes before the bootstrap's, the process the shell named is ended by SIGKILL, which it
cannot catch, from a connection of the account's own (`_end_sudo`, `END_SECONDS` at most), while its second read waits
on the input the session still holds; then the session ends. Where the kill does not say it ended sudo (its own exit
0) - its connection failed or took past `END_SECONDS`, or a sudo kept the account from signalling it - sudo reads its
input's end once the session closes it, a second failure, and the outcome says so (`NOT_ENDED`), sudo's words after its
asking again kept (`not_taken`). A machine whose sudoers changes `badpass_message` or sets `insults` says another
line, and its wrong password costs two, the session ending by the call's time as before. `aw status` sends a VM its
password the same way (`lib/claude_vm/status/reach.py`, card J22a): its line alone, the probe's script only once Python
says it runs (`held_bootstrap`), sudo ended at its asking again by the same words (`ending`) from a connection of
status's own, as the VM user, to its own process by the number its shell said. The VM's row says sudo refused the
password, not sent again this run, and that sudo was not ended where the kill did not land (`reach.NOT_TAKEN`,
`NOT_ENDED`, short, before sudo's words so that the row's cut ends those alone), sudo's words struck as the held session
strikes them (`sudo_said`, `forms_of`; an end that begins a form where they came near status's bound, `ERRORS_KEPT`); a
run reads a VM once, so the password is sent to it no more in the run. And
where it was sent and the bootstrap's line never came, however the session ended (by itself, at sudo's asking again,
by the call's time, cut or not reached), the machine's `Password` is marked refused, and the run sends it to that machine
no more: that call's outcome says so, once, and every later one takes `sudo -n`'s refusal as it is, since a password sent
on every read could lock the account where PAM counts the failures. A right password that sudo is slow to take is so
withheld too: it costs
a read, never the account. The run's first send settles it: calls side by side wait for that send, within their own
time, and then send it only where sudo took it. `Password(source)` is made once by a run for a machine and handed to
each call on it: its source is asked at the first call that needs it, and never again. Where sudo asks nothing, no
password is sent. The password is
read from its `Secret` by the runner alone, to send it, and by `remote.py`'s `forms_of` alone, once a run at its first ask
(`REVEALS`; and by `aw status` for a password a VM's sudo did not take), to make the forms a machine may say it back in, each a `Secret`: as sent; as the runner reads it, plain
(`text.plain_text`) and stripped; one plain line; JSON's escapes, in ASCII and not; and a C string's and a shell's
backslashes (`printf %q` of printable text). Each is put as its mark (`secret.struck_all`) wherever a machine says it
back: in what it said on its standard error, and where that came within 1 KiB of its bound (`CUT_NEAR`), an end of it
that begins a form (`secret.struck_end`), where the runner's cut may fall partway through the password; in every line
before it is parsed (a number said back is then no JSON, and the answer refused whole), in every string and key after,
and in why the call was cut. Not struck: a number a machine spells another way, a password split across lines or written
in another escape (`printf %q`'s `$'...'` of a control character, a URL's); nothing else secret follows the helper, so
`stdin` is bytes and never a `Secret`. What comes back is an `Answer` - the verb ran (its line of the bootstrap's came:
what a shell printed at login before it is dropped, as the bootstrap drops what comes before its mark) and ended by
itself: its exit status, each line after the bootstrap's parsed as JSON, NaN, Infinity, a number past a float and a
nesting past 64 levels refused, every string in it, keys too, made one plain line (`text.one_line`), and what it said on
its standard error as one plain line - a `NotRun` - it never started, no line of the bootstrap's: sudo refused it, marked
where it asked for a password, or the machine's interpreter could not be run or ended before that line; or its Python is older than the helper's floor, above - or a `NotAnswered`: not reached (ssh's 255, or nothing said within its
time), or out of its time, its answer's parse too, ended with what the run started for it, the lines it sent before kept
where every one parses within a second; or more than it may send, in bytes or in lines, or a line that is no JSON,
refused whole. A helper verb's `NotRun` as root where sudo asked for no password is said by `step.not_run` as not run
as root, in the machine's own words, a password held or not, since sudo's own refusal and an interpreter that ended
before its first line read alike; it names the vault only where sudo asked for one and none is held; a root step's
command (`run_as_root`) meets sudo's own refusal as its own exit status. `lib/claude_vm/guest/states.py`'s `read(job, target, parts, settings=...)` runs `probe` for the parts
asked (`system`, `claude`, `github`, `work`, `tailscale`) and returns `lib/claude_vm/status/found.py`'s records
of its answer (`ssh_found`), the parts not asked left out, so that a layer-2 step and status say each state by one
definition, which `tests/unit/test_aw_status_roles.py` holds to `tests/unit/status_roles.json`, the 2.x roles' answers
on the same states, frozen at their last commit (no role runs since K28), but for a login gh holds whose check
failed, which the roles said as signed out and status says as layer 2 does (live check F15); GitHub's refusal is
`HTTP 401` alone for
layer 2, the sign-in and `aw status` alike, one `REFUSED` in `lib/claude_vm/status/lines.py`; `settings` is one machine's in the shape status keeps, the probe's ask under `asked`. It runs as root only where a part root reads is asked
(Tailscale's), and where sudo refuses, as the machine's user once more, within what is left of `limits.seconds`, root's
part said not read, as `aw status` does; every other read is the user's, with no `sudo` at all. found.py is
reused as it stands, one name taken from it, and no module of Ansible is loaded.
`tests/unit/test_aw_guest_remote.py` holds it on F30's stand-in machines: each bound, each refusal and each answer
above, the tree of a verb out of its time ended (`claude_vm.proc`'s), the command line held to the bootstrap with every
canary of a verb's words, its ask, its input and the password in no word of `ssh`'s and no file of the machine's,
`sudo`'s rule call by call, a wrong password sent once however its session ended and however many calls were under way
side by side, one failure counted and the call ended at once where sudo asks again (the stand-in `sudo` keeps each
failure in its machine's `failed.log`, as pam_faillock counts them), and on a real Ubuntu 24.04 container with
pam_faillock at `deny=3` two wrong runs, and two wrong `aw status` reads, leaving the account unlocked and a third run
locking it, a kill that does not end sudo said so, status's wrong password one failure on its stand-in machine, a
password a stand-in `sudo` says back in each form above, a quote, a control character and a space at its end among them,
and cut by the bound five bytes in, in no field of an outcome, of the states' record or of the job's folder, nor on
status's row (cut at its own bound, `ERRORS_KEPT`), status's kill held to the last process its shell named and to sudo's
asking again as a whole line, a `.bashrc` that prints, the states equal to `found.py`'s records of status's probe on the
same machine, and a layer-2 step that asks whether Claude is signed in, in a Python of its own, with no Ansible loaded.

**An adopted machine's marker** (card J5). A machine the person lists is adopted, never owned, and says so in one
file, `/var/lib/agent-warehouse/adopted`: three lines, each ending in a newline, `adopted as <name> on
<YYYY-MM-DD>`, `fleet=<id>` and `controller=none` or `controller=<id>`, and a fourth, `configured=<YYYY-MM-DD>`, once
its first whole configure in that fleet succeeded (card J7e, 16.4), printable ASCII, at most 4096 bytes.
`lib/claude_vm/guest/marker.py`'s `render(name, date, fleet, configured)` makes it, `controller=none` always (the base's;
the add-on writes a controller's ID); `parse(data)` reads it with `fullmatch` and `lib/claude_vm/schema/patterns.py`'s
patterns - the name as a VM's (`vm_name`), the day (`date`), each ID a UUID in its lowercase canonical form (`fleet_id`),
the fourth line's day a real one - and gives its two fields, `Fields(fleet, controller)`, with the days of its first
and fourth lines beside them (`adopted`, `configured`; equality leaves them out), the first line being information
alone, or `Unreadable("content")` for any other bytes: the one line the branch `feat/machines` wrote, and a newer release's marker this one cannot parse, among
them. Either carries the SHA-256 of the bytes it was read from (`digest`, card J6a's), which its equality leaves out:
the token a decision is made on (16.4), so that a marker changed after its question never matches it. It is read, written and removed by three verbs of the helper, `lib/claude_vm/guest/helper/marker.py`, its read in a file of its own, `marker_read.py`, which the verbs carry before their own file (`bundle.NEEDS`) and aw status's probe carries too (card J21), sent by
`remote.py`'s `helper` alone, with its bounds and its `sudo` rule, under a wall clock of 20 seconds (`LIMITS`); the
marker's bytes to write are the verb's standard input, and nothing variable is on a command line. `marker-read` runs as
the machine's account, no `sudo`: it `lstat`s the name alone, never walking the folders above it, since under
`/var/lib` only root makes or replaces them and root can make its own marker say anything; a missing folder or name is
absent; anything but a regular file of root's that root alone may write, at most 4096 bytes, is unreadable, the name
never opened; otherwise it opens it with `O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_NOCTTY`, confirms with `fstat` that it
is the same file (else `changed`), and reads at most 4097 bytes. Its one line is absent, unreadable and why - `link`,
`fifo`, `directory`, `char-device`, `block-device`, `socket`, `not-a-regular-file`, `not-root-only`, `permission`,
`too-big`, `changed`, `io-error`, and no other - or present, with the bytes in base64. `marker-write` and
`marker-remove` run as root (`as_root`): the write makes `/var/lib/agent-warehouse` root:root 0755 where it is missing,
its mode set explicitly whatever umask `sudo` hands over (a missing `/var/lib` is refused, `ENOENT`), opens it with
`O_NOFOLLOW` (a link or a file there is refused), writes the marker to a temporary file beside the name (`O_CREAT |
O_EXCL | O_NOFOLLOW`, `fchown 0:0`, `fchmod 0644`, `fsync`), renames it over the name and `fsync`s the folder: a link or
a FIFO at the name is replaced, never written through, a directory there refused, and the same bytes already there,
root's at 0644, are `changed: false`; of two writers, the last rename wins and neither leaves half a file. The remove
unlinks a regular file and nothing else; neither deletes anything but its own temporary file. Their exit statuses: 0
done, 4 something at the name or the folder's place that may not be there (a directory, a link, a file, a FIFO, a
device, a socket), 5 the write failed (an errno's name), 6 a bad request; and each verb ends itself after 5 seconds
with 9 and no line, its signal's handler first unlinking the write's temporary file where one may stand (`PENDING`, the
folder's descriptor and the name), since `os._exit` runs no `finally`. On this computer a read is `Absent`, `Fields`, `Unreadable(reason)`
or `NotReached(why)` - the session failed, timed out (the wall clock, or the verb's own 9: `"timeout"`), broke a bound,
or answered anything but its one well-formed line - which is never taken for absent; a write or a remove is
`Done(changed)`, `Refused(status, reason)`, `SudoRefused(said)`, sudo's own words as `remote.py` gives them, or
`NotReached`. What reaches a person is an ID held to its pattern, a reason of the fixed lists, sudo's words, or
`remote.py`'s sentence or ssh's or the machine's words made one plain line, never a byte of the marker. `write` refuses before anything starts bytes that are not three
lines naming no controller. A test names a folder that stands for `/` and the owner's uid and gid (`stand_in`), which no
code of the product passes. A fourth verb of the same file, `base-read` (card J8), reads as the account what layer 1's raw
base check reads of a VM (`playbooks/system.yml`): the `ID` and `ID_LIKE` words of the first of `/etc/os-release` and
`/usr/lib/os-release` that is there, `uname`'s machine and the bits of its Python's userland, one line; `marker.base`
holds each word to its pattern and `base_refusal` says, worded for a machine, why configure can never run there: no
Ubuntu or Debian family (Raspberry Pi OS 64-bit is `ID=debian`), a machine but `x86_64` and `aarch64`, layer 1's two
(a stand-in machine on a Mac says `arm64`, which the tests' kit gives as `aarch64`), or a userland that is not 64-bit. The add-on's three
verbs of the same file (card L20) change the marker where two parties may write it, a person's computer and a
controller: `marker-look`, `marker-swap` and `marker-drop`, each as root. Each walks from `/` a folder at a time - `var`,
`lib` and `agent-warehouse`, each opened relative to the last with `O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC` and each,
`/` too, root's with no group or other write bit - refusing a link (`linked-folder`, a word apart from a link at the
marker's name, `link`), a file (`not-a-directory`) or a folder another may write (`unsafe-path`) on the way with 4; `marker-swap` makes the last folder as `marker-write` does, an
`EEXIST` at its `mkdir` taken as another writer's folder and opened with the same checks (experiment X75's B3 to B5).
It then takes an `flock` on the marker's folder, held for the comparison and the change, and says what stands at the
name as a token (`token`, the one J6a's `token_of` gives a decision): `absent`, `sha256:<digest>` of the bytes read
(a marker's, or bytes that do not parse), or `unreadable:<why>` - the read's reasons, or the walk's - the name looked
at three times in all where an honest replace lands between its `lstat` and its open. `marker-look` answers
that token (a folder in the way is `unreadable:<why>`); `marker-swap` writes its standard input as `marker-write` does
and `marker-drop` unlinks a regular file, each only where the token now equals the one it was asked to expect, the
token of the read whose outcome the person or the run was shown, and otherwise changes nothing and exits 3 with the
token now there (`Differs`): without the lock two writers that read one token both passed in every trial (X75's B1).
Under the lock each first unlinks a temporary file of a marker's write of the exact shape `.adopted.<pid>.<hex>` whose
process is gone, which a SIGKILL before the rename leaves for good and no reader opens (X75's C1). On this computer
`swap` and `drop` take the read shown and refuse before anything is sent a token that is not that read's;
`any`, the one token that names nothing, is taken only after `Unreadable(permission)` or `Unreadable(not-root-only)`,
reads the account could not make that root may see otherwise: `marker-look` is asked first, the run says what root
sees (`said`, in `described`'s words) before the write, and the write expects that token. The decision made from the
outcomes is card J6's. Every write of the add-on's is to go through these: the hand-over's at the person's computer
swaps, with the token of the plan's own read (card L20b, `control/adopted.py`, the one module of `control/` that swaps a
marker, [§16.11](11-control.md)); configure's `_finished`, deploy's adopt and `aw release` write and remove the marker
by `marker-write` and `marker-remove`, with no token to compare, at a computer and at a client alike (card L44 runs a
client's release at the person's computer and routes none of them; a client's adopt is card L44b's), and since card L20e
each takes the folder's lock too, so that a plain write waits out a swap's comparison and change and never lands between
them (review 616's L1). A release's removal is guarded by its run lock instead: the take reads the marker again under
the lock and refuses a changed one, and the removal reads it once more and removes only the one the release read (the
run lock, below). Once a change is made, a failed `fsync` of the folder after it still answers that it was made.
`tests/unit/test_aw_marker.py` and `tests/unit/test_aw_marker_swap.py` hold it on F30's stand-in machines and in their
own process; the `marker` scenario holds root's half
([§11.3](../testing.md#113-the-playbook-scenario--just-test-system)).

**A machine's run lock** (card L20a, the add-on's; taken by every run since card L20e). A run that changes an adopted
machine for minutes holds it against another party's take by a second lock, never the marker folder's (one lock for both
made a run's own marker write wait on itself, experiment X75's A5): `run-hold`, the helper's verb in
`lib/claude_vm/guest/helper/runlock.py`, walks from `/` to `/run/agent-warehouse` by the marker's own walk
(`helper/walk.py`, which both carry: a linked folder `linked-folder`, the folder gone at a reboot), opens `run.lock`
there - a regular file root's alone that no group or other may write, never through a link (`link`) - and takes an
`flock` on it as root: at once, or where asked to wait once it is free, its holder said first (`{"waiting": ...}`). One
that does not wait is refused with 3 and whose run holds it (`{"error": "held", "by": ...}`), from the `{"fleet", "run",
"since"}` the holder writes into the file. Held, it says `{"held": ...}` and keeps the lock while a line comes on its
standard input's descriptor, read below the bootstrap's buffer (so nothing is sent after the script until its first
answer), within each lease, giving it up at the input's end or once a lease passes with none (7), its holder cleared
either way: sshd's defaults let a frozen computer's session stand for hours (X75's A7), a lease freed it in 8 s (A7c).
On this computer `lib/claude_vm/guest/runlock.py`'s `take` runs it over a session of its own, held (`remote.py`'s
`held`: `sudo -n`, a login shell's lines before the bootstrap's dropped; or the run's password sent once by `helper`'s
own second session, `_admitted`, so that a wrong one costs one failure, sudo ended at its asking again) and gives a
`Lease`, which sends a line every third of the lease (30 s), calls `lost` where its session ends before `release`, and
frees the lock at once where the session dies (A6). Its first answer is waited for `SECONDS`, and a take that gives no
Lease, cancelled too, ends its session; what the machine says of whose run is held to run-hold's words. A take that
waited compares the marker again under the lock: its compare-and-write expects the token of its read before the wait
(A3, E2). `tests/unit/test_aw_run_lock.py` holds it in its own process and on F30's stand-in machines, and
`test_aw_marker_swap.py`'s table holds the walk for both verbs.

Card L20e has every run that changes a listed machine take it, by `lib/claude_vm/engine/runlocks.py`'s `Held`, at its
decision to change that machine and before its first change, and hold it to the run's end: deploy's `adopting` for
each machine it neither refuses nor leaves (a controller's DEPLOY job runs the same walk, with no terminal), login's
start for each machine it signs in (`deciding`), and `aw release` before the machine's first step (and before the
controllers' key lines it takes out alone where a run with no terminal refuses the rest); at a client the release runs
at the person's computer under the same take (card L44). A run takes its machines' locks in one order
(`runlocks.ordered`, which deploy's `adopting` and login's `_decided` walk): by the machine's own host key, filed in the
product's known-hosts file, which every fleet that reaches the machine reads alike, so two runs that name the same
machines in two orders, of one fleet or of two, never each hold one the other waits for; a machine with no key filed yet
(a first use at a terminal files it during the walk) comes after them by its name in this fleet, an order within one
fleet alone. A take waits only for a person at a terminal (a login attended, too; an agent's run never), saying whose
run it waits for (`WAITING`: its fleet, its run and since when), so a person can see what holds the lock and press
Ctrl-C. Every take, waited or not, reads the marker again under the lock before the run writes, and leaves a machine
whose marker is no longer the one it decided on (`MOVED`, X75's E2): between the decision's read and the take, a short
run of another fleet's may have written its own and ended. A read again that does not reach the machine leaves it too,
said as such (`UNREAD`). One that does not wait leaves a machine another run holds (`BUSY`, naming that run by `whose`
and the line to run again), and one whose take was not reached (`UNTAKEN`: its sudo refused, the machine gone) changes
nothing there either; both are a machine refused (3) in every verb. A lock lost while held (its session ended, or its
lease passed) is said (`LOST`, `the run lock on <name> was lost: <why>`) and stops the run as its first Ctrl-C does
(`attached.Context.stop`): what it started has the stop's grace, and the run ends `failed` with that why, never
`cancelled`, which is a person's. That stop is not at once, and that is X75's known gap, held by
`tests/unit/test_aw_attached.py` and `tests/unit/test_aw_run_lock_wired.py` and not closed: a step already sent - an
Ansible task under way, a marker write - can finish on the machine between the loss and the stop; and this computer
hears of a loss only when the lock's session ends, which ssh's keepalive gives up on after 45 s (`ServerAliveInterval`
15, `ServerAliveCountMax` 3) where the machine frees the lock after a lease, 30 s, with no beat (a sleep, a network that
left the session half-open), so for up to a quarter of a minute whole steps can begin under a lock another run may hold.
A release stops between its steps: once the run is stopped it begins no further step (`_stepped`), says each it never
began `skipped`, never removes the marker (the lock's new holder may have written its own) and takes out no key line
(`HALTED`, with the line to run again); the machine ends `failed` where its lock was lost and `cancelled` at a person's
Ctrl-C. Its removal reads the marker again just before it and removes only the one the release read, its own
(`UNMARK_CHANGED` keeps another's), which narrows that lag for the marker to the moment between that read and the
removal, since no compare-and-remove carries a release's token yet. `aw code` takes no lock: what it writes on a listed
machine (its own directory, the session notes and copies, a clone) is the person's work there, never the marker, the
units or the accounts a lock guards. At the run's end, before each lock is given up, each machine's marker is read once
more where the run was not stopped, and a marker that names another fleet now is said (`TAKEN_DURING`): a check, X75's
second comparison, that changes nothing. The hand-over takes each machine's lock with no wait at its `lock` seam
([§16.11](11-control.md)). A destroy takes none: it refuses every machine `machines.yml` lists, so it never changes one
(`tests/unit/test_control_destroy.py` holds that it never calls `take`). `tests/unit/test_aw_run_lock_wired.py` holds a
job and a run at a terminal taking turns, the read again under the lock, the order, a take not reached, the end's check,
login's take, each verb's lock given up at a cancel and a lost lock; `test_aw_release_machine.py` release's take, before
its first change, and its stop at a lost lock.

**A machine's key lines** (card J17, the add-on's: built on base-next, and nothing of 3.0 calls it). A controller logs
in to an adopted machine with a key line on the person's account, which the add-on's hand-over adds (card L20b,
[§16.11](11-control.md)) and a take by typed name, `release`, the retire and the take-over remove (cards J13a, J16,
L26): each through
`lib/claude_vm/guest/keylines.py` and four verbs of the helper, `lib/claude_vm/guest/helper/keylines.py`, sent by
`remote.py`'s `helper` alone under a wall clock of 20 seconds a call (`LIMITS`), each answering one JSON line and
ending itself after 5 seconds with 9 and no line, as the marker's verbs do. Which files: every file sshd reads for the
account, which a copy in `.ssh/authorized_keys2` showed (experiment M-5). `keylines-connection`, as the account, reads
the connection's `SSH_CONNECTION` before `sudo` drops it: the client's address, and the address and port it reached,
each held to its form (an IPv4 or IPv6 address, a port number; anything else is no connection), so no comma or newline
reaches sshd. `keylines-files`, as root through `sudo` (`sudo -n`, and the run's password only where it gives one),
holds them again and runs `/usr/sbin/sshd -T -C user=<account>,host=<addr>,addr=<addr>,laddr=<laddr>,lport=<lport>`
(the loopback's `host` and `addr` alone where there is no connection, as `checks.py`'s `sshd_match_spec`), and answers
`AuthorizedKeysFile`'s words, so that a `Match` block for the account, its address, or the local address and port is
read as for the connection this run came in on. A `Match` block for another address (a controller's) is not read, nor
an `AuthorizedKeysCommand`. Where `sudo` refuses or sshd says nothing, the default, `.ssh/authorized_keys` and
`.ssh/authorized_keys2` (`DEFAULT`): the outcome says which (`source`), and its `said` tells the person that only
those were read and a file `sshd_config` names elsewhere may still hold the line (`DEFAULTS_ONLY`). The other two run as the account, no `sudo`: each word is expanded as sshd expands it
(`%%`, `%h`, `%u`, `%U`; any other token refuses that file, `token`), joined to the home where it is not absolute, and
its links followed (`realpath`), so a linked `~/.ssh` or `authorized_keys` keeps its link and its target is what is read
and replaced. A line's key is read as sshd reads it, and as `lib/claude_vm/guest/keys.py`'s `parsed` does (a test holds
the two equal): after options a quoted string keeps whole, a line commented out holds no key. `keylines-list` answers,
for each file, absent, refused and why, or read, whether the account owns it, and each key line by its number, its
key's SHA256 fingerprint, whether options stand before it and the fleet's and controller's IDs its comment names in the
product's form, `agent-warehouse:fleet=<F>:controller=<C>`, each a UUID in its lowercase form; never a line's text. On
this computer a line is in the product's form where it has no options and that comment, and is this computer's own
where its key is one this computer's ssh offers the machine (`keys.py`'s `offered_by`, the run's environment and `ssh
-G`'s, as `deploy --remove-key` reads them). `remove(keys, typed=)` takes out each line whose key, by its type and
base64 alone, is one of `keys`, so a changed comment or options in front are the same line, or whose fingerprint the
person gave with the machine's name typed beside it (`Typed`), the one way to remove a line whose comment a machine's
root stripped; the product never takes a fingerprint from one machine to another. It is refused before anything
changes where the name typed is not the machine's (its listed identity, `runner.listed_identity`, is the target's,
whatever name the caller gives; so a VM, which has no listed name, takes no typed fingerprint), or a key to remove is one this computer's ssh offers, or may offer
where an identity of its cannot be read; and the verb keeps every line whose key this computer's ssh offers whatever
it is asked. `keylines-remove`, for each file, holds an exclusive `flock` on the file's folder from the read to the
rename, so that two removals, or a removal and the add, lose no line; reads it (a regular file, at most 1 MiB, the one
`lstat` saw, opened with `O_NOFOLLOW | O_NONBLOCK`, so a FIFO is refused at once); and where a line goes, replaces it
whole: a temporary file beside it given the old file's mode and group, written, `fsync`ed, renamed over it where it is
still the file read (else `changed`), and the folder `fsync`ed, every other byte kept, a last line with no newline
among them. A file another account owns (root's) is not changed, and is named with the lines of a key asked it still
holds, which still log in (`not-the-account-s`); one with more than one hard link is refused (`hard-links`); where no
line goes, nothing is written. A removal ends no open connection: the outcome's `said` says so (`STILL_OPEN`), and
ending the sessions is card L26's. `keylines-add` (`add`, card L19) puts one key's line in the product's form on, with
no options: held where a file sshd reads holds a line of its key, declined where a copy of one commented out stands
(the owner's no), else added at the end of the first file under the same lock, a newline given to a last line first
(said, `newline`), the file made 0600 and `~/.ssh` 0700 where missing, and another account's file or one of two hard
links refused as a removal refuses them. The undo of a hand-over's refused proof (`Over.undo`, [§16.11](11-control.md))
names that file to `keylines-remove` (`newline`), which takes the newline out with the line where that line is still
the file's last, so the file is left byte for byte, newline or none (card L89); every other removal keeps it. `keylines-only` (`only`, card L19c) leaves an automation account with one key: once a line of
that key stands in a file sshd reads for the account (else `unkept`, nothing changed), every other key's line is taken
out of each file as `keylines-remove` takes one out, under the same lock and with the same refusals; the engine's side
refuses vm_user's account, whose keys are the person's. `tests/unit/test_aw_keylines.py` holds it in its own process, on a
Python 3.10, on F30's stand-in machines, and with a real `sshd` on a lane for the `Match` blocks.

The reading half (card J19) is a file of its own, `lib/claude_vm/guest/helper/keylines_read.py`: a line read as sshd
reads it, its key's fingerprint, a word expanded, a file opened read-only (its folder `O_DIRECTORY`, the file
`O_RDONLY | O_NOFOLLOW | O_NONBLOCK`), and a file's key lines listed (`listed`). The four verbs carry it before their
own file (`bundle.NEEDS`), and aw status's probe carries it with its own files, so that the probe's script, held
to reads, carries no writer: `keylines.py`, with `rewritten`, its lock and its replace, is never in it. `deploy --only
configure --remove-key <fingerprint>` reads and removes through these verbs on a VM and on an adopted machine alike:
`holding(target, fingerprint, ...)` refuses as 3.0 did before it reads anything (`keys.held`, then `keys.refusal`: a
key `vm_ssh_public_keys` lists, one this computer's ssh offers, by the run's environment and then `ssh -G`), lists the
account's files, and fails the machine where a file could not be read, since a line there could still hold the key;
then `remove(target, given=Given((fingerprint,)), listed=...)` takes the key's lines out of the very files `holding`
read, its listing handed over, never a second `sshd -T`, whose answer could differ a few seconds later (sudo refusing
then, sshd slow, `sshd_config` edited) and leave a file `holding` read untouched. `Given` is the fingerprint the
person typed on the command line for every machine the run names, which a VM, with no listed name to type, takes as
an adopted machine does; never a fingerprint the product read on another machine: `engine/configure.py` alone makes
one, from `Plan.remove_key` (a scan in `test_aw_keylines.py`). The run says, for each account, how many lines it took
out of which file (`~/.ssh/authorized_keys2` or a file sshd names elsewhere), the default files' sentence where sshd -T
could not be asked, `COMMAND` where sshd -T names an `AuthorizedKeysCommand`, whose program may still give the key
and which no verb reads, and `STILL_OPEN`; a file of the listing left holding a line (another account's, one that
could not be written) fails the machine, said, after what was taken, its line to run again keeping `--remove-key`.
aw status's probe (card J19a) asks
`/usr/sbin/sshd -T -C user=<account>,host=127.0.0.1,addr=127.0.0.1`, one of its programs (`ALLOWED`), which files sshd
reads for the account (`key_files`, before the fork, in the root parent where there is one), from the loopback as
`keylines-files` asks with no connection, and reads its answer by the verb's own `said_files` in `lib/claude_vm/guest/helper/keylines_read.py`.
sshd tells root alone (as anyone else it has no host key to read), so where sshd did not answer the two default
files are read (`KEY_FILES`) and the answer says so (`defaults`), and why: where the probe runs as the account (sudo
refused it, as on a listed machine whose sudo asks the password status never gives one, or the read job's gate on an
adopted machine), the line naming a key line says sshd tells root alone; where root asked and `sshd -T` failed (a
`Match LocalPort` block, which `sshd -T` refuses without the `lport` the probe does not give; a configuration it
rejects; no answer within `SSHD_SECONDS`; no `/usr/sbin/sshd`) or named no `AuthorizedKeysFile`, the answer carries
why in whole words (`sshd_said`: sshd's last line, its reason after any "Deprecated option" warning, or that it timed
out, was not there or named no file; `found.py` making it one plain line) and the machine has an `unread` line of its own,
`status/lines.py`'s `sshd_unasked`, whether or not a key line was named (review 508's M1,
`tests/unit/test_aw_guest_helper.py`, `tests/unit/test_aw_status_pool.py`). The loopback's `-C` is no session's: a
`Match Address` or `Host` block for the person's own address, a `Match LocalAddress` or `RDomain` block (sshd -T then
gives the global value) and an `AuthorizedKeysCommand` are not read. `sshd -T` prints a quoted word of
`AuthorizedKeysFile` without its quotes, so a file whose name holds a blank is read as two words, two other files, by
status and `--remove-key` alike (review 508's L2). A word is held to one rule, printable with no blank and 1024
characters at most, by status's `found.py`, the engine's `files_outcome` (`guest/keys.py`'s `file_word`) and the verbs
(`keylines_read.py`'s), held equal by `tests/unit/test_aw_keylines.py`, so a file status names `--remove-key` reads
(review 514's L4). It lists, as the VM user in its child, the key lines of those files, and names each line whose key
neither `vm_ssh_public_keys` nor the fleet record's active `controllers` (card J13a; a retired one's line left is named,
review 530's L4; at a control VM whose record keeps no entry of its own, its fleet key, which its read job asks the key
holder for: [§16.11](11-control.md), live check F8) list by its file, sshd's word for it, and fingerprint (`unlisted`, 64 at most, and `unlisted_more`, how
many more, counted in one pass); `status/lines.py`'s `unlisted_keys` says them in one line with `--remove-key`'s form, on a
VM and a listed machine alike, and where the probe was not root and read the default files, that only those two were
(`tests/unit/test_aw_status_pool.py`, `tests/unit/test_aw_status_machines.py`; a controller's own line left out,
`tests/unit/test_aw_controller_lines.py`).

**A save of a machine's sessions.** `lib/claude_vm/guest/export.py`'s `save(job, target, folder, vm=, manifest=, ...)`
saves what of a machine's Claude Code sessions exists only there, as 2.x's destroy play's save did
(gone with K24); when and around what it runs is the destroy's (`engine/destroy.py`'s save, [§16.4](4-engine.md#164-engine--the-workflows-one-module-a-verb)). It is run as the machine's account, never
through `sudo`, so a machine whose sudo asks a password is still saved. First the helper's verb `export`, asked
`manifest`, the path of `aw code`'s manifest there (`manifest(projects, editor_files)`, `sessions.py`'s folders under
`~`), prints each transcript of `~/.claude/projects/` with what a save reads of it (its first directory, its newest
Claude Code, its branch, whether it holds a message, whether the manifest records it and it is still as written) and
each auto memory folder: `guest/helper/claude_sessions_info.py`'s read, in one process (that module reads
a large set in forked parts, the same values), its utilities copied from `guest/helper/agent_warehouse.py`
and held equal to it, so the export's script carries nothing that starts a program. `sessions.claude_sessions_saved`,
chooses from it; nothing chosen, nothing is made. Then the machine's own `tar` sends exactly those names
(`TAR`: `tar -cf - -C .claude/projects --null -T -`, in the account's home, where `sshd` starts a command, the names
on its standard input, each `./` first and ended by a NUL), a held `ssh` child ([§16.6](6-ssh.md#166-ssh--the-runner-over-openssh)) whose output is read as bytes,
and `receive` unpacks it into `<folder>/projects/`, 0700, beside which `sessions.json` is written, 0600, as 2.x's was:
the machine, its host, the note, the newest version, each session with the `claude --resume` that continues it here,
and the memory folders. The machines are the Debian family, whose GNU tar is what the save meets; whatever sends,
the receiver's bounds are what keep the computer safe. `unpack` is 2.x's fetch module's (gone with K24),
copied out of its module shell, its bounds and words unchanged: plain files and folders alone, at the names asked for
or inside a folder among them, never through a link (`O_NOFOLLOW`, a folder that is there must be one), never outside
the folder; no part of a name that starts with a dot (a `.git` planted in a memory folder would be read by a git run
inside it), holds a control character, passes 255 bytes or is `HEAD` in any case (a bare repository to git, whose
config a git run there reads), and no path deeper than 16; `destroy_sessions_max_size` of files, twice that and 64
MiB of stream, 200000 entries, kept by no list (`tarfile` keeps every entry it reads, and `members` is cleared), a
header that is no entry's own (a pax header, a GNU long name) of 1 MiB at most, refused in `tarfile`'s own
`_proc_member` before it is read whole into memory, and no such header after another but GNU tar's one long name and
one long link (`tarfile` reads a chain of them by recursion, each level holding its header: 300 pax headers of 1 MiB
held about 1 GiB before their `RecursionError`), no global header (its records go on every entry after it, a copy each)
and no sparse file (its map is as long as the sender makes it). A name past what this computer's file
system takes is left out, not the save failed; at most 50 entries left out are named, each by its first 200
characters, plain. What follows the archive's end is read to the stream's end, 1 MiB at most, so that `ssh` never
writes to a pipe already closed, and a stream that stops part way through a block is no whole archive. The stream is
read by a thread (`asyncio.to_thread`), since `tarfile` reads as a file is read, each read the loop's own (`_Pulled`,
which only reads: the stream mode asks no more, though typeshed's file object for `tarfile.open` asks write, seek and
tell too, so the type gate's finding on that call is ignored), within 300 seconds of silence and 3600 in all, so a
machine that sends a block and stops ends the save and never holds the run. Past any bound the save fails whole, what
arrived before kept and said; so do an entry asked for that did not
arrive (GNU tar exits 2 for a name it cannot find and sends the rest), an exit of tar's but 0 and 1 (1, a file that
changed as it was read, still sent), and ssh's own 255 ("its ssh exited 255"). `save` answers `Saved` (what was
saved, the files and the entries left out, the list's own refused among them) or `NotSaved` (why, and whether the
machine was reached for its list), and the receiver's own error is `Failed`, never one of `tarfile`'s, some of which
its reader takes for the archive's end, nor any other error of reading the stream: a pax header's sparse number that
is no number is `tarfile`'s `ValueError`, said as "what came back is not a whole archive (unread: ValueError)", the
error's own words, which hold the machine's text, left out. `tests/unit/test_aw_export.py` holds it on F30's stand-in homes, with the machine's own `tar` and with
a stand-in `tar` that sends what a machine could make up, and gives `guest/helper/claude_sessions_info.py` and the copy the same streams.

**Layer 1's child.** `lib/claude_vm/guest/layer1.py`'s `run` converges one machine with one `ansible-playbook`, started
through `children.start` as an `ansible` child of the run, in a session of its own and in the run's directory (`start`'s
`cwd`), never the caller's working folder, where Ansible looks for a task file too: it has no terminal, a terminal's
Ctrl-C reaches the run alone, and the run's ladder hands it on as SIGINT to the child's group ([§16.8](8-runs.md#168-runs--a-runs-record-and-text-log-the-locks-a-detached-run)). Its standard
input is `/dev/null` and its one pipe is the events', whose write end goes over through `start`'s descriptors and whose
read end the run reads while the child runs; what it prints goes to a file of its own, never the terminal, and its last
64 KiB come back, plain, with its exit status. Two files go into the run's directory: `layer1.cfg`, one for the run, and
an inventory of one host for each machine, `inventory-<identity>.yml`. The configuration names one stdout callback and
no other, one fork, facts kept under `ansible_facts`, pipelining, the `yaml` inventory plugin alone, this checkout's
`roles/`, Ansible's home and its local temporary files in the run's directory (ansible-core makes its home, and a folder
`debug` in it, at every play, so one at its default would be made in the person's `~/.ansible`), and every folder Ansible
searches for a plugin or a collection: the product's own (the callback's, and the engine's filter folder,
`lib/claude_vm/guest/ansible/filter_plugins/`, whose one adapter, `aw_filters.py`, gives `plain_text` and
`sshd_match_spec`, the two the roles call, each the core's function of its name - never 2.x's `filter_plugins/`, whose
filters run on this computer as a play calls them, `proxmox_trust_pick` opening a connection to the address it is
given; a role that calls another filter adds it to the adapter, and the engine's lookup folder,
`lib/claude_vm/guest/ansible/lookup_plugins/`, whose one lookup, `aw_secret`, asks the run for a secret, below) and, for
every other kind and for the collections, an
empty folder of the run's directory, Python's path not scanned for collections, so that nothing under the caller's home
or `/usr/share/ansible` is searched (a vars plugin in `~/.ansible/plugins/vars` runs without being enabled): every
module the system play's roles call is `ansible.builtin`'s (the ratchet, below), so the play needs no Galaxy
collection. Ansible still adds the play's own folders beside it
(`library/` and `module_utils/`, none since card K28a) and each role's, and searches a `collections/`
beside the play whatever the configuration names: the ratchet (below) holds the play's folder and the roles to
no folder of plugins. `ssh_args`, the one place ahead
of Ansible's own words to `ssh`, holds `-o PreferredAuthentications=publickey -o GSSAPIAuthentication=no -o
HostbasedAuthentication=no`, a key and no other way to log in, as the SSH runner offers, and never Ansible's default,
which would put `ControlMaster=auto` ahead of the host's options and make the child a connection's master. The one
callback named is the product's, `aw_events`, in
`lib/claude_vm/guest/ansible/callback_plugins/`, which only this configuration names. The one host is named by the
machine's identity, never the name a person
chose, which is the variable `aw_name`; its variables are the address and the account, `/usr/bin/python3` and
`/usr/bin/sudo` by their paths, and the connection as the SSH runner makes it (`runner.ansible_vars`, [§16.6](6-ssh.md#166-ssh--the-runner-over-openssh)): its
options first, `StrictHostKeyChecking=yes` against the product's own known-hosts file under the identity, the shared
socket with `ControlMaster=no`, so that the child rides the master the run opened, and the hop only where the target
carries one. Ansible's ssh connection puts words of its own ahead of them, none of them the host key's: the port, the
account, a connect timeout of 10 s, keyboard-interactive and password authentication off, and a
`PreferredAuthentications` with GSSAPI and host-based ahead of public keys, which the configuration's `ssh_args`, ahead
of it, outrank.
The child never takes a key: a target whose identity has no key filed is refused by name before anything is written,
naming the line that files it, and so is a first use's target, the Proxmox host, an identity that does not start
`agent-warehouse-`, and an inventory value that would open a template, since Ansible templates an inventory's values.
The environment is an allow list: `PATH`, `HOME`, `LANG` and `SSH_AUTH_SOCK` of the caller's, then `ANSIBLE_CONFIG`
naming the configuration, the untrusted-template switch at `ignore`, Ansible's own default pinned (an untrusted template
is handed back as its text and never rendered; `error` would fail every task that reads a machine's output holding `{{`,
for no protection more), the events pipe's descriptor
(`AGENT_WAREHOUSE_EVENTS`), `ANSIBLE_VERBOSITY` only for a run given `-v`, the child's own mark
(`AGENT_WAREHOUSE_LAYER1`) and the job's marker; no other `ANSIBLE_*`,
`PYTHON*` or exported stdout callback reaches it. The command line gives the variables only as `-e @<file>`, never
`key=value`, `--tags` with the parts asked for, and `--check` and `--diff` where asked. A call that ends while its child
runs (cancelled) ends the child with its tree (`claude_vm.proc`), its detached task worker among it. So does a child
whose events pipe has said nothing for `QUIET` (3600 s, a task's deadline, as long as the runner bounds layer 2's
longest calls): it is ended with its tree and its `Ended` is `quiet`, its `said` ending in `QUIET_SAID`'s sentence,
which names a task that hangs. A login of its play's is bounded by `runner.OPEN`
([§16.6](6-ssh.md#166-ssh--the-runner-over-openssh)): the host's `ansible_ssh_extra_args` has its `ssh` alone (never
`sftp` or `scp`) write its own words at `DEBUG1` to `layer1-ssh-<identity>.log` in the run's directory (`-v -E`),
removed before each child. Where that log has ended on the agent asked (`route.signing`) and grown no further for
`OPEN`, the child is ended the same way, `quiet`, its `said` ending in `runner.NOT_SIGNED`'s sentence. `Heard` adds what
that `ssh` said last to an unreachable host's message (`ssh_said`), since `-E` takes it from Ansible's.
Each child carries
a mark of its own in its environment (`CHILD_MARKER`, a random value), which its task workers inherit through their fork
and what they start through exec. Where a signal ended the child (killed with its task's worker, it leaves the events
pipe at its end and the task's programs running), or the pipe is still held once `EVENTS_GRACE` is over, every process
that carries that mark is ended and the mark is read again, until a read finds none (`ENDS` times at most): `proc.carrying` reads each process's environment as at its exec, from `/proc/<pid>/environ`
on Linux, where one that reads it empty while it has a program, in its exec, is read again every `proc.ENVIRON_STEP` for
`proc.ENVIRON_WAIT` at most (`tests/unit/test_processes_in_exec.py`), and from `ps -E` on macOS
(the environment after the command, word by word), the mark matched as a whole word,
each with its start from `proc`'s own table, and `proc.end_left` signals each still at that start. Something may still
run where no read found none (one that showed no environment among them), or the pipe is held a grace after that. The
run reports either, whether the play went well or not, for every caller (`LEFT_ENDED`, `LEFT_RUNNING`). A call that ends
before it returns, a hard stop of the run inside the grace among them, ends what carries the mark too, and reports what
may still run. A process that cleared its environment and left the tree carries no mark and is not found. None of this
ends the hop's master: a machine's `ProxyCommand` never makes one
([§16.6](6-ssh.md#166-ssh--the-runner-over-openssh), `tests/unit/test_route.py`). `tests/unit/test_processes.py` holds
both ways the mark is read, `ps -E` on Linux through a `ps` that answers as macOS's does. Only a test passes
`test_connection`, the host variables of a test-only connection: `local` for a play of one task on a stand-in machine,
`community.docker.docker` for a Molecule container, with the folder of collections that connection is found in beside it
(`test_collections`), named in place of the empty folder. `tests/unit/test_aw_layer1.py` holds it: the configuration
read back by `ansible-config dump --only-changed`, every folder ansible-core's own definitions search under its home
named, a run's collections' path its empty folder whatever the caller's environment names, a vars plugin under the
caller's home never run, a
play of one ping on a stand-in with its child in the run's registry, the environment as a task's module sees it, each
refusal before anything is written, SIGINT to the child's group and a cancelled call each leaving nothing, the words
Ansible's own ssh connection gave the stand-in `ssh` held by this computer's `ssh -G` over a `Host *` that loosens
them, a key alone among them, and scans that the argument list never holds `key=value` after `-e` and that no product
code passes the test-only connection or its folder of collections.

**The one secret that can reach a play** is the become password of a machine whose `sudo` asks: the VMs' password,
D7's `vm_password`, which configure hands `layer1.run` as `become` wherever the vault holds one, as 2.x's
`group_vars/all` sets `ansible_become_password` whatever `common_user_passwordless_sudo` says, and only once the run's
`Password` for the machine was not refused (card J22): Ansible's sudo, handed a wrong one, fails at `Sorry, try again.`
and sudo then reads its closed input, two failures where PAM counts them, so before the first play of a run configure
proves it by `run_as_root` of `true` where nothing of the run has seen sudo take or refuse it (`sudo -n` first, the held
session after, one failure at most), and where it was refused fails the machine at that step with
`configure.BECOME_REFUSED`, layer 1 not started (`tests/unit/test_aw_configure.py`). It is one line, not
empty, or refused before anything is written, and joins the run's redaction list before the child starts. The child is
given no value of it: its inventory names `ansible_become_password` and `common_user_password` each as the lookup
`{{ lookup('aw_secret', 'become') }}` (`layer1.ASKED`), never in the variables file, which takes neither name. While
the child runs, the run listens on a Unix socket of its own directory, `aw-secrets-<random>.sock` (0600, in the
directory's 0700), named to the child by `AGENT_WAREHOUSE_SECRETS`. Where that path would pass the 103 bytes macOS binds
a socket's path to (`layer1.SOCKET_MOST`), as it does under macOS's own `TMPDIR`, `/var/folders/<2>/<30>/T/`, the
socket goes in a folder of the run's own instead, `/tmp/aw-secrets-<job>-<random>` (0700), made for the child and
removed with the socket (`_short`); Linux's `/tmp` keeps it in the run's directory, and a path that still cannot fit is
refused before the child starts; the lookup sends the name, one line of JSON, and the
run answers one line of JSON, the value of the name it declared for that child, `become`, and of no other, and only to
a peer of its own user (`SO_PEERCRED` on Linux, `LOCAL_PEERCRED` on macOS); the lookup registers it as Ansible's own
secret (`register_secret`), so that what Ansible prints masks it, and returns it unsafe, so that it is never a template. The socket is gone however the call ends. So `roles/common/tasks/sudo.yml` meets the two
variables it compares and hashes as they stand. A task that prints it says the run's mark, or `$REDACTED$`, which
ansible-core 2.22 puts for a become password it was handed. Ansible's own `--become-password-file` was tried first and
fails on 2.22.0: its path is resolved, `/dev/fd/<n>` of a pipe becomes `/proc/<pid>/fd/pipe:[...]`, which is not found,
and it hands no task the password as a variable. `tests/unit/test_aw_layer1_become.py` holds it: on a stand-in whose
`sudo` asks, root reached by the password read once, the tasks given it under both names, and it in no file of the run,
event, the run's own text log, word or variable of the child, in any form the run strikes (plain, JSON's, `repr`'s);
a task's print of it struck; the system play's check passing the lookup and refusing a password set over it; the
socket's answers, its mode and its peer's user; the password served under a `TMPDIR` as long as macOS's own; and each
refusal.

**The system play.** `playbooks/system.yml` is layer 1's system play: one play over the one host of the inventory the
engine writes, which runs the three system roles, `common`, `vscode_server` and `dev_tools`, as they stand and under
their tags (`lib/claude_vm/guest/system.py`'s `PARTS`: a part asked for is a `--tags`, and Ansible checks every role's
arguments against its spec under any tag), after its opening tasks - the wait, the base's check by `raw`, the facts,
cloud-init's wait and root's temporary directory - which 2.x's guest play ran before it was deleted (K29).
The wait runs `wait_for_connection` only where `configure_wait_for_connection` is true, as it is by default, which
waits so for a VM still booting: `wait_for_connection` begins each try with its connection's reset,
`ssh -O stop` on the control path, which would end the machine's master the engine opened and every later login rides,
so that the next asked the person's agent to sign again. The system play never runs it (its play's
`configure_wait_for_connection: false`): the engine has waited for the machine before the child starts. Nothing else the
play reaches ends that master: no `wait_for_connection` but that one, gated so, no `reboot` and no
`meta: reset_connection`, which the ratchet (below) holds, with the play's switch false.
Its first task is 2.x's check of the options in effect (its host-keys task file's), made whole: each variable
of the connection - every variable of Ansible's ssh connection and of `sudo`, the connection's name, the interpreter and
become's own, held to ansible-core's own documentation - is the inventory's the engine wrote, as written, or set
nowhere, the inventory read back by its own source, `ansible_inventory_sources`, which no source of a host's variables
outranks, never by `inventory_file`, a host's variable that a file beside the play could point at a forged copy; one the
inventory names as the run's lookup is held to the lookup's answer. It is
read as the host's own variables are, so that an extra variable, a variables file beside the play or a
vars plugin that would loosen the host key's checking or replace the program fails it by name before anything
connects; the play's own vars and its roles' are none of those, and the ratchet holds every file the play reaches to
setting no `ansible_` variable. `system.variables(path, document, secrets=...)` writes the play's variables through
`variables.write` alone, given `system.NAMES` (guest/wiring.py's `NAMES`) as the names the play takes, after refusing by
its name a setting the run cannot serve: `common_user_passwordless_sudo` other than a boolean, or false where the run
holds no password to become root with (`become=`, the vault's `vm_password`).

**A later cloud-init instance.** A VM's cloud-init runs as a new instance at a start after its data changed in Proxmox
(its `sshkeys`, its `cipassword`, a rename, a repair that writes its settings): by default that makes all three SSH host
keys anew, which every computer that filed the old ones then refuses, and locks the account's password (experiment
X42). So every converge writes `/etc/cloud/cloud.cfg.d/99-agent-warehouse-instance.cfg`, root's, mode 0644, under
every tag, where cloud-init's settings folder is: `ssh_deletekeys: false` and the default user's `lock_passwd: false`.
A VM's alone: a machine's profile sets `system_cloud_init_drop_in` false, and its cloud-init is left as its owner set it.
X42 saw the host keys kept over five new instances with it. A `cipassword` set in Proxmox (the console password the
create's settings call sends) still puts that password back at each new instance, over one changed on the VM. A cfg.d
file named later outranks it key by key, and `common`'s own drop-in (`common_cloud_init_user_cfg`, passwordless sudo
off) sets `lock_passwd` alike. An image's converge writes it too; its generalise deletes the host keys, which cloud-init
makes for each clone whatever `ssh_deletekeys` says (`tests/unit/test_aw_layer1_play.py`, `molecule/system/`).

Layer 1 is held to state modules, and reaches nothing of this computer: `tests/unit/test_aw_layer1_ratchet.py` holds
what the play reaches through a walk of its own that reads what Ansible reads. It follows the play's pre-tasks, tasks,
post-tasks and handlers, a block's three parts among them; an include or import of tasks in any spelling (short,
`ansible.builtin.`, `ansible.legacy.`), from the including file's folder or a role's `tasks/`; a role the play names,
one included or imported from anywhere, and one a role's `meta/main.yml` names among its dependencies, found in the
roles' folder; each role's tasks, handlers, defaults, vars and meta in every spelling Ansible's own `_load_role_yaml`
takes (`main.yml`, `main.yaml`, `main.json`, `main`, a `main/` folder of defaults or vars, the file an include's
`_from` names), read through Ansible's own `find_vars_files`, and its argument specs, which Ansible templates here as
its check's arguments; the play's `vars_files`; each template a role's template task renders; and each file of a role's
`files/` that a `copy`, `unarchive`, `assemble` or `uri` sends from this computer (`src`, and `uri`'s multipart
`filename`s, unless `remote_src` is true as written, as it is for `assemble` unless said). What it does not follow it
never passes over: a playbook imported, an include in a handler
(Ansible resolves those otherwise), a file or role named by a template, a name Ansible reads otherwise than the walk
(one that starts with `~`, which `DataLoader` takes from the person's home, holds a `$`, which it expands, or is quoted,
which it takes off: the walk follows a relative name each part of which starts with a letter, a digit or `_`), a
collection's role, a `collections` keyword (under which a short name can stand for a collection's module or role),
an include's `apply` among them, which Ansible loads as a block (review 67), a role in the play's own roles folder
(searched before `roles_path`), and a template outside a role each raise `Unfollowed`, which fails every test (review
61). So do what Ansible renders that the walk would read as text - a template, or any string
of any file the walk read, that names another template (`include`, `import`, `from` or `extends`, `{%-` and `{%+` too:
Ansible renders a task's string with the play's folder to load from), or that sets its own delimiters, under which such
a statement reads as text (a `#jinja2:` line, ansible-core's `JINJA2_OVERRIDE`, or one of the template action's six
delimiter arguments) - and arguments the walk does not read, which ansible-core merges into a task's once its parser
has read them: `module_defaults` on a play, a role entry, a block, a task or an include's `apply`; an `args:` given as
one template (the parser's `_variable_params`); and a module given one template as its whole value, but a command's,
whose words `REASONS` holds. So do a task file Ansible looks for elsewhere before the walk's (review 50): an
`import_tasks` in a role's
file that an include or import brought in, which Ansible looks for first under that file's own folder's `tasks/` and
then the working folder's, and any include or import two files below the play, looked for beside the play first (one
file below, the walk's file is Ansible's first); a file sent from this computer outside a role, or one that is no
regular file of its role's `files/` as the checkout holds it (a name under `files/`, a folder, a link out); a role, or
one of its own folders (`tasks/`, `files/` and the rest), that is a link, and any file the play reaches that is a link
out of the checkout,
through which Ansible would read a folder the test never saw, on the computer the play runs on (review 67); and what
Ansible takes from the
play's folder that the walk does not read - `group_vars/` or `host_vars/`, whose variables reach the host whenever it
joins a group, `collections/`, a folder of any kind of plugin but those `BESIDE_THE_PLAY` lists with its reason
(none since card K28a moved `library/` and `module_utils/` out of `playbooks/`), and in them a name of Ansible's own module, action or
module_utils, which Ansible looks for there first under `ansible.legacy` (a local `normal.py` runs here for every module
that has no action of its own) - and any folder of plugins in a role, each kind and name read from Ansible itself.
Four tests read what it found. A `command`, `shell`, `raw`, `script` or `expect` is listed in `REASONS` with its reason
and with its module and arguments as Ansible's `ModuleArgsParser` reads them, so that a reason is held to what runs: a
new one, one no longer reached and one whose words changed under its name each fail, and two such tasks of one file and
name fail as one key. A module of `ansible.builtin` is one written so that ansible-core's own routing table
(`ansible_builtin_runtime.yml`, read from the installed package) keeps within `ansible.builtin` for its action and its
module, neither removed, and that names one of ansible-core's own actions or modules there: the table sends
`ansible.builtin.synchronize` (whose rsync starts here), `ansible.builtin.patch` and hundreds more to a collection, and
a test holds that no name it keeps within `ansible.builtin` comes to one of those the scans read by name. A module
outside `ansible.builtin` fails, and none is allowed, so that the product needs no Galaxy collection: the person's keys
are `file` and `lineinfile`, the watch limit `copy` and a `sysctl -p` of its file, the global npm packages a read of
`npm ls -g` and an `npm install -g` of each it lacks, its three commands in `REASONS` with the rest. Nothing it reaches sets a variable
whose name begins `ansible_` - the vars of a play, block, task, role entry or dependency, `vars_files`, `vars_prompt`, a
role's defaults and vars, a fact (a templated name refused), a register, a loop's variable, an include's `apply`,
`add_host` - nor includes variables at all, which the play's first check cannot see. And nothing runs or writes on this
computer: no `delegate_to`, `local_action` or `connection` on a play, role entry, block, task or `apply`, no `fetch`,
no `group_by` or `add_host` (a group joined after the play's check, whose variables the check never saw), no play over
any host but `all`, no `with_` loop and no private field of ansible-core's task, handler or block, read from its
`fattributes` (`loop_with` runs a `with_` loop's lookup over `loop`, review 67), and no lookup but those `LOOKUPS`
lists by its file and whole
string (the check's read of the inventory, `remote_tmp.yml`'s setting, the vendors' keys, and the helper the engine
wrote beside the play's variables, card F9), found as `lookup`,
`query` or `q` as a word (Jinja calls one wherever it is named: `(q)(...)`, or a name set to it) in every string of
every file the walk read (the roles' argument specs among them) and in the templates. Nor does it ask this computer of
its paths, which tells a name's existence, kind, real name, home or environment where the play is rendered, or open a
file there (review 67): no test of ansible-core's `files` test plugin but `abs` (`exists`, `file`, `link` and the
rest, read from the plugin) and no `vaulted_file` (core's, which opens the file to see whether it is a vault); no
`fileglob`, `realpath`, `relpath`, `expanduser` or `expandvars` filter, whether written or named to `select`,
`reject`, `selectattr`, `rejectattr` or `map`, or to one of those five that another is given by name
(`map('select', 'exists')`); and none of the five given a name only a run can say, or its arguments by `*` or `**`.
They are read as Jinja's own parser reads each string Ansible renders, not as words, which would take the same names
in the roles' prose and paths: a template and a string that opens one; and, as an expression, the way Ansible's
`_normalize_and_evaluate_conditional` and its debug and assert actions evaluate one, the value of a `when`,
`changed_when`, `failed_when`, `until` and a loop's `break_when`, a debug's `var` and an assert's `that` (read from the
arguments as the parser reads them, `var=` and `that=` among them), with the template a string in it holds, which
Ansible renders as it evaluates it. An expression made of one template, whose result Ansible evaluates as an
expression the walk never sees (the roles have none), and a string the parser cannot read are refused (review 67's
second reading). Each road review 61 ran is run as Ansible runs it too: planted under the test's own folder, found by
the four tests, then run by `layer1.run` over the test-only local connection on a stand-in machine, where its decoy
writes a mark in the test's own folder - a copy given its `src` by `module_defaults` or by `args:`, a fact of the
interpreter so given, `ansible.builtin.synchronize`'s rsync, a copy, template or include of a name that starts with `~`,
`q` named apart from its call, a template's own delimiters and its `#jinja2:` line, an include in a task's string, and
an import two files below the play; and review 67's `loop_with: pipe` and a role's `files/` linked to a folder
elsewhere. The `system` scenario
(`molecule/system/`, [§11.3](../testing.md#113-the-playbook-scenario--just-test-system)) converges a
container through `layer1.run` with the test-only `community.docker.docker` connection, twice, the second changing
nothing. `tests/unit/test_aw_layer1_play.py` holds the opening tasks equal to the guest play's, a part asked for running
that role alone, the check passing the inventory the engine wrote and failing a fact or a variables file beside the play
by the variable's name, a machine's output holding `{{` read as its text by a message, a fact, a condition and an
assert, a file beside the play that points `inventory_file` at a forged copy failing the check, the refusal, and the
product's own child, started as the engine starts it, loading the play and starting it with no folder of collections
at all (ansible-core resolves a role's modules as the play loads, and a collection's would fail the load).

**A play's variables.** ansible-core loads an extra-variables file as a trusted source, so a string in it that holds
`{{`, `{%` or `{#` would be rendered as a template: a setting would be code. `lib/claude_vm/guest/variables.py`'s
`write(path, document, secrets=..., names=...)` writes the play's variables as one JSON file, `vars.json` in the run's
directory,
in which every string is `{"__ansible_unsafe": <the string>}` (`wrap`): Ansible's loader reads the file as JSON first,
and its decoder hands such a string on as text, without the trusted mark. The standard library writes it, at 0600,
whole, beside the path and then put in its place, never through a link. Nothing is written where a variable's name is
not one a role variable's is (held first, so that a refusal never says a name with a control character), where a
variable names the play's connection (any `ansible_` name: an extra variable outranks the inventory, where the SSH
runner's options are, so no variable of the file names a connection's option), where a variable is named as one of
`FIXED`, which an extra variable would outrank for every task of the play - the inventory's own name of the machine
(`aw_name`), Ansible's magic variables (`inventory_hostname`, `group_names`, `inventory_file`, `hostvars`, ...) and
every name ansible-core reserves (`get_reserved_names()`: `omit`, whose value would make every `default(omit)` of the
roles pass one, the keywords of a play, a block and a task, and the templates' globals, such as `lookup` and `range`),
where a key anywhere begins `__ansible`, which the decoder reads as its own, or anything else would fail Ansible's JSON decoding (an integer past 64 bits, a float that is not finite, a
nesting past 32 levels), since its loader then reads the very same text as YAML, where a wrapped string is a plain
mapping and its string a trusted template; where a string is no text UTF-8 holds, which fails the YAML too; where a
value is of a type no variable holds, a `Secret` above all; where the document holds a secret the run opened, in a
name, a string or the file's text, which the refusal never says back: no secret is ever in this file; or, those first,
whatever it lists, where a variable is none of `names`, the names the play takes, which its caller gives and never leaves
out. An extra variable outranks a play's vars, a task's vars, a `set_fact` and a `register` too, so a name of the play's
own logic would turn it off for every task: the system play's check that the connection is the engine's
(`system_not_written`, `system_connection_variables`, `configure_wait_for_connection`), a register of its opening
tasks (`configure_base`), a role's
internal or register (`common_names_1x`, a list of files moved as root; `common_sshd_hardening`;
`common_user_password_salt`), a loop's `item`. For the system play the names are `guest/wiring.py`'s `NAMES`, the one
list, made from its `PLAY`, `TABLE` and `INTERNALS` and written once, which `guest/system.py` names beside the play
(`system.NAMES`); a later variable of the play is added there. `layer1.run` holds the file it is given to the same rules
(`held(path, names)`) and to the names of its own list of each play's (`PLAY_NAMES`, the system play to `system.NAMES`),
never a caller's: it takes no names, so a caller cannot widen the list by handing the file's own names or the play's
with more, and a variables file beside a play it lists none for is refused, a copy of the system play elsewhere among
them, before anything is written or started. The decoder is under `ansible._internal`, so the tests, not Ansible's
documentation, hold this across releases:
`tests/unit/test_aw_variables.py` holds each rule, a name outside `names` among them, by `write`, by `held` and by
`layer1.run`, and `tests/unit/test_aw_layer1_play.py` each name above refused by `system.variables` and by layer 1's hold
beside the system play, and a caller's own list refused (the file's names, a set made from them, `NAMES` and two
more); `test_aw_variables.py` holds `FIXED` equal to what a child of the locked ansible-core gives a host, a play
and a role's task beside an inventory's and a play's own, and its reserved names; it loads a written file through
Ansible's own loader, in a Python of its own, and finds no string trusted (the same document unwrapped, every string trusted), and through a real child on a stand-in machine a
wrapped `{{ 7 * 7 }}` reaches a task as that text, an unwrapped one is templated, with the untrusted-template switch at
`error` the wrapped one used as a template fails its task, and every kind of value comes back as it went; a walk of
every file written finds no bare string leaf. They are among the tests that must pass before the ansible-core pin moves
([§13](../toolchain.md)).

**The idle shutdown.** A VM an agent's run made turns itself off after `agents_vm_idle_shutdown_minutes` (45; 0: off)
with nobody logged in, no Remote Control running and the CPU quiet, with or without a control VM. The `common` role's
`idle.yml` installs the check, `/usr/local/sbin/agent-warehouse-idle` (`roles/common/files/idle_shutdown.py`), and a
timer that runs it as root every five minutes; at 0 it takes every file of it away. The check asks logind for a login
session, whose files there outlive a login for as long as work it left runs, the journal for a login since it last found
the VM in use, systemd for Remote Control's unit, and the kernel for the five-minute load average, over 0.2. Where any
says yes or cannot be read it writes the time down in `/run`, the one thing it keeps, which a boot empties; once that time
is old enough it runs `systemctl poweroff`. The sessions of `aw-reader`, a control VM's status read, are nobody's.

Who made the VM is its record's `made_by_agent`: configure hands the play 0 for any other machine. The converged digest
leaves that out and holds the setting alone, as `aw status` works it out by the settings, so a change of the setting says
every VM has a change to apply, which on a person's VM changes nothing. No agent may set it, and through a controller a
person's change waits for an approval. `tests/unit/test_aw_idle_shutdown.py` holds the check, and the `common` scenario
runs it over real logins and holds that a configure over SSH leaves no session behind.

**The play's variables from the settings.** Layer 1 hands the system play one variables file and an inventory of one
host, and nothing else: no `group_vars` or `host_vars`, and none of 2.x's wiring (its inventory defaults, which K27
deleted), is read. `lib/claude_vm/guest/wiring.py`'s
`role_variables(settings, target, parts, profile={})` makes that file's document as a pure function of the settings:
`settings` is `overrides.resolve`'s for the machine's run, `target` the machine's name, one VM name as layer 1 holds it,
`parts` the play's parts asked for, whose roles' variables it gives after the play's own
(`configure_wait_for_cloud_init`, its row's value), and `profile` what a kind of machine lays over a person's settings
(empty for a VM), by a setting's or an option's name, each laid over a value the fleet's files set and under one given
for the run, or set for that one machine, which the profile then leaves out (below). Its `TABLE`, written by hand as plain data and evaluating no template, gives each variable of the
three roles' specs, every entry point's, its source: a row of the settings table (`common_user`, `vscode_server_user`
and `dev_tools_user` are `vm_user`'s value, `common_user_ssh_public_keys` `vm_ssh_public_keys`', `common_extra_packages`
`vm_extra_packages`', `vscode_server_enabled` `vscode_remote`'s, and the six of `dev_tools` that are rows of their own
name those rows'); the machine's name (`common_hostname`, whose role default reads `inventory_hostname`, the identity in
layer 1's inventory); whether the run is a controller's configure of a VM it took (`common_automation_user_taken`,
handed true then alone, which leaves the automation account's keys as the take left them, card L19c); or the role's own
option of the same name, passed through (`passthrough.py`), handed only where
the settings hold it, so that set nowhere the role's own default applies, those worked out from the machine's facts
among them. `INTERNALS` names `common_user_password`, with its reason: it is the VMs' password, which layer 1 hands the
play by the run's lookup in the inventory (above), so it is never in the file, and the role's default, empty, stands
where the vault holds none. A name of the settings that is a variable made here and no row of its
own name - `common_user`, `common_hostname`, `common_user_password` - is refused by name, as `--set` and the fleet's
file refuse `common_user_password` as the vault's; so are a part that is none of the play's, a target that is no VM name
and a profile's name that is no setting or option of the table. Every value is a copy. `NAMES` is every name of `PLAY`,
and `TABLE`, never an internal, the names the play's variables may hold, and with every option set the
function makes each of
them. `tests/unit/test_aw_guest_wiring.py` holds the table to the roles' specs, every variable in it or among the
internals once; each setting to the row the wiring reaches the variable from, both ways; each option to
`passthrough.py`'s, both ways; `NAMES` to the table, every name the function makes among them and taken by the writer
and by layer 1's hold, with layer 1's own list; and the output, for the registry's defaults and four sets of overrides
(the rows the play reads, twice, with their switches set apart; every option of its roles; values given for one run),
equal variable by variable, in type and value (`true` is not `1`), to what a child of the locked ansible-core gives the
same roles, with a machine's facts set, from 2.x's example inventory with the same values in `local.yml`, against the
one host's inventory layer 1 writes and the file the play's own writer made, loaded as extra variables. No two rows the
play reads carry one value in every case, which the test holds too, so a row read in another's place is a difference.
The
`system` scenario converges its container from `role_variables` alone, its settings written into a fleet home of its own
and given with `--set`, with no `group_vars` or `host_vars` beside the play or the inventory.

**A kind of machine's profile.** `wiring.profile(kind, account, own)` gives what a kind lays over a person's settings, from
`PROFILES`, written by hand as plain data. A VM's is empty, so its variables are what they were: none of the switches
below is handed the play, and each stands at its role default. A machine of the person's own (card
J2; adopted, never owned) keeps what its owner set, so its profile is the machines plan's, with its own account as
`vm_user` (none is made): no wait for cloud-init (`configure_wait_for_cloud_init`), no cloud-init drop-in of the play's
(`system_cloud_init_drop_in`, the play's own option, which a profile alone lays and no setting holds), no helper
installed (`system_install_helper`, the play's other such option), and `common`'s hostname, account
(`common_manage_user`: the shell and groups, an account made where missing), sudo rule (`common_manage_sudo`), timezone
(`common_manage_timezone`), guest agent (`common_guest_agent`: its package and unit), sshd hardening, wholesale upgrade,
apt's download policy and cache (`common_apt_keep_downloads` on: the role writes no policy file and empties no cache)
and masked units each off; `dev_tools` leaves a Docker or Node.js whose program is there with no repository file of the
role's (`dev_tools_keep_existing`, which says which it left: `docker-ce` conflicts with `docker.io`, and replacing it
stops the machine's containers) and neither adds the account to the docker group nor, where Docker is off, takes it out
(`dev_tools_docker_group`). The person's keys still reach the account, by the list (`common_user_ssh_public_keys`), and
the profile never lays `vm_ssh_public_keys` (`NEVER_LAID`), whose default is this computer's key. Each value is one a
person's hold takes, a row's or an option's. The precedence (card J3): a machine is adopted to be changed as little as
its profile says, so the profile is laid over every value the fleet's files set for every machine (a fleet-wide
`common_harden_ssh: true` meant for the VMs never reaches it), and under a value given for the run (`--set`) and one set
for that one machine, a role's option in the fleet's `settings.yml` under `machines/<its name>` (16.9), which
`overrides.listed_own` names and `profile` leaves out (`own`); its account is its own (`FIXED`), whatever any layer
says, since a run logs in as `machines.yml`'s `user`. Configure lays the target's kind's profile in its converge, its
digest and its probe alike (`desired.digest(..., profile)`): a machine's digest is its own, and a machine converged once
is found current, its apt policy and upgrades left as the profile leaves them (`tests/unit/test_aw_desired.py`). The golden image reads `common_guest_agent`, `dev_tools_keep_existing` and
`dev_tools_docker_group`, which its `image_options` record. `tests/unit/test_aw_guest_wiring.py` holds both profiles,
the roles' scenarios (`roles/common/molecule/default/`, `roles/dev_tools/molecule/default/`) run each role under the
machine's switches, and the `system` scenario converges its container under the machine's profile, leaving
`sshd_config.d` with the `15-` and `20-` drop-ins alone.

**The automation account** (card F23, the add-on's: its one use is L19's, the fleet key on it alone). The setting
`vm_automation_user` (16.9; empty by default, else a lower-case name of at most 32 characters, `[a-z][a-z0-9_-]{0,31}`,
so never `ALL`, an alias or a name with a dot, which sudoers reads otherwise; never `root`, an account the Debian
family's cloud images have for themselves, a uid below 1000 or of 60000 and above, as `schema/patterns.py`'s
`SYSTEM_ACCOUNTS` lists them from the image this project builds on, nor a name starting with `_` or `systemd-`:
cloud-init would find such an account there and make it root without a password, before any role could refuse it. The
setting's form, the record's and `wiring.automation` hold to that one list (`patterns.AUTOMATION`), and
`test_aw_fleet_registry.py` holds it against the image's own `/etc/passwd` where the computer running it is one) names
an account of the product's own beside the person's, `vm_user`. It is root without a password and holds the person's
keys: whoever holds one of `vm_ssh_public_keys` is root on the VM through it, whatever `common_user_passwordless_sudo`
says, so the setting is refused while that is false (`wiring.automation`, in the create's checks and the play's
variables alike), until L19 puts the fleet's own key there. Where it is set, the create's settings call sends it as
cloud-init's user (`ciuser`), with `vm_ssh_public_keys` and the console password where the vault holds one, which is
then its password and not `vm_user`'s; it takes the VM's host key at first use logged in as it; and it writes it into
the VM's record (`automation`; no field is none). Status expects as cloud-init's user the record's account, `vm_user`
where the record has none, and the setting's only for a VM with no record. Configure takes the account from the record,
never the setting, and refuses a VM whose record names another than the setting does, naming both (`wiring.moved`): a VM
keeps the account it was made with. It reaches the VM as that account for layer 1 (the generated inventory's
`ansible_user`), for the probe of what a machine should be, and for a key taken off; and as `vm_user` for the rest:
layer 2's steps and the VPN's join, the home and the alias, after layer 1 has made `vm_user`'s account. The editor and
the sign-ins log in as `vm_user`, as they always do. `--remove-key` reads each account's lines (the person's first) and
takes the key off each that holds it; a VM neither of whose accounts holds it goes on, said, as one with no automation
account does. In the play, `wiring` makes `common_automation_user` of the
setting; `common` refuses, first of all its tasks, a name outside that rule, `common_user`'s, one beside sudo that asks
a password, and an account the system has for itself (a uid below 1000, or 60000 and above, nobody's among them); it
makes the account as it makes `common_user` (`user.yml` and `keys.yml` act on `common_account`, `common_user` unless an
include names the automation account), with the same shell, groups and key list, under the same switches
(`common_manage_user`), and gives it a passwordless rule of its own (`/etc/sudoers.d/90-<it>`, under
`common_manage_sudo`). With the role's default, `""`, every task does what it did. A machine's profile lays none and
holds that whatever a layer says (`FIXED`): layer 1 makes no account on a machine (J2), and its keys would have no
account to go to. The probe reads the second account's entry (`desired.Read`'s `accounts`, the helper's `present` given
`accounts`) and its `~<name>/.ssh` beside the person's; with none, it is asked what it was.
`tests/unit/test_aw_guest_wiring.py`, `test_aw_configure.py`, `test_aw_create.py`, `test_aw_desired.py`,
`test_aw_status_inputs.py`, `test_aw_status_pool.py` and `test_sudo.py` hold it, and the `system` scenario converges its
container with both accounts and logs in as each.

**The adopted machine's automation account** (card L20d, the add-on's, from experiment X73). A machine's `automation:
true` in `machines.yml` (16.9) opts it in to an account of the product's, `aw-auto`, a fixed name; the listed target
carries it (`fleet.Target.automation`), and `user` stays the owner's account and the owner's road to make it, take it
over and release it. Where deploy's decision on such a machine is to adopt or to change it, the account is made whole
first (`deploy._automated`): `account-make` as `aw-auto` itself, which needs no password, and only where that account
does not answer or its `sudo -n` is refused, through `user`'s `sudo`, the run's password asked where sudo asks for one.
A machine it cannot be made whole on is stopped and said (`NO_ACCOUNT`), nothing else changed; the first make says so
and what the account costs (`MADE_ACCOUNT`, `account.TAKE_OVER`), and the plan of every opted machine holds the same
sentences (`account.PLAN`, `account.TAKE_OVER`). Then every act of the product there goes as the account: the marker's
write (J5), the system layer, `--remove-key`'s lines (J17), configure's last write of the marker, and every act of layer
2's as root (the step context's `root`, `layer2/step.py`), the Tailscale join's among them; the marker's reads before
it, layer 2's acts as the person, the home and the alias stay the person's, as F23's automation account leaves them on a
VM, and so do the sign-ins (`aw login`) but for their acts as root: `aw login` reaches such a machine as `aw-auto` too,
a machine where it does not answer failing (where it lets in no key this computer's ssh offers, said as `aw-auto`'s,
with `aw deploy <name>`, which makes it with the listed keys: `AUTO_NOT_LET_IN`, review 682's M2), and the step
context's `root` is it, so Tailscale's sign-in and the keeper's unit go as `aw-auto`, never through the person's `sudo`
(`login.reach`, card L55). `aw release` removes it through `user`'s `sudo` before the marker, whatever
went before, so that a drop that stops keeps the marker and is said as a failed step; it does so on a machine no longer
opted in too, where its `/etc/passwd` line, read as the person, has the product's GECOS or cannot be read; where there
is none, or an `aw-auto` the product did not make, it says nothing and leaves it, and its question names the account
only on an opted machine or where that read finds the product's or fails (`release.account_made`,
`release._automation`, `release.account_dropped`). The helper's verbs, in `lib/claude_vm/guest/helper/account.py`, run
as root and refuse any other caller (`not-root`), and an account named `aw-auto` whose GECOS is not `agent-warehouse
automation` is not the product's and is refused by name by every verb (`not-the-product-s`), which a release on an opted
machine says and leaves. `account-make`, given the keys (at most 64, each one line), makes the account by `useradd
--create-home --user-group --shell /bin/bash`, sets its password field to `*` (no password opens it, and unlike `!` it
does not bar a key's login through PAM), takes off any expiry (a drop that stopped leaves one), writes
`/etc/sudoers.d/90-aw-auto` (`aw-auto ALL=(ALL:ALL) NOPASSWD: ALL`, 0440) to a temporary name checked by `visudo -cf`
before the rename, reads the rule back by `sudo -n -l -U`, and makes the keys exact. `bootstrap-make` makes `control
--on`'s bootstrap account `aw-bootstrap` the same way (GECOS `agent-warehouse bootstrap`, rule
`/etc/sudoers.d/90-aw-bootstrap`; card L20g, [§16.11](11-control.md)), its key the one the computer made, through the
person's `sudo` in place of cloud-init, its expiry two days on in place of none (a day at least: review 687's H2),
and refuses an account whose expiry has passed, changing nothing: `closed` where a hand-over closed it (its expiry
1), `expired` where a run that stopped left it to lapse (review 692's L6); the hand-over closes it whole, as it does a
control VM's. `reader-make` makes a VM's read job's account `aw-reader` the same way (GECOS `agent-warehouse status
reader`, rule `/etc/sudoers.d/90-aw-reader`; card L93, "The read job's key" above), given the probe key's type and
base64 and the held probe's two words alone, from which it writes the rule and the one key line itself, and reads back a
rule listed as its one grant; `reader-drop` removes it as `account-drop` removes `aw-auto`. `account-keys` makes
them exact alone: over every file `sshd -T -C user=aw-auto` names (read by keylines' `said_files`), the first holds exactly the
keys given, 0600 in a 0700 `.ssh` of the account's, each other in the home is removed, and one outside the home is named
and left (`left`, which deploy says beside `MADE_ACCOUNT`, or alone as `KEYS_OUTSIDE`); a first file outside the home is
refused (`first-outside-home`). Deploy gives the keys `vm_ssh_public_keys` lists and the key of each active controller a
hand-over writes a line for, the record's own and the one it hands over to, once each (`deploy._handing`,
`_with_controllers`; review 636's L6), never a retired one's, whose lines its retire takes out (review 682's H1), so the
person's next deploy never takes a controller's line off the account. So after an opted machine's hand-over `aw-auto`
keeps the person's listed keys beside the active controllers' (the owner's ruling on X73's item 2 and L19c's Q3, card
L55), and the hand-over makes no keys exact to the controllers' and ends no other key's sessions: a session ended would
be opened again with the person's key, which stays for the person's own ssh and, once the controller is retired, for a
deploy at this computer again: while the record names the controller, a deploy is asked of it (`cli/dispatch.py`'s
`controlled`), so no deploy of the person's uses that key. `sshd -T` is asked as a login from the loopback alone: a
`Match Address` or `Match Host`
block for the addresses the computer or a controller come from, which may name other files of keys, is not seen, and a
certificate login through `TrustedUserCAKeys` is neither made exact nor told by `account-end`; that is the limit.
`account-end`, given `keep` or `end` (fingerprints), ends the account's logins of the keys `end` names, or of every key
`keep` does not; its `Ended` means that nothing of a login it names stays and that nothing else was touched. A login is
told by its audit session id (`/proc/<pid>/sessionid`, which `pam_loginuid` gives each login and every process it starts
keeps, one through `setsid`, `nohup` or `sudo` too; logind named its session by it before systemd 259, which names each
`c<N>`). It is found two ways. By its connection: keyed by its local and its peer endpoint together, `(local, peer)`,
wherever it is read, the account's where the sshd processes holding it (`ss -tnp`) are its monitor, root's, and its
child running as the account's uid, never by an address in a log, so another account's login from a reused client port
or from the very client endpoint of one of the account's, and a connection of another service, are never taken, and a
channel that the child holds alone (an `ssh -L` or `-R` forward) is no login of its own and ends with its login. By its
logind session (`/run/systemd/sessions`, `closing` ones too, whose connection is gone while what it started runs on,
each file read without waiting, never the FIFO beside it, whatever its name, a number or `c<N>`): the
account's, by `UID=`, of `CLASS=user` alone (never `manager`, the user manager's own session from systemd 256), its
`LEADER=` the sshd monitor. Its logins are the ids that the processes of its scope (`SCOPE=`, read from each process's
`/proc/<pid>/cgroup`) carry with the account's loginuid, never another account's login that an sshd started inside it
serves, which logind leaves in its scope (a process of another loginuid is no member, so a session that holds only
such a login is none); one whose processes carry none is a login with no id, and one with no process left is none.
The caller's own session, the one whose `LEADER=` is the caller's ancestor, is never one; another that
carries the caller's id is `shared` where it is named. A login's keys are those in the `Accepted publickey` lines that
its own sshd monitors logged as root (each connection's holder and the session's leader, so a kept login through an sshd
left behind that carries a named session's id makes that login `shared`): this boot's journal read by the
trusted fields `_UID=0` and `_PID`, the line matched whole, an IPv6 zone (`%aw0`) taken off the address;
`/var/log/auth.log` by its `sshd[pid]` tag only where journald does not run, where a local account's `logger` can forge
one. Every process carrying a chosen login's id gets SIGTERM; the connections and the processes are read until none is
left, what stays past half of five seconds gets SIGKILL before the deadline is read, unless a login it ends now shares
(`shared`, what joined it since its SIGTERM left unkilled), and one left after five seconds fails loudly (`left`).
`loginctl terminate-session` is not sent: a session already stopping, as the monitor's SIGTERM makes it, ignores it
(logind's `session_stop`), and a session's scope may hold logins that are not the ones named. The verb ends nothing and
fails loudly where it cannot tell: a login with no logged key (`unlogged`); one whose processes carry no audit id
(`unaudited`, no `pam_loginuid`); one that shares its id with the caller, with a process whose real uid is neither the
account's nor root's (another account's login through an sshd without PAM started inside one of the account's, which
keeps its id), or with a login it must not end (`shared`: an sshd started by hand inside one of the account's logins
serves the next logins of the same account with that id kept, since `pam_loginuid` writes no id for the uid already set,
and one of another account's is refused while its monitor, root's, holds a connection not ended); and where sshd's
processes cannot be seen (`unseen`: no `CAP_SYS_PTRACE` in its effective set, under which `ss -p` names no holder, or,
called over ssh, no line of `ss`'s held by its own sshd). So a take-over never stops at a login it could not see or end,
and never ends another's. What a login started outside its id is not ended: a unit started through `systemd-run` and a
service. A login logind gave no session of its own (its sshd started by hand from another's login) is ended by its id
alone, and the other's session is never touched. `sessions-end` (card L96), given fingerprints (`keys`), ends those
keys' logins on the caller's own account, the one its login's `loginuid` names (which `sudo` keeps; none is `unowned`),
the same way: the retire's on every adopted machine it takes, through the owner's account and the vault's `sudo`
(`account.sessions`). There a login is often no key's: a login whose own sshd logged `Accepted password` or
`Accepted keyboard-interactive` is told as no key's, and a logind session of another `SERVICE=` than `sshd` (a
console's, a desktop's) is none to end; a login of another key, or of none, is never ended, and one whose key cannot be
told still refuses the whole (`unlogged`), naming each such login, at most 8, by its connection's peer
(`<address> port <n>`), else its logind session's scope, else its audit session id (review 741's L4): a certificate's,
a gssapi or hostbased login, or one whose `Accepted` line the journal no longer holds, refuses every run until it is
closed. A key passed as one part of several methods (`AuthenticationMethods`) is told
by the line of the method that finished the login. `account-drop` removes it whole: never from its own session
(`own-session`); first the grant, its rule removed, the account expired (`usermod --expiredate 1`, which shuts out every
key, one outside the home too) and its keys emptied; then logind's sessions of it ended (`loginctl terminate-user`)
where their scopes hold the account's processes alone, else its user manager stopped (`user@<uid>.service`) and its
runtime folder (`/run/user/<uid>`) unmounted and removed, never `user-runtime-dir@<uid>.service` stopped, which every
session scope of it requires on systemd 259, so that another's login that an sshd started inside one of its logins
serves is left whole; and every process of its uid, and every one of its logins' audit ids whose loginuid is the
account's and whose real uid is the account's or root's (one through `sudo`; never another's through an sshd without
PAM), sent SIGKILL, since `userdel` refuses a busy account: an id is a login of the account's where a process of the
account's loginuid carries it, never another's login that holds a process of the account's (`sudo -u`, `sudo -iu` and
`su -` into it keep the caller's id, as neither PAM stack has `pam_loginuid`), which is left whole but for that process;
then every file of its uid or group under `/tmp`, `/var/tmp` and `/dev/shm` swept while the uid is still its own; then
`userdel --remove`, one that fails while a process of the uid stays (one a unit starts again) said as `processes`, read
back with every kind left named (`left`). A drop that stops leaves an account no key opens and no rule makes root, and a
second one goes on;
an absent account has only its rule removed. `lib/claude_vm/guest/account.py` calls them and holds each answer to its
fixed words and counts (`outcome`, `sentence`); L20f's hand-over and L25's retire and take-over call them too
([§16.11](11-control.md)). `tests/unit/test_aw_automation_account.py` holds it on F30's stand-in machines and in its own
process, and the `account` scenario holds X73's five items as root against a real sshd
([§11.3](../testing.md#113-the-playbook-scenario--just-test-system)).

**Layer 1's events.** The product's stdout callback (`guest/ansible/callback_plugins/aw_events.py`) writes each event
of the play as one line of JSON on the events pipe, whose descriptor `AGENT_WAREHOUSE_EVENTS` names and which it makes
non-inheritable at once, and nothing on the terminal; a child started without the pipe refuses to start. The events are
a play's start, a task's, each result (`ok`, `changed`, `failed`, `skipped`, `unreachable`, a loop's item with `item`),
a retry, a diff and the recap, each with its task's name and its part, the role it is in. A result says its message,
and where it failed, was unreachable or the run was given `-v`, its output, return code and exception: never more of a
result than those, and of a result Ansible censored for `no_log` only its kind and its task, since ansible-core 2.21
keeps a censored result's `exception` and `warnings` and hands a callback them whole. A diff is written only in a run
given `--diff`, never for a task's own `diff: true` alone and never for a censored task. A fault of one of its hooks is
an event of its own (`fault`, the hook and the error's type), never Ansible's warning alone, under which a result would
vanish in a run that exits 0. A result's message, its item and its output are written as the values they are, a
mapping or a list as one, never as JSON text inside a string, whose escaping would hide a secret holding a quote, a
backslash, a line break or a character outside ASCII from the strike by its exact text. Every string Ansible handed
over, a mapping's keys among them, passes through one function, `masked`: ansible-core's `mask_secrets()`, which puts `$REDACTED$` for each
secret Ansible itself registered, as a substring with no word's boundary, wherever it is (a play's or a task's name, a
message, an exception), before the pipe and beside the run's own strike by value. `mask_secrets()` knows a secret as it
is and as JSON escapes it, not as `repr` does, which is how an exception's text quotes a message that is a list: so a
line that holds one in `repr`'s form, or its UTF-8 bytes in theirs, is written as `$REDACTED$` whole. What is not covered: a
secret quoted twice, a `repr` inside a `repr`. Ansible registers a value given
`register_secret` (a lookup that marks its value secret calls it) and each value a module's `no_log` argument
received, and not a become password it is given as a variable alone; layer 1's child is given no vault password, so no
value of a vaulted file, a secret or not, is registered there. The callback's own words (an event's kind, the
recap's count names, a fault's fields) are never masked, so a registered value as short as a letter leaves every event
readable and the recap's counts whole. Where the masking fails, the string is written as `$REDACTED$` alone, and the
failure is said once, a `fault` of the hook `mask_secrets` the reader says as its own sentence, never as a run with no
recap. A string past 256 KiB keeps its end from a line break, after the masking, never a part of a line.

**No reader, no run.** The first write to the pipe that fails (EPIPE, its reader gone, or any other error, said once as
a warning in the child's output) ends the writing and the play: from then on every hook Ansible's main thread calls
raises `KeyboardInterrupt`, the end a Ctrl-C gives a play, and the child ends with Ansible's own "User interrupted
execution" (exit 99). The main thread starts every task, and `v2_runner_on_start` is its last call before a task's
worker is forked, so no task starts after the stop. A write that fails in Ansible's results thread (a loop's item, a
retry), where a raise ends nothing, returns, and the main thread's next hook, the task in flight's result, raises. A
play whose run died, by `kill -9` or a crash, so ends at the latest at the end of the task in flight; that task's own
command may still finish on the machine, as after every ending
([§16.8](8-runs.md#168-runs--a-runs-record-and-text-log-the-locks-a-detached-run)). Experiment 39 found the play
otherwise converging the machine to its end with no run behind it, beside a second run that had taken the freed lock;
no sweep of orphans stands in its place. No signal is sent. A SIGINT to the child's own process, which experiment 39
tried, reaches ansible-core's handler, which sends SIGINT to the worker in flight, and that worker exits at once, the
results queue's write lock held where it was sending a result (a loop's item): the play's own cleanup then waits on
that lock for good, to put its last word on the queue, and the child never ends (the rounds below, put back, hung in
their first plays). A SIGINT is also lost where ansible-core's main thread handles it while it forks a worker
(ansible/ansible#87812); a `KeyboardInterrupt` the hook raises itself is never handled in a fork.
`lib/claude_vm/guest/events.py`'s `Heard` reads the pipe in the
run's process, a line at most 4 MiB, and hands each event, as it comes, to the job's `emit` ([§16.8](8-runs.md#168-runs--a-runs-record-and-text-log-the-locks-a-detached-run)) as a `step` event of
the machine, keyed by its identity, the one key of a machine in every event of a run, as `job.json`'s `machines` and a
machine's `end` have it, with the name a person chose beside it (`name`) for what is drawn: its text the task's or the
play's name, its data a fixed set of fields each held to its type (`status`, `part`, `task`, and where there is one the
item, the message, the output, the return code, the exception, the warnings, the diff, the attempts, and whether the
result was censored or its failure ignored). Every string is struck of every secret of the run's redaction list
(the job's, `Job.redacted`: every `Secret` the run opened, which the run adds with `redact`), the longest first (`secret.struck_all`), so
that of two where one holds the other the longer is struck whole; made plain (`text.plain_text`); and struck again, so
that a secret an escape sequence split is struck once whole; then cut to its field's bound, after the strike. A
message, an item or an output written as a structure stays one until each of its strings is so made, and is then made
one text, JSON's form of it, struck once more, then cut. The strike meets a secret in the forms Ansible itself quotes
one in too (`secret.struck_all`): JSON's escape of it, with and without ASCII's, as a mapping's diff is written, and
`repr`'s, as an exception's text quotes a value or a key that is a tuple is made text. What it does not promise: a
secret in base64 or a URL's escapes, one split across two strings, or one split by a character `plain_text` keeps (a
zero-width space). A line that is no event, or
too long, is said as one that could not be read; a line the child did not finish at the pipe's end is none.
`layer1.run` returns, with the exit status, the counts a caller needs (`events.Counts`: the failed, the unreachable, the
changed), from Ansible's own recap or, where the child ended before it, counted from the results heard; and the end of
what the child printed, from a line's start, struck and plain the same way, which a person sees line by line, never
whole. A listener that fails while the child runs ends the child with its tree, and its error is raised. Nothing is
drawn here, and NEXT STEPS are not derived. `tests/unit/test_aw_layer1_events.py` holds it on the pinned ansible-core,
with a listener of its own standing for the job's text log: a ping's events, in order, handed to `emit`, written in the
log and nothing printed on the terminal; a `no_log` task that fails, with a message, an output, an exception and a
loop's item, absent from the pipe, from `emit` and from the log, where the same failure without `no_log` says both; a
secret of the redaction list printed by tasks, in a task's name, an output, an item and split by an escape sequence,
absent from every event, the log and the record; a secret holding a quote, a backslash, a line break and characters
outside ASCII in a `debug` and a `fail` whose message is a mapping or a list and in a loop over mappings, absent in every
form, raw and escaped; a value Ansible holds secret (given `register_secret`, a module's `no_log` argument, a become
password a lookup marked secret), in no redaction list, in a play's and a task's name, a message and an exception,
masked on the pipe as the child wrote it, in `emit`'s events and in the run's own text log, one with a quote and a
backslash in a failure whose message is a list among them, and a failed `no_log` task
quoting it with no exception written; `masked` the locked ansible-core's `mask_secrets()`; a masking that fails
writing the mask, said once, the kinds and the recap whole; a value as short as `e` registered, every event heard and
the recap's counts read right; of two secrets one inside the other, the longer struck whole in either order; one machine's steps
and its end keyed by the one identity the record names; a control sequence reaching the log as plain text; the diff's
two rules; the pipe closed by its reader before and in the play, and by a `kill -9` of a parent that holds it (X39's
case), each ending interrupted with no task after the one in flight and nothing of its tree left, where the same play
with its reader alive runs to its end; 40 plays frozen at a random moment and their pipes closed, so that the failed
write lands on a task's start, a result or a loop's item, each ending the same way; in the callback's own process, the
first failed write raising in the main thread, every later hook of it raising, and no SIGINT sent, and a failed write
in another thread returning; a listener's failure; and the reader's own rules on
lines of its own.

**The deep diff (`deploy --check`, card F21).** `layer1.check` runs the same child as `layer1.run` with `--check
--diff`, so nothing on the machine changes, and returns `layer1.Checked`: how the child ended, and each task as check
mode makes it (`events.Checked`, from `Heard.checked`), in the order the tasks started. A task is "would change" where
a result said changed, with every diff heard of it; "would not change" where every result said ok or was skipped by a
false condition; and "not evaluated" where check mode skipped it unrun, and where it failed, was unreachable or had no
result. Which skip is which the callback says, a yes or no alone (`condition`): Ansible marks a skip of a false `when`
(`false_condition`, `skip_reason`), of the task or of every item of its loop, and any other skip is check mode's own,
of a module that does not support it (`tempfile`, `expect`) or a `command`, `shell`, `script` or `raw` it would have
run, so no module is named here. A diff is written only in this mode and never for a task censored for `no_log`, and
is struck as every event's text. Layer 2 has no check mode: `step.check_steps(ctx, steps)` answers each step from its
`probe` and its `difference`, applies nothing and emits nothing: "would change" with the difference, "would not
change" where there is none, "would apply" for a step with no read of its own (its `reads` False), never probed, and
"not evaluated" where its probe could not go on, with why, struck of the run's secrets. Each step reads the machine as
it is, so a later step never sees what an earlier one would write. `tests/unit/test_aw_layer1_check.py` holds both on
the pinned ansible-core against the stand-in machine.

**Layer 2's steps.** `lib/claude_vm/guest/layer2/step.py` is the one shape of a step: a `name` (its events' key, as a
stage's step is keyed), a `part` (one of a configure's six), `probe(ctx)`, which reads the machine and changes nothing,
`apply(ctx, state)`, which brings it from that state to its settings and says whether it changed anything (nothing
where the state is what the settings name, so a second run applies nothing), and `difference(state)`, what `apply`
would change, what it is about, as it is and as it would be, or none: what F21's `--check --diff` says, with no
`apply`. A step that cannot go on raises `Failed` with its sentence. A step is a `Step[S]`, `S` the state its probe
returns and only its own `apply` and `difference` take; a list of steps of different states is one of `AnyStep`,
`Step[Any]`, since Python has no type for a step of some state, and `run_steps` hands each state only from a step's
probe to that step. Each step enters such a list through `step.held`, which works out its `S`, so one whose `probe`
returns what its `apply` or `difference` does not take fails `just lint types` (`tests/unit/test_aw_types.py`).
The `Context` is one machine's in one run: the job,
the route's `Target`, the key its events name it by, the settings by name, the environment of its children and the
cancel flag, and the run's `Password` (`remote.Password`) where it holds one; `run` is the SSH runner's one bounded call
on the machine, as its account or as root through its sudo by its path, as `remote.run_as_root` runs it, and `emit` one
event about the machine. **A root step where sudo asks** (`common_user_passwordless_sudo: false`): `sudo -n` first,
and only where that is refused for want of a password, in sudo's words or sudo-rs's, a second session with `sudo -S
-p ''`, held, as a helper call's is above: the password's line alone, then nothing until `/bin/sh`, by its path,
says `remote.RAN`; then a word of the call's own, random, and the step's own input, a `Secret` among it where it has
one (`Held.feed`). The shell reads one line after `RAN` and runs the command in its place only where that line is the
word, saying `remote.GO` first; else it says `remote.HELD` and runs nothing. So the command reads only what the engine
sent it: where sudo asked no password at `-S` (a timestamp made between the two sessions, a rule that differs for
`/bin/sh`), the shell reads the password's line in place of the word, and where `RAN` comes after the wait, its
input's end; either way nothing runs and the step fails, said (`NotRun` with `sudo` false), the `Password` neither
taken nor refused. It is taken once `GO` comes, and the lines up to `GO` are dropped from the step's. So the password
reaches sudo on standard input alone, never a word, a variable or a file; a wrong one costs one of sudo's attempts and
never reads the step's input as another, and once sudo did not take it the machine's `Password` is refused and sent no
more; a machine whose sudo asks none is reached by `sudo -n` alone and the password is never read. Each form of it is struck from what the command says back, as a helper's answer is, and it is on the
job's redaction list from configure's start. Configure hands each VM's steps one `Password` of its own, whose source is
the vault's `vm_password`; where none is held, or sudo did not take it, the step fails, said (`step.not_run`'s
sentence). Destroy makes one for each VM the same way, for its sudo step, its pause, its release and its resume
(section 16.4). A VM whose
`common_user_passwordless_sudo` is false with no `vm_password` is refused by `--only provision` before anything is
created (`engine/create.py`), since no configure could become root on it. `tests/unit/test_aw_layer2_become.py` holds
it: on a stand-in whose sudo asks, root reached by `sudo -S` read once, the step's `Secret` input after the password,
and the password in no word or variable of any child, file of the run, event, text log or record, in any form the run
strikes, nor in what the command says back; no password, a wrong one, a sudo that asks none, one that asks at `-n` and
not at `-S`, and one whose `RAN` comes late, where nothing runs. `run_steps(ctx, steps)` runs a
machine's steps in order, each between two `step` events, its part and the run's stage on each, the end `done` with
whether it changed anything, `skipped` where its apply raised `Passed` (its settings leave it nothing to do, said),
or `failed` with why; the first that fails stops the machine, and a run that is stopping
starts no next step. It returns the machine's outcome, each step's change and why it failed.

**Claude Code's install.** `lib/claude_vm/guest/layer2/claude_install.py`'s step `claude-install` is every way Claude
Code is installed, 2.x's `install_native.yml` and `install_npm.yml` (gone with K28) in plain code, which nothing of layer 1 does:
it reads `claude_code_install_method` and `claude_code_download_url`, the role's options passed through by their own
names (the role's own defaults where none is set, held equal to them), `claude_code_version`, held to stable, latest or
a release's version before anything runs, and `tls_ca_file` and `network_proxy` for this computer's reads. Natively, the
default, the probe reads as the machine's account what `~/.local/bin/claude` resolves to and that file's SHA-256, and
runs nothing of it: an install counts only where the launcher resolves to a release's file under
`~/.local/share/claude/versions/` (the layout the binary's own `install` keeps, which the helper's probe reads the
version from) and that file is the binary the signed manifest of its version gives, and anything else is installed
over; a channel installs only where no such install is and an exact version where another is; the release is settled here by `vendors/downloads.py`'s
`claude_release` ([§16.7](7-vendors.md#167-vendors--one-https-transport-tailscales-calls-verified-downloads)), which returns the version and the digests only once Anthropic's signature of its manifest
verified by the vendored key, so this module verifies nothing itself. The machine's platform is read (`uname -m`,
the role's map) and a release with no binary for it refused; then, as the account, three calls: the binary downloaded by
the machine's `curl` (https alone, bounded) into `~/.claude/downloads` and its SHA-256 said back and held here to the
manifest's; its digest checked again on the machine and only then its own `install` of that exact release run, never a
channel's name, bounded there by `timeout`, and what `~/.local/bin/claude` resolves to held to that release's file
under `~/.local/share/claude/versions/` and to the same digest, the launcher removed where it is not; and the download
removed, whatever happened. The installer script is never used. Under `npm`, as root:
`npm --version` must answer, `npm ls -g --depth=0 --json` is read, and `@anthropic-ai/claude-code` is installed with
`npm install -g` where it is absent, with its version only where an exact one is wanted, so a channel installs once and
an exact version moves it, and what npm lists after is held to it (`guest/npm.py` reads the list). Status runs no npm on
a machine: the probe, asked for npm's (`npm` in its `claude` ask), reads the package's files behind the `claude` on its
PATH. The difference names the release installed and the one wanted. `tests/unit/test_aw_claude_install.py` holds
the step, on F30's stand-in machines and the fake download server over TLS
with keys of the test's own: each method installing once, a second run applying nothing, an exact version moving it, a
manifest that does not verify, of another release or past
its cap, a binary not the manifest's never run (on this computer, and on the machine where the download changes between
the two calls), a launcher that resolves elsewhere refused and removed on every run, a launcher the step did not verify
installed over, the download gone whatever happened, `stable` never npm's version, npm not answering and a sudo that wants a password each a named failure, the
version `guest.states` reads after it, the steps' runner, and a scan of the step's source: no channel's name in an
`install` argument and no URL of the installer script.

**Claude Code's settings and Remote Control.** Two steps follow it, 2.x's `settings.yml`, `main.yml` and
`remote_control.yml` (gone with K28) in plain code. `claude_settings.py`'s `claude-settings` merges the managed settings
(`claude_code_settings`, the vault's `anthropic_api_key` in its `env` block, natively the update channel where
`claude_code_version` is one, and `env.DISABLE_AUTOUPDATER` where it is an exact version, so Claude Code's own updater
never moves the machine off the pin) into `~/.claude/settings.json` as Ansible's recursive `combine` does, read and
written as the machine's account, its content on the call's standard input and renamed into place, mode 0600; an empty
file is `{}`, one that is no JSON object fails naming it, and a key or an updater's name an earlier run wrote that no
setting manages now is removed, each by its own name, with an `env` block it leaves empty, as is a channel on an exact
version. `claude_code_global_instructions` is `~/.claude/CLAUDE.md` as it is. The
key is on the run's redaction list before the file is read, and no value is an argument, an event or a difference: the
difference names the settings that change by name. `remote_control.py`'s `remote-control` decides once whether Remote
Control is wanted (`remote_control_wanted`, the rule: `claude_code_remote_control` and no key, since a key outranks
the claude.ai login), the one definition `aw status` reads too. Not wanted, each unit installed is stopped, disabled
and removed, the path unit first, and a key that turned it off is said. Wanted, it reads the binary, `claude auth
status`, settings.json's blockers, `~/.claude.json`'s answers and both units, and is eligible only where the login is
claude.ai's with no `apiKeySource` of any kind and nothing in settings.json in the way. It answers the three prompts
where one is unanswered, installs the service rendered here from the role's template with jinja2 alone (held byte for
byte to Ansible's template module, since a unit whose text changed is restarted), removes the path unit unless the
login is the one thing missing, and then starts the service and holds it to have stayed up, or installs and starts the
path unit (`PathChanged=` on the credentials file, never `PathExists=`), or leaves the service stopped; each outcome
emits its report and its NEXT STEPS records, and none starts a sign-in. The units' state is read by `systemctl show`
as the account, which asks systemd over the system's D-Bus: where none answers (systemd's "Failed to connect to bus"
before 254, "Failed to connect to system scope bus via local transport" from 254, a minimal system's), the step fails with `NO_BUS`'s sentence (`remote_control.unread`), naming the dbus package and the setting
that turns it off (card J8a). Every change's systemctl runs as root through the machine's sudo, and a value of the settings that is no single line is refused before a unit is made. The units' folder is a
test's own on a stand-in, whose systemctl keeps each unit's state where `guest.states` reads it and does what systemd's
path watch does on a tick of its own. `tests/unit/test_aw_claude_settings.py` holds the steps: both directions
converging, a login landing starting the service through the path unit, a stopped service left stopped, and the path
unit's `PathChanged=` with a test of its own. `tests/unit/test_remote_control_unit.py` holds the service unit's
rendered text to 2.5's, byte for byte.

**gh's sign-in.** `lib/claude_vm/guest/layer2/github.py`'s step `github-auth` is 2.x's `auth.yml` and
`auth_status.yml` (gone with K28) in plain code, over the rows `github_auth`, `github_auth_method` and `github_login_scopes` and the
store's `github_token`; a method other than auto, web and token is refused before the machine is read, a GitHub App's
hourly token named, since nothing standalone renews one. Its probe reads, as the machine's account: whether gh is
there, `gh auth status --json` (a gh too old for it, before 2.81.0, a named failure where the run manages gh, never
"signed out"), the active account, and, wherever gh holds one, its check passed or not (state `error`), the token
gh holds piped on the machine into its own `python3`,
which prints its digest and the kind its prefix tells and never the token, so that the token never leaves the machine;
the marker `~/.config/agent-warehouse/gh-login`, the digest of a login the product made, `github_token`'s alone (a
device-flow login's marker is `gh-device-login`, which the step never reads or signs out by); and git's helpers for
github.com. `decide(found, wanted)` is auth.yml's decisions in one function, by digests alone, never by a token's
prefix: the token signs gh in where gh is signed out, signed in by the product, or the method is token, and a login
made by hand stays, the token only listing there; with the method taking no token, only the marked login is signed out,
by account, and the marker goes once gh holds no login; an agent's run on a VM an agent made, told the store's token
is withheld (`github_token_withheld`, `configure.withheld`), does nothing to gh; a login whose check failed is a login all the same, decided
by its digest and said as unchecked or refused, never "not signed in", by `aw status` too: one GitHub refused
in `status/lines.py`'s `github_refused`, whose it is by the marker and the step that gives gh a token GitHub takes
(`aw login <name> --only github` as each place prints it, a computer's with `--host` where it has several, a
controller's with none, and configure's line wherever a token is the method), one unchecked (an `error` of another
kind, or `timeout`) by `github_unchecked`, which advises no sign-in; the status probe reads
whether the marker holds the digest of any login gh holds, checked or not, never which token that is, so a marked
login's step where `github_token` is filed is configure's line; its `gh auth token` runs with `XDG_STATE_HOME` at
`/dev/null`, where gh can make no `refresh.lock`, so that reading never refreshes an expiring login, which would
rewrite `hosts.yml` or, its refresh token spent, delete the login; the marker is written wherever the login is the
token's; gh is made git's helper where git has no entry of gh's. The acts are fixed commands of the runner: `gh auth login
--with-token --insecure-storage` with the token on its standard input alone (a refusal fails quoting gh, but one for a
missing scope under auto, which keeps listing and leaves gh signed out, the scopes named), the logout (`LOGOUT`,
never revoking), the marker written on its command's standard input or removed, `gh auth setup-git`; the state is read again after a sign-in or a
sign-out, and nothing is ever revoked. The report is `status/lines.py`'s line with its NEXT STEPS record, but for a
token short of a scope, a token beside a login of the person's own and a sign-in that follows, auth.yml's own
sentences. The token joins the run's redaction list before anything is read, and no message, event, argument or
difference carries it. `tests/unit/test_aw_github_credential.py` holds the sign-in
against `tests/molecule/fake_gh.sh` on stand-in machines, greps every event, file of the run and call of the stand-in
`ssh` for every canned token, and holds that no sign-out is decided from a token's prefix.
Under the GitHub App opt-in (`github_app`, [§16.11](11-control.md)) gh's login is the App's where gh says so: gh records
an installation token's login as the App's bot, `<app>[bot]` (`status/lines.py`'s `APP_ACCOUNT`, which `aw status`
reads too), never told by the token's prefix (experiment X78). The fleet's bot would be told by its slug where the
settings held it; none holds it yet, so any `[bot]` is taken for the App's, and a login a person made by hand with an
App of their own is signed in over by the next mint and said as the controller's (it lasts its hour alone). Only a
token the App minted for the machine (`github_token_minted`, set by the mint's delivery alone) signs in over that
login, by the same `gh auth login --with-token` on standard input, so a re-mint replaces the token under the same
account; a run that is no mint's leaves it, the store's token beside, and nothing signs it out: its hour ends it. A
mint never signs in over a login that is not the App's: a person's own, pasted or by the device flow, stays, the token
beside it. gh signed out takes the store's `github_token` where one is held, under the opt-in too: only the App's login
waits for a mint. Its report says the App's hourly token, with no `scopes` key read as no scope lacking; one GitHub
refused, said alike by layer 2 and by `aw status` (`github_app_refused`), or gh signed out under the opt-in with no
store token, says a mint is next (`credentials.mint`), never gh's own advice to log in or out. The opt-in takes
effect only where the fleet's record names a controller, whose mint it waits on (`status/lines.py`'s `github_app_on`,
read by `settings_of`, `aw code` and `aw status`): with none, every road is as with it off, and `aw status` says the
setting waits (`APP_WAITS`). Under the opt-in no road starts gh's device flow or advises it, `gh auth refresh` among
it: `due` (below) holds only with the opt-in off, so `aw deploy` and `aw login --only github` say layer 2's line and
start nothing; `aw code` counts nothing and, by gh's active account as the probe reads it (`guest/signin/github.py`'s
`held`), hands the Claude terminal the mint's line (`engine/code.py`'s `GITHUB_MINT`) where gh holds no login or the
App's refused, and nothing to do where GitHub checked its login; the session notes, which `aw code` marks under the
opt-in, say the mint in their GitHub row, for the App's login or none, and list no `aw login --only github`;
`aw status`'s line for gh signed out says the mint (`GITHUB_APP_MINTS`); the organisation's line asks the identity's
settings alone; and a login made by hand stays as it is: one that is not the App's, GitHub refusing it or not
answering, is told it is left, of no mint and no device flow, with the token's way on (`OWN_LEFT`, `GITHUB_OWN`), by
layer 2, `aw status`, the terminal, `aw code`'s report and the notes alike (`test_aw_login_github.py`,
`test_aw_code.py`, `test_aw_session_notes.py`, `test_aw_status_inputs.py`, `test_aw_github_credential.py`). A gh too
old for `--json` is never read as signed out, the opt-in on or off: `aw code` hands the terminal layer 2's line for it
(`GITHUB_TOO_OLD`), its protocol empty, so no window starts a flow over a login gh could not report. gh 2.81.0 prints
most of an installation token in its status's text, so no step, report, test or file the engine ships (layer 1's play
and roles, its scripts and templates among them) reads gh's status but as `--json hosts`, the editor's terminal's
sign-in check and the session notes' among them (`tests/unit/test_aw_github_credential.py`).

**The listing and the clones.** `lib/claude_vm/guest/layer2/clones.py`'s step `clones` is 2.x's
`clone.yml` of the role `github_projects` and the two modules it ran, `github_repos.py` and `git_clone_many.py`, in
plain code; K28 deleted the role. The listing runs on the machine, where the token is: `LISTING`, a
program for the machine's `python3` of the standard library alone, started with the store's token on its standard input
where one is held, else with the token gh stored there, which `gh auth token` pipes into it on the machine, so that gh's
token never leaves the machine and this computer makes no call to GitHub with one. It asks GitHub's API as
`github_repos.py` did (the token's own account first; the account's every repository where the token is its, else its
public ones; a next link followed only to the API's own scheme and host; no redirect followed; a token over plain http to
loopback alone), and prints a line a repository, then the count, the account and whether a token listed. Where gh's
login is a GitHub App installation's, and the store holds no token or the opt-in is on, the listing is the
installation's, with gh's token alone: `/installation/repositories`, every page, exactly the repositories the token was
minted for, never `/user` or `/user/repos`, which GitHub answers 403 for such a token, and the account a git identity is
derived from asked by its name, `/users/<github_username>`; a name of the machine's own list the token does not
reach is said to wait for the next mint, which fails naming it where the installation lacks it. The selection
is in the engine: `filter_repos`, `github_repos.py`'s copied whole (a test hands both the same listings), then
`select`, the role's `vars/main.yml`: forks and archived ones out but where the machine's own list names them, empty
ones out, a name with a leading dot never cloned and named, the exclude list out, and in, the machine's own list where
its record keeps one (it replaces `github_projects`, and a name is only compared with the listing), else
`github_projects`, else every one. A private repository is cloned only where git has a credential for it, over ssh,
or over https with gh signed in and gh git's helper (made so by this run under `github_auth`, or by hand), never keyed
off `github_auth` alone; otherwise it is skipped and named. The git identity is read first, each key on its own, and
only under `github_auth`: a value of `git_user_name` or `git_user_email` is written; else the account's name and
GitHub's noreply address, where the key is unset, so one set by hand stays; an organisation gives none, which NEXT
STEPS' `github_identity` says. The checkouts are the helper's verb `clones`, run as the account: asked first to change
nothing, the probe's and the check's read, then to make each missing clone in a partial folder renamed into place once
whole, and under `github_projects_update_existing` to pull a checkout that was there by a fast-forward alone: only a
folder that is no link, is its own work tree's top, has the repository as its origin in its config (host and
owner/name compared in lower case, `.git` and the scheme's spelling aside, never as an `insteadOf` rewrites it), and is
on the default branch with no local change, fetched with no depth; any other is left as it is and said in the report.
Nothing removes a checkout.
Over ssh, GitHub's published SSH host keys (the API's `/meta`, which takes no token) are read on this computer by the
one transport, and the verb puts them in the account's `known_hosts`, replacing a stale line of github.com's. A
repository not cloned or a checkout git failed to pull fails the step, each named with git's own reason (`last_line`:
its words up to its first `fatal:` or `error:` line, its `hint:` lines passed over, so "dubious ownership" and never
the advice before or after it; else its last line, card J8a), the rest cloned. With `github_username` empty, as `init` leaves it at an Enter, nothing of the account is read or done (no
listing, no clone, no identity derived); the projects folder is still made where it is not there, which `aw code`
opens, and a `git_user_name` or `git_user_email` set still written where the run manages gh. The step ends done where
it made or wrote one, else skipped, its line (`status/lines.py`'s `checkouts_unnamed`, which `aw status` says too)
recorded under NEXT STEPS' `github_identity` either way; a `github_projects` list or the VM's own list has no
account to compare its names with, and is refused by name: `--repos` or `github_projects` by the deploy at its start
(`deploy.unnamed`, before anything is made), and each again by the step. The token joins the run's redaction list
before anything is read (`github.wanted`). `tests/unit/test_aw_clones.py`
holds the copy against `tests/molecule/fake_github_api.py`, local bare repositories and stand-in machines, holds that the copy chooses what
2.x's module chose, and that a redirect is never followed with the token.

**Tailscale's install and join.** Layer 1 installs the package, layer 2 joins it. The system play's part `tailscale`
is the role's entry `system` (`roles/tailscale/tasks/system.yml`, imported by `playbooks/system.yml` under the tag
`tailscale`, never in an image): `ownership.yml`, then `install.yml` where `tailscale_wanted` and the Tailscale is the
role's (none there, or the one its marker marks), the log switch's drop-in before the package; nothing else of the
role, no 1.x move. Its variables are the four of that entry alone (`wiring.ENTRY`), `tailscale_wanted` a `chosen`
source, whether `vpn` is `tailscale`, as the wiring makes it. A configure runs the part last, apart from
`configure.SYSTEM_PARTS`, just before the join ([§16.4](4-engine.md#164-engine--the-workflows-one-module-a-verb)). `lib/claude_vm/guest/layer2/tailscale.py`'s step `vpn-join` is `state.yml`,
`connect.yml`, `settings.yml` and `report.yml` in plain code. Its probe reads as root what dpkg says, the role's
markers `tailscale-installed` and `tailscale-joined` (the node key of the login it made) and a Tailscale outside dpkg,
then `tailscale status --json` a second apart until it is neither `NoState` nor `Starting`, for 30 seconds at most, and
`tailscale debug prefs` where it runs. `decide(found, wanted)` holds the rules: the key is sent only from a settled
`NeedsLogin` with no `HaveNodeKey`, on a VM whose record says it never had a login (G1's `joined`, which configure hands the
step as `tailscale_joined_before`, a setting it requires: a run that hands none fails by name before the machine is
read), under a method that takes it and never an OAuth client's secret with no tags; and only to a VM at all
(`tailscale_key_allowed`, required as well, which configure sets for a VM read from Proxmox alone, the rule of
2.x's `tailscale_auth_key_allowed`): a listed machine (card J10), where nothing its root cannot change keeps whether it
joined, is never handed the store's key (`configure.own_secrets` leaves it out of its settings, and the sign-in's
`Tailscale.context` tells it none is filed without reading one), and is offered the web login alone, the method key
with no login failing with the sentence that names it, and NEXT STEPS' line (`key_not_allowed`, the engine's fact and
`aw status`'s block of a listed machine's, never 2.x's) saying the same; the sign-in's guard reads the key's kind only
where the target is known to be a VM (`tailscale_key_allowed` true); under
the method key, a VM that had a login and has none fails, naming why; a Tailscale or a login the role did not make is
reported and left; a node that has a login is never handed the key, since one Tailscale no longer accepts logs it out
(tailscale#19501); a sign-in of the role's that ended after its run (the marker `pending`, a login now) is recorded as
the role's; only the role's own running login is held to the rows, by one `tailscale set` naming only the settings
that differ, its tags compared and never set. The join is `tailscale up --auth-key=file:/dev/stdin` with the key on
its standard input alone, sent once; the state is read again, settled, and the marker made to say what the join left
(the node key, `pending` for a join whose `--timeout` ran out, which `tailscaled` goes on with, none after a refusal,
which is a report), each marker written from its command's standard input into a file beside it and then renamed.
After an `up` that ends `Unreachable` the key is never sent again in the run: a login read again is recorded, none fails the step, and the next run decides from a settled state. The step's `seen` says, by the
machine, whether its Tailscale has had a login, which configure writes into the VM's record ([§16.4](4-engine.md#164-engine--the-workflows-one-module-a-verb)). Off, `vpn` not `tailscale`, is
left as it is: the markers alone are read, nothing is logged out and no package removed. The key joins the run's
redaction list before anything is read, since a machine's words may echo it, and is read in `_key` alone. The step's
report is `lib/claude_vm/status/lines.py`'s `tailscale_report` line, what `aw status` says of the VPN too; it imports
`lib/claude_vm/engine/report.py` inside `_say` alone, as the other steps of layer 2 do, since `guest/` is imported
where the engine is not. `tests/unit/test_aw_tailscale.py` carries
`test_tailscale.py`'s cases against `tests/molecule/fake_tailscale.sh` on stand-in machines and greps every event,
file and call for every canned key.

**Tailscale's web login.** `lib/claude_vm/guest/signin/tailscale.py`'s `attend(ctx)` is one attempt at 2.x's
`web_login.yml` on one machine, for a run that signs machines in one after another to call. It reads the settings by
the join's `wanted` with `keyless`, so the store's key is never read on this path and the method `key`
is refused nothing for want of one (whether a key is filed is the run-set flag `tailscale_key_filed`, and whether it is an OAuth client's secret
`tailscale_key_client`, its kind alone, which the queue's provider sets, so that a line says the key is held back from
a VM that joined before, names the key as joining a VM only where one is filed, and says a client's secret with no tags
refused, as configure refuses it), and the machine as the join's step does (`layer2/tailscale.py`'s `read`), and starts a sign-in only where `possible(found, wanted)` holds,
2.x's `tailscale_login_possible`: Tailscale chosen, the package and the role's marker there, a settled `NeedsLogin`,
a method that is not `key`, and no expired login made by hand (`Found.expired_elsewhere`: a node key that is not the
marker's, with no sign-in of the role's pending), over which `up --reset` would put the role's settings and take the
login for its own. A machine it does not sign in gets one line, the join's report or why there is nothing to sign in,
and no `up`. Otherwise it runs one keyless `tailscale up --timeout=5s` with the join's flags, since each keyless `up`
mints a new page and the one on screen would stop working, and fails in tailscale's words where `up` ends neither
well nor at its own timeout. The page is read once, from `tailscale status --json` a second apart for 30 seconds at
most, until it holds an `AuthURL` or the node is `Running` or `NeedsMachineAuth`; the marker `tailscale-joined` says
`pending` before the page is said, so a page approved after the run is the role's login, which the next configure
records. The page is said as what the run waits for (a `waiting` event that carries it), and opened here only with
`login_desktop` and where it is Tailscale's own sign-in page (`https://login.tailscale.com/a/<hex>`) or a path under
`tailscale_login_server`, by `lib/claude_vm/desktop.py`'s `page_opener` and a child meant to outlive the run
([§16.8](8-runs.md#168-runs--a-runs-record-and-text-log-the-locks-a-detached-run)); a page the machine chose
elsewhere is said with a warning and never opened. Then only the state is read, every 5 seconds for
`tailscale_login_timeout`, to `Running` or `NeedsMachineAuth`, and a stop of the run ends the wait at its next read; a stop
before the `up` starts none, and one during it or the page's read says no page and opens nothing, the page still
marked `pending`.
A login is recorded, the node key in the marker, only once the settled state is `Running` or `NeedsMachineAuth`,
never from `HaveNodeKey` alone, which an expired node keeps while its page waits; a wait that runs out is the join's
report, the page still pending. `attend` returns whether the machine's Tailscale has had a login or has a sign-in
under way, the join's `seen`, for the record. `tests/unit/test_aw_signin_tailscale.py` carries `test_tailscale.py`'s
web-login cases against `tests/molecule/fake_tailscale.sh` on stand-in machines, and opens no page of the person's.

**GitHub's device flow.** `lib/claude_vm/guest/signin/github.py`'s `attend(ctx, *, fleet, run=None, show=None)` is one attempt at 2.x's
`device_flow.yml` on one machine. It reads the settings as gh's step does (`layer2/github.py`'s `wanted`), with
`github_projects_clone_protocol` and `login_desktop` (and `vm_projects_dir` and `editor_files_dir`, for the go's
path: `ROWS`), and gh's state by that step's `read`, and starts a flow only where `due` holds: the run manages gh,
the method takes the web (web, or auto with no token), the GitHub App's opt-in is off, gh reports its state, and it
holds no login but one GitHub refused; a machine it does not sign in gets that step's report, no flow and `None`. `due`
departs from 2.x's `github_projects_login_due`, which signed in again over a login gh could not check with GitHub
(GitHub out of reach, say): on a clean slate a login made by hand stays, and gh's step's report already says that the
run leaves it as it is. The flow is `gh auth login --hostname github.com --git-protocol <protocol> --web
--skip-ssh-key`, with `--scopes` where `github_login_scopes` sets any, run as the machine's account as a child the run
holds (B3's `hold`), under a wait of 930 seconds, which is also its far end's `timeout`, and under X26's wrapper,
`lib/claude_vm/guest/signin/__init__.py`'s `WRAPPER`, which `wrapped` puts in front of a held sign-in's command with
that sign-in's own name for bash's `$0`: `bash -c 'exec "$@" < <(exec 2>/dev/null; cat; kill -TERM 0)' aw-signin gh auth
login …`; GitHub's own (`UNMARKING`) takes the flow's mark (`FLOW_MARK`, below) as `$1` and removes it before its
`kill`, so that the mark ends with the flow, the run killed too. gh never reads its input and, with its channel gone,
polls until its code expires, about fifteen minutes; `sshd` runs the command as the leader of a process group of its
own, the process substitution alone holds the channel's input, so its `cat` reads its end however the channel ends (the
flow ended here, the run's end killing its `ssh`, the run killed and the kernel closing its pipe) and `kill -TERM 0`
ends the whole group, gh with it, while a gh that ends by itself keeps its exit status. Nothing is written on the
machine for the flow but its mark, and no pid is kept: the group is the record. Its output is read a line at a time as
it comes, on both streams (`Held.lines()` and `errors()`): gh 2.106.0 with no terminal prints all of it on standard
error. The code is the first word of GitHub's
shape, `XXXX-XXXX`, within 30 seconds, else the flow is ended and the machine fails with what gh said, every page it
named that is not GitHub's own withheld. The code goes on the run's redaction list at once, so no event and no record
carries it, and is shown in one line: by the caller's `show`, else on standard error only where `at_terminal` holds
(the job attached, its standard input a terminal whose foreground the run is, and its standard error a terminal),
which the live view says above its region and no listener writes down. A detached run's standard error is its text
log (`lib/claude_vm/runs/detached.py`'s `under_way`), and every run of the agents' server is detached, so there, and
anywhere else with no terminal, the default shows the code nowhere. Under `login_desktop` the page is opened here by
`desktop.page_opener`, as Tailscale's is, and the code given to `pbcopy`, `wl-copy` or `xclip` on its standard input,
never in its words. The `waiting` event says the page, `https://github.com/login/device`, which is fixed and never a
page read from gh, and where the code went: this run's terminal, the caller, or the clipboard; where it went nowhere,
that the flow needs a terminal, with the command that gives a fresh code; and, where no line showed the code, that gh
named a page not GitHub's own, where it did. Then the run waits for the
child to end, by an approval, gh's own expiry, the wait's limit or a stop of the run, which ends it; gh's state is read
again, and the outcome is that state, never gh's words. A login gets the marker `gh-device-login`, the digest of the
token gh stored (made on the machine, as gh's step makes it), mode 0600, which `destroy`'s release reads and gh's step
never does, and gh's step's report; an attempt that did not sign in fails the machine with why, the code's expiry or
gh's last line, and the command for a fresh code. `attend` returns a `Signin`: the machine, `signed_in` or
`cancelled`, the page, the code as a `Secret` and the account signed in; `None` where `due` does not hold. Every gh
sign-out of the product's, layer 2's and a release's (`github.LOGOUT`), ends the login without revoking its token:
from gh 2.106.0 a plain `gh auth logout` revokes the GitHub CLI OAuth token it holds, which ends that token wherever
else it is held, and the controller hands one token to every VM it signs in (live check F13: one VM's release signed
every VM and the controller out of GitHub). So it is `gh auth logout --hostname github.com --no-revoke`; a gh before
2.106.0 refuses that flag and its plain logout revokes nothing (cli/cli's `pkg/cmd/auth/logout`), so it gets none, by
the version `gh --version` says on the machine, and a version that cannot be read gets the flag: refused, never a
revoke. `tests/unit/test_aw_signin_github.py` holds
the device flow against `tests/unit/aw_signins.py`'s gh on stand-in machines, the endings
with nothing of the flow left on the machine, the code in no event, record or text log, the default `show` in a
detached run whose text log holds no code, `due`'s gates and the login it leaves unchecked, and a private repository
cloned after the sign-in.

**GitHub's ten.** GitHub documents, and no run here has observed (X15a was put off, O12a), that it keeps ten tokens for
one user, one application and one set of scopes, revokes the oldest when an eleventh is made, and makes at most ten in
an hour; every sentence below says so. Before a flow starts, once `due` holds, `attend` counts with `count(job, fleet,
*, env, own)`: `fleet` is the fleet's machines, each by its name with its `Target` where it runs, the reason it has
none where it runs with none (no address yet, a route that refuses it), and `None` where it is stopped, with each
machine of the fleet's other hosts that their listing does not call stopped and each other host that could not be
listed, by the reason this run does not read it (16.4's `counted`), the machine
signing in left out (`own`, its key and its name), and the probe's `github` part is read on every running one with a
`Target` at once (`guest/states.py`'s `document`), gh's kind of login told on the machine from its token's prefix, the
token never leaving it. Only kind `oauth`, the prefix a device flow gives, counts: never a token pasted by hand, a gh
signed out or a login GitHub refused. GitHub's refusal is its `HTTP 401` alone, layer 2's `REFUSED`, the one rule
`Found.refused` and so `due` follow: every other state of a login gh holds that is not `success`, an `error` of
another kind (a 403, which a spent rate limit may also give, a 429, a transport's error) or `timeout`, is a login
gh could not check with GitHub, which `due` leaves and starts no flow over, since a new token would be one
more of GitHub's ten while the old one may live. A running machine the count could not read is named unread: one
with no `Target`, named with its reason; one out of reach or whose gh is too old to report; and one whose gh holds a
login it could not check with GitHub, whose kind the probe does not tell; and one on another host of the fleet, or
another host whose machines could not be listed, counted as one. Every machine unread is counted as a
device-flow login (the owner's word of 2026-12-02), so a person is asked whenever an eleventh might end another
machine's login, and the line names each with why it was not read, a why several share said once after their
names, and says it was counted. The `Count` keeps the
logins, the machines read, those unread (and of them those unchecked and those with no `Target`, with its reason, for
the line's why) and those stopped. The count reads gh's kind alone, since which account the person will approve is
not known before the flow, so it takes every account's and every set of scopes' alike, and says so, with stopped
machines and the person's own computers left out. `counted` makes the sentence, which the line that shows the code
and the `waiting` event both end with: sign-in N of the ten; at the tenth, that the next one will end one of these
logins; past it, that GitHub will end the oldest of the others with nothing said on its machine, each "may" where
part of the count is only supposed. Past ten the flow starts only on a yes to `runs/ask.py`'s question, asked through
`run`, the run's Context, which `attend` requires as it requires `fleet`, with no as its default and Enter's answer;
with no terminal the default is the answer, as anywhere else in `aw`, so an agent's job, a script or a detached run
never starts it. `github_login_auto_start`, the caller's, never skips this question. A sign-in not started gets a
report (`not_started`), the same logins as the line and the machines unread, and NEXT STEPS naming the two ways on:
`Wanted`'s `login_command` at a terminal, which asks, or one token for every machine, `aw vault github_token`, with
`aw settings github_auth_method --value auto` where the method is `web` (which never uses a stored token), and then
`Wanted`'s `configure_command`; `attend` returns `None`.
`tests/unit/test_aw_signin_github_count.py` holds it on eleven stand-in machines, the question at a pseudo-terminal of
the test's own. Every road that starts gh's device flow is held to the ten: `aw deploy` and `aw login` through
`attend`, and the Claude terminal of `aw code`'s VS Code window, which `code` counts for as the window is planned,
which starts no flow at ten counted or with no count, and which starts one only where the go its `aw code` left, once
its count passed, was under `GO_MINUTES` (fifteen) old when the terminal started (16.4's `code`). Every sign-in leaves
its mark on its machine before its count reads the fleet, only its owner removes it, and every count reads each
machine's marks (`GOING`, by that machine's own clock) before its gh, and counts them, where gh is signed out, as a
sign-in under way, counted as a login (`pending`) and named in the line; a machine whose marks' read never reached it
is unread at once, with no read of its gh. So a flow that ends between the two reads is counted once, as the login it
made, and one that starts between them is counted by its own count, which reads this run's mark. The marks are
`attend`'s `FLOW_MARK` (`~/.config/agent-warehouse/gh-device-flow`, 0600, the run's ID in it),
written before its count and again as its flow starts, and removed, where it is the run's own, once its flow
ends (`_unmarked`, and the flow's wrapper `UNMARKING`), read for `WAIT`'s 930 seconds, the longest its flow runs; and,
in `code`'s helpers (`go_file`'s folder, from `vm_projects_dir` and `editor_files_dir`, under its home), each run's
own mark of its count (`COUNTING` and its ID, `github-counting-<ID>`, every one read), written before its count and
removed by that run alone on every way out, which no terminal reads, and its go (`GO`, `github-go`), written only after
a count that passed, both read for `GO_MINUTES`; and the terminal's mark of its flow (`FLOWING`, `github-flow`), read
for `WAIT`, the go linked to it, never over another, and touched as the flow starts, and removed by that terminal alone
once the flow ends, where it still holds the go's ID; while one is under its bound, no other window of the VM starts a
flow, and one past it, which marks nothing, is removed before the link while it holds the ID it was read with. Every
mark, and the go, is refused before the write where it is a link or no file (`MARK`, `code`'s `FILE`, the terminal's
look). So of two runs that count at once, or of one that
counts while another's flow is under way, at least one counts the other: both may be held, each saying so, and `aw
login` asks; neither makes an eleventh unasked. `attend` and `code` both give `count` the go's path.

**Claude's sign-in.** `lib/claude_vm/guest/signin/claude.py` holds `claude auth login` as the run's own `ssh` child,
as the machine's user, for as long as the person takes, to a deadline; nothing waits on the machine once that child is
gone, and nothing is written there for a sign-in: no pipe, no pidfile, no record of the run (experiment X26). It reads
three rows of the run's settings (`ROWS`), as Tailscale's sign-in reads its own, and a value not of its type fails the
attempt before anything runs: `claude_code_login_args`, words put after `auth login` (`--sso`, say), each printable
with no space; `claude_code_login_timeout`, the seconds claude has to answer a pasted code (120); and
`claude_code_login_approval_timeout`, the seconds the browser has to come back (300). `start(ctx)` finds `claude` where
2.x's role did (`bash -lc 'command -v claude'`, an absolute path, since `shlex.join` would quote a `~`), and holds,
through B3's `hold`, `env BROWSER=/usr/local/bin/aw-signin-page` before the sign-ins' wrapper, `wrapped` with bash's `$0`
`aw-claude-signin`, as GitHub's flow has it: `env BROWSER=/usr/local/bin/aw-signin-page bash -c 'exec "$@" < <(exec
2>/dev/null; cat; kill -TERM 0)' aw-claude-signin <claude> auth login …`. Claude Code 2.1.333 with no terminal does not
end when its channel does, so the wrapper is what ends it, its whole group with the `BROWSER` it started, however the
channel ends - the input closed, the `ssh` ended, the run killed, the connection lost - while a claude that ends by
itself keeps its own exit status. The group is the record: no pid is read or kept. `hold`'s deadline bounds the child
at both of its ends, `timeout` put before `env` on the machine, so that the wrapper's `kill -TERM 0` still reaches
claude in `timeout`'s group: the page's 30 seconds and 5 for the full one, then half an hour for the person to
read the page and paste (or the approval's seconds, where those are longer), then two answers; at it the local `ssh` is
ended and the attempt fails, saying so, and where the connection outlives the run the far end ends there too. claude
starts its `BROWSER` with its output on `/dev/null`, and with none it prints only a short page with no port, so the
system play puts a page writer at `/usr/local/bin/aw-signin-page` once, root's, mode 0755, under common's part
(`PAGE_WRITER`, two lines that print the page they are handed on a line of their own to `/proc/$PPID/fd/1`, claude's
own output, after its prompt, which has no newline). claude's output is read by bytes, 64 KiB of it kept, so that the
prompt is never a line cut short: `pages()` takes the short page, the paste's, and the full one, whose `redirect_uri`
gives the callback's port (1 to 65535, from the full page alone), each held to `claude_code_login_page_pattern`
(`PAGE_PATTERN`, held equal to the role's) and one plain URL; a page that is not Claude's is never offered, and with no
full page the paste alone is. The attempt is then `waiting`, a `Signin` value with its ID, the machine's identity, the
state (`starting`, `waiting`, `signed_in`, `cancelled`, `failed`), the pages and the port, and why, never the code.
`complete(attempt, code)` puts the code, a `Secret` read hidden by the caller, on the run's redaction list, then writes
it as one line to the child's standard input by `Held.send`, which alone reveals it; from then on every line claude
says, its output, the child's result and each `Signin`'s `said` have it struck, so that a claude, or a reply it
relays, that quotes the code says it nowhere. A line on standard error after it while claude still runs, a second
later, is claude asking for the whole code again (`That doesn't look like the full code ...` since 2.1.333, `Invalid
code ...` before: never keyed on the words), asked once more and then the attempt's end; no answer within
`claude_code_login_timeout` ends the attempt too. The outcome is the child's exit status through the wrapper - 0
signed in, once the probe reads the credentials file there (F2's `claude` part); 1 refused, claude's words quoted
through `plain_text` on one line; 143 ended - read once its output and error are read to their end.
`outcome(attempt)` waits for the child to end by itself, as it does once the browser's return reaches claude's own
callback through F17's forward, for `claude_code_login_approval_timeout` seconds at most: past them the attempt is
ended and fails with 2.x's words, "the browser did not come back within N seconds". `end(attempt)` closes the
child's standard input, gives the wrapper a few seconds, then ends the local `ssh` (B3's `end`); a Ctrl-C, the run's
end and a killed run end the child just the same, through C2's registry or the kernel's close of its pipe, and the
wrapper ends claude on the machine. Two sign-ins of one machine never overlap (G12's queue, the machine's lock), so no
rule is kept for an earlier attempt still waiting. `tests/unit/test_aw_signin_claude.py` holds the sign-in
against F38's stand-in claude, which, like 2.1.333, does not end at its input's end,
on stand-in machines whose `ssh` runs a command as `sshd` does (F39); the tests that need the full page, which the page
writer gives only through Linux's `/proc`, are skipped elsewhere.

**The markers of the logins the product made** (card J10). Beside gh's `gh-login` (the store's token) and
`gh-device-login` (the device flow) and Tailscale's `tailscale-joined` (the node key), a Claude sign-in the queue
made writes `~/.config/agent-warehouse/claude-login` (`guest/states.py`'s `CLAUDE_MARKER`), mode 0600, as the
machine's account: the SHA-256 of the account and organization `claude auth status` names after it (none where it
names no account, which is said), so that a release ends only a login the product made (`engine/signin_claude.py`'s
`mark` and `account`); a status not read after it, or a marker not written, fails that sign-in, saying so. On a listed machine
(`claude_code_key_marked`, which configure sets, true for one alone, and which a run that hands none fails by name
before the machine is read) `claude-settings` takes an `ANTHROPIC_API_KEY` in
settings.json as the product's only where `~/.config/agent-warehouse/claude-api-key` holds its SHA-256 or it is the
vault's: one it did not write is the owner's, neither removed nor written over, and said, with Remote Control held back
by it; the marker is written with the vault's key and removed with the product's own. Each name is reserved in
`fleet/paths.py`'s `RESERVED_ON_A_MACHINE`. `tests/unit/test_aw_machine_signins.py` holds the three markers after the
three sign-ins on a listed stand-in machine, the claude marker's mode, the key never revealed in the run nor sent to it,
and an owner's API key left in place. The pin's updater name and channel (card F52) are written and removed on a listed
machine by their own names, as on a VM, an owner's key kept beside them (`tests/unit/test_aw_claude_settings.py`).

**Claude's sign-in kept on the machine** (card F16a, the add-on's: L27's sign-in from any device, which needs an attempt
that outlives the run that started it). `lib/claude_vm/guest/signin/keeper.py` is 2.x's keeper (`browser_login.yml`,
gone with K28) behind the helper's verbs `signin-start`, `signin-complete` and `signin-end`, run as the machine's
account, each one document and its own exit status (`DONE`, `IN_THE_WAY` for another attempt, `FAILED` or `BAD`, as the
marker's); no workflow of 3.0 calls it, and the base's sign-in above is unchanged. Its files are that keeper's, in the
machine's `~/.config/agent-warehouse` (`FILES`, each a name `paths.RESERVED_ON_A_MACHINE` reserves), and one more,
`claude-login.status`. `start(ctx, told=, record=)` finds `claude` as `claude.py` does, then `signin-start` looks for an
earlier attempt: a pid in the pidfile whose process is still a `claude auth login` (`ps -ww`) and whose reaper has
recorded no end. One is refused, with 2.x's words, while the run its record names is under way or cannot be asked
about (`refused`, by `desktop.controller_run_state`'s rule alone: only a run of this computer, since it last started,
with no process of that start at its pid, is gone), and the person is told how to end it by hand; one of a run that is
gone is ended first (`signin-end`, below) and the start made again. Otherwise every file of an earlier attempt is
unlinked, never truncated; the browser that hands its page over is written (0700), the pipe made (`mkfifo`, 0600), and
the record `claude-login.run` written before claude's pid: the run that waits for it (`desktop.controller_run`, this
computer's name and start, the run's pid and its start) and the attempt's ID. A reaper, a program of its own (`REAPER`)
started in a session of its own on `/dev/null`, so it outlives the verb as Ansible's async wrapper outlives a task, and
never a bare fork, opens the pipe read-write as claude's standard input, the output file new (`O_EXCL`) as its output
and error, starts `claude auth login` itself, so the pid it records is claude's, waits for it to the attempt's deadline
(`claude.Bounds.deadline`, the base sign-in's half hour and the answers), ends it there, still its own unreaped child, and records
its exit status with the attempt's ID; the verb waits for the page and the full one and answers what claude printed,
which reaches a `Signin` only through `plain_text` and `claude.pages`. `complete(ctx, signin, code)` puts the code on
the run's redaction list and hands it to `WRITER`, a plain program on the machine's `python3` that takes it on its
standard input alone, since a helper verb's input is never a secret (`remote.helper`): it opens the pipe's path
read-write first, without following a link and never creating a file, and refuses anything there but a pipe; then, only
where the record's ID is the attempt's and claude has not ended, it writes the pasted line alone. A start removes the
old record before it makes the new pipe, and writes the new record after it, so a record that still names the attempt
after the open proves the pipe opened is that attempt's. A blank line is no code: nothing is written, and the attempt is
ended, `cancelled`, saying so. `signin-complete` then reads claude's answer after it, as `claude.py`'s `complete`
decides one (the whole code asked once more, the probe's read of the login). `end(ctx, signin)` ends claude by its
recorded pid only while that is still the attempt's claude with no end recorded, a TERM and a KILL a second later, asked
again before each, then removes the attempt's files; an attempt whose record names another ID is never touched. Each
returns the attempt's `Signin` (ID, the machine's identity, state, pages, port, why; never the code) and hands `told`
each state it enters. What is L27's: who holds the `Signin` between runs, and the page and the phone that complete it.
`tests/unit/test_aw_signin_keeper.py` holds it on stand-in machines.

**The keeper's unit** (card F26, the add-on's). Where the helper has root and systemd runs the machine, the keeper is
a transient unit of systemd's, tried first; sudo refused (`NO_ROOT`) or no booted systemd or `systemd-run` (`NO_UNIT`,
7) falls back to the pipe above, as the account, and any other failure of the root start is the start's. Each of the
two carries its reason (`step.not_run`'s, sudo's words, the vault named only where sudo asked for a password and
none is held), which every later verb as root (`watch`, `end`, a second start) fails on; where sudo refused the
vault's password, the attempt says so as it waits on the pipe. `start` asks
`signin-start` with `unit` `system` and the account. One start at a time holds `/run/aw-signin.lock` (`flock`), from
its first look to its record written; a second is refused at once, "another sign-in is being started there". Each
loaded unit named for an attempt (`aw-signin-<32 hex>.service`, no other name touched) is read (`systemctl show`): one
active whose record, in `/run/aw-signin/<id>/record`, names the unit's `InvocationID` is still waiting and the start is
refused, `IN_THE_WAY`, naming its ID, invocation, claude's pid (read from systemd's `MainPID` there, never recorded),
run and port, for the keeper to judge as above and end through `signin-end` with that invocation; any other is stopped
and `reset-failed`, and a folder of `/run/aw-signin` with no loaded unit is removed. A name not `not-found` after that
is refused. The folder is made `root:<group>` 0750, the account's primary group's, its pipe `in` 0660 (`mkfifo`), the
page file 0660 and the browser, F16a's recorder that writes the URL it is handed to the page file, 0750; then
`systemd-run --unit=aw-signin-<id>.service --uid --gid --service-type=exec --no-block --collect` with `RuntimeMaxSec=`
the attempt's deadline, `KillMode=control-group`, `NoNewPrivileges=yes`, its output `file:<folder>/out`,
`--setenv=BROWSER=<recorder>` and `ExecStopPost=+/bin/rm -rf <folder>` (as root, so the folder goes with the unit
whatever ended it). claude's input is the pipe opened by the account's own shell (`exec 0<>"$1"`), never
`StandardInput=file:`, whose open would hang on a pipe with no writer. `Type=exec`, never `simple`, makes a shell that
cannot exec the start's failure; the shell then execs claude, so a claude that cannot run is seen as the unit's end,
its words in `out`. Its network is never sandboxed (`PrivateNetwork=`, `IPAddressDeny=`): the browser's return reaches
claude's callback on its port. `systemd-run` exits 1 for any failure, so a name is taken only where systemd has the
unit loaded after it (`not_started`); any other failure says `systemd-run`'s own words, which the keeper reads through
`plain_text`. The verb holds `out` open, reads the page and the page file's full page, and writes the record,
`root:<group>` 0640: the run, the account, `started` (the time it was started), the deadline, the attempt's ID, the
unit's invocation and the port read from the full page's `redirect_uri`, the page held to `claude.py`'s
`PAGE_PATTERN` first, as `claude.pages` reads it. A start that fails once its unit is made (its pages' read, its
record's write) stops that unit (`_stopped`) and fails, and one whose answer cannot then be given, its asker gone (a job
killed while claude came up: X5's case 5b), stops it too and fails (`_unanswered`), which nothing else would end before
its `RuntimeMaxSec`; a start that meets an earlier attempt's unit still waiting, its run gone (a
controller's job whose process has ended), ends it first, as above (card L92). The record names no process: the attempt
is named by its unit's name and invocation ID, which `signin-end` stops it by. The keeper's `Signin` is a `Held`, with the unit and the invocation.
`complete` hands the code to `UNIT_WRITER`, run as root with the code on its standard input (never through the helper):
it opens `out` first, then `in` without following a link and never creating a file, refuses anything there but a pipe,
a record of another ID (4) or invocation (3), a unit not active, and a pipe that is not claude's input
(`/proc/<MainPID>/fd/0`, 5), seeks `out` to its end, writes the line, and reads claude's answer through that
descriptor until the cleanup unlinks it (`st_nlink` 0) or claude falls silent; the verdict is claude's words read
there, never systemd's after the end: `signed_in` where it said so (then the probe, as `claude.py`), a refused code
`failed` at once with nothing asked again, the whole code asked again only while claude still runs.
`watch(ctx, signin)` is the reader of the browser's return: `signin-watch`, as root, opens `out` and, while the record
names the invocation, waits until the cleanup unlinks it or the attempt's time passes, and answers what claude said,
judged as `complete`'s. Where `out` is already gone, it is asked for the account and the login file's identity at the
start: the start reads the account's `~/.claude/.credentials.json` just before `systemd-run` (its device, inode, size
and mtime, or none) and answers it beside `began` (its time, by the machine's clock), and `Held` keeps both. The watch
is `signed_in` only where the file is there and its identity has changed, so no clock, nor a step of it, decides; any
writer of the file after the start counts, the person's own `claude` login there or an attempt on 2.x's pipe as much
as this one. A file as it was is left as it is and said, the attempt `failed`; none, or an identity not known, is
`failed` too.
`callback(signin, address)` takes the address the browser came back to as a `Secret`, since it carries the
authorization code as the paste does, and returns it, still a `Secret`, only where it is the attempt's own
(`http://localhost:<port>/callback`, `code` and `state` alone, the state the full page's), since any request to
`/callback` ends claude's attempt; anything else, an address `urlsplit` cannot read among them, is `None`. `end` with
the invocation stops the unit only while it is still that invocation's, `cancelled`, and waits for its folder to go;
where the unit had ended by itself, the login file is read and judged as the late watch's. The two keepers do not see
each other's attempts: the pipe is
kept only where the unit cannot be, so a machine has attempts of both only where one run had the unit and another did
not: its sudo or its systemd changed between them, a run held no vault `vm_password` where sudo asks one while another
held it, or a sudo session failed once.
`molecule/keeper/` holds it on systemd 249, 255 and 259
([§11.3](../testing.md#113-the-playbook-scenario--just-test-system)) and `tests/unit/test_aw_signin_unit.py` its
tables.

**Claude's sign-in at this computer.** `claude.py`'s `attend(attempt, run, attended=)` is the person's part of a waiting
attempt, 2.x's `browser_login.yml` (gone with K28) from the page read to the wait, with the run's own Context (`run`) for its one
question. It reads the run's `vm_name` and `host_flag` (its `RUN_SET`), for the line that signs the machine in later,
and `login_desktop` (`lib/claude_vm/guest/signin/forward.py`'s `ROWS`), each held to its type before anything else, a
bad value the attempt's failure. With no terminal (`runs/ask.py`'s `terminal()`) and no `--attended`, the agents'
server's word that someone is at the screen, nothing is asked or forwarded: the attempt is ended and the machine left
with its NEXT STEPS line. The browser comes back by itself where all of this holds: `login_desktop` on, a full page of
Claude's whose port a forward takes (1024 to 65535), a browser here to open it (`desktop.py`'s `page_opener`, by the
sign-ins' `opener`), and the run not itself over SSH (`SSH_CONNECTION`), where the browser would be another computer's.
Then `forward.hold` makes B3's `forward` ([§16.6](6-ssh.md#166-ssh--the-runner-over-openssh)), a connection of its own
(`ControlPath=none`) through the machine's route, one `-L` for each loopback family (`127.0.0.1:<port>:127.0.0.1:<port>`
and `[::1]:<port>:127.0.0.1:<port>`), its far end `timeout <deadline> cat` on a pipe the run holds and never writes, so
that it ends on both sides the moment the run ends, however it ends (experiment X26); its deadline is the approval's
seconds and a few, since the attempt fails at those. `ssh` with `ExitOnForwardFailure` exits 255 at once where the port
is held here on either family, so a forward still up after `SETTLE` seconds is taken as made. The full page is said (a
`report`, NEXT STEPS's line kept while the machine is signed out), the run's record says it waits (`waiting`, with the
page), the page is opened as a child meant to outlive the run, and `outcome` waits for claude to end by itself once the
browser's return reaches its callback, for `claude_code_login_approval_timeout` at most, or until the forward ends; the
forward is closed (its pipe, then its group) however the wait ends. A forward that fails, or ends while the browser is
away, is said and falls back to the paste, as does every other case. The paste says the short page (opened here at a
terminal by the full page's rule, `login_desktop` on and the run not over SSH: one predicate, `_at_the_desk`) and asks
`Code:` hidden, through `runs/ask.py`, never `/dev/tty`: the sign-ins' `pasted` takes the space around the code off and
makes a blank one no answer (it alone reads the code's value here), and the code is handed to `complete`, which writes
it to claude's standard input; where claude asks for the whole code again, that is said and `Code:` asked once more.
Enter alone, a blank code or no terminal is the skip: the attempt ended, "no code was entered", and the machine's `aw
login <name> --only claude` line kept for NEXT STEPS. One Ctrl-C at the question ends the run, the attempt with it. Each
end is said once: signed in, the line taken back; failed, why with the line. Two sign-ins of one run are one machine
after another, so no lock is taken for this computer's desk; a port another run holds fails this forward, which falls
back to the paste. `tests/unit/test_aw_signin_forward.py` holds both paths and the skip on stand-in machines, the paste
at a pseudo-terminal of the test's own, the forward's endings at a Ctrl-C, the run's end and a killed run with nothing
left on either side, and the openers as recorders of the test's own.

**A person's keys.** The keys a machine accepts are the person's own, `vm_ssh_public_keys`, and layer 1 alone adds them:
`common`'s keys tasks (`roles/common/tasks/keys.yml`) put each listed key on the account, every line of it made the
listed form, and leave every other line, so the list only adds and a key that is on a machine and not in the list stays.
They find a listed key where `sshd` reads a line's key, at its start or after one word of options
(`common_ssh_key_options`, a backslash escaping a double quote alone), so a line of another key whose comment or forced
command names a listed key is not its line. No task the system play reaches takes a key off `authorized_keys` or writes
the file whole: each task that names the file or `~/.ssh`, or a variable that does, in any of its keys (its arguments,
`vars`, `loop` and `with_` values, `when`), is a read, `~/.ssh` made a folder, a `lineinfile` that adds its line with no
pattern, or a `lineinfile` or `replace` whose pattern, its task's and its role's variables put in and each value a
template gives escaped, matches within one line, and which, rendered for a listed key as Ansible renders it, writes the
listed line and finds no line `sshd` reads as another key's (`tests/unit/test_aw_keys.py`, through the ratchet's walk).
And nothing of the engine sends Proxmox's `sshkeys` but the create's settings call (`create.settings_call`), since a
changed `sshkeys` makes a living VM's next start a new cloud-init instance; the same test holds it by a scan. Taking a
key off is an act of its own, never the side effect of two lists that differ: `aw deploy --only configure --remove-key
<fingerprint>` takes each line whose key has that SHA256 fingerprint out of every file sshd reads for the account,
through the key lines' verbs above (`keylines.holding`, then `keylines.remove` with `Given`; card J19), as the account,
never as root, every other byte of each file kept. A line's key is read as `sshd` reads it: options in front skipped, a
quoted one whole, a backslash escaping a quote alone, an RSA key under `rsa-sha2-256` or `rsa-sha2-512` its key, a line
commented out no key's; a line of another key whose option or comment names this one is kept. A fingerprint on no line
is no key to take off: nothing is run or changed, and the VM is said to hold none in the files it read and goes on,
since a VM may never have held the key of a computer that is lost. Refused with nothing changed: a key the list
names, which the next configure would put back; and a key this computer's ssh offers the machine, which the run may be
using. What ssh offers is asked of ssh for each
machine (`runner.shown`, `ssh -G` with the machine's whole line: the product's options, `vm_ssh_options`, the person's
own `~/.ssh/config`): the agent its `identityagent` names (a path, `${VAR}` or ssh's older `$VAR`, else the run's
`SSH_AUTH_SOCK`), asked for its keys, and each `identityfile`'s public half; and the authority that signed each
certificate ssh offers (an `identityfile`'s `-cert.pub`, a `certificatefile`, one the agent holds; `keys.py`'s
`signer`), since a `cert-authority` line of that key lets this computer in (J17's review 374, finding 9; card J19a),
the refusal naming the certificate; an identity file that is there whose public half cannot be read, a certificate
that is there and cannot be read (review 508's L5), one named with a token `keys.py` does not expand, a `pkcs11provider`, whose token's keys it cannot
list, or an agent that is there and does not list its keys within `AGENT_SECONDS` (silent, a failure, an answer short,
malformed or too large, or any socket error but nothing listening, which ssh would mostly take for no agent, though it
waits on a full backlog and then uses the agent), refuses the key
too, the agent's sentence saying what it did and never what it sent, with the way out: unlock it, or, where the key is
in no agent, run without it (its variable unset, or `IdentityAgent none` in `~/.ssh/config` or as `-o` in
`vm_ssh_options`); a `.pub` put beside it is offered for an identity file alone. Nothing listening at the agent's socket
is no agent, as it is to ssh. A full backlog refuses, as ssh would wait on it: Linux answers it `EAGAIN` at once, and
macOS 26 lets the connect wait, which ends at `AGENT_SECONDS`; a macOS that answers it `ECONNREFUSED` takes it for no agent, the one road on which
an agent that is there reads as none. A path longer than a socket's address may be (104 bytes on macOS, 108 on Linux)
refuses too: its connect fails with no error number. A locked OpenSSH
agent lists no keys, so it refuses nothing, as ssh offers nothing from it. `deploy` refuses a listed key, and one the run's own environment offers, before the run. A computer that is lost has the one procedure: its key out of `vm_ssh_public_keys`, then `--remove-key` from
another computer.

**An image.** What a golden image carries is declared once, in `lib/claude_vm/guest/image.py`. `build_steps()` names
what runs against a build machine, in its order: the system play under the tag `image` (`image.TAG`), which imports the
`image` entries of `common` and `dev_tools` as they stand (`roles/common/tasks/image.yml`,
`roles/dev_tools/tasks/image.yml`), each tagged `[image, never]` so that no converge runs either and the tag reaches
every task they include, after the play's opening tasks, which run under any tag; then layer 2's `claude-install`, the
one way Claude Code is installed. Nothing else is in an image: not the VPN (Tailscale's part is its own tag), not the
editors' needs (`vscode_server`'s role runs under its own), not a login, a `ciuser` or anything read from one machine.
Its play variables are written by `image.variables(path, settings, secrets=...)`: `wiring.role_variables` of the two
roles, made with a fixed name in place of a machine's and every variable made from that name left out, so the variables
file holds no machine's name, through `system.variables`, whose refusals hold. It holds no
`common_user_passwordless_sudo` either: no image step reads it (`roles/common/tasks/image.yml` leaves sudo to
configure) and it is no image option, so an image is built with it false as with it true, to the same key and with
nothing of the password, and each clone's configure serves it with the vault's `vm_password`.
`generalize(job, target, ...)` makes the machine one of no one by the scrub,
`playbooks/tasks/golden_generalize.yml`, as it stands, imported after root's
temporary directory by a play of its own, `playbooks/generalize.yml`, run through `layer1.run` once the steps have run,
so that the image play's handlers have run before the host keys go: its variables are the account whose home it scrubs
(`vm_user`, the route's account) and, where the caller says the machine is a container (`container=True`, the system
scenario's), the scrub's switch for one, else the SMBIOS UUID the machine must show (`uuid`, `claude_vm_golden_build_uuid`:
16.4's bake gives the build VM's), which the play's import hands the scrub as `claude_vm_golden_held_to`, the one name
the shared tasks read, as `golden_build.yml` hands the one it records, to hold the machine to it before it deletes
anything and in each command that cannot be undone (`tasks/golden_identity.yml`), an empty one refused, and that name
refused wherever the host's own vars hold it (an inventory or extra var); a `uuid` of `""` beside no `container` is a
`ValueError`; its commands are on the ratchet's list with their reasons, as the system play's
are, and it fails (`image.Failed`) unless it ran whole, said by the last failing task's own words as the job heard them
(its message, else what it printed), since the child's own output is its events and may be empty. The key an image is
selected by, `key(settings, secrets=...)`, hashes what the steps run (`image.files()`): every file the parts' image
entries reach, by `golden.reached`, and the scrub, `golden.py`'s own walk with `lib/claude_vm/golden.py` unchanged; the
generalise play and each tasks file it or the image mode imports; the system play's image mode as parsed
(`image_mode()`: its variables, its opening tasks and the tasks tagged `image`, so that a change to the converge alone
leaves the key); and the source of every layer-2 step `build_steps` names. No file of the `claude_code` role is read
but its argument specs' `image_options` names, since no step of an image runs one. The options are each baked role's `image_options` names, as the steps are given them
(`common` and `dev_tools` from the image's variables, an option set nowhere given its role's default, so an option set
to its default gives the image left alone and its key; `claude_code`'s from the settings, else the install step's
defaults, its user `vm_user`), so two builds of the same settings give one key and a changed option, role file, scrub or
install step another. A secret the run opened, held in an option, refuses the key by the option's name
(`image.Refused`), struck and never revealed: an image is every clone's. Card E18's build runs the steps on a build VM
and makes the golden's key with `golden.golden_key` from this digest, its build and its base; a clone of a golden is
configured in full, and nothing skips on an image's say-so. `tests/unit/test_aw_image.py` holds it, and the system
scenario builds an image's layer 1 and generalises a container last
([§11.3](../testing.md#113-the-playbook-scenario--just-test-system)).

**What a machine should be.** `lib/claude_vm/guest/desired.py` decides whether a configure runs layer 1's child (card
F28). `digest(settings, choices, version)`, a pure function, is what the machine should be: a SHA-256 over the play's
variables `wiring.role_variables` makes of the settings for every part (the play's own wait left out), its choices
(`Choices`: its name, and the VMs' password, where passwordless sudo is off and layer 1 puts it in place, as an HMAC
keyed by the host's token's secret, never its value) and `version()`, the digest of every file of the play's roles (each
folder whole, a `molecule` or `__pycache__` folder under the checkout and a file whose name starts with a dot left out),
the play, its task file, the engine's plugins and the modules they import (`__init__.py`, `text.py`, `checks.py`), with
ansible-core's version, so that a changed setting, role file, template, plugin or Ansible changes it (`HELD` names the
three). What the probe reads is `TABLE`, a row for each task file the play runs (`golden.reached`), each keeping the
SHA-256 of its task file, and of the vars files a literal path of it copies (`held`), as it was last read against them
(a changed one fails `tests/unit/test_aw_desired.py` until its row is read again and the hash moved), each listing the
files read (kind, owner, a mode but a link's, a link's target and a file's SHA-256; Tailscale's installed marker under
its 1.x folder among them, which `ownership.yml` looks for, and the play's cloud-init drop-in with its folder), the
files that must be there, the packages dpkg must hold installed, the units' load, file and active states, npm's global
packages by name and version, the account and the hostname, and what makes layer 1 due whatever it reads: apt's upgrades
(what `apt-get -s --with-new-pkgs upgrade` would install, as `apt.yml`'s `upgrade: safe` does), its lists older than the
cache's valid time, a download left in apt's cache; and cloud-init where the play waits for it. What only the child does
is `CHILD_ONLY`, and a row's `child`: passwordless sudo off, whose password the child puts in place. A task file with no
row, or an option a row cannot read, is no state the probe reads, so the child runs (`ask`'s `child`). The helper's verb
`present` reads a machine for `ask`, as root, changing nothing, its programs its own `ALLOWED` (`dpkg-query --show`,
`systemctl show`, `cloud-init status`, the safe upgrade's simulation) and the probe's `run`, packed with it
(`bundle.WITH_PROBE`). `decide(converged, present, wanted, ask, found)` gives why the child runs, "" where it is left
out: no digest recorded, a digest that differs, a row that leaves it to the child, nothing read, a due state, or a read
whose digest (`seen`) is not the one the last converge recorded. Configure records both after a whole converge
([§16.4](4-engine.md#164-engine--the-workflows-one-module-a-verb)), and `aw status` says the VMs whose digest differs.
`tests/unit/test_aw_desired.py` holds the digest's inputs one by one, the table against the play, each state the verb
reads and its absence, and the decision; the system scenario holds a second configure that starts no child and a removed
package that starts it.

**How the engine's tests reach a machine.** A test of the new engine reaches no real machine: it reaches a stand-in,
a directory of the test's own that `tests/unit/aw_machine.py` makes, through the SSH runner ([§16.6](6-ssh.md#166-ssh--the-runner-over-openssh)) as it reaches a
VM. `machine()` gives each an identity made for the test (`agent-warehouse-<a UUID>`), a made-up ed25519 host key, an
address from RFC 5737's documentation ranges, never a real network's, and a directory that holds its home, made for a
state as the stand-in VMs make theirs (`tests/unit/test_status_vms.py`), the files the probe reads, `root/`, the
home a command run under its `sudo` is given, and a `bin/` of stand-ins found first on its `PATH`: the
`systemctl`, `dpkg-query` and `getent`, the fakes' `tailscale`, a `claude` and a `gh` of `tests/unit/aw_signins.py`, a
`python3` that is the test's own Python, on every system (macOS's own is 3.9), coreutils' `timeout` as the runner's
far end uses it, an `sshd` whose `-T` answers under that `sudo` alone (the machine's `authorized-keys-file`, else
sshd's two default files), a `bash` that is this computer's own run with no system profile
([§11.1](../testing.md#111-unit--just-test-unit)), and a `sudo` of its own. The `claude` and
the `gh` sign in as Claude Code 2.1.333 and gh 2.106.0 do held over `ssh` with no terminal (experiment X26), and hand
every other call to the fakes, `tests/molecule/fake_claude.sh` and `tests/molecule/fake_gh.sh`, sourced as they are,
which 2.x's tests keep: `claude auth login` never ends at its input's end, only at SIGTERM, which it logs and ends with
143, by its own outcome, or 900 seconds after its input's end (the seconds of a file `fake-deadline`, where there is
one), logged and exit 1, so that a stand-in a failed test left does not stay on a lane; prints the short page, then its
prompt with no newline; with `BROWSER` set listens on `127.0.0.1` for its callback and runs `BROWSER` with the full
page, its input and output on `/dev/null`, so that a page writer reaches the channel only through `/proc/$PPID/fd/1`;
answers a code with no `#` on standard error and waits again; refuses one with `Couldn't log in: …` and exit 1; and ends
its attempt from its own callback, never through its standard input. A callback of another attempt's state or with no
code ends the attempt as a refused code does, `Couldn't log in: …` and exit 1: the strict side, the stand-in's choice,
X26 having sent no such callback. `claude --version` is `2.1.333 (Claude Code)`, or `2.1.296 (Claude Code)` under a file
`fake-2.1.296` of the stand-in's own, and the fake's `fake-absent` holds for every call, the sign-in too: bash's line
and 127. gh's device flow prints every line on standard error, an empty line first, and never reads its input, and its
logout of a stored token with the `gho_` prefix, which the device flow gives, revokes it as gh 2.106.0's does: it
prints gh's revoke line, records it, and puts the token on the stand-ins' shared list of revoked tokens
(`FAKE_GH_REVOKED`), so a later `auth status` of that token on any machine is refused, HTTP 401; a token already
revoked fails with gh's HTTP 404, its login kept, exit 1. With `--no-revoke` it revokes nothing and prints gh's
warning. `gh --version` is 2.106.0's, or a file `fake-release`'s: a gh older than 2.106.0 revokes nothing and refuses
`--no-revoke` as an unknown flag. With no login stored, or a `--user` that is not the stored login, the logout refuses
in gh's words (`not logged in to any hosts`, `not logged in to github.com account <name>`), exit 1. The `sudo` runs as the same user,
with sudo's `env_reset` and `secure_path` (`root/` its `HOME`, the machine's `PATH` whatever the caller's), takes `-l`,
`-v`, `-k`, `-K` and the long options and refuses a shell, records each call's `-n` and `-S`, and, made with a password,
refuses `-n` for want of one and on `-S` reads a line an attempt, each to its newline or carriage return: a wrong one is
followed by the next line, up to sudo's three, as experiment M-2 saw sudo do, so a caller that sends anything after the
password's line before sudo has answered loses it as an attempt. `ssh_stand_in()` gives the folder of an `ssh` that a
test puts first on its own `PATH` (`first_on_path`): it reads the runner's words as `ssh` reads them, refuses with 255
an address no machine has and words whose first `StrictHostKeyChecking` is neither `yes` nor `accept-new` or whose first
`BatchMode` is not `yes`, and checks the key of the machine at the address as `ssh` checks it, under the first
`HostKeyAlias` (or the address) in the files of the first `UserKnownHostsFile` (or `~/.ssh`'s two, `~` the test's own
home), never in this computer's own `~/.ssh`: the machine's key filed there passes; none filed is refused under `yes`
and filed under `accept-new`, as a first use files it; another filed is refused; each refusal in `ssh`'s words. So a
connection that names one machine's identity at another's address is refused, as the rule that a VM reporting a
sibling's address is refused rests on. `filed()` files a machine's key under its identity, in the file `target()`
checks unless given another. The stand-in records every call in that machine's `calls.log` (its words and the names of
its variables, never their values), and runs the command with `/bin/sh -c` in the machine's home as `sshd` runs one
with no terminal: in a session of its own (so `/dev/tty` fails at once), out of the stand-in's own process tree (a
keeper forked away from it, which the system then holds, carrying nothing of the stand-in's environment, as `sshd`'s
process carries nothing of its caller's - a run's mark among it, which the run's end follows ([§16.8](8-runs.md#168-runs--a-runs-record-and-text-log-the-locks-a-detached-run)) - starts the
command, waits for it and hands its status back on a pipe), on pipes the stand-in holds, with that home, its `bin/`
first on `PATH` and the test's own failing stand-ins next, `GIT_CONFIG_NOSYSTEM`, since a VM's git reads no system
config of this computer's (its credential helper, macOS's login keychain), and nothing else of the test's environment;
its standard
input is copied to the command's whole, and the
command's output and error to its own until both end, whatever ends its caller hands it: one it left nonblocking, or
one socket for input and output, as an `rsync` hands its `-e` command, is waited on where it would block, as `ssh`
polls its own, so an input with nothing in it yet is no end of it, and the hand-off's `rsync` reaches a stand-in as a
VM (`tests/unit/test_aw_machine.py`). So the end of the local `ssh`, the runner's, a kill, or an
attached run's own at a Ctrl-C, a `SIGTERM` or its settling, which reach everything under the run and nothing of a VM's,
closes the command's input, output and error and sends it nothing: a command that never reads or writes them goes on,
as on a VM (experiment X26), and only a wrapper that ends the command's group at its input's end leaves nothing; a
`kill -TERM 0` in the command reaches its own session alone. The stand-in takes `SIGHUP`, `SIGINT`, `SIGQUIT` and
`SIGTERM` as OpenSSH's client loop does, exiting 255 (`Killed by signal N.` said from `LogLevel=VERBOSE` up), so a held
child's result after B3's `end` is `Unreachable`, as over a VM. The stand-in records each session by its leader's pid
in the test's stand-ins folder, `left()` names what is still running in a machine's, and the kit ends every process
left in one once the test ends; `-O check` and `-O stop` answer as a live master would, and a forward is recorded and
never opened, but one with `ExitOnForwardFailure=yes` that binds the address `forward_held()` named fails at once, 255,
in `ssh`'s words, as at a port held on this computer. A `ProxyCommand` other than
`none`, the first given, is run as `ssh` runs one before the key is checked, its tokens expanded, its standard error the
`ssh`'s own (so what it leaves running holds that, as under OpenSSH), and the connection goes on only where it answers
as an SSH server first does; `ssh -G`, which dials nothing, is answered by this computer's own
`ssh` by its path, given the test's own configuration (`-F` with `HOME`'s `.ssh/config`, or `/dev/null`, where the line
gives none), since OpenSSH finds `~` in the account database and would read the developer's. `hop()` makes a stand-in
Proxmox host the hop to the machines (16.4's routes), at one of RFC 5737's addresses or the fake Proxmox's own: its `-O
check` and `-O stop` answered from a file at the socket's path (live, or stale for a socket nothing listens at), its
master's open writing that file or refused as a login is, and a forward through it (`-W`) meeting, in the mode
`hop_modes()` sets, the host refusing to forward, `ssh` failing to use it, a machine that says nothing, a login that
never ends, or the machine's `sshd`'s first words. `unsigned()` makes a machine's logins, or a hop's, ones that the
person's agent never signs. `planted()` makes a VM of the Proxmox fake that machine: its guest
agent reports the machine's address on the VM's own card, and its SMBIOS UUID is the identity's. An adopted machine is a
stand-in made without it. Layer 1 meets a stand-in only in a play of one task over its test-only `local` connection
(`layer1_host()`), which touches only the machine's directory, since the real roles would run as root on the computer
running the tests: they converge in a Molecule container.

What the module's own code writes is under the test's directory, but a machine is a directory, not a confinement: a
command on one can still write the computer's `/tmp`, reach a file by its absolute path and read its ancestors'
environment, and finds the system's programs past its `bin/` (on macOS BSD `tar`, and no `timeout`, `sha256sum` or
`flock`). So each card points the absolute paths and URLs of its steps at the machine's directory or at a fake, and a
command that needs GNU's tools brings a stand-in for each into the machine's `bin/`, or marks its macOS case with why.
No test of the engine writes an `ssh` stand-in of its own, or hands the runner one, but the SSH layer's own tests, the
guard's, and one that tests a child named `ssh`, which `tests/unit/test_aw_machine.py` names with why.
