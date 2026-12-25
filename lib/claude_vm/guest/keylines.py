"""An account's key lines on a machine: each listed by its fingerprint (`list`), the lines of some keys taken out of
every file sshd reads for the account (`remove`), one key's line put on in the product's form (`add`), the read job's
(`add_reader`), and every key's line but one's taken out (`only`), by the helper's verbs keylines-connection, -files,
-list, -remove, -add and -only through guest/remote.py's helper alone (docs/architecture/engine/10-guest.md §16.10).
Never a line's text: a fingerprint, an ID held to its pattern, a fixed word, an errno's name or remote.py's sentence."""

from __future__ import annotations

import builtins
import dataclasses
import errno
import ipaddress
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import TYPE_CHECKING

from claude_vm.guest import bundle, remote
from claude_vm.guest import keys as ssh_keys
from claude_vm.schema import patterns
from claude_vm.ssh import runner

if TYPE_CHECKING:
    from asyncio.subprocess import Process

    from claude_vm.runs.job import Job

CONNECTION, FILES, LIST, REMOVE = "keylines-connection", "keylines-files", "keylines-list", "keylines-remove"
ADD, ONLY = "keylines-add", "keylines-only"
PRODUCT = "agent-warehouse:fleet={fleet}:controller={controller}"
NO_FILE = "its sshd reads no file of keys for the account (AuthorizedKeysFile none)"
DEFAULT = (".ssh/authorized_keys", ".ssh/authorized_keys2")
SSHD, DEFAULTED = "sshd", "default"
LIMITS = runner.Limits(seconds=20)
FILES_MOST = 16
NUMBER_MOST = 1 << 20
LATE = 9
ADDRESS = re.compile(r"[0-9A-Fa-f:.]{2,45}")
PORT = re.compile(r"[1-9][0-9]{0,4}")
TIMEOUT = "timeout"
BAD_ANSWER = "it answered as the key lines' verbs never do"
NOT_THE_ACCOUNTS = "not-the-account-s"
UNOWNED = (
    "{file} is not the account's own, so it was not changed: a key file sshd reads for the account is written only"
    " where the account owns it, so give it to the account"
)
FAILURES = frozenset(errno.errorcode.values())
REASONS = frozenset(
    {
        "link",
        "fifo",
        "directory",
        "char-device",
        "block-device",
        "socket",
        "not-a-regular-file",
        "hard-links",
        "too-big",
        "permission",
        "io-error",
        "changed",
        "token",
        NOT_THE_ACCOUNTS,
    }
)
DEFAULTS_ONLY = (
    "only {files} were read on {name}, since its sshd did not say which files it reads: a file its sshd_config names"
    " elsewhere may still hold a line of the key"
)
UNPERSONED = "no vm_user is set for the machine, so the person's own account is not known: no key was taken off it"
STILL_OPEN = "a connection that logged in with a removed key before its removal keeps working until it closes"
COMMAND = (
    "{name}'s sshd also takes keys from the program its AuthorizedKeysCommand names, which this run neither reads nor"
    " changes: that program may still give the key"
)


class Refused(ValueError):
    """A removal not started, nothing changed: the sentence."""


class Failed(Exception):
    """A machine's key lines not read or not taken out as asked: the sentence."""


@dataclasses.dataclass(frozen=True)
class KeyLine:
    """One key line: its file (as AuthorizedKeysFile names it) and number, its key's fingerprint, whether it is in the
    product's form, the fleet's and the controller's IDs its comment names in that form, and whether its key is one
    this computer's ssh offers."""

    file: str
    line: int
    fingerprint: str
    form: bool
    fleet: str | None
    controller: str | None
    own: bool


@dataclasses.dataclass(frozen=True)
class File:
    """One file sshd reads for the account: its state (absent, refused, read; removed, unchanged, failed), why where
    refused or failed (a word of REASONS or an errno's name), whether it is the account's own (a read), and its count:
    lines taken out (removed), or left holding a key asked where it was read and not replaced."""

    file: str
    state: str
    why: str | None = None
    account: bool | None = None
    count: int = 0

    def said(self, name: str) -> str:
        """What a person is told of this file on the machine called name, where it was left as it was (refused or
        failed): that a line of the key there may still log in."""
        if self.why == NOT_THE_ACCOUNTS:
            return (
                f"{self.file} on {name} is not the account's own, so it was not changed: its {self.count} line(s) of"
                " the key still log in"
            )
        return f"{self.file} on {name} was not changed ({self.why}): any line of the key there still logs in"


@dataclasses.dataclass(frozen=True)
class Listed:
    """Every key line of the account's files, each file's state, where the files came from (SSHD or DEFAULTED), each
    of this computer's identities its ssh offers that this run could not read, and whether sshd -T named an
    AuthorizedKeysCommand (command)."""

    files: tuple[File, ...]
    lines: tuple[KeyLine, ...]
    source: str
    unread: tuple[str, ...]
    command: bool = False

    def said(self, name: str) -> tuple[str, ...]:
        """What a person is told of the listing on the machine called name: DEFAULTS_ONLY where the files were, and
        COMMAND where sshd names one."""
        return _sources(name, self.source, self.command)


@dataclasses.dataclass(frozen=True)
class Removed:
    """Each file's state after a removal, where the files came from (SSHD or DEFAULTED), and whether sshd -T named an
    AuthorizedKeysCommand (command)."""

    files: tuple[File, ...]
    source: str
    command: bool = False

    def said(self, name: str) -> tuple[str, ...]:
        """What a person is told of the removal on the machine called name: DEFAULTS_ONLY and COMMAND as Listed says
        them, each file left as it was where a line of a key asked may still stand, and STILL_OPEN where any line was
        taken out."""
        told = [each.said(name) for each in self.files if each.state in ("refused", "failed")]
        still = [STILL_OPEN] if any(each.state == "removed" for each in self.files) else []
        return (*_sources(name, self.source, self.command), *told, *still)


@dataclasses.dataclass(frozen=True)
class Added:
    """A key's line put on an account (add): the file, as AuthorizedKeysFile names it, that holds it now; its state
    there, added or held (a line of the key stood there already); where the files came from (SSHD or DEFAULTED);
    whether sshd -T named an AuthorizedKeysCommand; whether the add gave the file's last line a newline first; and, of
    the read job's line, how many other lines of its key it took out that were no read job's line, an owner's narrowing
    of it (card L84)."""

    file: str
    state: str
    source: str
    command: bool = False
    newline: bool = False
    narrowed: int = 0


@dataclasses.dataclass(frozen=True)
class Unkept:
    """keylines-only changed nothing: no file sshd reads for the account holds a line of the key to keep."""


@dataclasses.dataclass(frozen=True)
class Unproven:
    """keylines-only asked nothing: sshd did not say which files it reads (source DEFAULTED), or names an
    AuthorizedKeysCommand (command), so no file's state shows the one key left to let in."""

    source: str
    command: bool = False

    def said(self, name: str) -> tuple[str, ...]:
        """DEFAULTS_ONLY and COMMAND, as Listed says them."""
        return _sources(name, self.source, self.command)


@dataclasses.dataclass(frozen=True)
class NotReached:
    """The machine gave no answer to take: why, TIMEOUT for the verb's own, or remote.py's sentence."""

    why: str


@dataclasses.dataclass(frozen=True)
class Typed:
    """Fingerprints a person gave, with the machine's name they typed beside them."""

    name: str
    fingerprints: tuple[str, ...]


@dataclasses.dataclass(frozen=True)
class Given:
    """Fingerprints a person gave a run's command line (deploy --remove-key), for every machine the run names."""

    fingerprints: tuple[str, ...]


@dataclasses.dataclass(frozen=True)
class Read:
    """The read job's lines a listing holds (read_lines, card L84): their keys' fingerprints, found by their comment."""

    fingerprints: tuple[str, ...]


@dataclasses.dataclass(frozen=True)
class Holding:
    """A key's lines on an account, read before anything changes (holding): its fingerprint, and the listing."""

    fingerprint: str
    listed: Listed

    @property
    def lines(self) -> tuple[KeyLine, ...]:
        """The listing's lines that hold the key."""
        return tuple(line for line in self.listed.lines if line.fingerprint == self.fingerprint)


def _sources(name: str, source: str, command: bool) -> tuple[str, ...]:
    defaulted = (DEFAULTS_ONLY.format(files=" and ".join(DEFAULT), name=name),) if source == DEFAULTED else ()
    return (*defaulted, *((COMMAND.format(name=name),) if command else ()))


def _answered_line(outcome: remote.Outcome) -> dict[str, object] | NotReached:
    """The verb's one line, a mapping; NotReached for every other outcome."""
    if isinstance(outcome, remote.NotAnswered):
        return NotReached(outcome.why)
    if isinstance(outcome, remote.NotRun):
        return NotReached(outcome.said or BAD_ANSWER)
    if outcome.status == LATE and not outcome.lines:
        return NotReached(TIMEOUT)
    line = outcome.lines[0] if outcome.status == 0 and len(outcome.lines) == 1 else None
    return line if isinstance(line, dict) else NotReached(BAD_ANSWER)


def _one(outcome: remote.Outcome) -> builtins.list[object] | NotReached:
    """The verb's one line's files, a list; NotReached for every other outcome."""
    line = _answered_line(outcome)
    if isinstance(line, NotReached):
        return line
    found = line.get("files") if set(line) == {"files"} else None
    return found if isinstance(found, builtins.list) else NotReached(BAD_ANSWER)


def _count(value: object) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and 0 <= value < NUMBER_MOST:
        return value
    return None


def _id(value: object) -> str | None:
    return value if isinstance(value, str) and patterns.full("fleet_id", value) else None


def _key_line(word: str, given: object, own: frozenset[str]) -> KeyLine | None:
    shape = {"line", "fingerprint", "options", "fleet", "controller"}
    if not isinstance(given, dict) or set(given) != shape:
        return None
    number, printed, options = _count(given["line"]), given["fingerprint"], given["options"]
    fleet, controller = _id(given["fleet"]), _id(given["controller"])
    if not number or not isinstance(printed, str) or not ssh_keys.FINGERPRINT.fullmatch(printed):
        return None
    named = (given["fleet"], given["controller"]) == (None, None) or (fleet is not None and controller is not None)
    if not isinstance(options, bool) or not named:
        return None
    return KeyLine(word, number, printed, not options and fleet is not None, fleet, controller, printed in own)


def _file(word: str, given: object, states: frozenset[str]) -> File | None:
    """One file's answer held to its shape: its state among states, why from REASONS or an errno's name."""
    if not isinstance(given, dict) or given.get("file") != word or not isinstance(given.get("state"), str):
        return None
    if given["state"] not in states:
        return None
    state, rest = str(given["state"]), {key: value for key, value in given.items() if key not in ("file", "state")}
    left = _count(rest.pop("left", 0))
    why, error, account = rest.get("why"), rest.get("error"), rest.get("account")
    if state == "refused" and set(rest) == {"why"} and isinstance(why, str) and why in REASONS and left is not None:
        return File(word, state, why, count=left)
    if state == "failed" and set(rest) == {"error"} and left is not None:
        return File(word, state, error, count=left) if isinstance(error, str) and error in FAILURES else None
    if state == "removed" and set(rest) == {"removed"} and _count(rest["removed"]):
        return File(word, state, count=_count(rest["removed"]) or 0)
    if state in ("absent", "unchanged") and not rest and left == 0:
        return File(word, state)
    if state == "read" and set(rest) == {"account", "lines"} and isinstance(account, bool) and left == 0:
        return File(word, state, account=account)
    return None


def listed_outcome(
    outcome: remote.Outcome, words: Sequence[str], source: str, own: ssh_keys.Offered, command: bool = False
) -> Listed | NotReached:
    """What keylines-list's outcome says of the files words name: each key line held to its shape, own where this
    computer's ssh offers its key; NotReached for anything the verb never answers."""
    found = _one(outcome)
    if isinstance(found, NotReached):
        return found
    if len(found) != len(words):
        return NotReached(BAD_ANSWER)
    files: builtins.list[File] = []
    lines: builtins.list[KeyLine] = []
    for word, given in zip(words, found, strict=True):
        each = _file(word, given, frozenset({"absent", "refused", "read"}))
        if each is None or (each.state == "refused" and each.why == NOT_THE_ACCOUNTS):
            return NotReached(BAD_ANSWER)
        files.append(each)
        held = given.get("lines", []) if isinstance(given, dict) else None
        if not isinstance(held, builtins.list):
            return NotReached(BAD_ANSWER)
        for line in held:
            key = _key_line(word, line, own.fingerprints)
            if key is None:
                return NotReached(BAD_ANSWER)
            lines.append(key)
    return Listed(tuple(files), tuple(lines), source, own.unread, command)


def removed_outcome(
    outcome: remote.Outcome, words: Sequence[str], source: str, command: bool = False
) -> Removed | NotReached:
    """What keylines-remove's outcome says of the files words name, each held to its shape; NotReached for anything
    the verb never answers."""
    found = _one(outcome)
    if isinstance(found, NotReached):
        return found
    if len(found) != len(words):
        return NotReached(BAD_ANSWER)
    states = frozenset({"absent", "refused", "removed", "unchanged", "failed"})
    files = [_file(word, given, states) for word, given in zip(words, found, strict=True)]
    if any(each is None for each in files):
        return NotReached(BAD_ANSWER)
    return Removed(tuple(each for each in files if each is not None), source, command)


def added_outcome(
    outcome: remote.Outcome, words: Sequence[str], source: str, command: bool = False
) -> Added | File | NotReached:
    """What keylines-add's outcome says of the files words name: Added; the File, absent, declined (a copy of the line
    commented out, its owner's no), refused or failed, where the line was not put on; NotReached for anything the verb
    never answers."""
    line = _answered_line(outcome)
    if isinstance(line, NotReached):
        return line
    word, state = line.get("file"), line.get("state")
    if word not in words or not isinstance(word, str):
        return NotReached(BAD_ANSWER)
    if set(line) == {"file", "state"} and state in ("added", "held"):
        return Added(word, str(state), source, command)
    extra, narrowed = set(line) - {"file", "state"}, line.get("narrowed", 1)
    if state == "added" and extra and extra <= {"newline", "narrowed"} and line.get("newline", True) is True:
        if type(narrowed) is int and narrowed > 0:
            return Added(word, str(state), source, command, "newline" in line, narrowed if "narrowed" in line else 0)
    if set(line) == {"file", "state"} and state in ("absent", "declined"):
        return File(word, str(state))
    found = _file(word, line, frozenset({"refused", "failed"}))
    return NotReached(BAD_ANSWER) if found is None else found


def only_outcome(
    outcome: remote.Outcome, words: Sequence[str], source: str, command: bool = False
) -> Removed | Unkept | NotReached:
    """What keylines-only's outcome says of the files words name: Unkept where no file holds the key to keep, else each
    file's state held to its shape as removed_outcome holds it; NotReached for anything the verb never answers."""
    line = _answered_line(outcome)
    if isinstance(line, NotReached):
        return line
    if line == {"unkept": True}:
        return Unkept()
    return removed_outcome(outcome, words, source, command)


def files_outcome(outcome: remote.Outcome) -> tuple[tuple[str, ...], str, bool] | NotReached:
    """The words of AuthorizedKeysFile sshd -T gave keylines-files, SSHD, and whether it named an AuthorizedKeysCommand;
    DEFAULT, DEFAULTED and False where sudo did not run it or sshd did not say them; NotReached where the machine gave
    no answer to take."""
    if isinstance(outcome, remote.NotRun) and outcome.sudo:
        return DEFAULT, DEFAULTED, False
    if isinstance(outcome, remote.NotAnswered):
        return NotReached(outcome.why)
    if isinstance(outcome, remote.NotRun):
        return NotReached(outcome.said or BAD_ANSWER)
    if outcome.status == LATE and not outcome.lines:
        return NotReached(TIMEOUT)
    line = outcome.lines[0] if outcome.status == 0 and len(outcome.lines) == 1 else None
    if line == {"error": "sshd"}:
        return DEFAULT, DEFAULTED, False
    command = isinstance(line, dict) and set(line) == {"files", "command"} and line["command"] is True
    words = line.get("files") if isinstance(line, dict) and (command or set(line) == {"files"}) else None
    if not isinstance(words, builtins.list) or len(words) > FILES_MOST:
        return NotReached(BAD_ANSWER)
    if not all(ssh_keys.file_word(word) for word in words):
        return NotReached(BAD_ANSWER)
    return tuple(words), SSHD, command


def _address(given: object) -> bool:
    if not isinstance(given, str) or not ADDRESS.fullmatch(given):
        return False
    try:
        ipaddress.ip_address(given)
    except ValueError:
        return False
    return True


def connection_outcome(outcome: remote.Outcome) -> dict[str, str] | None | NotReached:
    """The account's connection keylines-connection gave, its addr and laddr each an IPv4 or IPv6 address and its
    lport a port number; None where it has none; NotReached for anything else."""
    found = _answered_line(outcome)
    if isinstance(found, NotReached):
        return found
    given = found.get("connection", False) if set(found) == {"connection"} else False
    if given is None:
        return None
    if not isinstance(given, dict) or set(given) != {"addr", "laddr", "lport"}:
        return NotReached(BAD_ANSWER)
    lport = given["lport"]
    held = isinstance(lport, str) and PORT.fullmatch(lport) is not None and int(lport) <= 65535
    if not (held and _address(given["addr"]) and _address(given["laddr"])):
        return NotReached(BAD_ANSWER)
    return {"addr": given["addr"], "laddr": given["laddr"], "lport": lport}


def _names(target: runner.Target, typed: object) -> bool:
    """Whether typed is the name of the machine target reaches: its listed identity is target's."""
    try:
        return isinstance(typed, str) and target.identity == runner.listed_identity(typed)
    except runner.Refused:
        return False


async def _shown(job: Job, target: runner.Target, env: Mapping[str, str], name: str) -> dict[str, builtins.list[str]]:
    """ssh -G's options for target (runner.shown), or Failed with ssh's words."""
    result = await runner.shown(job, target, dict(env))
    if isinstance(result, runner.Done) and result.status == 0:
        return ssh_keys.shown_options(result.lines)
    why = getattr(result, "said", "") or "no answer"
    raise Failed(
        f"this computer's ssh could not say which keys it offers {name} (ssh -G): {' '.join(why.split())[:300]}"
    )


async def _offered(job: Job, target: runner.Target, env: Mapping[str, str]) -> ssh_keys.Offered:
    """What this computer's ssh offers target: the run's own environment's keys and those ssh -G names for it."""
    alone = ssh_keys.offered_by(env, None, target.identity_file)
    result = await runner.shown(job, target, dict(env))
    if not (isinstance(result, runner.Done) and result.status == 0):
        return ssh_keys.Offered(alone.fingerprints, (*alone.unread, "the identities ssh -G names for it"))
    shown = ssh_keys.offered_by(env, ssh_keys.shown_options(result.lines))
    unread = tuple(dict.fromkeys((*alone.unread, *shown.unread)))
    return ssh_keys.Offered(alone.fingerprints | shown.fingerprints, unread)


async def _files(
    job: Job,
    target: runner.Target,
    env: Mapping[str, str],
    password: remote.Password | None,
    python: str,
    become_exe: str,
    limits: runner.Limits,
    started: Callable[[Process], None] | None,
    stand_in: str | None,
    person: str = "",
) -> tuple[tuple[str, ...], str, bool] | NotReached:
    on = {"limits": limits, "env": env, "python": python, "started": started}
    given = connection_outcome(await remote.helper(job, target, CONNECTION, asked={}, as_root=False, **on))
    if isinstance(given, NotReached):
        return given
    asked: dict[str, object] = {"account": person or target.account}
    if given is not None:
        asked["connection"] = given
    if stand_in is not None:
        asked["sshd"] = stand_in
    outcome = await remote.helper(
        job,
        target,
        FILES,
        asked=asked,
        password=password,
        limits=limits,
        env=env,
        python=python,
        become_exe=become_exe,
        started=started,
    )
    return files_outcome(outcome)


async def list(
    job: Job,
    target: runner.Target,
    *,
    env: Mapping[str, str],
    password: remote.Password | None = None,
    python: str = bundle.PYTHON,
    become_exe: str = remote.SUDO,
    limits: runner.Limits = LIMITS,
    started: Callable[[Process], None] | None = None,
    stand_in: str | None = None,
    person: str = "",
) -> Listed | NotReached:
    """Every key line of the files sshd reads for target's account, or person's through its sudo where given (card
    L46s), read by keylines-list as that account; the files asked of sshd -T by keylines-files as root (password the
    run's) for the connection keylines-connection read, else DEFAULT. stand_in, a test's alone: a stand-in sshd."""
    own = await _offered(job, target, env)
    found = await _files(job, target, env, password, python, become_exe, limits, started, stand_in, person)
    if isinstance(found, NotReached):
        return found
    words, source, command = found
    asked = {"account": person or target.account, "files": [*words]}
    on = {"limits": limits, "env": env, "python": python, "started": started, "person": person}
    on["become_exe"] = become_exe
    outcome = await remote.helper(job, target, LIST, asked=asked, as_root=False, **on)
    return listed_outcome(outcome, words, source, own, command)


async def remove(
    job: Job,
    target: runner.Target,
    keys: Iterable[ssh_keys.Key] = (),
    *,
    name: str,
    typed: Typed | None = None,
    given: Given | None = None,
    read: Read | None = None,
    listed: Listed | None = None,
    env: Mapping[str, str],
    password: remote.Password | None = None,
    python: str = bundle.PYTHON,
    become_exe: str = remote.SUDO,
    limits: runner.Limits = LIMITS,
    started: Callable[[Process], None] | None = None,
    stand_in: str | None = None,
    person: str = "",
    newline: str = "",
) -> Removed | NotReached:
    """Each line whose key is one of keys, or whose fingerprint typed gives with target's name typed, given or read
    gives, taken out of every file sshd reads for target's account, or person's (list's), as list finds them or listed's
    where given (no second sshd -T), by keylines-remove as that account, and newline's file's last newline where add
    gave it (Added.newline) and the line taken is the last; name, target's in sentences. Refused before anything
    changes where the name typed is not target's, or a key is one this computer's ssh offers or may offer."""
    asked = [key.fingerprint if isinstance(key, ssh_keys.Key) else None for key in keys]
    if None in asked:
        raise Refused("a key is removed by its type and base64, a Key")
    if given is not None:
        if not isinstance(given, Given):
            raise Refused("a fingerprint a person gave the run is removed as Given")
        try:
            asked += [ssh_keys.held(each) for each in given.fingerprints]
        except ssh_keys.Refused as refused:
            raise Refused(str(refused)) from None
    if read is not None:
        if not isinstance(read, Read):
            raise Refused("the read job's lines are removed as read_lines found them, a Read")
        try:
            asked += [ssh_keys.held(each) for each in read.fingerprints]
        except ssh_keys.Refused as refused:
            raise Refused(str(refused)) from None
    if typed is not None:
        if not isinstance(typed, Typed) or not _names(target, typed.name):
            raise Refused(f"a key is removed by its fingerprint alone with {name}'s name typed beside it")
        try:
            asked += [ssh_keys.held(each) for each in typed.fingerprints]
        except ssh_keys.Refused as refused:
            raise Refused(str(refused)) from None
    removing = frozenset(each for each in asked if each is not None)
    if not removing:
        raise Refused("no key was given to remove")
    own = await _offered(job, target, env)
    if removing & own.fingerprints:
        raise Refused(
            f"{', '.join(sorted(removing & own.fingerprints))} is a key this computer's ssh offers {name}: this"
            " computer's own key is never removed"
        )
    if own.unread:
        raise Refused(
            f"this computer's ssh offers {name} {'; '.join(own.unread)}, so this run cannot tell that no key to"
            " remove is its own: nothing was removed"
        )
    if listed is not None:
        found = tuple(each.file for each in listed.files), listed.source, listed.command
    else:
        found = await _files(job, target, env, password, python, become_exe, limits, started, stand_in, person)
    if isinstance(found, NotReached):
        return found
    words, source, command = found
    request = {
        "account": person or target.account,
        "files": [*words],
        "remove": sorted(removing),
        "keep": sorted(own.fingerprints),
        **({"newline": newline} if newline in words else {}),
    }
    on = {"limits": limits, "env": env, "python": python, "started": started, "person": person}
    on["become_exe"] = become_exe
    outcome = await remote.helper(job, target, REMOVE, asked=request, as_root=False, **on)
    return removed_outcome(outcome, words, source, command)


def product_line(key: ssh_keys.Key, fleet: str, controller: str) -> str:
    """key's line in the product's form, naming fleet and controller (PRODUCT): what add puts on an account and
    control's hand-over writes as a VM's cloud-init keys, the same line (§16.11)."""
    return f"{key.type} {key.data} {PRODUCT.format(fleet=fleet, controller=controller)}"


async def add(
    job: Job,
    target: runner.Target,
    key: ssh_keys.Key,
    *,
    fleet: str,
    controller: str,
    env: Mapping[str, str],
    password: remote.Password | None = None,
    python: str = bundle.PYTHON,
    become_exe: str = remote.SUDO,
    limits: runner.Limits = LIMITS,
    started: Callable[[Process], None] | None = None,
    stand_in: str | None = None,
) -> Added | File | NotReached:
    """key's line, in the product's form naming fleet and controller (PRODUCT), put on target's account by keylines-add
    as the account: in the first file sshd reads for it (as list finds them), where none of them holds a line of the
    key; added_outcome's answer. Refused before anything is asked where an ID is not one."""
    if not (isinstance(key, ssh_keys.Key) and _id(fleet) and _id(controller)):
        raise Refused("a key is put on by its type and base64, a Key, naming the fleet's and the controller's IDs")
    found = await _files(job, target, env, password, python, become_exe, limits, started, stand_in)
    if isinstance(found, NotReached):
        return found
    words, source, command = found
    if not words:
        return NotReached(NO_FILE)
    request = {
        "account": target.account,
        "files": [*words],
        "line": product_line(key, fleet, controller),
    }
    outcome = await remote.helper(
        job, target, ADD, asked=request, as_root=False, limits=limits, env=env, python=python, started=started
    )
    return added_outcome(outcome, words, source, command)


def person_line(line: object) -> str | None:
    """line where it is a person's key line add_person puts on (vm_ssh_public_keys'): one line, a key at its start with
    no options, its comment its own and never the product's, every character printable or a tab; None otherwise."""
    if not isinstance(line, str) or not line.replace("\t", " ").isprintable() or line != line.strip(" \t"):
        return None
    key, words = ssh_keys.parsed(line), line.split(None, 2)
    if key is None or words[:2] != [key.type, key.data]:
        return None
    return None if re.fullmatch(PRODUCT.format(fleet=".*", controller=".*"), (words[2:] or [""])[0]) else line


async def add_person(
    job: Job,
    target: runner.Target,
    line: str,
    *,
    env: Mapping[str, str],
    password: remote.Password | None = None,
    python: str = bundle.PYTHON,
    become_exe: str = remote.SUDO,
    limits: runner.Limits = LIMITS,
    started: Callable[[Process], None] | None = None,
    stand_in: str | None = None,
) -> Added | File | NotReached:
    """A person's key line (person_line) put on target's account by keylines-add as the account, as add puts the
    product's: in the first file sshd reads for it, where none of them holds a line of the key; added_outcome's answer.
    Refused before anything is asked where it is no such line (the retire's step 6, §16.11)."""
    if person_line(line) is None:
        raise Refused("a person's key is put on by its own line: a key with no options, never the product's comment")
    found = await _files(job, target, env, password, python, become_exe, limits, started, stand_in)
    if isinstance(found, NotReached):
        return found
    words, source, command = found
    if not words:
        return NotReached(NO_FILE)
    request = {"account": target.account, "files": [*words], "line": line, "person": True}
    outcome = await remote.helper(
        job, target, ADD, asked=request, as_root=False, limits=limits, env=env, python=python, started=started
    )
    return added_outcome(outcome, words, source, command)


async def add_reader(
    job: Job,
    target: runner.Target,
    key: ssh_keys.Key,
    *,
    fleet: str,
    controller: str,
    folder: str,
    env: Mapping[str, str],
    password: remote.Password | None = None,
    python: str = bundle.PYTHON,
    become_exe: str = remote.SUDO,
    limits: runner.Limits = LIMITS,
    started: Callable[[Process], None] | None = None,
    stand_in: str | None = None,
    person: str = "",
) -> Added | File | NotReached:
    """The read job's line of key on target's account, or person's through its sudo (card L84): guest/reader.py's
    adopted_line, the account and folder its words, the product's comment naming fleet and controller after the key;
    by keylines-add as the account, appended to the first file sshd reads for it, the key's other lines there taken
    out; held where it is the first of the key's lines sshd reads, declined where a copy commented out stands. Refused
    before anything is asked where a word or an ID is not one."""
    from claude_vm.guest import reader

    if not (isinstance(key, ssh_keys.Key) and _id(fleet) and _id(controller)):
        raise Refused("the read job's key is put on by its type and base64, a Key, naming the fleet and controller")
    account = person or target.account
    try:
        line = reader.adopted_line(
            f"{key.type} {key.data}", account, folder, comment=PRODUCT.format(fleet=fleet, controller=controller)
        )
    except ValueError as error:
        raise Refused(str(error)) from None
    found = await _files(job, target, env, password, python, become_exe, limits, started, stand_in, person)
    if isinstance(found, NotReached):
        return found
    words, source, command = found
    if not words:
        return NotReached(NO_FILE)
    request = {"account": account, "files": [*words], "line": line, "reader": True}
    on = {"limits": limits, "env": env, "python": python, "started": started, "person": person}
    on["become_exe"] = become_exe
    outcome = await remote.helper(job, target, ADD, asked=request, as_root=False, **on)
    return added_outcome(outcome, words, source, command)


def commanded(found: Listed | Added) -> bool:
    """Whether sshd named an AuthorizedKeysCommand where found was read or put: a machine whose keys no file shows, so
    the retire's proof refuses it (control/machines.py's UNSHOWN) and the hand-over before its proof (X77a's case b)."""
    return found.command


def unadded(found: File) -> str:
    """Why found, a file keylines-add left as it was (absent, refused or failed), did not take the line: UNOWNED's
    words where the account does not own it (X77a's case (a))."""
    if found.state == "absent":
        return f"{found.file}'s folder is not there"
    if found.state == "refused" and found.why == NOT_THE_ACCOUNTS:
        return UNOWNED.format(file=found.file)
    return f"{found.file} was not changed ({found.why})"


def read_lines(listed: Listed, fleet: str, controllers: Iterable[str]) -> Read:
    """The read job's lines listed holds (add_reader's, card L84), by their keys' fingerprints: options before the key,
    the product's comment naming fleet and one of controllers."""
    named = frozenset(controllers)
    found = (each for each in listed.lines if not each.form and each.fleet == fleet and each.controller in named)
    return Read(tuple(sorted({each.fingerprint for each in found})))


async def only(
    job: Job,
    target: runner.Target,
    key: ssh_keys.Key,
    *,
    person: str,
    env: Mapping[str, str],
    password: remote.Password | None = None,
    python: str = bundle.PYTHON,
    become_exe: str = remote.SUDO,
    limits: runner.Limits = LIMITS,
    started: Callable[[Process], None] | None = None,
    stand_in: str | None = None,
) -> Removed | Unkept | Unproven | NotReached:
    """Every line of a key but key's taken out of every file sshd reads for target's account (as list finds them) by
    keylines-only as the account, once a line of key stands in one of them: only_outcome's answer; Unproven, nothing
    asked, where sshd did not say the files or names a command. Refused before anything is asked where key is no Key,
    or the account is person's (vm_user's) or person is none."""
    if not isinstance(key, ssh_keys.Key):
        raise Refused("the key kept alone is given by its type and base64, a Key")
    if not person:
        raise Refused(UNPERSONED)
    if target.account == person:
        raise Refused(f"{person}'s keys are the person's own: only an automation account is left with one key")
    found = await _files(job, target, env, password, python, become_exe, limits, started, stand_in)
    if isinstance(found, NotReached):
        return found
    words, source, command = found
    if source != SSHD or command:
        return Unproven(source, command)
    if not words:
        return NotReached(NO_FILE)
    request = {"account": target.account, "files": [*words], "keep": key.fingerprint}
    outcome = await remote.helper(
        job, target, ONLY, asked=request, as_root=False, limits=limits, env=env, python=python, started=started
    )
    return only_outcome(outcome, words, source, command)


async def holding(
    job: Job,
    target: runner.Target,
    fingerprint: str,
    *,
    name: str,
    env: Mapping[str, str],
    listed: Sequence[object] = (),
    password: remote.Password | None = None,
    python: str = bundle.PYTHON,
    become_exe: str = remote.SUDO,
    limits: runner.Limits = LIMITS,
    started: Callable[[Process], None] | None = None,
    person: str = "",
) -> Holding:
    """The lines of the key of fingerprint in every file sshd reads for target's account, or person's (list), nothing
    changed: ssh_keys.Refused first where listed (vm_ssh_public_keys) names it or this computer's ssh offers it
    (ssh_keys.refusal); Failed where the machine gave no answer, or a file could not be read."""
    fingerprint = ssh_keys.held(fingerprint)
    why = ssh_keys.refusal(fingerprint, listed, env, target.identity_file)
    if why is None:
        why = ssh_keys.refusal(fingerprint, (), env, None, await _shown(job, target, env, name))
    if why is not None:
        raise ssh_keys.Refused(why)
    found = await list(
        job,
        target,
        env=env,
        password=password,
        python=python,
        become_exe=become_exe,
        limits=limits,
        started=started,
        person=person,
    )
    if isinstance(found, NotReached):
        raise Failed(f"the key lines of {person or target.account} on {name} could not be read: {found.why}")
    unread = [f"{each.file} ({each.why})" for each in found.files if each.state == "refused"]
    if unread:
        raise Failed(
            f"{', '.join(unread)} on {name} could not be read, so this run cannot tell that no line there holds the key"
            f" {fingerprint}: nothing was taken off"
        )
    return Holding(fingerprint, found)
