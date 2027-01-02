"""Stand-in machines for the new engine's tests: directories of a test's own that B3's runner reaches as if over SSH
(docs/architecture/engine/10-guest.md §16.10).

- `machine(root, name, **state)` makes one under root: an identity made for the test (agent-warehouse-<a UUID>), a
  made-up ed25519 host key of its own, an address from RFC 5737's documentation ranges, never one of a real network, and
  a directory that holds `home/`, its HOME, made for a state as today's stand-in VMs make theirs
  (tests/unit/test_status_vms.py's `_vms`, held equal by a test), `system/`, the files the probe reads, made by the same
  `_tree`, `root/`, the home a command run under sudo is given, and `bin/`, the stand-ins a command finds first: today's
  systemctl, dpkg-query and getent, tests/molecule's fake tailscale, a claude and a gh whose sign-ins behave as Claude
  Code 2.1.333's and gh 2.106.0's do over a held child and whose every other call is tests/molecule's fake's
  (tests/unit/aw_signins.py), a python3 that is the test's own Python, coreutils' timeout as the runner's far end uses
  it, an sshd whose -T answers under that sudo alone, as root alone is answered (the machine's
  `authorized-keys-file` its AuthorizedKeysFile, sshd's two default files where there is none, each call's arguments
  appended to its `sshd.log`), a bash that is this computer's own run with no system profile, and a sudo of its own. As
  a login shell that bash reads the home's profile alone, never this computer's /etc/profile (macOS's puts Homebrew's
  folder first), and where it then finds claude, gh or tailscale outside the test's own directory and the machines' it
  runs nothing, exits 126 and names each in the desktop stand-ins' calls.log, which fails the test (LOGIN). A setsid
  stands for util-linux's, which macOS lacks (SETSID). That sudo
  runs the command as the same user, with root/ as its HOME and its secure_path as its PATH, and records each call's -n
  and -S in the machine's `sudo.log`; made with `sudo_password=`, it refuses -n for want of one and on -S reads a line
  an attempt, up to sudo's three, each kept as a digest only.
- `ssh_stand_in(root, machines)` gives the folder of an `ssh` for the first place on a run's PATH
  (`engine_guard.first_on_path`, or `first_on_path=` for a run of the kit's). It reads B3's words as ssh reads them;
  refuses with status 255 an address no machine has, and words whose first StrictHostKeyChecking is neither yes nor
  accept-new or whose first BatchMode is not yes; checks the key of the machine at the address, under the first
  HostKeyAlias (or the address), in the files of the first UserKnownHostsFile, as ssh checks it: one filed passes, none
  filed is refused under yes and filed under accept-new, another filed is refused, each in ssh's words; appends its
  words and the names of its environment's variables to that machine's `calls.log`; runs the command after the address,
  the machine's interpreter by its path (bundle.PYTHON) its python3, with /bin/sh -c in the machine's home as sshd runs
  one with no terminal, in a session of its own out of its own
  process tree (a keeper forked away from it, with nothing of its environment, as sshd's own process, waits for the
  command and hands its status back on a pipe), on pipes it holds, with that HOME, its bin/ first on PATH, the test's
  own failing stand-ins next and the system's folders last, GIT_CONFIG_NOSYSTEM, since a VM's git reads no system config
  of this computer's, and nothing else of the test's environment, the home's `.bashrc` read first where it has one, as
  bash run by sshd reads it; copies its standard input to the command's, and the command's output and error to its own
  until both end, so that its own end, or an attached run's end of everything under it, closes the command's input,
  output and error and sends it nothing (experiment X26: a command that never reads or writes them goes on); exits 255
  at SIGHUP, SIGINT, SIGQUIT and SIGTERM, as ssh's client loop does; and records the session by its leader's pid in the
  test's stand-ins folder (aw_kit.SESSIONS), where `left(machine)` finds what still runs and engine_guard ends it once
  the test ends (aw_kit.end_sessions). -O check and -O stop answer as a live master would; a forward (-L) is recorded
  and never opened, but one with ExitOnForwardFailure=yes whose bind address `forward_held(machine, address)` named
  fails at once, 255, as ssh fails at a port held there; a command's SSH_CONNECTION is the one `reached_over(machine,
  address)` names, and none is set otherwise. A ProxyCommand other than none, the first given, is run as ssh runs one
  before the key is checked, its %-tokens expanded, its standard error ssh's own, and the connection goes on only where
  it answers as an SSH server first does. ssh -G is answered by this computer's own ssh, by its path, given the test's
  own configuration (-F with HOME's .ssh/config, or /dev/null, where the line gives no -F), which dials nothing and
  reads nothing of the developer's - after the seconds a file slow-G beside it holds, or ended by a signal where a file
  killed-G is there, as a person's Match exec may make it; it never runs this computer's ssh otherwise, never reads or
  writes this computer's own ~/.ssh, and refuses a command that names a sudo by its path, which on a lane would be this
  computer's own and run as root on the runner. One line alone is taken: aw status's probe, word for word as
  status/reach.py sends it, run by the machine's own sudo as the account, in the test's own Python (STATUS_PROBE), which
  points what the probe reads at the machine's directory and answers for apt itself, so that nothing of this computer's
  is read.
- `hop(root)` makes a stand-in Proxmox host the hop to the machines (engine/routes.py), in the modes `hop_modes()` sets:
  its -O check and -O stop are answered from a file at the socket's path (live, or stale for a socket nothing listens
  at), its master's open writes that file or is refused as a login, after the seconds a slow login takes, and a forward
  through it (-W), to every machine or to one address, meets the host refusing to forward, ssh failing to use it, a
  machine that refuses the connection, says nothing, or closes it before a word, a login that never ends, or the
  machine's sshd's first words.
- `says(machine, words)` makes every connection to the machine end before its command runs, ssh saying words of it.
- `unsigned(machine)` makes every login to the machine, or to a hop with no shared connection live, one its sshd
  answers and the person's agent never signs.
- `offered(machine, line)` lets a login of its own (ControlPath none) in only where a line of line's key stands in the
  account's authorized_keys or authorized_keys2 (another account's own file, `also_takes`), as sshd would; one naming a
  socket is asked too, but where a login of that account's opened a master there (ControlMaster yes or auto) not stopped
  since, which it rides, asked nothing. A login runs the
  command= of that key's line where it has one, as sshd runs a forced command (the read job's line, card L84), the
  command it gave, if any, in SSH_ORIGINAL_COMMAND; one that gives none is refused where the line has none.
- `filed(machine, path)` files the machine's key under its identity in the known-hosts file at path, as B5 files one;
  `target(machine)` is the machine as B3's runner reaches it, its key checked strictly in the file `filed` writes by
  default, marked as a route marks one (runner.Target.routed_as, with what it was decided from): straight at it, or
  through the hop it is given.
- `planted(fake, vmid, machine)` makes the Proxmox fake's VM vmid that machine: its guest agent reports the machine's
  address on the VM's own network card, and its SMBIOS UUID is the identity's, so that a VM made against the fake is
  reached at the stand-in. An adopted machine is one made without it, reached at the address machine() gave it, under
  the account it was made with.
- `also_takes(root, machine, *accounts, line=...)` makes the machine's ssh take those accounts too, as a VM with an
  automation account beside the person's does, each with a key file of its own, which holds line, or nothing: with
  `offered`, the key opens only the account whose own file holds it, a fleet key on the automation account never the
  person's.
- `layer1_host(machine)` is the host variables of a play of one task over F3's test-only local connection, which
  touches only the machine's own directory. The real roles never run on a stand-in: they would run as root on the
  runner (F6's Molecule scenario converges them).

What this module's own code writes is under the test's own directory, and it reaches no network, this computer's
~/.ssh, ~/.claude, browser, clipboard or terminal. A machine is a directory, not a confinement: a command run on one
can still write the computer's /tmp, reach a file by its absolute path, read its ancestors' environment through /proc
and run the system's programs past its bin/ (on macOS, BSD tar and no sha256sum or flock), and a step's
absolute path written as root fails or lands on the computer itself. So each card points the absolute paths and URLs
of its steps at the machine's directory (as `_vms` points today's role at markers/) or at a fake, and a command that
needs GNU's tools brings a stand-in for each into the machine's bin/, or marks its macOS case with why. No test of the
new engine writes an ssh stand-in of its own, or hands the runner one, but the files tests/unit/test_aw_machine.py
names: the SSH layer's own tests, the guard's, and one that tests a child named ssh.
"""

from __future__ import annotations

import base64
import dataclasses
import hashlib
import ipaddress
import json
import os
import re
import shlex
import shutil
import struct
import sys
import uuid
from collections.abc import Iterable, Mapping
from pathlib import Path

import aw_signins
import harness
import pytest
import servers
from aw_kit import SESSIONS, in_sessions, sessions, stand_ins
from harness import FAKES, GETENT, STAND_INS
from test_status_vms import DPKG_QUERY, SYSTEMCTL, _tree
from test_status_work import _commit, _git

from claude_vm import proxmox
from claude_vm.cli import status_inputs
from claude_vm.fleet import paths
from claude_vm.guest import bundle, remote
from claude_vm.ssh import runner
from claude_vm.status import reach

# RFC 5737's documentation ranges, the only addresses a stand-in machine is given: none is a real network's. The
# machines take 203.0.113.0/24's in order, apart from the fake's own guests, which report 192.0.2.0/24's.
DOCUMENTATION = (
    ipaddress.IPv4Network("192.0.2.0/24"),
    ipaddress.IPv4Network("198.51.100.0/24"),
    ipaddress.IPv4Network("203.0.113.0/24"),
)
FIRST = ipaddress.IPv4Address("203.0.113.10")
# A machine's name: a word a VM's name is, which becomes the name of its folder.
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
# The account a machine is reached under, unless it is made with another: the VM user's.
ACCOUNT = "dev"
# The type of every machine's made-up host key: the one key a machine shows, as a VM's sshd shows its ed25519 one first.
KEY_TYPE = "ssh-ed25519"
# The control directory of a stand-in's target: short, as a socket's path must be, and never made, since the stand-in
# opens no socket.
CONTROL = Path("/aw-machines/cp")
# What a machine's command finds after its bin/ and the test's own failing stand-ins: the system's folders.
SYSTEM_PATH = ("/usr/bin", "/bin", "/usr/sbin", "/sbin")
# The stand-ins of a machine's bin/, by name: each a program of the machines' shared folder (PROGRAMS), linked, as
# today's harness keeps one copy of each, since macOS scans each program it has not run before.
TOOLS = (
    "systemctl",
    "dpkg-query",
    "getent",
    "gh",
    "tailscale",
    "claude",
    "sudo",
    "sudo-for-lock",
    "python3",
    "timeout",
    "sshd",
    "bash",
    "setsid",
)
# The stand-in bash's BASH_ENV, read by this computer's bash run with --noprofile: for a login shell, the home's profile
# as bash reads one, then the guard of the tools a login shell must find on the machine alone (the folders it allows
# filled in by _programs); for any other, nothing. BASH_ENV is left to no command.
LOGIN = """unset BASH_ENV
if shopt -q login_shell; then
  for _aw_profile in .bash_profile .bash_login .profile; do
    if [ -f "$HOME/$_aw_profile" ]; then . "$HOME/$_aw_profile"; break; fi
  done
  _aw_outside=
  for _aw_tool in {tools}; do
    _aw_found=$(type -P "$_aw_tool") || continue
    case $_aw_found in
      {own}/*|{root}/*) ;;
      *) _aw_machine=${{HOME%/*}}
         printf 'bash -l on %s: %s at %s\\n' "${{_aw_machine##*/}}" "$_aw_tool" "$_aw_found" >> {calls}
         _aw_outside=1 ;;
    esac
  done
  if [ -n "$_aw_outside" ]; then
    echo "stand-in bash: this machine's login shell found one of {tools} outside the test's own folders," \\
      "and runs nothing" >&2
    exit 126
  fi
  unset _aw_profile _aw_outside _aw_tool _aw_found _aw_machine
fi
"""
PROGRAMS = ".programs"
SSH_FOLDER = ".ssh-stand-in"

# The stand-in sudo: the same user, every call a JSON line of the machine's sudo.log - its -n and -S, the lines it
# read and what it did, never a line's text. Where the machine asks a password (its machine.json holds the digest of
# one), -n is refused for want of it, and -S reads a line an attempt, each as far as its newline or carriage return
# and no further, as sudo's tgetpass reads one: a right one runs the command, with the rest of standard input
# untouched; a wrong one is followed by "Sorry, try again." and the next line, up to sudo's three attempts
# (passwd_tries), and the third ends with sudo's words, as experiment M-2 saw sudo 1.9.9 to 1.9.15 do. A standard
# input that ends first is "no password was provided" (read from sudo's source, not run). Each failed attempt is a
# line of the machine's failed.log, as pam_faillock counts them (experiment X77): a wrong line, kept before "Sorry, try
# again." is said, and an attempt whose input ended, which PAM counts too. Where it asks none, -S reads
# nothing, as sudo does. The command runs as sudo's env_reset and secure_path leave it: HOME the target's (root/, or
# the account's home for -u <account>), PATH the machine's (its bin/, the test's failing stand-ins, the system's
# folders) whatever the caller's was, USER and LOGNAME the target, SUDO_USER the account, and STAND_IN, the stand-ins'
# own, and GIT_CONFIG_NOSYSTEM, the machine's, kept; -E keeps the caller's variables but PATH, and
# --preserve-env=<names> those named. -l lists, -v validates, -k and -K with no command end at once, and the long
# options are sudo's; -i and -s, a shell, are refused.
# The stand-in timeout, coreutils' `timeout DURATION COMMAND...` as the runner's far end uses it (runner.bounded), on
# every system, macOS's having none: the command run in a group of timeout's own, the signals timeout passes on passed
# on to it and the group; at DURATION seconds SIGTERM sent to both and 124 the status; else the command's status, or
# its signal raised again, as coreutils' does.
# What the timeout stand-in's wrapper hands it for an LC_CTYPE the command was not given.
UNSET = "//unset"
TIMEOUT = r"""
import os, signal, subprocess, sys

env = dict(os.environ)
if sys.argv[1] == "//unset":
    env.pop("LC_CTYPE", None)
else:
    env["LC_CTYPE"] = sys.argv[1]
del sys.argv[1]
try:
    seconds, command = float(sys.argv[1]), sys.argv[2:]
except (IndexError, ValueError):
    sys.stderr.write("timeout: invalid time interval\n")
    sys.exit(125)
if not command:
    sys.stderr.write("timeout: missing operand\n")
    sys.exit(125)
try:
    os.setpgid(0, 0)
except OSError:
    pass
try:
    child = subprocess.Popen(command, env=env)
except OSError as error:
    # As GNU timeout says it, in the C locale.
    sys.stderr.write(f"timeout: failed to run command '{command[0]}': {error.strerror}\n")
    sys.exit(127 if isinstance(error, FileNotFoundError) else 126)


def ended(signum, frame=None):
    child.send_signal(signum)
    kept = signal.signal(signum, signal.SIG_IGN)
    try:
        os.killpg(os.getpgrp(), signum)
    except OSError:
        pass
    signal.signal(signum, kept)


for each in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT, signal.SIGQUIT):
    signal.signal(each, ended)
try:
    status = child.wait(seconds if seconds > 0 else None)
except subprocess.TimeoutExpired:
    ended(signal.SIGTERM)
    child.wait()
    sys.exit(124)
if status < 0:
    if -status not in (signal.SIGKILL, signal.SIGSTOP):
        signal.signal(-status, signal.SIG_DFL)
    os.kill(os.getpid(), -status)
sys.exit(status)
"""

# aw status's probe on a machine: the script on its standard input given to the bootstrap the line carried, argv[2],
# read only once the bootstrap reads it, so that what it says before (reach.held_bootstrap's line) comes first,
# what it is asked pointed at the machine's directory, argv[1], as test_status_vms.py's _vms points its probe's (its
# adoption marker under slash/, the folder that stands for its / where the marker's helper reads it, owned by this
# account in place of root, as the helper's STAND_IN owner is), and
# apt's simulation, which would be this computer's, answered with nothing to install, and sshd -T asked of the machine's
# stand-in sshd in place of this computer's.
STATUS_PROBE = r"""
import io, json, os, sys

machine, bootstrap = sys.argv[1:]


class Asked(io.StringIO):
    def read(self, size=-1):
        program, asking = sys.__stdin__.read().rsplit("_last.main(json.loads(", 1)
        asked = json.loads(json.loads(asking.strip().removesuffix("))")))
        system = os.path.join(machine, "system")
        if "system" in asked:
            asked["system"]["root"] = system
        if "tailscale" in asked:
            each = asked["tailscale"]
            each["foreign"] = [os.path.join(system, path.lstrip("/")) for path in each["foreign"]]
            for key in ("marker", "joined"):
                each[key] = os.path.join(machine, "home", "markers", os.path.basename(each[key]))
        if "adopted" in asked:
            asked["adopted"] = os.path.join(machine, "slash", asked["adopted"].lstrip("/"))
        apt = "_last.apt_key = lambda: 'none'\n_last.upgrades = lambda timeout: {'upgrades': 0, 'security': 0}\n"
        sshd = f"_last.SSHD = {json.dumps(os.path.join(machine, 'bin', 'sshd'))}\n"
        owner = f"_last.MARKER_OWNER = {os.getuid()}\n"
        return f"{program}{apt}{sshd}{owner}_last.main(json.loads({json.dumps(json.dumps(asked))}))\n"


sys.stdin = Asked()
exec(bootstrap, {"__name__": "__main__"})
"""

# The stand-in sshd: -T answered where the stand-in sudo ran it (SUDO_USER), as sshd answers root alone and says it has
# no host key to anyone else, its AuthorizedKeysFile the machine's authorized-keys-file, or sshd's two default files.
SSHD = r"""#!/bin/sh
machine="$(dirname "$(dirname "$0")")"
printf '%s\n' "$@" >> "$machine/sshd.log"
if [ -z "${SUDO_USER-}" ]; then
    echo "sshd: no hostkeys available -- exiting." >&2
    exit 1
fi
words=".ssh/authorized_keys .ssh/authorized_keys2"
if [ -f "$machine/authorized-keys-file" ]; then
    words="$(cat "$machine/authorized-keys-file")"
fi
printf 'port 22\nauthorizedkeysfile %s\nauthorizedkeyscommand none\n' "$words"
"""

# util-linux's setsid, which macOS lacks: the command in a session of its own, forked first where the caller leads its
# group, as setsid(1) without --wait does, its caller answered at once.
SETSID = r"""
import os, sys

if os.getpgrp() == os.getpid() and os.fork():
    os._exit(0)
os.setsid()
try:
    os.execvp(sys.argv[1], sys.argv[1:])
except (IndexError, OSError) as error:
    sys.stderr.write(f"setsid: {error}\n")
    os._exit(127)
"""

SUDO = r"""
import hashlib, json, os, shutil, sys

machine, args = sys.argv[1], sys.argv[2:]
# The log its calls go to: sudo.log, or the one sudo-for-lock names, which no command it runs is handed.
LOG = os.environ.pop("AW_SUDO_LOG", "sudo.log")
with open(os.path.join(machine, "machine.json")) as made:
    record = json.load(made)
asks, account = record["sudo"], record["account"]
# sudo's options that take a value, and those that take none, as sudo(8) gives them, and its long options by the
# short one each stands for.
VALUED = set("CDghpRrTtUu")
FLAGS = set("ABbEHiKklnPSsv")
LONG = {
    "askpass": "A", "bell": "B", "background": "b", "close-from": "C", "chdir": "D", "preserve-env": "E",
    "group": "g", "set-home": "H", "host": "h", "login": "i", "remove-timestamp": "K", "reset-timestamp": "k",
    "list": "l", "non-interactive": "n", "preserve-groups": "P", "prompt": "p", "chroot": "R", "role": "r",
    "stdin": "S", "shell": "s", "type": "t", "command-timeout": "T", "other-user": "U", "user": "u", "validate": "v",
}
TRIES = 3
USAGE = "usage: sudo [-nS] [-p prompt] [-u user] command"


def log(entry):
    with open(os.path.join(machine, LOG), "a") as out:
        out.write(json.dumps(entry) + "\n")


def said(text):
    sys.stderr.write(text + "\n")
    sys.stderr.flush()


def failed(why):
    with open(os.path.join(machine, "failed.log"), "a") as out:
        out.write(why + "\n")


def ended(entry, outcome, *words):
    log({**entry, "outcome": outcome})
    for text in words:
        said(text)
    sys.exit(1)


flags, valued, preserved = set(), {}, None
while args and args[0].startswith("-") and args[0] != "-":
    word = args.pop(0)
    if word == "--":
        break
    if word.startswith("--"):
        name, equals, value = word[2:].partition("=")
        letter = LONG.get(name)
        if letter is None:
            said(f"sudo: unrecognized option '{word}'")
            said(USAGE)
            sys.exit(1)
        if letter == "E":
            flags.add("E")
            preserved = value.split(",") if equals else None
        elif letter in VALUED:
            if not equals:
                if not args:
                    said(f"sudo: option '--{name}' requires an argument")
                    sys.exit(1)
                value = args.pop(0)
            valued.setdefault(letter, []).append(value)
        elif equals:
            said(f"sudo: option '--{name}' doesn't allow an argument")
            sys.exit(1)
        else:
            flags.add(letter)
        continue
    for at, letter in enumerate(word[1:], 1):
        if letter in VALUED:
            value = word[at + 1:] or (args.pop(0) if args else None)
            if value is None:
                said(f"sudo: option requires an argument -- '{letter}'")
                sys.exit(1)
            valued.setdefault(letter, []).append(value)
            break
        if letter not in FLAGS:
            said(f"sudo: invalid option -- '{letter}'")
            sys.exit(1)
        flags.add(letter)
entry = {"n": "n" in flags, "S": "S" in flags, "read": 0}
if flags & {"i", "s"}:
    ended(entry, "refused: a shell", "stand-in sudo: refused: it runs a command as given, never a shell or a login"
          " shell (-i, -s)")
if flags & {"K", "k"} and not args:
    log({**entry, "outcome": "timestamp"})
    sys.exit(0)
if not args and not flags & {"l", "v"}:
    ended(entry, "refused: no command", USAGE)
user = (valued.get("u") or ["root"])[0]
if user not in ("root", account):
    ended(entry, "refused: another user", f"sudo: unknown user {user}")


def line():
    # One line of standard input, as tgetpass reads one: to its newline or carriage return; None where it ends first.
    got, any_byte = bytearray(), False
    while (byte := os.read(0, 1)) not in (b"", b"\n", b"\r"):
        got += byte
        any_byte = True
    if byte == b"" and not any_byte:
        return None
    return bytes(got)


if asks is not None:
    if "n" in flags:
        ended(entry, "refused: a password is required", "sudo: a password is required")
    if "S" not in flags:
        ended(entry, "refused: no terminal to ask at", "sudo: a terminal is required to read the password; either use"
              " the -S option to read from standard input or configure an askpass helper",
              "sudo: a password is required")
    prompt = valued.get("p", ["[sudo] password for %p: "])[0].replace("%p", account)
    for attempt in range(1, TRIES + 1):
        if attempt > 1:
            said("Sorry, try again.")
        if prompt:
            sys.stderr.write(prompt)
            sys.stderr.flush()
        given = line()
        if given is None:
            failed("ended")
            wrong = attempt - 1
            counted = [f"sudo: {wrong} incorrect password attempt{'s' if wrong != 1 else ''}"] if wrong else []
            ended(entry, "refused: no password", "sudo: no password was provided", *counted)
        entry["read"] = attempt
        if hashlib.sha256(given).hexdigest() == asks:
            break
        failed("wrong")
    else:
        ended(entry, "refused: a wrong password", f"sudo: {TRIES} incorrect password attempts")
home = os.path.join(machine, "home" if user == account else "root")
if "E" in flags and preserved is None:
    env = dict(os.environ)
    if "H" in flags:
        env["HOME"] = home
else:
    env = {name: os.environ[name] for name in (preserved or []) if name in os.environ}
    env["HOME"] = home
env.update({"PATH": record["path"], "USER": user, "LOGNAME": user, "SUDO_USER": account})
for name in ("STAND_IN", "GIT_CONFIG_NOSYSTEM"):
    if name in os.environ:
        env[name] = os.environ[name]
if "v" in flags and not args:
    log({**entry, "outcome": "validated"})
    sys.exit(0)
if "l" in flags:
    if not args:
        log({**entry, "outcome": "listed"})
        print(f"User {account} may run the following commands on {record['name']}:")
        print("    (ALL : ALL) " + ("ALL" if asks is not None else "NOPASSWD: ALL"))
        sys.exit(0)
    found = shutil.which(args[0], path=env["PATH"])
    if found is None:
        ended(entry, "refused: not found", f"sudo: {args[0]}: command not found")
    log({**entry, "outcome": "listed"})
    print(" ".join([found, *args[1:]]))
    sys.exit(0)
if shutil.which(args[0], path=env["PATH"]) is None:
    ended(entry, "refused: not found", f"sudo: {args[0]}: command not found")
log({**entry, "outcome": "ran"})
os.execvpe(args[0], args, env)
"""

# The stand-in ssh: its route table, machines.json, beside it. Every call to a machine is a JSON line of that
# machine's calls.log - its words, the names of its environment's variables and what it did - and a call to an address
# no machine has, or one that asks ssh -G, a line of unrouted.log beside it.
SSH = r'''
import base64, binascii, hashlib, hmac, json, os, pwd, re, select, selectors, shlex, signal, subprocess, sys
import threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "machines.json")) as table:
    MACHINES = json.load(table)
# ssh's own options that take a value, and those that take none, as ssh(1) gives them.
VALUED = set("BbcDEeFIiJLlmOopQRSWw")
FLAGS = set("46AaCfGgKkMNnqsTtVvXxYy")
# The policies of StrictHostKeyChecking a connection to a machine may have: strict, or a first use's.
POLICIES = ("yes", "accept-new")
argv = sys.argv[1:]


def log(path, outcome):
    with open(path, "a") as out:
        out.write(json.dumps({"argv": argv, "env": sorted(os.environ), "outcome": outcome}) + "\n")


def said(text, status):
    sys.stderr.write(text + "\n")
    sys.stderr.flush()
    sys.exit(status)


def words():
    """argv read as ssh reads it: its flags, each other option's values in their order, -o's as (name in lower case,
    value), the destination, and the command's words: everything after the destination once -- was given, else from
    the first word after it that is no option. A destination's user@, and a -o User= (as Ansible's ssh connection names
    the account), count as a -l where they come, a value's double quotes taken off as ssh takes them off."""
    flags, valued, options, destination, i, ended = set(), {}, [], None, 0, False
    while i < len(argv):
        word = argv[i]
        if not ended and word == "--":
            ended, i = True, i + 1
            continue
        if not ended and word.startswith("-") and len(word) > 1:
            for at, letter in enumerate(word[1:], 1):
                if letter in VALUED:
                    value = word[at + 1:]
                    if not value:
                        i += 1
                        if i >= len(argv):
                            said(f"ssh: option requires an argument -- {letter}", 255)
                        value = argv[i]
                    if letter == "o":
                        name, _, rest = value.replace("=", " ", 1).partition(" ")
                        options.append((name.strip().lower(), rest.strip()))
                        if name.strip().lower() == "user":
                            valued.setdefault("l", []).append(rest.strip().strip('"'))
                    else:
                        valued.setdefault(letter, []).append(value)
                    break
                if letter not in FLAGS:
                    said(f"ssh: unknown option -- {letter}", 255)
                flags.add(letter)
            i += 1
            continue
        if destination is not None:
            return flags, valued, options, destination, argv[i:]
        destination, i = word, i + 1
        if "@" in destination:
            valued.setdefault("l", []).append(destination.rpartition("@")[0])
        if ended:
            return flags, valued, options, destination, argv[i:]
    return flags, valued, options, destination, []


def first(options, name):
    """The value ssh keeps for an option: the first given."""
    return next((value for key, value in options if key == name), None)


def named_by(field, name):
    """Whether a known-hosts line's first field names name, as ssh reads one: a name ssh hashed (|1|salt|hash, an
    HMAC-SHA1 of the name), or names and patterns split by commas, * and ? wildcards, in any case, ! excluding."""
    if field.startswith("|1|"):
        salt_text, _, digest_text = field[3:].partition("|")
        try:
            salt = base64.b64decode(salt_text, validate=True)
            digest = base64.b64decode(digest_text, validate=True)
        except (binascii.Error, ValueError):
            return False
        return hmac.compare_digest(hmac.new(salt, name.encode(), "sha1").digest(), digest)
    found = False
    for pattern in field.split(","):
        excluded = pattern.startswith("!")
        shape = "".join(".*" if ch == "*" else "." if ch == "?" else re.escape(ch) for ch in pattern[excluded:].lower())
        if re.fullmatch(shape, name, re.S):
            if excluded:
                return False
            found = True
    return found


def looked_up(files, name, kind, body):
    """What ssh finds for the machine's key under name in files: ("known", None) where a line holds that very key;
    ("changed", (file, line)) where a line of the key's type holds another, the first such named; else ("new", None).
    A comment, a marker's line and a key of another type are passed over, as ssh passes them."""
    offending = None
    for path in files:
        try:
            with open(path, "rb") as kept:
                text = kept.read().decode("utf-8", "replace")
        except OSError:
            continue
        for number, each in enumerate(text.splitlines(), 1):
            fields = each.split()
            if len(fields) < 3 or fields[0].startswith(("#", "@")) or fields[1] != kind:
                continue
            if not named_by(fields[0], name):
                continue
            if fields[2] == body:
                return "known", None
            offending = offending or (path, number)
    return ("changed", offending) if offending else ("new", None)


def take(path, name, kind, body):
    """The key added at the end of path under name, as ssh adds one at a first use: the line ended where the file's
    last is not, ~/.ssh made 0700 where the file is in it and it is not there. Where it cannot be written, ssh says so
    only at INFO, which LogLevel=ERROR keeps back, and goes on."""
    folder = os.path.dirname(path)
    if folder == os.path.join(os.path.expanduser("~"), ".ssh") and not os.path.isdir(folder):
        os.mkdir(folder, 0o700)
    try:
        with open(path, "a+b") as kept:
            kept.seek(0, os.SEEK_END)
            if kept.tell():
                kept.seek(-1, os.SEEK_END)
                if kept.read(1) != b"\n":
                    kept.write(b"\n")
            kept.write(f"{name} {kind} {body}\n".encode())
    except OSError:
        pass


def key_files(machine, account):
    """The files sshd reads for account on machine: the account it was made with's two in its home, another's its own
    (also_takes())."""
    if account != machine["account"]:
        return [os.path.join(machine["directory"], "keys", account)]
    return [os.path.join(machine["home"], ".ssh", each) for each in ("authorized_keys", "authorized_keys2")]


def opens(machine, account):
    """Whether a login as account is let in by the key this computer logs in with, where the test names one (offered(),
    the file "offered"): a line of it stands in a file sshd reads for that account."""
    with open(os.path.join(machine["directory"], "offered")) as held:
        body = held.read().strip()
    words = []
    for each in key_files(machine, account):
        try:
            with open(each) as lines:
                words += lines.read().split()
        except OSError:
            pass
    return body in words


def forced(files, body):
    """The command= of the line of the key whose base64 is body in files, as sshd reads the option: one word, or none
    where no such line has one."""
    for each in files:
        try:
            with open(each) as lines:
                for text in lines:
                    found = re.match(r'\S*?command="((?:\\"|[^"])*)"\S* \S+ (\S+)', text)
                    if found and found.group(2) == body:
                        return [found.group(1).replace('\\"', '"')]
        except OSError:
            pass
    return []


def probed(line):
    """line, or where it is aw status's probe, word for word, the machine's own running of it: its sudo, as the
    account, whose home the probe reads as the user's (its shell before it where a password is sent), and the
    stand-in of the probe's Python, given the bootstrap the line carried."""
    try:
        words = shlex.split(line)
    except ValueError:
        return line
    rest = words[: -len(PROBE)]
    if words[-len(PROBE):] not in PROBES or rest not in SUDOS:
        return line
    at = rest.index(BECOME) if rest else 0
    own = os.path.join(machine["directory"], "bin", "sudo")
    sudo = [*rest[:at], own, *rest[at + 1:], "-u", machine["account"]] if rest else []
    python = [sys.executable, "-I", "-B", os.path.join(HERE, "status-probe.py"), machine["directory"], words[-1]]
    return shlex.join([*sudo, *python])


def detached(line, env, given, status):
    """In this ssh's child: a keeper of the command forked out of this ssh's tree, as sshd's own process is on the
    machine. The child makes a session of its own and ends at once, so the keeper is the system's (init's); the keeper,
    keeper.py (KEEPER), runs with nothing of this ssh's environment, as sshd's process carries nothing of its caller's -
    a run's mark among it (runs/children.py's MARKER), which a run's end follows - and holds nothing of this ssh's but
    given and status. Never returns."""
    try:
        os.setsid()
        if os.fork() == 0:
            try:
                for fd in (*given, status):
                    os.set_inheritable(fd, True)
                words = json.dumps([machine, line, env, list(given), status])
                os.execve(sys.executable, [sys.executable, "-I", "-S", os.path.join(HERE, "keeper.py"), words], {})
            finally:
                os._exit(127)
    finally:
        os._exit(0)


def killed(signum, frame=None):
    """ssh's own end at SIGHUP, SIGINT, SIGQUIT or SIGTERM, as OpenSSH's client loop ends: 255, said only at
    LogLevel VERBOSE or above."""
    if verbose:
        os.write(2, f"Killed by signal {signum}.\r\n".encode())
    os._exit(255)


def read(fd):
    """What fd has, waited for where the caller made it nonblocking: ssh polls the ends it is handed, so neither their
    flags nor one socket handed as both input and output end what it relays."""
    while True:
        try:
            return os.read(fd, 65536)
        except BlockingIOError:
            select.select([fd], [], [])


def written(fd, data):
    """data written to fd whole, waited for where fd is nonblocking and full, as read() waits."""
    while data:
        try:
            data = data[os.write(fd, data):]
        except BlockingIOError:
            select.select([], [fd], [])


def relayed(fd):
    """The local ssh's standard input copied to the command's until it ends, which closes the command's: as ssh sends
    it over the channel and sshd writes it. What the command no longer reads is read and dropped, as sshd drops it."""
    try:
        while True:
            data = read(0)
            if not data:
                break
            if fd is not None:
                try:
                    written(fd, data)
                except OSError:
                    os.close(fd)
                    fd = None
    except OSError:
        pass
    if fd is not None:
        os.close(fd)


flags, valued, options, destination, command = words()
unrouted = os.path.join(HERE, "unrouted.log")
if "G" in flags:
    # Answered by this computer's own ssh, by its path, given the test's own configuration: HOME's .ssh/config, or
    # /dev/null, where the line gives no -F. OpenSSH finds ~ in the account database, never in HOME, so without the -F
    # it would read the developer's. -G dials nothing.
    if REAL is None:
        log(unrouted, "refused: -G, no ssh on this computer")
        said("stand-in ssh: this computer has no ssh to ask -G of", 255)
    log(unrouted, "-G")
    # slow-G beside the stand-in: ssh -G takes that many seconds first, as a person's Match exec may; killed-G: it is
    # ended by a signal before it answers.
    if os.path.exists(os.path.join(HERE, "slow-G")):
        with open(os.path.join(HERE, "slow-G")) as seconds:
            time.sleep(float(seconds.read()))
    if os.path.exists(os.path.join(HERE, "killed-G")):
        os.kill(os.getpid(), 9)
    if "F" not in valued:
        config = os.path.join(os.environ.get("HOME", "/nonexistent"), ".ssh", "config")
        argv = ["-F", config if os.path.isfile(config) else "/dev/null", *argv]
    os.execv(REAL, [REAL, *argv])
if destination is None:
    log(unrouted, "refused: no destination")
    said("usage: ssh [options] destination [command]", 255)
# ssh keeps the first account given, by -l, -o User= or as the destination's user@, and this computer's own where none
# is.
address = destination.rpartition("@")[2]
account = (valued.get("l") or [os.environ.get("USER", "")])[0]
port = (valued.get("p") or ["22"])[0]
machine = MACHINES.get(address)
if machine is None:
    log(unrouted, "refused: no machine has the address")
    said(f"ssh: connect to host {address} port {port}: No route to host", 255)
calls = os.path.join(machine["directory"], "calls.log")
# A Proxmox host made a hop (hop()): its modes, and its shared connection a file at the socket's path that holds live,
# or stale for a socket nothing listens at.
hop = None
if os.path.exists(os.path.join(machine["directory"], "hop.json")):
    with open(os.path.join(machine["directory"], "hop.json")) as modes:
        hop = json.load(modes)
socket = first(options, "controlpath")
socket = None if socket is None or socket.lower() == "none" else socket


def master():
    """What the hop's shared connection holds: live, stale, or "" for none."""
    if socket is None or not os.path.exists(socket):
        return ""
    with open(socket) as held:
        return held.read()


policy = (first(options, "stricthostkeychecking") or "").lower()
if policy not in POLICIES or (first(options, "batchmode") or "").lower() != "yes":
    log(calls, "refused: not StrictHostKeyChecking=yes or accept-new, and BatchMode=yes")
    said("stand-in ssh: refused: a connection to a machine checks its host key strictly, or takes it at a first use,"
         " and never asks (StrictHostKeyChecking=yes or accept-new, and BatchMode=yes, the first value of each), and"
         " this one does not", 255)
# The key a test names (offered()), and the mark of the master a login of this account's opened at this socket.
offered = os.path.join(machine["directory"], "offered")
opened = None
if socket is not None:
    marked = hashlib.sha256(f"{account}\0{socket}".encode()).hexdigest()
    opened = os.path.join(machine["directory"], f"opened-{marked}")
riding = opened is not None and os.path.exists(opened)
control = (valued.get("O") or [None])[0]
if control is not None:
    if account not in (machine["account"], *machine.get("others", ())):
        log(calls, "refused: another account")
        said(f"{account}@{address}: Permission denied (publickey).", 255)
    if hop is not None and control in ("check", "stop"):
        # The hop's, as ssh answers from its socket: a master running, a socket nothing listens at, or none.
        log(calls, f"-O {control}")
        held = master()
        if held == "live":
            if control == "stop":
                os.remove(socket)
                said("Stop listening request sent.\r", 0)
            said(f"Master running (pid={os.getpid()})\r", 0)
        if held == "stale":
            said(f"Control socket connect({socket}): Connection refused\r", 255)
        said(f"Control socket connect({socket}): No such file or directory\r", 255)
    unopened = os.path.exists(offered) and not riding
    if control == "check" and (unopened or os.path.exists(os.path.join(machine["directory"], "unsigned"))):
        log(calls, "-O check")
        said(f"Control socket connect({socket}): No such file or directory\r", 255)
    if control == "check":
        log(calls, "-O check")
        said(f"Master running (pid={os.getpid()})\r", 0)
    if control == "stop":
        if riding:
            os.remove(opened)
        log(calls, "-O stop")
        said("Stop listening request sent.\r", 0)
    log(calls, f"refused: -O {control}")
    said(f"stand-in ssh: -O {control} is not answered: a stand-in master answers check and stop alone", 255)
# A ProxyCommand other than none, the first given: run as ssh runs one, its %-tokens expanded (%h the address, %p the
# port, %r the account, %% a %), by $SHELL, or /bin/sh where it is unset or empty, as `exec <command>`, with this ssh's
# environment, its standard error ssh's own, handed on as ssh hands it, so that what the proxy leaves running holds it;
# a shell that cannot be run is said as ssh says it; ssh goes on only where its standard output begins as an SSH
# server's does, and otherwise says what ssh says of a proxy that closed before the server spoke.
proxy = first(options, "proxycommand")
if proxy is not None and proxy.lower() != "none":
    tokens = {"h": address, "p": port, "r": account, "%": "%"}
    expanded = re.sub(r"%(.)", lambda found: tokens.get(found.group(1), found.group(0)), proxy)
    sys.stderr.flush()
    shell = os.environ.get("SHELL") or "/bin/sh"
    try:
        through = subprocess.run(
            [shell, "-c", "exec " + expanded],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            timeout=60,
        )
    except subprocess.TimeoutExpired:
        log(calls, "refused: its proxy said nothing")
        said("Connection timed out during banner exchange\r\nConnection to UNKNOWN port 65535 timed out", 255)
    except OSError as error:
        log(calls, "refused: its proxy's shell could not be run")
        said(f"{shell}: {error.strerror}\r\nConnection closed by UNKNOWN port 65535", 255)
    if not through.stdout.startswith(b"SSH-"):
        log(calls, "refused: its proxy reached no SSH server")
        said("kex_exchange_identification: Connection closed by remote host\r\n"
             "Connection closed by UNKNOWN port 65535", 255)
# The host key, as ssh checks it at every connection before any account is tried: under the first HostKeyAlias, else
# the address ([address]:port off port 22), in the files of the first UserKnownHostsFile, else ~/.ssh's two, with ~ the
# test's own HOME (ssh's is the account's, from the account database). The system's own known-hosts files are never
# read: a made-up key is in none.
alias = first(options, "hostkeyalias")
name = shlex.split(alias)[0] if alias else (address if port == "22" else f"[{address}]:{port}")
listed = first(options, "userknownhostsfile")
listed = shlex.split(listed) if listed is not None else ["~/.ssh/known_hosts", "~/.ssh/known_hosts2"]
files = [] if [each.lower() for each in listed] == ["none"] else [os.path.expanduser(each) for each in listed]
try:
    own_ssh = os.path.join(os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir), ".ssh")
except KeyError:
    # An account the account database does not know has no home of its own to keep out.
    own_ssh = None
if own_ssh and any((os.path.realpath(each) + os.sep).startswith(own_ssh + os.sep) for each in files):
    log(calls, "refused: this computer's own ~/.ssh")
    said("stand-in ssh: refused: a known-hosts file in this computer's own ~/.ssh, which no test reads or writes", 255)
kind, body = machine["key"].split()
found, offending = looked_up(files, name, kind, body)
label = kind.removeprefix("ssh-").upper()
if found == "changed":
    path, number = offending
    fingerprint = base64.b64encode(hashlib.sha256(base64.b64decode(body)).digest()).decode().rstrip("=")
    log(calls, "refused: another host key is filed under the name")
    said("\n".join([
        "@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@",
        "@    WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED!     @",
        "@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@@",
        "IT IS POSSIBLE THAT SOMEONE IS DOING SOMETHING NASTY!",
        "Someone could be eavesdropping on you right now (man-in-the-middle attack)!",
        "It is also possible that a host key has just been changed.",
        f"The fingerprint for the {label} key sent by the remote host is",
        f"SHA256:{fingerprint}.",
        "Please contact your system administrator.",
        f"Add correct host key in {files[0]} to get rid of this message.",
        f"Offending {label} key in {path}:{number}",
        f"{label} host key for {name} has changed and you have requested strict checking.",
        "Host key verification failed.",
    ]), 255)
if found == "new" and policy == "yes":
    log(calls, "refused: no host key is filed under the name")
    said(f"No {label} host key is known for {name} and you have requested strict checking.\n"
         "Host key verification failed.", 255)
if found == "new" and files:
    take(files[0], name, kind, body)
if account not in (machine["account"], *machine.get("others", ())):
    log(calls, "refused: another account")
    said(f"{account}@{address}: Permission denied (publickey).", 255)
# The key this computer logs in with (offered()) is asked of the account's own files (opens) at each login but one that
# rides a master, as ssh's rides are; one let in with ControlMaster yes or auto is the master from then on.
if os.path.exists(offered) and not riding and not opens(machine, account):
    log(calls, "refused: no line of the key offered")
    said(f"{account}@{address}: Permission denied (publickey).", 255)
if opened is not None and (first(options, "controlmaster") or "").lower() in ("yes", "auto"):
    open(opened, "w").close()
if os.path.exists(os.path.join(machine["directory"], "unsigned")) and (hop is None or master() != "live"):
    log(calls, "unsigned")
    if (first(options, "loglevel") or "").upper() == "DEBUG1":
        sys.stderr.write("debug1: Remote protocol version 2.0, remote software version stand-in\n")
        sys.stderr.write("debug1: Server accepts key: user@here ED25519 SHA256:stand-in agent\n")
        sys.stderr.flush()
    time.sleep(3600)
if hop is not None and valued.get("W"):
    # A forward through the hop (-W): on its shared connection where one is live, else a login of its own, refused in
    # its mode; a ProxyCommand's (ControlMaster=auto) with none live becomes the master, as ssh's does.
    forward_to = valued["W"][0]
    shared = socket is not None and master() == "live"
    alone = "" if shared else " unshared"
    if not shared and hop["login"] == "refused":
        log(calls, f"refused: the login, for a forward to {forward_to}{alone}")
        said(f"{account}@{address}: Permission denied (publickey).", 255)
    if not shared and socket is not None and (first(options, "controlmaster") or "").lower() == "auto":
        with open(socket, "w") as made:
            made.write("live")
    log(calls, f"forward {forward_to}{alone}")
    mode = hop.get("to", {}).get(forward_to.rpartition(":")[0], hop["forward"])
    if mode == "stalled":
        # The login never done: no word of it, and nothing until the caller's limit.
        time.sleep(3600)
    if (first(options, "loglevel") or "").upper() in ("VERBOSE", "DEBUG", "DEBUG1", "DEBUG2", "DEBUG3"):
        sys.stderr.write(f'Authenticated to {address} ([{address}]:{port}) using "publickey".\n')
        sys.stderr.flush()
    if mode == "prohibited":
        said("channel 0: open failed: administratively prohibited: open failed\r\nstdio forwarding failed", 255)
    if mode == "failed":
        said("stdio forwarding request failed: Session open refused by peer", 255)
    if mode == "refused":
        said("channel 0: open failed: connect failed: Connection refused\r\nstdio forwarding failed", 255)
    if mode == "silent":
        time.sleep(3600)
    if mode == "wordless":
        # The machine took the connection and closed it before its sshd said a word.
        sys.exit(0)
    reached = MACHINES.get(forward_to.rpartition(":")[0])
    if reached is None or reached is machine:
        said("channel 0: open failed: connect failed: No route to host\r\nstdio forwarding failed", 255)
    # What the machine's sshd says first, then the end of the forward.
    sys.stdout.buffer.write(b"SSH-2.0-OpenSSH_9.6 stand-in\r\n")
    sys.stdout.flush()
    sys.exit(0)
if hop is not None and "N" in flags and not valued.get("L"):
    # The hop's master opened, in its login's mode, after the seconds its slow login takes: never over a socket file
    # there, as a master never takes a path over: it says so and goes on as a connection of its own.
    time.sleep(hop.get("slow", 0))
    if hop["login"] == "refused":
        log(calls, "refused: the login")
        said(f"{account}@{address}: Permission denied (publickey).", 255)
    if socket is not None and master():
        log(calls, "a master, beside one there")
        sys.stderr.write(f"ControlSocket {socket} already exists, disabling multiplexing\n")
        sys.stderr.flush()
        time.sleep(3600)
    if socket is not None:
        with open(socket, "w") as made:
            made.write("live")
    log(calls, "a master, opened")
    sys.exit(0)
if valued.get("L") and "f" in flags:
    # Gone to the background with its forwards, which are never opened.
    log(calls, "forward, never opened")
    sys.exit(0)
if "N" in flags and not valued.get("L"):
    # A master's open: the master goes to the background, and none is ever opened.
    log(calls, "a master, never opened")
    sys.exit(0)
if "N" in flags:
    log(calls, "forward, never opened")
    while True:
        time.sleep(3600)
# A machine made to say words of its own (says()): its sshd's, or ssh's of it, at once, 255, as ssh exits where the
# connection ends before the command runs.
if hop is None and os.path.exists(os.path.join(machine["directory"], "says")):
    with open(os.path.join(machine["directory"], "says")) as words:
        log(calls, "said")
        said(words.read().rstrip("\n"), 255)
original = None
if os.path.exists(offered):
    with open(offered) as held:
        made = forced(key_files(machine, account), held.read().strip())
    if made:
        original, command = (" ".join(command) if command else None), made
    if made or not command:
        log(calls, "forced" if made else "no forced command")
if not command:
    log(calls, "refused: no command")
    said("stand-in ssh: no command given: a stand-in machine runs a command, never a shell", 255)
line = probed(" ".join(command))
# A check that the line names no sudo by its path as a word - one whose last part starts with sudo (sudo-rs, sudo.ws),
# but the machine's own, which its PATH finds - and no command -p, which takes the system's default PATH: it catches a
# caller naming /usr/bin/sudo, as today's plays do, and not a shell that builds the path.
own = os.path.join(machine["directory"], "bin", "sudo")
named = re.findall(r"[^\s'\"`;|&()<>]+", line)
by_path = [word for word in named if word.startswith("/") and os.path.basename(word).startswith("sudo") and word != own]
default_path = [
    word for word, after in zip(named, named[1:]) if word == "command" and re.fullmatch(r"-[a-zA-Z]*p[a-zA-Z]*", after)
]
if by_path or default_path:
    log(calls, "refused: this computer's own sudo")
    said("stand-in ssh: refused: the command names a sudo by its path, or command -p, which would be this computer's"
         " own and run as root on it: a stand-in machine's sudo is the one its PATH finds", 255)
# A login shell other than the machine's own bash (its PATH's, or bin/bash), or any interactive shell: either reads this
# computer's system profile or rc (macOS's path_helper puts Homebrew's folder first), which the machine's bash alone
# does not (LOGIN).
own_bash = os.path.join(machine["directory"], "bin", "bash")
shells = []
for at, word in enumerate(named):
    if os.path.basename(word) not in ("bash", "sh", "dash", "ksh", "zsh"):
        continue
    for option in named[at + 1:]:
        if re.fullmatch(r"-[a-zA-Z]*i[a-zA-Z]*", option):
            shells.append(f"{word} {option}")
        elif (option == "--login" or re.fullmatch(r"-[a-zA-Z]*l[a-zA-Z]*", option)) and word not in ("bash", own_bash):
            shells.append(f"{word} {option}")
        elif not option.startswith("-"):
            break
if shells:
    log(calls, "refused: this computer's login shell")
    said("stand-in ssh: refused: the command starts a login shell other than the machine's own bash, or an interactive"
         f" one ({', '.join(shells)}), which would read this computer's system profile: a stand-in machine's login"
         " shell is bash -l, the one its PATH finds", 255)
# A port held on this computer at a forward's bind address (forward_held()): ssh, with ExitOnForwardFailure, fails as it
# binds, at once, in its own words.
forward_held = os.path.join(machine["directory"], "forward-held")
if valued.get("L") and os.path.exists(forward_held) and (first(options, "exitonforwardfailure") or "").lower() == "yes":
    with open(forward_held) as kept:
        taken = kept.read().strip()
    for spec in valued["L"]:
        bind, _, rest = spec[1:].partition("]:") if spec.startswith("[") else spec.partition(":")
        if bind == taken:
            taken_port = rest.split(":")[0]
            log(calls, f"refused: a forward's port is held, {spec}")
            said(f"bind [{taken}]:{taken_port}: Address already in use\r\nchannel_setup_fwd_listener_tcpip: cannot"
                 f" listen to port: {taken_port}\r\nCould not request local forwarding.", 255)
log(calls, "forward, never opened" if valued.get("L") else "ran")
# The machine's own interpreter by its path (bundle.PYTHON) is its python3, the test's own Python: a machine's meets the
# helper's floor, which this computer's may not (macOS's /usr/bin/python3 is 3.9).
line = re.sub(
    rf"(?<![^\s'\"]){re.escape(PYTHON)}(?![^\s'\"])", os.path.join(machine["directory"], "bin", "python3"), line
)
env = {"HOME": machine["home"], "PATH": machine["path"], "STAND_IN": machine["home"], "GIT_CONFIG_NOSYSTEM": "1"}
if original is not None:
    env["SSH_ORIGINAL_COMMAND"] = original
if os.path.exists(os.path.join(machine["directory"], "connection")):
    with open(os.path.join(machine["directory"], "connection")) as reached:
        env["SSH_CONNECTION"] = reached.read().strip()
# The home's .bashrc read first, where it has one, as Debian's and Ubuntu's bash reads it for a command sshd runs: what
# it prints comes before anything of the command's.
if os.path.isfile(os.path.join(machine["home"], ".bashrc")):
    line = '. "$HOME/.bashrc"\n' + line
# As sshd runs a command with no terminal: in a session of its own, out of this ssh's process tree, on pipes this ssh
# holds, so that this ssh's end, however it comes, closes the command's input, output and error and sends it nothing,
# and nothing that ends this ssh's group or the run's tree reaches the command.
reading, feeding = (None, None) if "n" in flags else os.pipe()
output, output_end = os.pipe()
error, error_end = os.pipe()
status, status_end = os.pipe()
nothing = os.open(os.devnull, os.O_RDONLY) if reading is None else None
child = os.fork()
if child == 0:
    detached(line, env, (nothing if reading is None else reading, output_end, error_end), status_end)
os.waitpid(child, 0)
for each in (reading, nothing, output_end, error_end, status_end):
    if each is not None:
        os.close(each)
verbose = (first(options, "loglevel") or "").upper() in ("VERBOSE", "DEBUG", "DEBUG1", "DEBUG2", "DEBUG3")
for each in (signal.SIGHUP, signal.SIGINT, signal.SIGQUIT, signal.SIGTERM):
    if signal.getsignal(each) != signal.SIG_IGN:
        signal.signal(each, killed)
if feeding is not None:
    threading.Thread(target=relayed, args=(feeding,), daemon=True).start()
# The command's output and error copied to this ssh's until both end, as sshd closes the channel only then: a process
# the command left that still holds either keeps this ssh waiting, as it keeps ssh. Where this ssh's own is closed,
# the command's is closed too, and its next write fails.
outputs = {output: 1, error: 2}
watching = selectors.DefaultSelector()
for each in outputs:
    watching.register(each, selectors.EVENT_READ)
while outputs:
    for key, _ in watching.select():
        data = os.read(key.fd, 65536)
        if data:
            try:
                written(outputs[key.fd], data)
            except OSError:
                data = b""
        if not data:
            watching.unregister(key.fd)
            os.close(key.fd)
            del outputs[key.fd]
answered = b""
while chunk := os.read(status, 64):
    answered += chunk
# A command ended by a signal has no status ssh can pass on, nor one whose keeper was ended: 255, as ssh exits. Gone at
# once, with its input's copy still waiting on this ssh's standard input, as ssh ends once the channel has closed.
os._exit(int(answered) if answered and int(answered) >= 0 else 255)
'''


# The stand-in ssh's keeper of a command (the SSH stand-in's detached): it starts the command, waits for it and writes
# its status to status, a signal's as its negative number. argv: the machine, the command's line and environment, the
# ends it is given and status, as JSON.
KEEPER = r'''
import json, os, signal, sys

machine, line, env, given, status = json.loads(sys.argv[1])


def recorded():
    """The command's session, its own as sshd starts one with no terminal (so /dev/tty fails at once), recorded by its
    id, the command's own pid, in the test's sessions file before the command starts: the kit ends what is left in it
    once the test ends (aw_kit.end_sessions)."""
    with open(machine["sessions"], "a") as kept:
        kept.write(json.dumps({"machine": machine["name"], "session": os.getpid()}) + "\n")


def command_run(line, env, given):
    """In the command's own process: a session of its own, recorded, its standard input, output and error the ends of
    given, nothing else of this ssh's held, every signal at its default, then /bin/sh -c line in the machine's home.
    Never returns."""
    try:
        os.setsid()
        recorded()
        for at, fd in enumerate(given):
            os.dup2(fd, at)
        os.closerange(3, os.sysconf("SC_OPEN_MAX"))
        for each in signal.valid_signals():
            if each not in (signal.SIGKILL, signal.SIGSTOP):
                try:
                    signal.signal(each, signal.SIG_DFL)
                except (OSError, ValueError):
                    pass
        os.chdir(machine["home"])
        os.execve("/bin/sh", ["/bin/sh", "-c", line], env)
    finally:
        os._exit(127)


try:
    command = os.fork()
    if command == 0:
        command_run(line, env, given)
    nothing = os.open(os.devnull, os.O_RDWR)
    for at in (0, 1, 2):
        os.dup2(nothing, at)
    os.closerange(3, status)
    os.closerange(status + 1, os.sysconf("SC_OPEN_MAX"))
    _, waited = os.waitpid(command, 0)
    try:
        os.write(status, str(os.waitstatus_to_exitcode(waited)).encode())
    except OSError:
        pass
finally:
    os._exit(0)
'''


@dataclasses.dataclass(frozen=True)
class Machine:
    """A stand-in machine: its name, its identity, its host key, the address it is reached at, the account it takes,
    its directory, and whether its sudo asks a password."""

    name: str
    identity: str
    key: str
    address: str
    account: str
    directory: Path
    asks_password: bool

    @property
    def uuid(self) -> str:
        """Its SMBIOS UUID, as Proxmox gives the identity's."""
        return self.identity.removeprefix("agent-warehouse-")

    @property
    def line(self) -> str:
        """The known-hosts line that files its key under its identity, as B5 files one: `<identity> <type> <base64>`."""
        return f"{self.identity} {self.key}"

    @property
    def home(self) -> Path:
        return self.directory / "home"

    @property
    def root_home(self) -> Path:
        """The HOME a command run under its sudo is given, as sudo gives root's."""
        return self.directory / "root"

    @property
    def system(self) -> Path:
        """The root of the files the probe reads (status_system_root)."""
        return self.directory / "system"

    @property
    def bin(self) -> Path:
        return self.directory / "bin"

    def calls(self) -> list[dict]:
        """Every call the stand-in ssh took for this machine, in order: its words, its variables' names, its outcome."""
        return harness._json_lines(self.directory / "calls.log")

    def sudo_calls(self) -> list[dict]:
        """Every call of its sudo, in order: its -n and -S, the lines it read, and its outcome."""
        return harness._json_lines(self.directory / "sudo.log")

    def failures(self) -> list[str]:
        """Each failed attempt its sudo took, as pam_faillock counts them: "wrong" for a wrong line, "ended" for an
        attempt whose input ended."""
        held = self.directory / "failed.log"
        return held.read_text().splitlines() if held.exists() else []


def unbounded(word: str) -> str:
    """A command line the runner handed ssh, as the command was given: the far end's bound (runner.bounded, `timeout`
    and its seconds) taken off where the line has one."""
    bound, _, rest = word.partition(" ")
    seconds, _, command = rest.partition(" ")
    return command if bound == "timeout" and seconds.isdigit() and command else word


def _programs(root: Path) -> Path:
    """The machines' shared stand-ins under root, made on first use: one copy of each, which each machine's bin/
    links."""
    folder = root / PROGRAMS
    if folder.is_dir():
        return folder
    folder.mkdir(parents=True)
    real_bash = shutil.which("bash", path=os.pathsep.join(SYSTEM_PATH))
    if real_bash is None:
        pytest.fail(f"a stand-in machine's bash is this computer's own, which none of {SYSTEM_PATH} holds")
    texts = {
        "systemctl": SYSTEMCTL,
        "dpkg-query": DPKG_QUERY,
        "getent": GETENT,
        **aw_signins.programs(folder, sys.executable),
        "tailscale": (FAKES / "fake_tailscale.sh").read_text(),
        "python": STAND_INS["python"],
        "sshd": SSHD,
        # The test's own Python, as a machine's python3: one Python on every system, never macOS's own 3.9. Plain, as
        # a machine's is: today's python wrapper would take its HOME from its own folder, bin/.
        "python3": f'#!/bin/sh\nexec "{sys.executable}" "$@"\n',
        # The machine's directory, from the path the link in its bin/ was run by, which the kernel hands the shell.
        "sudo": f'#!/bin/sh\nexec "{sys.executable}" -I "{folder / "sudo.py"}" "$(dirname "$(dirname "$0")")" "$@"\n',
        # The same sudo for a run lock's take (card L20e), its calls in lock-sudo.log: sudo.log counts the marker's.
        "sudo-for-lock": f'#!/bin/sh\nAW_SUDO_LOG=lock-sudo.log exec "{sys.executable}" -I "{folder / "sudo.py"}" '
        '"$(dirname "$(dirname "$0")")" "$@"\n',
        # The command's LC_CTYPE handed over as it was, which Python's locale coercion would otherwise set for it.
        "timeout": f'#!/bin/sh\nexec "{sys.executable}" -I "{folder / "timeout.py"}" "${{LC_CTYPE-{UNSET}}}" "$@"\n',
        "bash": f'#!/bin/sh\nBASH_ENV="{folder / "login.bash"}"\nexport BASH_ENV\n'
        f'exec "{real_bash}" --noprofile "$@"\n',
        "setsid": f'#!/bin/sh\nexec "{sys.executable}" -I "{folder / "setsid.py"}" "$@"\n',
    }
    standing = _test_stand_ins()
    (folder / "login.bash").write_text(
        LOGIN.format(
            own=shlex.quote(str(standing.parent)),
            root=shlex.quote(str(root)),
            calls=shlex.quote(str(standing / ".desktop" / "calls.log")),
            tools=" ".join(harness.GUARDED_TOOLS),
        )
    )
    (folder / "sudo.py").write_text(SUDO)
    (folder / "setsid.py").write_text(SETSID)
    (folder / "signins.py").write_text(Path(aw_signins.__file__).read_text())
    (folder / "servers.py").write_text(Path(servers.__file__).read_text())
    for fake in ("fake_claude.sh", "fake_gh.sh"):
        (folder / fake).write_text((FAKES / fake).read_text())
    (folder / "timeout.py").write_text(TIMEOUT)
    for name, text in texts.items():
        harness._executable(folder / name, text)
    return folder


def _taken(root: Path) -> set[str]:
    return {json.loads(made.read_text())["address"] for made in root.glob("*/machine.json")}


def _address(root: Path, given: str | None) -> str:
    """given, held to RFC 5737's ranges and to no other machine's of root; or the next of 203.0.113.0/24's free."""
    taken = _taken(root)
    if given is not None:
        try:
            address = ipaddress.IPv4Address(given)
        except ValueError:
            pytest.fail(f"a stand-in machine's address is one IPv4 address: {given!r}")
        if not any(address in network for network in DOCUMENTATION):
            pytest.fail(f"a stand-in machine's address is one of RFC 5737's documentation ranges, never {given}")
        if str(address) in taken:
            pytest.fail(f"another stand-in machine under {root} has {given}")
        return str(address)
    for offset in range(245):
        address = str(FIRST + offset)
        if address not in taken:
            return address
    pytest.fail(f"every address of 203.0.113.0/24 a stand-in takes is taken under {root}")


def _made_up_key() -> str:
    """A made-up ed25519 public key, as OpenSSH writes one: its type, then the base64 of the type's name and 32 bytes
    of the test's own, which no machine anywhere holds the private half of."""
    blob = struct.pack(">I", len(KEY_TYPE)) + KEY_TYPE.encode() + struct.pack(">I", 32) + os.urandom(32)
    return f"{KEY_TYPE} {base64.b64encode(blob).decode()}"


def _home(home: Path, *, claude, login, units, gh, ts, marker, projects) -> None:
    """home made for a state as tests/unit/test_status_vms.py's _vms makes a stand-in VM's: Claude Code's link and
    login, Remote Control's units, gh's files, Tailscale installed by the role and its stand-in's files, and a checkout
    of the VM user's with a commit on no remote."""
    if claude:
        versions = home / ".local" / "share" / "claude" / "versions"
        versions.mkdir(parents=True)
        (versions / claude).write_text("")
        (home / ".local" / "bin").mkdir(parents=True)
        (home / ".local" / "bin" / "claude").symlink_to(versions / claude)
    (home / ".claude").mkdir()
    if login:
        (home / ".claude" / ".credentials.json").write_text('{"claudeAiOauth": {"accessToken": "never-read"}}')
    (home / "units").mkdir()
    for unit, text in units.items():
        (home / "units" / f"claude-remote-control.{unit}").write_text(text)
    (home / ".config" / "gh").mkdir(parents=True)
    for file_name, content in gh.items():
        (home / ".config" / "gh" / file_name).write_text(content)
    (home / "markers").mkdir()
    (home / "dpkg-status").write_text("installed")
    (home / "markers" / "tailscale-installed").write_text("installed by the role\n")
    if marker:
        (home / "markers" / "tailscale-joined").write_text(f"nodekey:{marker}\n")
    (home / ".tailscale-fake").mkdir()
    for file_name, content in ts.items():
        (home / ".tailscale-fake" / file_name).write_text(content)
    if projects:
        checkout = home / "projects" / "proj"
        checkout.mkdir(parents=True)
        _git(checkout, "init", "-q", "-b", "main")
        _commit(checkout, "README")


def machine(
    root: Path,
    name: str,
    *,
    claude: str | None = None,
    login: bool = False,
    units: Mapping[str, str] | None = None,
    gh: Mapping[str, str] | None = None,
    ts: Mapping[str, str] | None = None,
    marker: str | None = None,
    tree: Mapping[str, object] | None = None,
    projects: bool = False,
    account: str = ACCOUNT,
    address: str | None = None,
    sudo_password: str | None = None,
) -> Machine:
    """A stand-in machine named name under root, a folder of the test's own: its state as one of
    tests/unit/test_status_vms.py's CASES gives one - claude (the version its link names, or none), login, units, gh,
    ts, marker, tree (_tree's), projects - reached under account at address (the next free one of RFC 5737's), its sudo
    asking sudo_password where one is given. Its identity and its host key are made for the test."""
    if not NAME.fullmatch(name):
        pytest.fail(f"a stand-in machine is named as a VM is, a word of a-z, 0-9 and -: {name!r}")
    if sudo_password is not None and (not isinstance(sudo_password, str) or "\n" in sudo_password):
        pytest.fail("a stand-in's sudo password is one line of text")
    root.mkdir(parents=True, exist_ok=True)
    reached_at = _address(root, address)
    programs = _programs(root)
    directory = root / name
    directory.mkdir()
    made = Machine(
        name=name,
        identity=f"agent-warehouse-{uuid.uuid4()}",
        key=_made_up_key(),
        address=reached_at,
        account=account,
        directory=directory,
        asks_password=sudo_password is not None,
    )
    made.bin.mkdir()
    for tool in TOOLS:
        (made.bin / tool).symlink_to(programs / tool)
    made.home.mkdir()
    made.root_home.mkdir()
    _home(
        made.home,
        claude=claude,
        login=login,
        units=dict(units or {}),
        gh=dict(gh or {}),
        ts=dict(ts or {}),
        marker=marker,
        projects=projects,
    )
    # The interpreter of a play over the local connection (layer1_host): today's wrapper, whose HOME and STAND_IN are
    # the folder of the link, the home, and whose PATH starts with the machine's bin/, the folder beside it.
    (made.home / "python").symlink_to(programs / "python")
    _tree(made.system, **dict(tree or {}))
    digest = None if sudo_password is None else hashlib.sha256(sudo_password.encode()).hexdigest()
    record = {
        "name": name,
        "identity": made.identity,
        "key": made.key,
        "address": made.address,
        "account": account,
        "sudo": digest,
        # sudo's secure_path on the machine: the PATH a command run under its sudo has, whatever the caller's.
        "path": machine_path(made),
    }
    (directory / "machine.json").write_text(json.dumps(record))
    return made


def _test_stand_ins() -> Path:
    """The folder of the failing stand-ins engine_guard checks once the test ends: the test's own home's."""
    home = os.environ.get(paths.VARIABLE)
    if not home:
        pytest.fail(f"a stand-in machine is reached in a test, whose home conftest.py's aw_home sets: {paths.VARIABLE}")
    return stand_ins(Path(home))


def machine_path(made: Machine) -> str:
    """The PATH a machine's command runs with: its bin/, the test's own failing stand-ins - for the desktop's openers
    and clipboards, this computer's ssh, ansible-playbook and login keychain - and the system's folders."""
    standing = _test_stand_ins()
    return os.pathsep.join([str(made.bin), str(standing / ".refused"), str(standing / ".desktop"), *SYSTEM_PATH])


def left(made: Machine) -> list[int]:
    """Every process still running on made that the stand-in ssh started, by its pid: each one in a session it started
    a command of made's in, as sshd starts one. The kit ends them once the test ends (aw_kit.end_sessions)."""
    return in_sessions(sessions(_test_stand_ins(), made.name))


def ssh_stand_in(root: Path, machines: Iterable[Machine]) -> Path:
    """The folder of the stand-in ssh for machines, under root, for the first place on a run's PATH: made again, with
    its table, at each call."""
    folder = root / SSH_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    table: dict[str, dict] = {}
    for made in machines:
        if made.address in table:
            pytest.fail(f"two stand-in machines have {made.address}")
        table[made.address] = {
            "name": made.name,
            "identity": made.identity,
            "key": made.key,
            "directory": str(made.directory),
            "home": str(made.home),
            "account": made.account,
            "others": json.loads((made.directory / "machine.json").read_text()).get("others", []),
            "path": machine_path(made),
            "sessions": str(_test_stand_ins() / SESSIONS),
        }
    (folder / "machines.json").write_text(json.dumps(table))
    # This computer's own ssh, by its path, for -G alone, which reads the test's own configuration and dials nothing.
    own = {
        "REAL": shutil.which("ssh", path=os.defpath),
        "PYTHON": bundle.PYTHON,
        "PROBE": [status_inputs.PYTHON, "-I", "-B", "-c", reach.BOOTSTRAP],
        "PROBES": [
            [status_inputs.PYTHON, "-I", "-B", "-c", each] for each in (reach.BOOTSTRAP, reach.held_bootstrap())
        ],
        "BECOME": status_inputs.BECOME_EXE,
        "SUDOS": [
            [],
            [status_inputs.BECOME_EXE, "-n", "-H"],
            [remote.SH, "-c", remote.NAMED, "sh", remote.ENV, remote.LOCALE, status_inputs.BECOME_EXE, "-S"]
            + ["-p", "", "-H"],
        ],
    }
    (folder / "ssh.py").write_text("".join(f"{name} = {value!r}\n" for name, value in own.items()) + SSH)
    (folder / "status-probe.py").write_text(STATUS_PROBE)
    (folder / "keeper.py").write_text(KEEPER)
    harness._executable(folder / "ssh", f'#!/bin/sh\nexec "{sys.executable}" -I "{folder / "ssh.py"}" "$@"\n')
    return folder


# The modes a hop is made in: its login (open, or refused as a key the host does not take is), and what a forward
# through it meets (answer: the machine's sshd speaks; prohibited: the host's sshd refuses to forward; failed: ssh
# cannot use the host as a hop; refused: the machine refuses the host's connection; silent: the machine says nothing;
# wordless: the machine takes the connection and closes it before a word; stalled: the login for a forward of its own
# never ends).
HOP_LOGINS = ("open", "refused")
HOP_FORWARDS = ("answer", "prohibited", "failed", "refused", "silent", "wordless", "stalled")
# Where the fake Proxmox listens, and so where host.yml points a host made against it (fleet_fixture.with_port): the one
# address but RFC 5737's a stand-in is reached at, and only a hop, which the stand-in ssh alone answers.
LOOPBACK = "127.0.0.1"


def hop(
    root: Path, name: str = "pve", *, address: str | None = None, login: str = "open", forward: str = "answer"
) -> Machine:
    """A stand-in Proxmox host under root that is the hop to the machines (engine/routes.py): a machine reached as root
    (machine()), at address - one of RFC 5737's, or LOOPBACK, the fake Proxmox's own, where host.yml points the host -
    in the modes hop_modes() sets. The stand-in ssh answers its -O check and -O stop from a file at the socket's path
    (live, or stale for a socket nothing listens at), opens its master in its login's mode by writing that file, and
    answers a forward (-W) in its forward's mode: to a machine of its table, the machine's sshd's first words."""
    at = address
    if address == LOOPBACK:
        at = None
    made = machine(root, name, account="root", address=at)
    if address == LOOPBACK:
        record = json.loads((made.directory / "machine.json").read_text())
        record["address"] = LOOPBACK
        (made.directory / "machine.json").write_text(json.dumps(record))
        made = dataclasses.replace(made, address=LOOPBACK)
    hop_modes(made, login=login, forward=forward)
    return made


def offered(made: Machine, line: str) -> None:
    """made let in by the stand-in ssh only where a line of line's key (an authorized_keys line), the key this computer
    logs in with, stands in the files of the account the login names: the made account's authorized_keys or
    authorized_keys2, another's own file (also_takes)."""
    (made.directory / "offered").write_text(line.split()[1] + "\n")


def also_takes(root: Path, made: Machine, *accounts: str, line: str) -> None:
    """made's ssh, the stand-in's under root, takes accounts too from now on, beside the one it was made with, as a VM
    with an automation account beside the person's (card F23) does, each with a key file of its own that holds line
    ("" where no key opens it), which offered() has each login held to; its sudo stays the made account's."""
    keys = made.directory / "keys"
    keys.mkdir(exist_ok=True)
    for account in accounts:
        (keys / account).write_text(f"{line}\n" if line else "")
    record = json.loads((made.directory / "machine.json").read_text())
    record["others"] = list(accounts)
    (made.directory / "machine.json").write_text(json.dumps(record))
    table = root / SSH_FOLDER / "machines.json"
    if table.exists():
        held = json.loads(table.read_text())
        held[made.address]["others"] = list(accounts)
        table.write_text(json.dumps(held))


def unsigned(made: Machine) -> None:
    """Every login to made from now on waits on an agent that never signs, as ssh's words at DEBUG1 show one; a hop's
    live shared connection goes on."""
    (made.directory / "unsigned").touch()


def forward_held(made: Machine, address: str) -> None:
    """A port held on this computer at address, 127.0.0.1 or ::1: a forward to made that binds it there fails as ssh
    with ExitOnForwardFailure fails at once, 255, in ssh's words."""
    if address not in ("127.0.0.1", "::1"):
        pytest.fail(f"a forward binds 127.0.0.1 or ::1 here: {address!r}")
    (made.directory / "forward-held").write_text(address)


def reached_over(made: Machine, address: str) -> None:
    """made's sshd reached at address, as the SSH_CONNECTION its commands are given says: a tailnet's, say."""
    (made.directory / "connection").write_text(f"192.0.2.250 50022 {address} 22\n")


def hop_modes(
    made: Machine,
    *,
    login: str | None = None,
    forward: str | None = None,
    to: str | None = None,
    slow: float | None = None,
) -> None:
    """made's modes as a hop, each kept where not given: its login, one of HOP_LOGINS, and a forward's, one of
    HOP_FORWARDS - with to, an address, the forward's to that address alone; and slow, the seconds its login takes
    before it is opened or refused."""
    path = made.directory / "hop.json"
    modes = json.loads(path.read_text()) if path.exists() else {"login": "open", "forward": "answer"}
    if slow is not None:
        modes["slow"] = slow
    if login is not None:
        if login not in HOP_LOGINS:
            pytest.fail(f"a hop's login is one of {', '.join(HOP_LOGINS)}: {login!r}")
        modes["login"] = login
    if forward is not None:
        if forward not in HOP_FORWARDS:
            pytest.fail(f"a forward through a hop is one of {', '.join(HOP_FORWARDS)}: {forward!r}")
        if to is None:
            modes["forward"] = forward
        else:
            modes.setdefault("to", {})[to] = forward
    path.write_text(json.dumps(modes))


def says(made: Machine, words: str) -> None:
    """Every connection to made from now on ends before its command runs, ssh saying words of the machine (its sshd's
    disconnect, a time-out, a closed connection) on standard error and exiting 255; through a hop, after the hop's
    forward has answered as made's sshd."""
    (made.directory / "says").write_text(words + "\n")


def unrouted(folder: Path) -> list[dict]:
    """The calls the stand-in ssh in folder took for no machine: an address none has, or ssh -G."""
    return harness._json_lines(folder / "unrouted.log")


def known_hosts(made: Machine) -> Path:
    """The known-hosts file a target of made's checks its key in unless it is given another: one beside the machines,
    which filed writes by default."""
    return made.directory.parent / "known_hosts"


def filed(made: Machine, path: Path | None = None) -> Path:
    """made's key filed under its identity in the known-hosts file at path (known_hosts(made) unless given), as B5
    files one and a first use leaves it: the line `<identity> <type> <base64>` (Machine.line), added once at the file's
    end, the file made 0600 where it is not there. path."""
    where = known_hosts(made) if path is None else Path(path)
    where.parent.mkdir(parents=True, exist_ok=True)
    text = where.read_text() if where.exists() else ""
    if made.line not in text.splitlines():
        handle = os.open(where, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(handle, (("\n" if text and not text.endswith("\n") else "") + made.line + "\n").encode())
        finally:
            os.close(handle)
    return where


def target(made: Machine, *, routed_as: str | None = None, **over) -> runner.Target:
    """made as B3's runner reaches it: its identity, address and account, its key checked strictly against
    known_hosts(made), where a test files it with filed(made), and a control directory that is never made. over goes
    to runner.machine (first_use, known_hosts, given, ...). Marked as a route marks one (connections.target_for, which
    a test that settles no route does not reach): through the hop where over gives one, else straight at its address;
    routed_as gives another mark, "" none, which the runner refuses. A mark is given with what it was decided from
    (runner.decided_from), as target_for gives it."""
    given = {"known_hosts": known_hosts(made), **over}
    made_target = runner.machine(made.identity, made.address, made.account, CONTROL, **given)
    mark = ("hop" if made_target.hop is not None else "direct") if routed_as is None else routed_as
    if not mark:
        return made_target
    return dataclasses.replace(made_target, routed_as=mark, routed_from=runner.decided_from(made_target))


def interfaces(mac: str, address: str) -> list[dict]:
    """What a VM's guest agent reports for a machine at address on the card whose MAC is mac: loopback, and that
    card."""
    return [
        {
            "name": "lo",
            "hardware-address": "00:00:00:00:00:00",
            "ip-addresses": [{"ip-address": "127.0.0.1", "ip-address-type": "ipv4", "prefix": 8}],
        },
        {
            "name": "eth0",
            "hardware-address": mac.lower(),
            "ip-addresses": [{"ip-address": address, "ip-address-type": "ipv4", "prefix": 24}],
        },
    ]


def planted(fake: str, vmid: int, made: Machine, node: str = "pve") -> None:
    """The VM vmid on node of the Proxmox fake at fake (fake_fleet's URL) made the stand-in machine made: its guest
    agent reports made's address on the VM's own network card (its configuration's net0), and its SMBIOS UUID is
    made's identity's, the rest of its smbios1 kept. Written as a fixture writes, with the fake's own token."""
    config = harness._pve(fake, "GET", f"nodes/{node}/qemu/{vmid}/config")["data"]
    mac = proxmox.net_mac(str(config.get("net0", "")))
    harness._pve(fake, "PUT", "fake/agent-answer", vmid=vmid, result=json.dumps(interfaces(mac, made.address)))
    kept = [part for part in str(config.get("smbios1", "")).split(",") if part and not part.startswith("uuid=")]
    harness._pve(fake, "PUT", f"nodes/{node}/qemu/{vmid}/config", smbios1=",".join([f"uuid={made.uuid}", *kept]))


def layer1_host(made: Machine) -> dict[str, object]:
    """The host variables of a play over F3's test-only local connection on made, for a play of one task that touches
    only made's directory: its modules run by today's interpreter wrapper from made's home, so their HOME is made's home
    and made's bin/ is first on their PATH; the module's own files in a folder of made's directory, the play's remote
    one; become off, and made's own sudo where a play turns it on, never this computer's. A task's ~ is made's home
    where the module expands it (a path option); an action plugin that expands it here (copy's, template's) expands it
    to the test's own home, as the local connection's shell is the run's."""
    return {
        "ansible_connection": "local",
        "ansible_host": made.address,
        "ansible_python_interpreter": str(made.home / "python"),
        "ansible_remote_tmp": str(made.directory / "ansible-tmp"),
        "ansible_become": False,
        "ansible_become_exe": str(made.bin / "sudo"),
    }
