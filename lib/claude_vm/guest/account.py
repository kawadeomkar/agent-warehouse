"""The automation account of an adopted machine, aw-auto, by the helper's verbs as root through guest/remote.py's
helper (card L20d, X73; docs/architecture/engine/10-guest.md §16.10): made with its rule and keys (`make`), its keys
made exact (`exact`), its sessions of some keys ended (`end`), removed whole (`drop`); each outcome held to its fixed
words and counts (`outcome`), said by `sentence`; aw-bootstrap (`bootstrap`, L20g) and aw-reader (`reader`,
`reader_drop`, L93) alike; the retire ends some keys' sessions on the person's own account alike (`sessions`, L96)."""

from __future__ import annotations

import dataclasses
import errno
import re
from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING

from claude_vm.guest import bundle, remote
from claude_vm.guest import keys as ssh_keys
from claude_vm.ssh import runner

if TYPE_CHECKING:
    from asyncio.subprocess import Process

    from claude_vm.runs.job import Job

ACCOUNT = "aw-auto"
COMMENT = "agent-warehouse automation"
MAKE, KEYS, END, DROP = "account-make", "account-keys", "account-end", "account-drop"
BOOTSTRAP, BOOTSTRAP_MAKE = "aw-bootstrap", "bootstrap-make"
SESSIONS = "sessions-end"
READER_MAKE, READER_DROP = "reader-make", "reader-drop"
LIMITS = runner.Limits(seconds=60)
KEYS_MOST = 64
LOGINS_MOST = 8
LOGIN = re.compile(r"[0-9A-Fa-f.:]{2,45} port [0-9]{1,5}|[A-Za-z0-9@._-]{1,64}\.scope|audit session [0-9]{1,10}")
LATE = 9
TIMEOUT = "timeout"
BAD_ANSWER = "it answered as the automation account's verbs never do"
CHANGES = frozenset({"account", "password", "expiry", "rule", "keys"})
KINDS = frozenset({"account", "group", "home", "rule", "processes", "files"})
IN_THE_WAY = frozenset(
    {"absent", "not-the-product-s", "own-session", "first-outside-home", "no-file", "command", "token"}
    | {"closed", "expired"}
)
FAILED = frozenset(
    {"sshd", "useradd", "password", "visudo", "rule-unread", "log", "ss", "unlogged", "left", "processes", "expire"}
    | {"expiry", "userdel", "unseen", "unaudited", "shared", "unowned", *errno.errorcode.values()}
)
BAD = frozenset({"bad-request", "not-root"})
WHY = {
    "absent": "it has no account {account}",
    "not-the-product-s": "it has an account {account} that agent-warehouse did not make",
    "closed": (
        "its account aw-bootstrap was closed by a hand-over, so a controller was handed over there already, which"
        " control --on does not make again: nothing was changed there"
    ),
    "expired": (
        "its account aw-bootstrap expired after a run of control --on that stopped: remove it there (sudo userdel -r"
        " aw-bootstrap && sudo rm -f /etc/sudoers.d/90-aw-bootstrap), then run control --on again"
    ),
    "own-session": "the account cannot be removed from its own session",
    "first-outside-home": "the first file its sshd reads keys from for {account} lies outside the account's home",
    "no-file": "its sshd reads no file of keys for {account} (AuthorizedKeysFile none)",
    "command": "its sshd asks an AuthorizedKeysCommand for {account}'s keys, so no file makes them exact",
    "token": "its sshd's AuthorizedKeysFile holds a token this project does not expand",
    "sshd": "sshd -T did not say which files it reads keys from",
    "useradd": "useradd did not make the account",
    "password": "the account's password field could not be made *",
    "visudo": "visudo refused the account's sudo rule, which was not put in place",
    "rule-unread": (
        "sudo does not read the account's rule (is /etc/sudoers.d included?), or lists a wider grant beside the rule"
        " (look at what else in sudoers grants {account})"
    ),
    "log": "neither the journal nor /var/log/auth.log could be read for sshd's logins",
    "ss": "ss did not list the machine's connections",
    "unlogged": "{left} of its logins have no line their own sshd logged that tells their key (a certificate's,"
    " gssapi's or hostbased login, or one whose line the journal no longer holds)",
    "left": "{left} of the logins it ended are not over: a connection or a process of theirs stays",
    "unseen": "it cannot see which sshd process holds a connection (ss -p names none, as root without CAP_SYS_PTRACE),"
    " so it ended no session",
    "unaudited": "{left} of the logins to end carry no one audit session id of the account's (pam_loginuid), on their"
    " connection or in their logind session, so their processes cannot be told and it ended none",
    "unowned": "the login it ran from carries no loginuid (pam_loginuid) of an account, so whose sessions to end cannot"
    " be told and it ended none",
    "shared": "{left} of the logins to end share their processes with the caller's, with another account's or with"
    " another login an sshd of theirs serves, so it did not end them",
    "expiry": "the account's expiry, set by a release that stopped, could not be taken off",
    "expire": "usermod did not expire the account, so nothing of it was removed but its sudo rule",
    "processes": "{left} of its processes did not end",
    "userdel": "userdel did not remove the account",
    "bad-request": "it was asked what the verb does not take",
    "not-root": "the verb did not run as root",
}
TAKE_OVER = (
    "aw-auto spares this computer your sudo password on {name}, never you: where a controller that holds its keys is"
    " lost, it is taken over through your own account {user} and its sudo, your password asked where sudo asks for"
    " one; where {user} has no sudo, only {name}'s console is left. A release goes through {user} the same way"
)
PLAN = (
    "an account aw-auto made through {user}'s sudo, its password field * (no password opens it), its rule"
    " /etc/sudoers.d/90-aw-auto (root with no password), its keys exactly those vm_ssh_public_keys lists, in every file"
    " sshd reads for it; the system layer, the marker and the keys then go through it"
)


@dataclasses.dataclass(frozen=True)
class Made:
    """account-make's: whether the account was made, what changed (of CHANGES), and of the other files sshd reads keys
    from for it, how many were removed and how many lie outside its home, left."""

    made: bool
    changed: tuple[str, ...]
    removed: int
    left: int


@dataclasses.dataclass(frozen=True)
class Keyed:
    """account-keys': whether the first file changed, and the others removed and left, as Made's."""

    changed: bool
    removed: int
    left: int


@dataclasses.dataclass(frozen=True)
class Ended:
    """account-end's and sessions-end's: how many of the account's sessions were ended."""

    ended: int


@dataclasses.dataclass(frozen=True)
class Dropped:
    """account-drop's: whether there was an account to remove, and how many of its uid's files were swept."""

    dropped: bool
    swept: int = 0


@dataclasses.dataclass(frozen=True)
class Refused:
    """The verb ran and stopped: its status (4, 5 or 6), why (a fixed word or an errno's name), the count or the kinds
    it left, and the logins it could not tell apart (unlogged's, LOGIN's shape)."""

    status: int
    reason: str
    left: int = 0
    kinds: tuple[str, ...] = ()
    logins: tuple[str, ...] = ()


@dataclasses.dataclass(frozen=True)
class SudoRefused:
    """sudo did not run the verb as root: what it said, one plain line."""

    said: str


@dataclasses.dataclass(frozen=True)
class NotReached:
    """The machine gave no answer to take: why, TIMEOUT for the verb's own, or F2's sentence."""

    why: str


Outcome = Made | Keyed | Ended | Dropped | Refused | SudoRefused | NotReached


def _count(value: object) -> int | None:
    return value if type(value) is int and 0 <= value < 1 << 20 else None


def _done(verb: str, line: Mapping[str, object]) -> Outcome:
    shapes = {
        MAKE: {"made", "changed", "removed", "left"},
        BOOTSTRAP_MAKE: {"made", "changed", "removed", "left"},
        READER_MAKE: {"made", "changed", "removed", "left"},
        KEYS: {"changed", "removed", "left"},
        END: {"ended"},
        SESSIONS: {"ended"},
        DROP: {"dropped", "swept"} if "swept" in line else {"dropped"},
        READER_DROP: {"dropped", "swept"} if "swept" in line else {"dropped"},
    }
    if set(line) != shapes[verb]:
        return NotReached(BAD_ANSWER)
    if verb in (END, SESSIONS):
        ended = _count(line["ended"])
        return Ended(ended) if ended is not None else NotReached(BAD_ANSWER)
    if verb in (DROP, READER_DROP):
        swept, dropped = _count(line.get("swept", 0)), line["dropped"]
        return Dropped(dropped, swept) if isinstance(dropped, bool) and swept is not None else NotReached(BAD_ANSWER)
    removed, left, changed = _count(line["removed"]), _count(line["left"]), line["changed"]
    if removed is None or left is None:
        return NotReached(BAD_ANSWER)
    if verb == KEYS:
        return Keyed(changed, removed, left) if isinstance(changed, bool) else NotReached(BAD_ANSWER)
    made = line["made"]
    if not isinstance(made, bool) or not isinstance(changed, list) or not set(changed) <= CHANGES:
        return NotReached(BAD_ANSWER)
    return Made(made, tuple(str(each) for each in changed), removed, left)


def outcome(verb: str, answered: remote.Outcome) -> Outcome:
    """What verb's outcome says: sudo's refusal in its own words, its answer held to its shape, or its stop held to its
    fixed words; NotReached for every other."""
    if isinstance(answered, remote.NotRun) and answered.sudo:
        return SudoRefused(answered.said)
    if isinstance(answered, remote.NotAnswered):
        return NotReached(answered.why)
    if isinstance(answered, remote.NotRun):
        return NotReached(answered.said or BAD_ANSWER)
    if answered.status == LATE and not answered.lines:
        return NotReached(TIMEOUT)
    line = answered.lines[0] if len(answered.lines) == 1 else None
    if not isinstance(line, dict):
        return NotReached(BAD_ANSWER)
    line = {str(key): value for key, value in line.items()}
    if answered.status == 0:
        return _done(verb, line)
    reason, left, kinds = line.get("error"), _count(line.get("left", 0)), line.get("kinds", [])
    logins = line.get("logins", [])
    if not set(line) <= {"error", "left", "ended", "kinds", "logins"} or left is None or not isinstance(kinds, list):
        return NotReached(BAD_ANSWER)
    if not isinstance(logins, list) or len(logins) > LOGINS_MOST or (logins and reason != "unlogged"):
        return NotReached(BAD_ANSWER)
    if not all(isinstance(each, str) and LOGIN.fullmatch(each) for each in logins):
        return NotReached(BAD_ANSWER)
    words = {4: IN_THE_WAY, 5: FAILED, 6: BAD}.get(answered.status, frozenset())
    if reason not in words or not set(kinds) <= KINDS:
        return NotReached(BAD_ANSWER)
    return Refused(answered.status, str(reason), left, tuple(str(each) for each in kinds), tuple(logins))


def sentence(found: Refused | SudoRefused | NotReached, account: str = ACCOUNT) -> str:
    """Why a verb did not do its work, in a plain clause, naming account where it names one."""
    if isinstance(found, SudoRefused):
        return f"sudo did not run it as root: {found.said}"
    if isinstance(found, NotReached):
        return found.why
    if found.kinds:
        return f"after userdel, its {', '.join(found.kinds)} still stand"
    said = WHY.get(found.reason, f"it failed ({found.reason})").format(left=found.left, account=account)
    return f"{said}: {', '.join(found.logins)}" if found.logins else said


def product_made(lines: Sequence[str]) -> bool:
    """Whether /etc/passwd's lines of aw-auto hold the one this product makes: its comment COMMENT, word for word."""
    return any(line.split(":")[:1] == [ACCOUNT] and line.split(":")[4:5] == [COMMENT] for line in lines)


def held_keys(given: Sequence[object]) -> list[str]:
    """The key lines given, each one line ssh reads as a key's, every key once; Refused (runner's) otherwise."""
    lines = [each for each in given if isinstance(each, str)]
    parsed = [ssh_keys.parsed(each) for each in lines]
    prints = {each.fingerprint for each in parsed if each is not None}
    if not lines or len(lines) != len(given) or len(lines) > KEYS_MOST or None in parsed or len(prints) != len(lines):
        raise runner.Refused(f"the automation account's keys are 1 to {KEYS_MOST} key lines, each key once")
    if any("\n" in each or "\r" in each for each in lines):
        raise runner.Refused("a key line is one line")
    return lines


async def _verb(
    verb: str,
    job: Job,
    target: runner.Target,
    asked: Mapping[str, object],
    env: Mapping[str, str],
    password: remote.Password | None,
    python: str,
    become_exe: str,
    limits: runner.Limits,
    started: Callable[[Process], None] | None,
) -> Outcome:
    answered = await remote.helper(
        job,
        target,
        verb,
        asked=dict(asked),
        as_root=True,
        password=password,
        limits=limits,
        env=env,
        python=python,
        become_exe=become_exe,
        started=started,
    )
    return outcome(verb, answered)


async def make(
    job: Job,
    target: runner.Target,
    keys: Sequence[str],
    *,
    env: Mapping[str, str],
    password: remote.Password | None,
    python: str = bundle.PYTHON,
    become_exe: str = remote.SUDO,
    limits: runner.Limits = LIMITS,
    started: Callable[[Process], None] | None = None,
) -> Outcome:
    """The account made on target, or found the product's and made whole again: its password field, its rule, its keys
    exactly keys (held_keys) over every file sshd reads for it."""
    asked = {"keys": held_keys(keys)}
    return await _verb(MAKE, job, target, asked, env, password, python, become_exe, limits, started)


async def bootstrap(
    job: Job,
    target: runner.Target,
    keys: Sequence[str],
    *,
    env: Mapping[str, str],
    password: remote.Password | None,
    python: str = bundle.PYTHON,
    become_exe: str = remote.SUDO,
    limits: runner.Limits = LIMITS,
    started: Callable[[Process], None] | None = None,
) -> Outcome:
    """control --on's bootstrap account (BOOTSTRAP) made on target as make makes the automation account, through the
    person's sudo, its keys exactly keys: the controller's enrolment in place of cloud-init (card L20g)."""
    asked = {"keys": held_keys(keys)}
    return await _verb(BOOTSTRAP_MAKE, job, target, asked, env, password, python, become_exe, limits, started)


async def reader(
    job: Job,
    target: runner.Target,
    key: ssh_keys.Key,
    person: str,
    folder: str,
    *,
    env: Mapping[str, str],
    password: remote.Password | None,
    python: str = bundle.PYTHON,
    become_exe: str = remote.SUDO,
    limits: runner.Limits = LIMITS,
    started: Callable[[Process], None] | None = None,
) -> Outcome:
    """A VM's read job's account (guest/reader.py's ACCOUNT) made on target as make makes the automation account: its
    rule reader.sudoers(person, folder) alone, its keys exactly key's reader.vm_line (card L93); runner's Refused, with
    nothing asked, where key is no Key or the gate's words refuse person or folder (reader.unreadable)."""
    from claude_vm.guest import reader as read

    why = read.unreadable(person, folder)
    if not isinstance(key, ssh_keys.Key) or why:
        raise runner.Refused(why or "the read job's key is put on by its type and base64, a Key")
    asked = {"key": f"{key.type} {key.data}", "account": person, "folder": folder}
    return await _verb(READER_MAKE, job, target, asked, env, password, python, become_exe, limits, started)


async def exact(
    job: Job,
    target: runner.Target,
    keys: Sequence[str],
    *,
    env: Mapping[str, str],
    password: remote.Password | None,
    python: str = bundle.PYTHON,
    become_exe: str = remote.SUDO,
    limits: runner.Limits = LIMITS,
    started: Callable[[Process], None] | None = None,
) -> Outcome:
    """The product's account's keys on target made exactly keys over every file sshd reads for it: L20f's hand-over
    (the controller's line), L25's retire (the person's keys put back) and take-over."""
    asked = {"keys": held_keys(keys)}
    return await _verb(KEYS, job, target, asked, env, password, python, become_exe, limits, started)


async def end(
    job: Job,
    target: runner.Target,
    *,
    keep: Sequence[str] | None = None,
    ending: Sequence[str] | None = None,
    env: Mapping[str, str],
    password: remote.Password | None,
    python: str = bundle.PYTHON,
    become_exe: str = remote.SUDO,
    limits: runner.Limits = LIMITS,
    started: Callable[[Process], None] | None = None,
) -> Outcome:
    """The account's sessions on target ended, never the caller's own: of every key but those keep fingerprints, or of
    those ending fingerprints (one of the two given), with their logind sessions; Refused (FAILED) where one stays."""
    if (keep is None) == (ending is None):
        raise runner.Refused("account-end keeps some keys or ends some, one of the two")
    prints = list((keep if keep is not None else ending) or ())
    held = all(isinstance(each, str) and ssh_keys.FINGERPRINT.fullmatch(each) for each in prints)
    if len(prints) > KEYS_MOST or not held:
        raise runner.Refused(f"account-end is given at most {KEYS_MOST} fingerprints, as ssh-keygen -l prints them")
    asked = {"keep" if keep is not None else "end": prints}
    return await _verb(END, job, target, asked, env, password, python, become_exe, limits, started)


async def sessions(
    job: Job,
    target: runner.Target,
    fingerprints: Sequence[str],
    *,
    env: Mapping[str, str],
    password: remote.Password | None,
    python: str = bundle.PYTHON,
    become_exe: str = remote.SUDO,
    limits: runner.Limits = LIMITS,
    started: Callable[[Process], None] | None = None,
) -> Outcome:
    """The sessions of the keys fingerprints names on target's own account ended through its sudo, as end ends
    aw-auto's, never the caller's own nor another key's: the retire's, of every key it took out (card L96)."""
    prints = list(fingerprints) if not isinstance(fingerprints, str) else []
    held = all(isinstance(each, str) and ssh_keys.FINGERPRINT.fullmatch(each) for each in prints)
    if not prints or len(prints) > KEYS_MOST or not held:
        raise runner.Refused(f"sessions-end is given 1 to {KEYS_MOST} fingerprints, as ssh-keygen -l prints them")
    return await _verb(SESSIONS, job, target, {"keys": prints}, env, password, python, become_exe, limits, started)


async def reader_drop(
    job: Job,
    target: runner.Target,
    *,
    env: Mapping[str, str],
    password: remote.Password | None,
    python: str = bundle.PYTHON,
    become_exe: str = remote.SUDO,
    limits: runner.Limits = LIMITS,
) -> Outcome:
    """A VM's read job's account removed whole as drop removes the automation account, through target's sudo (card
    L93); runner's Refused, nothing asked, where target logs in as it."""
    from claude_vm.guest import reader as read

    if target.account == read.ACCOUNT:
        raise runner.Refused("the read job's account is removed through another account, never its own session")
    return await _verb(READER_DROP, job, target, {}, env, password, python, become_exe, limits, None)


async def drop(
    job: Job,
    target: runner.Target,
    *,
    env: Mapping[str, str],
    password: remote.Password | None,
    python: str = bundle.PYTHON,
    become_exe: str = remote.SUDO,
    limits: runner.Limits = LIMITS,
    started: Callable[[Process], None] | None = None,
) -> Outcome:
    """The product's account on target removed whole through another account's sudo (target's, never aw-auto): its
    rule, its expiry and keys first, then its processes, its uid's files in /tmp, /var/tmp and /dev/shm, userdel, then
    read back."""
    if target.account == ACCOUNT:
        raise runner.Refused("the automation account is removed through another account, never its own session")
    return await _verb(DROP, job, target, {}, env, password, python, become_exe, limits, started)
