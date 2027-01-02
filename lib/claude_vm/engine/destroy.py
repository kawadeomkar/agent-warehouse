"""destroy's handler and the deletion of the VMs it names, the core (cards G5 and G8;
§16.4): the names confirmed, each VM read again, deleted with its disks, and its SSH alias removed.

**Before the run.** The host chosen (fleet/hosts.py's reach) and the settings read for it with the run's `--set` values.
`--confirm=<names>` is held to the VMs given once more, in this process, by engine/confirm.py's `names`, the one
validator (schema/rules.py's destroy.2 refused it at the parse already). With `destroy_save_sessions` (card G13) its
size and folder are held first, and in the run each VM's sessions are saved before it is stopped; with
`destroy_release` (card G14) each is then released by engine/release.py, which never stops its deletion
(§16.4). With no terminal to ask at (runs/ask.py's `terminal()`, decided before the run
draws anything) and no `--confirm`, the answer is no: said as the person's answer, never as a failure - the question
not asked, and `Nothing was deleted: the deletion was not confirmed.` - before any job is made, exit 1 (EXITS'
refused), as a prompt's default.

**The run**, under each VM's lock and the fleet's shared (the verb's row: machines), the live view made first:

1. The host opened (fleet.open_for_run: the vault once, each `--set` value held to its secrets), and the VMs read
   (fleet.requested, a changing read): a name two members carry, a name no member carries (naming the pool), and a
   target the fleet does not own are refused before anything is asked; so is the run while any member of the pool
   cannot be read (whole), since one unread may carry a target's UUID. `destroy_allow_unrecorded` lifts the one refusal
   of a member with no record (pve/ownership.py's `unrecorded`), said for each such VM before the question; never a
   template, a VM outside the pool, one whose record names another UUID or one with no SMBIOS UUID. Under
   `machine_claims: refuse` a VM whose record names another computer's run is refused too, with the run's own line and
   `--take-over`, which goes on past it; under inform it is said (engine/claims.py's `stand_back`, card G22).
2. The question: a CONFIRM DELETION block that names the VMs, by the names Proxmox gives them, each made one
   line, their disks, and the host where the fleet has more than one, then `Type yes to continue`, whose safe answer is
   "" (no). `yes` takes it, and `true`, in any case; under `destroy_confirm: names`, the stricter opt-in, the
   names of the VMs typed in its place, held by `confirm.names`. `--confirm` answers it. Anything else is the person's
   answer, said back, and the run ends declined (`Context.decline`, exit 1), never failed: nothing is
   deleted.
3. Each VM side by side, every one said in one line. Read again from its own endpoint whether it runs (`current`); one
   that runs is stopped (the client's `stop`, followed with the run's stopping event, so a Ctrl-C leaves it stopped and
   undeleted; sent once more where Proxmox's file lock refused it, as a stop sent seconds after a start may meet), then
   owned again through `fleet.requested` and held to the VM confirmed, its identity and VMID. Then, in the run's shield,
   which a Ctrl-C lets finish and says so: the `DELETE` (the client's `delete`, holding the configuration's identity
   and digest to the read, `destroy-unreferenced-disks` alone, no `purge`), its task followed with no stop, and the VM
   confirmed gone from `resources("vm")` - its VMID no VM's of the cluster's, or another's than the one deleted - never
   from a refusal's words. A task that ended `WARNINGS: <n>` is a success whose lines are said. Then, still in the
   shield and only for a VM said gone (a `DELETE` whose answer was lost among them), its alias's block taken out of the
   managed SSH config (engine/aliases.py's forget), unless the block records another host of the fleet, whose VM of the
   name it is: kept, and said. A removal that fails is said with the run that prunes it, and fails nothing.

The VM's line in the product's known-hosts file stays, as the tombstone of its identity (in a controller's job its key
is taken out of the key holder's, fleet_keys.unheld); nothing here writes a record. Exits 0 where every VM was
deleted, 2 (EXITS' failed) where one was not, the
others gone on, 1 for a refusal, and 130 for a run a person stopped; a lock another run holds is refused by cli/main.py,
in runs/locks.py's Held's sentence. Blocking calls of the client run in threads; asyncio is imported where it is used.
"""

from __future__ import annotations

import dataclasses
import os
import re
import sys
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from .. import proxmox, sessions
from ..fleet import hosts, overrides, paths, sealed
from ..guest import bundle, remote
from ..hosts import model
from ..pve.client import FILE, TASK_ENDED, Locked, ProxmoxError, Stopped
from ..runs.stages import Declared, Stage, Step
from ..schema.patterns import named_vm
from ..schema.printer import line, said
from ..schema.words import EXITS, Line
from ..ssh import runner
from ..text import banner, one_line
from ..vendors.transport import TransportError, Unknown
from . import adoption, aliases, claims, confirm, fleet, fleet_keys, release, report, routes

if TYPE_CHECKING:
    from ..guest.export import Saved, Sealed
    from ..runs.attached import Context

PROGRAM_ROOT = Path(__file__).resolve().parents[3]
CHECK, SAVE, RELEASE, DELETE = "check", "save", "release", "delete"
STOP_STEP, DELETE_STEP = "stop", "delete"
START_STEP, REACH_STEP, SUDO_STEP, PAUSE_STEP, SAVE_STEP = "start", "reach", "sudo", "pause", "sessions"
CLAUDE_STEP, GITHUB_STEP, TAILSCALE_STEP = "claude", "github", "tailscale"
CHECKING = Stage(CHECK, "check", each_machine=False)
DELETING = Stage(DELETE, "delete", steps=(Step(STOP_STEP, "stop"), Step(DELETE_STEP, "delete")))
SAVING = Stage(
    SAVE,
    "save",
    steps=(
        Step(START_STEP, "start"),
        Step(REACH_STEP, "reach"),
        Step(SUDO_STEP, "sudo"),
        Step(PAUSE_STEP, "Remote Control paused"),
        Step(SAVE_STEP, "Claude Code sessions"),
    ),
)
RELEASE_STEPS = (Step(CLAUDE_STEP, "Claude Code"), Step(GITHUB_STEP, "GitHub"), Step(TAILSCALE_STEP, "Tailscale"))
RELEASING = Stage(RELEASE, "release", steps=RELEASE_STEPS)
RELEASING_ALONE = Stage(RELEASE, "release", steps=(*SAVING.steps[:4], *RELEASE_STEPS))
DECLARED = Declared("destroy", (CHECKING, DELETING, Stage(aliases.STAGE, "SSH aliases")))
DECLARED_SAVING = Declared("destroy", (CHECKING, SAVING, DELETING, Stage(aliases.STAGE, "SSH aliases")))
# What the VM's own endpoint says of one that runs.
RUNNING = "running"
# What takes the question, in any case.
YES = ("yes", "true")
TITLE = "CONFIRM DELETION"
# The person's answer, as destroy says it back.
DECLINED = "Nothing was deleted: the deletion was not confirmed."
# The same with no terminal to ask at, and the line that answers it: a template said whole (said's {line}).
UNASKED = "Nothing was deleted: the deletion was not confirmed. With no terminal to ask at, {line} answers it."
# A VM's line where it was deleted: the view says it under the VM's name.
DELETED = "deleted, with its disks."
# NEXT STEPS' matter of every report destroy says (engine/report.py's say): a VM not deleted leaves its line.
MATTER = "destroy"
SUDO = remote.SUDO
PYTHON = bundle.PYTHON
UNITS = "/etc/systemd/system"
SSHD = 180.0
ASKED = 20.0
PAUSE = 2.0
QUICK = runner.Limits(seconds=30.0, silent=None)
RESUMED = 10.0
BEFORE_SAVED = "before its sessions were saved"
BEFORE_RELEASED = "before it was released"
NOT_RELEASED = "Not released - {why} - so {left}"
OFF_RELEASED = "Not released (destroy_release: false), so {left}"
HOST_KEY_FAILED = "Host key verification failed"
SESSIONS = ".sessions"
PAUSE_UNITS = """set -u
for unit in "$2.path" "$2.service"; do
  [ -e "$1/$unit" ] || continue
  case "$(systemctl show "$unit" --property=ActiveState)" in
    ActiveState=active|ActiveState=activating|ActiveState=reloading) ;;
    *) continue ;;
  esac
  systemctl stop "$unit" && printf '%s\\n' "$unit"
done
"""
RESUME_UNITS = 'set -u\nfailed=0\nfor unit in "$@"; do systemctl start "$unit" || failed=1; done\nexit "$failed"\n'
UNSAVED = "Claude Code sessions: not saved, nor its auto memory, if it had any: {why}."
OFF = "Claude Code sessions: not saved (destroy_save_sessions: false)."
KEY_CHANGED = (
    "its SSH host key is not the one filed under {identity} in the product's known-hosts file, or none is, so ssh"
    " refused it: a VM built again under its name has a new key, and anything else at its address is not this VM"
)
KEPT_UNSAVED = (
    "kept, neither released nor deleted - its Claude Code sessions could not be saved ({why}). Run {line} again once"
    " that is fixed, or set {off} to delete it without them.{given}"
)
SAVE_OFF = "destroy_save_sessions: false"
BOTH_OFF = f"destroy_release: false and {SAVE_OFF}"
NOT_REACHED = (
    "your ssh, with any jump its settings give, did not reach {name} at {address} ({why}), and nothing said it was not"
    " there"
)
NOT_LET_IN = "an SSH server answered for {name} at {address}, but this run could not use it ({why})"
FLEET_KEY_REFUSED = (
    "{name} at {address} answered and let in no fleet key as {account}, the account this controller logs in as there"
    " (its record's automation account, else vm_user), so the fleet key is not on that account"
)
SHARED = (
    "another VM reports its address, {address}, too, so neither is reached: nothing here can tell which is telling the"
    " truth"
)
NOT_ASKED = "its address could not be asked for ({why})"
NO_ADDRESS = "its guest agent answered, so it is up, but gave no address to reach it at"
NO_CARD = "its configuration gives no network card to read it on"
# test: tests/unit/test_aw_destroy_save.py::test_a_vm_goes_unsaved_only_where_its_sshd_was_tried_and_nothing_answered
_NOTHING = re.compile(
    r"port [0-9]+(?:: Connection refused|: No route to host|: Host is down|(?:: \w+)? timed out)"
    r"|timed out during banner exchange|no answer within "
)
_NOT_THERE = "open failed: connect failed: "
_JUMP_ENDED = "kex_exchange_identification"
KEPT_UNRELEASED = (
    "kept, neither released nor deleted - it could not be released ({why}). Run {line} again once that is fixed, or"
    " set destroy_release: false to delete it unreleased.{given}"
)
NOT_DELETED = "not deleted - {why}, so it is still there: run {line} again once that is fixed.{given}"
STOOD = "not deleted - {why}."
SET_AGAIN = " Give that line its --set values again: {settings}."
KEPT_ROAD = (
    "kept, neither released nor deleted - {why}. {status} says what the host reports for it; run {line} again once it"
    " answers, or set destroy_release: false and destroy_save_sessions: false, which delete it as it is, neither"
    " released nor saved.{given}"
)
STOPPED_AGAIN = (
    "Stopped {name} again, as this run found it: started for the save or the release, the run then failed before it"
    " deleted it."
)
NOT_STOPPED_AGAIN = (
    "Could not stop {name} again, which this run started for the save or the release ({why}): stop it in the Proxmox"
    " web interface."
)
NOT_RESUMED = (
    "Could not start Remote Control again on {name}, paused by this run for the save or the release ({why}): run"
    " {line} to start it."
)
PAUSE_CUT = "its pause outlasted the run's stop by {seconds:g} s, so what it stopped is not known"
ENDED = "the run was ended before it"
STOP_UNKNOWN = "its stop's end could not be read, so whether it still runs is not known"
START_UNKNOWN = "its start may have been sent and its answer was not read, so it may run once that start ends"
UNAPPROVED = "{vm} is not among the VMs whose deletion was approved: nothing was deleted"
MOVED = (
    "{vm} is not the VM whose deletion was approved, {name} of VMID {vmid} and identity {identity}: it was renamed or"
    " made again since it was asked, so nothing was deleted. Ask for its deletion again"
)


class Failed(Exception):
    """One VM was not deleted: why, in words that follow "not deleted - "."""

    def __init__(self, sentence: str) -> None:
        super().__init__(sentence)
        self.sentence = sentence


class Stood(Failed):
    """One VM stood back from another computer's line at the read its deletion is held to: the refusal, which names
    over, the one VM's own line with --take-over, and is said alone."""

    def __init__(self, sentence: str, over: Line) -> None:
        super().__init__(sentence)
        self.over = over


class Kept(Exception):
    """One VM kept by its save or its reach, neither released nor deleted: why, and whether the road through the host
    is what failed (road), not the save, or it was never reached (unreached), which its release needs too."""

    def __init__(self, sentence: str, road: bool = False, unreached: bool = False) -> None:
        super().__init__(sentence)
        self.sentence, self.road, self.unreached = sentence, road, unreached


class _Step(Protocol):
    """A step of one VM's deletion, its event emitted: `_one`'s `step`."""

    def __call__(self, which: str, outcome: str | None = None, why: str = "", stage: str = DELETE) -> None: ...


@dataclasses.dataclass
class Paused:
    """Remote Control's units this run's pause stopped on a VM, in that order, and why what is left of them is not
    known, where it is not: started again, or said, on an end that keeps the VM running (§16.4)."""

    units: list[str] = dataclasses.field(default_factory=list)
    unknown: str = ""

    def forget(self) -> None:
        self.units.clear()
        self.unknown = ""


@dataclasses.dataclass
class Started:
    """A VM this run started for its save or its release, its start's task, and whether that start was, or may have
    been, sent and its end not read (unread): followed to its end then before the VM is read again (§16.4)."""

    owned: fleet.Owned
    task: Any = None
    unread: bool = False


@dataclasses.dataclass(frozen=True)
class How:
    """What a run's deletion was asked: --confirm's names, what the question takes, destroy_allow_unrecorded, the host
    the question names ("" with one), the save: whether, into which folder or sealing (a controller's) and how much at
    most; whether each VM is released; machine_claims' rule, --take-over, its line and --set's settings, which it leaves
    out (claims.stand_back, claims.given), and all of them (named), which a VM's own line run again leaves out; and at a
    controller's job the identity and VMID approved under each VM's name (held; None at a computer)."""

    confirmed: str = ""
    takes: str = "yes"
    unrecorded: bool = False
    host: str = ""
    save: bool = False
    sessions: Path | None = None
    most: int = 0
    release: bool = False
    rule: str = claims.INFORM
    take_over: bool = False
    over: Line | None = None
    given: tuple[str, ...] = ()
    named: tuple[str, ...] = ()
    held: Mapping[str, tuple[str, int]] | None = None
    sealed: Any = None


def declared(how: How) -> Declared:
    """The run's stages, as the live view draws them: only those it runs."""
    if how.save:
        middle = (SAVING, RELEASING) if how.release else (SAVING,)
    else:
        middle = (RELEASING_ALONE,) if how.release else ()
    return Declared("destroy", (CHECKING, *middle, DELETING, Stage(aliases.STAGE, "SSH aliases")))


def _refused(sentence: str) -> int:
    print(sentence, file=sys.stderr)
    return EXITS["refused"]


def _error(error: BaseException) -> str:
    return f"error: {one_line(getattr(error, 'sentence', None) or str(error), None).removeprefix('error: ')}"


def question(names: Sequence[str], host: str = "", takes: str = "yes") -> str:
    """The deletion's question: the block that names the VMs (each made one line of plain text), their disks
    and, where given, the host, then what to type."""
    listed = ", ".join(one_line(name, None) for name in names)
    on = f" on {one_line(host, None)}" if host else ""
    disks = "its disks" if len(names) == 1 else "their disks"
    typed = "yes" if takes == "yes" else "its name" if len(names) == 1 else "their names"
    return banner(f"This deletes {listed}{on} and {disks}.", TITLE) + f"Type {typed} to continue:"


def answered(answer: str, names: Sequence[str], takes: str = "yes") -> str | None:
    """None where answer confirms the deletion of names - yes (or true), in any case, or under takes "names" the
    names themselves, as confirm.names holds them; else what is said after DECLINED ("" for nothing more)."""
    typed = answer.strip()
    if takes == "names":
        if not typed:
            return ""
        differs = confirm.names(typed, names)
        return f" The names typed are not the VMs': {differs}." if differs else None
    return None if typed.lower() in YES else ""


def sessions_root(program_root: str | os.PathLike[str], environ: Mapping[str, str]) -> Path:
    """Where destroy_sessions_dir's default puts a VM's saved sessions: a checkout's own .sessions/, git-ignored, or,
    for the installed program, the data folder's sessions/. Creates nothing."""
    if paths.kind(program_root, environ) == "checkout":
        return Path(os.path.abspath(program_root)) / SESSIONS
    try:
        return paths.installed(environ, program_root)[2] / "sessions"
    except paths.Refused as refused:
        raise ValueError(f"destroy_sessions_dir is empty, and {refused}") from None


def _saving(
    settings: Mapping[str, overrides.Value], environ: Mapping[str, str], sealed: bool = False
) -> tuple[Path | None, int]:
    """The save's folder and its most in bytes, from destroy_sessions_dir (absolute, its ~ made the home, by the
    settings' type) and destroy_sessions_max_size, no folder where the save is sealed: ValueError, with the sentence
    that refuses the run, for no size, or a sealed save's past export.MOST_BYTES, the most a computer collects."""
    size = settings["destroy_sessions_max_size"].value
    most = sessions.claude_sessions_cap(size)
    if most < 1:
        raise ValueError(
            f"destroy_sessions_max_size is the most one VM's saved sessions may hold, a size such as 4G or 500M, not"
            f" {one_line(str(size), 60)!r}: nothing was deleted"
        )
    from ..guest import export

    if sealed and most > export.MOST_BYTES:
        raise ValueError(
            f"destroy_sessions_max_size at a controller is {export.MOST_BYTES >> 30}G at most, the most a computer"
            f" collects of a sealed save, not {one_line(str(size), 60)!r}: nothing was deleted"
        )
    return (None if sealed else sessions_dir(settings, environ, ": nothing was deleted")), most


def sessions_dir(settings: Mapping[str, overrides.Value], environ: Mapping[str, str], then: str = "") -> Path:
    """destroy_sessions_dir's folder on this computer: absolute (its ~ made the home, by the settings' type), else its
    default (sessions_root); ValueError, its sentence ending in then, for a relative one."""
    folder = str(settings["destroy_sessions_dir"].value or "")
    if folder and not os.path.isabs(folder):
        raise ValueError(
            f"destroy_sessions_dir is a folder on this computer and must be an absolute path (or start with ~), not"
            f" {one_line(folder, 200)!r}{then}"
        )
    return Path(folder) if folder else sessions_root(PROGRAM_ROOT, environ)


def chosen_of(values: Mapping[str, object], settings: Mapping[str, overrides.Value]) -> tuple[str, ...]:
    """The VMs a destroy of values deletes: the names given, else vm_default_name's."""
    return _named(values) or (str(settings["vm_default_name"].value),)


def _named(values: Mapping[str, object]) -> tuple[str, ...]:
    asked_names = values.get("names") or ()
    assert isinstance(asked_names, (list, tuple))
    return tuple(str(name) for name in asked_names)


def confirm_refusal(values: Mapping[str, object]) -> str | None:
    """The sentence that refuses a destroy whose --confirm names other VMs than those given; None where it names the
    same, or is not given."""
    confirmed, names = str(values.get("confirm") or ""), _named(values)
    if not confirmed:
        return None
    differs = confirm.names(confirmed, names) if names else "no VM is given beside it"
    if not differs:
        return None
    given = ",".join(names)
    return f"error: --confirm names {confirmed}, but the VMs given are {given} ({differs}): nothing was deleted"


def listed_of(values: Mapping[str, object], home: paths.Home) -> str | None:
    """The sentence that refuses a destroy naming a machine machines.yml lists (fleet.listed_refusal), at a computer
    and at a controller's job alike; None for none. Refused as fleet.listed is."""
    return fleet.listed_refusal("destroy", values, fleet.listed(home, _named(values)))


def how_of(
    values: Mapping[str, object],
    settings: Mapping[str, overrides.Value],
    words: Sequence[str],
    host_name: str,
    many: bool,
    environ: Mapping[str, str],
    sealing: Any = None,
) -> How:
    """What a destroy of values asks with the run's --set words, the host's settings resolved, at a computer and at a
    controller's job alike, a save sealed where sealing is given; ValueError, the sentence that refuses the run, for the
    save's folder or size."""
    save = settings["destroy_save_sessions"].value is not False
    folder, most = _saving(settings, environ, sealing is not None) if save else (None, 0)
    given = claims.given({"set": list(words)})
    return How(
        confirmed=str(values.get("confirm") or ""),
        takes=str(settings["destroy_confirm"].value),
        unrecorded=settings["destroy_allow_unrecorded"].value is True,
        host=host_name if many else "",
        save=save,
        sessions=folder,
        most=most,
        sealed=sealing if save else None,
        release=settings["destroy_release"].value is not False,
        rule=str(settings["machine_claims"].value),
        take_over=values.get("take_over") is True,
        over=claims.again("destroy", values, host_name if many else "", names=list(chosen_of(values, settings))),
        given=given,
        named=claims.given({"set": list(words)}, over=False),
    )


def title_of(values: Mapping[str, object], host_name: str, many: bool) -> str:
    """The run's title, its line as a person would type it: the host named where several are and --host is not."""
    return line("destroy", values, refused=True, host_flag=None if values.get("host") else host_name if many else "")


def destroy(run: Any, **values: object) -> int:
    """destroy's handler (words.py's row): refused before the run as the module says, then the deletion as its run,
    under each VM's lock. The exit status."""
    environ = dict(os.environ)
    names = _named(values)
    words = tuple(str(word) for word in getattr(run, "set", ()) or ())
    confirmed = str(values.get("confirm") or "")
    try:
        home = paths.home(PROGRAM_ROOT, environ)
        layout = hosts.Layout(home, environ)
        machines = listed_of(values, home)
        if machines is not None:
            return _refused(machines)
        reached = hosts.reach(layout, model.Request(host=str(values.get("host") or ""), names=names))
        many = layout.many()
        for note in reached.notes:
            print(f"warning: {note.text}" if note.level == "warning" else note.text, file=sys.stderr)
        given = overrides.run_values(words, secrets=(), environ=environ)
        settings = overrides.resolve(home, reached.host.name, given, environ=environ)
    except (hosts.Refused, overrides.Refused, paths.Refused, fleet.Refused, ValueError) as error:
        return _refused(_error(error))

    host_name = reached.host.name
    chosen = chosen_of(values, settings)
    try:
        machine = fleet.chosen_refusal("destroy", values, home, chosen)
    except fleet.Refused as error:
        return _refused(_error(error))
    if machine is not None:
        return _refused(machine)
    host_flag = None if values.get("host") else host_name if many else ""
    differs = confirm_refusal(values)
    if differs is not None:
        return _refused(differs)
    try:
        how = how_of(values, settings, words, host_name, many, environ)
    except ValueError as error:
        return _refused(f"error: {error}")

    from .. import runs
    from ..runs import ask, detached, locks, textlog

    if not confirmed and ask.terminal() is None:
        asked = question(chosen, how.host, how.takes).splitlines()[-1].rstrip(":")
        print(ask.NOT_ASKED.format(question=asked, answer="no"), file=sys.stderr)
        way = Line("destroy", {"names": list(chosen), "confirm": ",".join(chosen)}, host_flag=host_flag)
        print(said(UNASKED, {"line": way}), file=sys.stderr)
        return EXITS["refused"]

    away = getattr(run, "detached_run", False) is True
    starter = {"kind": "detach" if away else "terminal"}
    verbosity = getattr(run, "verbosity", 0)
    title = title_of(values, host_name, many)

    async def body(ctx: Context) -> int:
        import asyncio

        from ..runs import live

        view = live.Live(
            ctx.job,
            declared(how),
            verbosity=verbosity if isinstance(verbosity, int) else 0,
            cancelled=ctx.cancelled,
            title=title,
            host=host_name if many else "",
        )
        try:
            host = await asyncio.to_thread(fleet.open_for_run, home, reached, words, environ, aside=view.aside)
        except (fleet.Refused, overrides.Refused, sealed.Refused, paths.Refused) as error:
            return _refused(_error(error))
        with host:
            try:
                return await delete(ctx, host, chosen, how)
            except fleet.Refused as error:
                return _refused(_error(error))

    draft = runs.Draft(
        paths.jobs_dir(home),
        "destroy",
        title,
        host_name,
        [],
        starter,
        True,
        values=values,
        lock_machines=[(host_name, name) for name in chosen],
        lock_policy=locks.policy_of(str(settings["run_lock"].value)),
        logs=textlog.logs(home, run),
        detached_limit=detached.limit_of(settings["run_detached_limit"].value),
        ready=fleet.key_ready(home, settings, environ),
    )
    return runs.run(draft, body)


# ---------------------------------------------------------------- the run ----


def _its(how: How, name: str, host_flag: str, take_over: bool) -> Line:
    """name's own line, as the run was asked: --confirm where it was given, and --take-over where take_over."""
    values: dict[str, object] = {"names": [name]}
    if how.confirmed:
        values["confirm"] = name
    if take_over:
        values["take_over"] = True
    return Line("destroy", values, host_flag=host_flag)


async def _call[**P, T](function: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    import asyncio

    return await asyncio.to_thread(function, *args, **kwargs)


def _read(host: fleet.Host, names: Sequence[str], how: How, addresses: bool | None = None) -> fleet.Requested:
    """The VMs as a deletion reads them: a changing read of the whole pool, the guest agents asked only for a save or a
    release (addresses, where not given)."""
    asked = (how.save or how.release) if addresses is None else addresses
    found = fleet.requested(host, tuple(names), change=True, unrecorded=how.unrecorded, whole=True, addresses=asked)
    targets = adoption.kept(None, found.targets)
    return dataclasses.replace(found, targets=targets)


async def delete(ctx: Context, host: fleet.Host, names: Sequence[str], how: How) -> int:
    """The deletion of names on host, as the module says (steps 1 to 3): the exit status. fleet.Refused, said by the
    handler, for a refusal before anything was deleted: before the question, or once it was answered."""
    from ..runs import ask

    ctx.emit("stage", None, CHECK)
    found = await _call(_read, host, names, how)
    moved = None if how.held is None else held_refusal(found.targets, how.held)
    if moved is not None:
        raise fleet.Refused(moved)
    for said_line in found.said:
        report.say(ctx, None, MATTER, said_line, "")
    targets = found.targets
    mine = await _call(claims.this, ctx.job)
    met: set[str] = set()
    _stood_back(ctx, targets, how, mine, met)
    for target in targets:
        if target.record is None:
            report.say(
                ctx,
                None,
                MATTER,
                f"{target.said} has no record of this fleet's: it is deleted only because destroy_allow_unrecorded"
                " is on.",
                "",
            )
    if how.confirmed:
        ctx.emit("step", None, f"confirmed by --confirm: {', '.join(names)}")
    else:
        shown = [target.name for target in targets]
        answer = await ask.ask(ctx, question(shown, how.host, how.takes), "")
        why = answered(str(answer), names, how.takes)
        if why is not None:
            # The person's answer, said back and never as a failure: the check done, nothing deleted, and
            # the run declined, exit 1.
            ctx.emit("stage", None, CHECK, outcome="done")
            report.say(ctx, None, MATTER, DECLINED + why, "")
            ctx.decline(DECLINED + why)
            return EXITS["refused"]
        _stood_back(ctx, (await _call(_read, host, names, how)).targets, how, mine, met)
    ctx.emit("stage", None, CHECK, outcome="done")
    import asyncio

    reach: routes.Route | str | None = None
    if (how.save or how.release) and targets:
        if host.password is not None:
            ctx.job.redact(host.password)
        try:
            reach = await routes.settle(ctx, host)
            await reach.ready()
        except routes.Refused as refused:
            reach = one_line(refused.sentence, None)
    async with asyncio.TaskGroup() as group:
        tasks = [group.create_task(_one(ctx, host, target, how, reach, found.names, (mine, met))) for target in targets]
    ends = [task.result() for task in tasks]
    if ctx.cancelled.is_set():
        return EXITS["cancelled"]
    return EXITS["done"] if all(end == "deleted" for end in ends) else EXITS["failed"]


def held_refusal(targets: Sequence[fleet.Target], held: Mapping[str, tuple[str, int]]) -> str | None:
    """The sentence that refuses a deletion where a VM read is not the one held under its name (its identity and VMID,
    names taken as a run takes them, - and _ and case alike); None where each is."""
    kept = {named_vm(name): each for name, each in held.items()}
    for target in targets:
        approved = kept.get(named_vm(target.name))
        if approved is None:
            return UNAPPROVED.format(vm=target.said)
        if approved != (target.identity, target.vmid):
            identity, vmid = approved
            return MOVED.format(vm=target.said, name=target.name, vmid=vmid, identity=identity)
    return None


def _stood_back(
    ctx: Context, targets: Sequence[fleet.Target], how: How, mine: claims.Claim, met: set[str], one: Line | None = None
) -> None:
    """Another computer's line on each of targets met by machine_claims' rule (claims.stand_back): said once, or
    refused with the line that takes over and the settings it leaves out: the run's (fleet.Refused), or where one, the
    line of one VM alone, is given, that one's (Stood), its siblings deleted or not."""
    over = one or how.over
    over = over or Line("destroy", {"names": [target.name for target in targets], "take_over": True}, host_flag="")
    for target in targets:
        try:
            sentence = claims.stand_back(target.name, target.record, mine, how.rule, how.take_over, over)
        except claims.Claimed as claimed:
            said_ = claims.said(target.name, claimed.met, how.rule, False, over, writes=False, settings=how.given)
            if one is None:
                raise fleet.Refused(said_) from None
            raise Stood(said_.removeprefix(f"{target.name}: "), one) from None
        if sentence and sentence not in met:
            met.add(sentence)
            report.say(ctx, None, MATTER, sentence, "")


def _warned(ctx: Context, key: str, status: object) -> None:
    warnings = getattr(status, "warnings", 0)
    if warnings:
        lines = " | ".join(getattr(status, "lines", ()) or ())
        kind = getattr(getattr(status, "task", None), "kind", "") or "its"
        ended = f"Proxmox's {kind} task ended with {warnings} warning(s)"
        report.say(ctx, key, MATTER, ended + (f": {lines}" if lines else ""), "")


async def _stop(ctx: Context, host: fleet.Host, owned: fleet.Owned, key: str, paused: Paused) -> None:
    """owned stopped, as pulling its power would, its task followed with the run's stopping event: sent once more where
    Proxmox's file lock of its configuration refused it, as a stop sent seconds after a start may meet (X6). A stop
    whose end is not known marks paused so (_unsure)."""
    client = host.client
    for attempt in (1, 2):
        task = None
        try:
            task = await _call(client.stop, owned)
            _warned(ctx, key, await _call(client.follow, task, None, ctx.stopping))
            return
        except Locked as locked:
            if locked.lock != FILE or attempt == 2:
                raise
        except (ProxmoxError, TransportError) as error:
            _unsure(paused, error, task)
            raise


def _unsure(paused: Paused, error: Exception, task: object) -> None:
    """paused marked not known where a stop's end is not (TaskTimedOut, a poll's error, a POST answered by none):
    never resumed then, but said (§16.4)."""
    unknown = task is not None or isinstance(error, Unknown)
    if paused.units and unknown and not isinstance(error, (*TASK_ENDED, Stopped)):
        paused.unknown = STOP_UNKNOWN


def _again(host: fleet.Host, target: fleet.Target, how: How, after: str = "its stop", addresses: bool = False):
    """target read again now (after its stop or its start, which may apply pending changes to its configuration):
    through fleet.requested, never one configuration's read, and held to the VM confirmed - its identity and VMID. The
    Target, its Owned made from that read; its address asked where addresses."""
    try:
        [now] = _read(host, (target.name,), how, addresses).targets
    except fleet.Refused as refused:
        raise Failed(f"read again after {after}, {one_line(refused.sentence, None).rstrip('.')}") from None
    if (now.identity, now.vmid, now.node) != (target.identity, target.vmid, target.node) or now.owned is None:
        raise Failed(f"read again after {after}, the VM named {target.name} is no longer {target.said}, confirmed")
    return now


def gone(host: fleet.Host, owned: fleet.Owned) -> bool:
    """Whether owned is gone, from the cluster's listing: no VM of the listing's at its VMID, or one whose SMBIOS UUID
    is not its own (the VMID taken again); never decided from a refusal's words. One listed there whose configuration
    cannot be read is not known to be gone."""
    listed = [entry for entry in host.client.resources("vm") if entry.vmid == owned.vmid and entry.type == fleet.QEMU]
    if not listed:
        return True
    try:
        config = host.client.config(listed[0].node, owned.vmid, host.nic)
    except (ProxmoxError, TransportError):
        return False
    return config.identity != owned.uuid


async def _one(
    ctx: Context,
    host: fleet.Host,
    target: fleet.Target,
    how: How,
    reach: routes.Route | str | None = None,
    others: Sequence[str] = (),
    seen: tuple[claims.Claim, set[str]] | None = None,
) -> str:
    """One VM's deletion, said in one line: deleted, failed, kept by its save, or cancelled where the run stopped before
    its deletion was sent. With how.save its sessions are saved first and with how.release it is released then, through
    reach (routes.Route, or why none); others, the pool's names, which its Tailscale device may be another VM's by;
    seen, the run's Claim and the sentences said, which the read the deletion is held to is checked by (_stood_back)."""
    import asyncio

    key, name, client = target.identity, target.name, host.client
    again = _its(how, name, host.host_flag, how.take_over)
    started: list[Started] = []
    paused = Paused()
    reached: runner.Target | str | None = None
    password = remote.Password(lambda: host.password)

    def step(which: str, outcome: str | None = None, why: str = "", stage: str = DELETE) -> None:
        extra: dict[str, object] = {"stage": stage}
        if outcome is not None:
            extra["outcome"] = outcome
        if why:
            extra["why"] = why
        ctx.emit("step", key, which, **extra)

    first = SAVE if how.save else RELEASE if how.release else DELETE
    at, left_line = first, ""
    ctx.emit("stage", key, at, name=name)
    try:
        owned = target.owned
        if owned is None:
            raise Failed("it was read for reading alone")
        current = await _call(client.current, target.node, target.vmid)
        running = current.status == RUNNING
        if how.save or how.release:
            before = BEFORE_SAVED if how.save else BEFORE_RELEASED
            if isinstance(reach, str):
                raise Kept(reach, road=True)
            if not running:
                if ctx.cancelled.is_set():
                    raise Failed(f"the run was stopped {before}")
                step(START_STEP, stage=first)
                started.append(Started(owned))
                target = await _started(ctx, host, target, how, started[-1])
                step(START_STEP, "done", stage=first)
            else:
                step(START_STEP, "skipped", stage=first)
            account, person = through(host, target)
            reached, sudo = await _ready(
                ctx, host, target, reach, bool(started), step, first, before, password, account=account
            )
            if how.save:
                line_said = await _save(ctx, host, target, how, reached, sudo, step, paused, password, person=person)
                report.say(ctx, key, MATTER, line_said, "")
                ctx.emit("stage", key, SAVE, outcome="done")
            if how.release:
                if how.save:
                    at = RELEASE
                    ctx.emit("stage", key, RELEASE, name=name)
                left_line = await _release(
                    ctx, host, target, reached, sudo, paused, not how.save, others, step, password, person=person
                )
                ctx.emit("stage", key, RELEASE, outcome="done")
            owned, running, at = target.owned or owned, True, DELETE
            ctx.emit("stage", key, DELETE, name=name)
        if running:
            step(STOP_STEP)
            try:
                await _stop(ctx, host, owned, key, paused)
            except (Stopped, asyncio.CancelledError):
                paused.forget()
                raise
            started.clear()
            paused.forget()
            step(STOP_STEP, "done")
            now = await _call(_again, host, target, how)
            if seen is not None:
                _stood_back(ctx, (now,), how, *seen, one=_its(how, name, host.host_flag, True))
            owned = now.owned or owned
        else:
            step(STOP_STEP, "skipped")
        if ctx.cancelled.is_set():
            raise Failed("the run was stopped before its deletion was sent")
        step(DELETE_STEP)
        # Sent, a deletion cannot be undone: a stop waits for its task's end and its look at the listing.
        async with ctx.shield(f"the deletion of {name}"):
            lost = ""
            try:
                task = await _call(client.delete, owned)
            except Unknown as error:
                # Sent, and no answer came: it may have been carried out, and is never sent again.
                task, lost = None, one_line(fleet.sentence(error), None)
            if task is not None:
                try:
                    _warned(ctx, key, await _call(client.follow, task, None, None))
                except TASK_ENDED:
                    raise
                except (ProxmoxError, TransportError) as error:
                    # A task whose end is not known (its deadline, a poll that failed): the listing says.
                    lost = one_line(fleet.sentence(error), None)
            if not await _call(gone, host, owned):
                raise Failed(
                    f"its deletion's end could not be read ({lost.rstrip('.')})"
                    if lost
                    else "Proxmox's deletion task ended, but the cluster still lists it"
                )
            # Gone, so its alias would point at nothing, or at whatever takes its address next.
            forgotten = await aliases.forget(ctx, host, target, MATTER)
            unheld = await _call(fleet_keys.unheld, host, key)
        step(DELETE_STEP, "done")
    except asyncio.CancelledError:
        await _as_found_at_once(ctx, host, target, reached, paused, started, password)
        raise
    except Kept as kept:
        await _as_found(ctx, host, target, reached, paused, started, password)
        return _kept(ctx, host, key, name, kept, at, again, how)
    except Stood as stood:
        await _as_found(ctx, host, target, reached, paused, started, password)
        return _not_deleted(ctx, key, stood.sentence, stood.over, at, told=True)
    except Failed as failed:
        await _as_found(ctx, host, target, reached, paused, started, password)
        return _not_deleted(ctx, key, failed.sentence, again, at, how.named)
    except (ProxmoxError, TransportError, fleet.Refused) as error:
        await _as_found(ctx, host, target, reached, paused, started, password)
        what = {SAVE: "its save", RELEASE: "its release"}.get(at, "its deletion")
        why = f"{what} failed ({one_line(fleet.sentence(error), None).rstrip('.')})"
        return _not_deleted(ctx, key, why, again, at, how.named)
    ctx.emit("stage", key, DELETE, outcome="done")
    ctx.emit("stage", key, aliases.STAGE)
    ctx.emit("stage", key, aliases.STAGE, outcome=forgotten)
    if unheld:
        report.say(ctx, key, MATTER, unheld, "")
    if not how.release:
        left_line = OFF_RELEASED.format(left=release.left(release.api_of(host), release.hostname_of(host, name)))
        report.say(ctx, key, MATTER, left_line, "")
    report.say(ctx, key, MATTER, DELETED, left_line)
    ctx.emit("end", key, "deleted", outcome="succeeded")
    return "deleted"


async def _started(ctx: Context, host: fleet.Host, target: fleet.Target, how: How, start: Started) -> fleet.Target:
    """A stopped target started for its save, its task followed, its address waited for, and read again: the Target
    from that read, held to the VM confirmed and owned again (_again). A start whose end was not read is marked so in
    start, its task kept."""
    import asyncio

    from ..pve import agent

    client, owned = host.client, target.owned
    assert owned is not None
    try:
        start.task = await _call(client.start, owned, ctx.stopping)
        await _call(client.follow, start.task, None, ctx.stopping)
    except (ProxmoxError, TransportError, asyncio.CancelledError) as error:
        sent = start.task is not None or isinstance(error, (Unknown, asyncio.CancelledError))
        start.unread = sent and not isinstance(error, TASK_ENDED)
        raise
    if target.mac:
        try:
            await agent.wait_for_address(client, target.node, target.vmid, target.mac, agent.DEADLINE, ctx.cancelled)
        except agent.NoAddress:
            pass
        except asyncio.CancelledError:
            if not ctx.cancelled.is_set():
                raise
            raise Failed(f"the run was stopped {BEFORE_SAVED if how.save else BEFORE_RELEASED}") from None
    return await _call(_again, host, target, how, "its start", True)


async def _raced[T](ctx: Context, work: Awaitable[T], what: str) -> T:
    """work's result, or Failed once the run is stopping (what: when, after "the run was stopped "): work is then
    cancelled and waited for until it has ended, so the runner has ended its ssh, nothing of it left running."""
    import asyncio

    task = asyncio.ensure_future(work)
    stopping = asyncio.ensure_future(ctx.cancelled.wait())
    try:
        await asyncio.wait({task, stopping}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        stopping.cancel()
        if not task.done():
            task.cancel()
            await asyncio.wait({task})
    if task.cancelled():
        raise Failed(f"the run was stopped {what}")
    return task.result()


async def _as_found(
    ctx: Context,
    host: fleet.Host,
    target: fleet.Target,
    reached: runner.Target | str | None,
    paused: Paused,
    started: list[Started],
    password: remote.Password,
) -> None:
    """A VM kept left as this run found it (§16.4): stopped again where this run started it (_stopped_again), then
    Remote Control started again where paused (_resumed), or said where whether it runs is not known."""
    if await _stopped_again(ctx, host, target, paused, started):
        paused.forget()
    await _resumed(ctx, host, target, reached, paused, password)


async def _as_found_at_once(
    ctx: Context,
    host: fleet.Host,
    target: fleet.Target,
    reached: runner.Target | str | None,
    paused: Paused,
    started: list[Started],
    password: remote.Password,
) -> None:
    """_as_found where the run ends its body at once (its grace over, or a signal), within the SETTLE seconds it
    waits for the body: each sent, its end not always waited for."""
    import asyncio
    import contextlib

    from ..runs import attached

    with contextlib.suppress(TimeoutError, asyncio.CancelledError):
        await asyncio.wait_for(_as_found(ctx, host, target, reached, paused, started, password), attached.SETTLE - 1)


async def _resumed(
    ctx: Context,
    host: fleet.Host,
    target: fleet.Target,
    reached: runner.Target | str | None,
    paused: Paused,
    password: remote.Password,
) -> None:
    """The units paused started again, in reverse, and forgotten; held to RESUMED seconds once the run is stopping. A
    resume that fails fails nothing, and is said with the configure that starts Remote Control; so is paused.unknown."""
    import asyncio

    from ..guest.layer2 import step as layer
    from ..guest.layer2 import tailscale as ts_step

    unknown, units = paused.unknown, list(paused.units)
    paused.forget()
    if unknown:
        _not_resumed(ctx, host, target, unknown)
        return
    if not units or not isinstance(reached, runner.Target):
        return
    resume = ["/bin/sh", "-c", RESUME_UNITS, "resume", *reversed(units)]
    try:
        ran = await asyncio.wait_for(
            _as_root(ctx, reached, resume, dict(host.environ), password), RESUMED if ctx.cancelled.is_set() else None
        )
    except TimeoutError:
        _not_resumed(ctx, host, target, f"it took longer than {RESUMED:g} s")
        return
    except asyncio.CancelledError:
        _not_resumed(ctx, host, target, ENDED)
        raise
    if isinstance(ran, remote.NotRun):
        _not_resumed(ctx, host, target, layer.not_run(ran, reached.account, password).rstrip("."))
    elif not (isinstance(ran, runner.Done) and ran.status == 0):
        _not_resumed(ctx, host, target, ts_step.failure(ran).rstrip("."))


def _not_resumed(ctx: Context, host: fleet.Host, target: fleet.Target, why: str) -> None:
    configure = Line("deploy", {"names": [target.name], "only": "configure"}, host_flag=host.host_flag)
    text = said(NOT_RESUMED, {"name": target.name, "why": why, "line": configure})
    left = line(configure.verb, configure.values, refused=False, host_flag=configure.host_flag)
    report.say(ctx, target.identity, MATTER, text, "", also={"remote_control": left})


async def _stopped_again(
    ctx: Context, host: fleet.Host, target: fleet.Target, paused: Paused, started: list[Started]
) -> bool:
    """A VM this run started for its save and did not stop stopped again, as the run found it, and said: best effort,
    its failure said with the way to stop it by hand. In the run's shield, but once the run is stopping, which the
    shield refuses, without it, within the grace. Whether the VM is now known stopped; a run ended before the stop
    was sent says both it and Remote Control, paused, left (§16.4)."""
    import asyncio
    import contextlib

    if not started:
        return False
    start = started.pop()
    owned, key, name = start.owned, target.identity, target.name
    reason = f"the stop of {name}, which this run started"
    held = contextlib.nullcontext() if ctx.cancelled.is_set() else ctx.shield(reason)
    begun, task, lost = False, None, ""
    try:
        async with held:
            if start.unread:
                lost = await _start_ended(host, start)
            current = await _call(host.client.current, owned.node, owned.vmid)
            if current.status != RUNNING:
                if lost:
                    report.say(ctx, key, MATTER, NOT_STOPPED_AGAIN.format(name=name, why=lost), "")
                return not lost
            begun = True
            task = await _call(host.client.stop, owned)
            await _call(host.client.follow, task, None, None)
    except asyncio.CancelledError:
        if not begun:
            report.say(ctx, key, MATTER, NOT_STOPPED_AGAIN.format(name=name, why=ENDED), "")
            if paused.units or paused.unknown:
                _not_resumed(ctx, host, target, ENDED)
        paused.forget()
        raise
    except (ProxmoxError, TransportError) as error:
        why = one_line(fleet.sentence(error), 300).rstrip(".")
        report.say(ctx, key, MATTER, NOT_STOPPED_AGAIN.format(name=name, why=why), "")
        _unsure(paused, error, task)
        return False
    report.say(ctx, key, MATTER, STOPPED_AGAIN.format(name=name), "")
    return True


async def _start_ended(host: fleet.Host, start: Started) -> str:
    """start's task, whose end the run did not read, followed to it within the run's grace, with no stopping event:
    "", or why its end is still not known, the VM read stopped then perhaps about to run (§16.4)."""
    from ..runs import attached

    if start.task is None:
        return START_UNKNOWN
    try:
        await _call(host.client.follow, start.task, float(attached.STOP_GRACE), None)
    except TASK_ENDED:
        pass
    except (ProxmoxError, TransportError) as error:
        return one_line(fleet.sentence(error), 300).rstrip(".")
    start.unread = False
    return ""


def _kept(ctx: Context, host: fleet.Host, key: str, name: str, kept: Kept, stage: str, again: Line, how: How) -> str:
    """The VM's one line where its save or its road kept it, neither released nor deleted, in stage, and its end:
    failed, or cancelled as _not_deleted says one where the run was stopped; again as _not_deleted's. It names every
    setting that deletes it as it is."""
    if ctx.cancelled.is_set():
        return _not_deleted(ctx, key, kept.sentence.rstrip("."), again, stage, how.named)
    off = BOTH_OFF if kept.unreached and how.release else SAVE_OFF
    fields = {"why": kept.sentence.rstrip("."), "line": again, "off": off, "given": _given_again(how.named)}
    if kept.road:
        status = Line("status", {"names": [name]}, host_flag=host.host_flag)
        text = said(KEPT_ROAD, {**fields, "status": status})
    else:
        unsaved = KEPT_UNRELEASED if stage == RELEASE else KEPT_UNSAVED
        text = said(unsaved, fields)
    ctx.emit("stage", key, stage, outcome="failed", why=text)
    ctx.emit("end", key, text, outcome="failed")
    return "failed"


async def _ready(
    ctx: Context,
    host: fleet.Host,
    target: fleet.Target,
    reach: routes.Route | str | None,
    started: bool,
    step: _Step,
    stage: str,
    before: str,
    password: remote.Password,
    *,
    account: str = "",
) -> tuple[runner.Target | str, str]:
    """target reached for its save or its release (_reached), as account where one is given (through's), and its sudo
    asked in a step of its own: its runner.Target, or why it goes unsaved and unreleased (str); and "" where sudo
    works, else why it does not."""
    step(REACH_STEP, stage=stage)
    reached = await _reached(ctx, host, target, reach, started, before, account)
    if isinstance(reached, str):
        step(REACH_STEP, "skipped", stage=stage)
        step(SUDO_STEP, "skipped", stage=stage)
        return reached, ""
    step(REACH_STEP, "done", stage=stage)
    step(SUDO_STEP, stage=stage)
    sudo = await _raced(ctx, _as_root(ctx, reached, ["true"], dict(host.environ), password), before)
    if isinstance(sudo, runner.Done) and sudo.status == 0:
        step(SUDO_STEP, "done", stage=stage)
        return reached, ""
    if isinstance(sudo, remote.NotRun):
        from ..guest.layer2 import step as layer

        said_by = layer.not_run(sudo, reached.account, password).rstrip(".")
    else:
        said_by = one_line(getattr(sudo, "said", "") or "", 200).rstrip(".") or "no reason given"
    step(SUDO_STEP, "skipped", stage=stage)
    return reached, f"sudo on it failed ({said_by})"


async def _save(
    ctx: Context,
    host: fleet.Host,
    target: fleet.Target,
    how: How,
    reached: runner.Target | str,
    sudo: str,
    step: _Step,
    paused: Paused,
    password: remote.Password,
    *,
    person: str = "",
) -> str:
    """target's sessions saved into how.sessions, as its user (person through the reached account's sudo where one is
    given, through's), Remote Control paused for it where sudo works, the units stopped added to paused: the sessions
    line to say. Kept where the save fails."""
    from ..guest import export

    if isinstance(reached, str):
        step(PAUSE_STEP, "skipped", stage=SAVE)
        step(SAVE_STEP, "skipped", stage=SAVE)
        return UNSAVED.format(why=reached.rstrip("."))
    env = dict(host.environ)
    if sudo:
        step(PAUSE_STEP, "skipped", stage=SAVE)
    else:
        step(PAUSE_STEP, stage=SAVE)
        await _paused(ctx, host, reached, env, paused, password)
        step(PAUSE_STEP, "done", stage=SAVE)
    step(SAVE_STEP, stage=SAVE)
    import time

    values = {each: found.value for each, found in host.values.items()}
    manifest = export.manifest(str(values.get("vm_projects_dir") or ""), str(values.get("editor_files_dir") or ""))
    if how.sealed is not None:
        sealing = export.seal(
            ctx.job, reached, how.sealed, vm=target.name, host=host.name, manifest=manifest, most=how.most, env=env,
            python=PYTHON, person=person, become_exe=SUDO,
        )  # fmt: skip
        made = await _raced(ctx, sealing, BEFORE_SAVED)
        if isinstance(made, export.NotSaved):
            raise Kept(made.why)
        step(SAVE_STEP, "done", stage=SAVE)
        return sealed_line(made) if isinstance(made, export.Sealed) else saved_line(made)
    assert how.sessions is not None
    folder = how.sessions / f"{target.name}-{time.strftime('%Y%m%d-%H%M%S')}"
    saving = export.save(
        ctx.job, reached, folder, vm=target.name, host=host.name, manifest=manifest, most=how.most, env=env,
        python=PYTHON, person=person, become_exe=SUDO,
    )  # fmt: skip
    saved = await _raced(ctx, saving, BEFORE_SAVED)
    if isinstance(saved, export.NotSaved):
        raise Kept(saved.why)
    step(SAVE_STEP, "done", stage=SAVE)
    return saved_line(saved)


async def _release(
    ctx: Context,
    host: fleet.Host,
    target: fleet.Target,
    reached: runner.Target | str,
    sudo: str,
    paused: Paused,
    pause: bool,
    others: Sequence[str],
    step: _Step,
    password: remote.Password,
    *,
    person: str = "",
) -> str:
    """target released from Claude Code, gh and Tailscale (engine/release.py), each step caught and its work made
    when it runs, as person through the reached account's sudo where one is given (through's), Remote Control paused
    first where pause; said with what is left, or unreleased where unreached or sudo failed: its NEXT STEPS line (""
    where nothing is left). Raises Failed alone, where the run was stopped."""
    key, name, api = target.identity, target.name, release.api_of(host)
    hostname = release.hostname_of(host, name)
    if isinstance(reached, str) or sudo:
        for each in (*((PAUSE_STEP,) if pause else ()), CLAUDE_STEP, GITHUB_STEP, TAILSCALE_STEP):
            step(each, "skipped", stage=RELEASE)
        why = (reached if isinstance(reached, str) else sudo).rstrip(".")
        unreleased = NOT_RELEASED.format(why=why, left=release.left(api, hostname))
        report.say(ctx, key, MATTER, unreleased, "")
        return unreleased
    env = dict(host.environ)
    if pause:
        step(PAUSE_STEP, stage=RELEASE)
        await _paused(ctx, host, reached, env, paused, password, BEFORE_RELEASED)
        step(PAUSE_STEP, "done", stage=RELEASE)
    machine = release.Machine(ctx.job, reached, env, name, hostname, password, SUDO, person=person)
    service = release.service_of(host)
    vault = host.secrets.get("github_token")
    elsewhere, unseen = _elsewhere(host)
    every = (*others, *elsewhere, *fleet.listed_names(host.home, ()))
    siblings = release.siblings_of(host, name, [each for each in every if each and each != name])
    steps = (
        (CLAUDE_STEP, release.CLAUDE, lambda: release.claude(machine, paused.units, service, release.method_of(host))),
        (GITHUB_STEP, release.GITHUB, lambda: release.github(machine, vault)),
        (TAILSCALE_STEP, release.TAILSCALE, lambda: release.tailscale(machine, api, siblings, unseen=unseen)),
    )
    done = []
    for each, part, work in steps:
        step(each, stage=RELEASE)
        done.append(await _raced(ctx, release.caught(part, work()), BEFORE_RELEASED))
        step(each, "done", stage=RELEASE)
    sentence, kept = release.said(done)
    report.say(ctx, key, MATTER, sentence, "")
    return sentence if kept else ""


def through(host: fleet.Host, target: fleet.Target) -> tuple[str, str]:
    """The account a controller's job logs in as on target, and the one its save and release act as through that
    account's sudo: the automation account target's record names, and vm_user, as configure reaches it (card L88, with
    F23 and L20d: a take leaves the fleet key on that account alone); ("", "") at a computer, or for a record naming
    none, the run logging in as vm_user."""
    automation = "" if target.record is None else target.record.automation
    if host.home.handed is None or not automation:
        return "", ""
    return automation, target.user


def _elsewhere(host: fleet.Host) -> tuple[list[str], list[str]]:
    """The names of the VMs of the checkout's other hosts (aliases.Rules' others), from the aliases recording them, and
    the hosts unseen: none. In a controller's job (paths.Handed), from the VMs the service handed of each (its reads),
    and each of the others or of Handed.unread whose VMs it handed none of, unseen (card L46r; review 707's H1)."""
    rules = aliases.Rules.of(host, ())
    handed = host.layout.home.handed
    if handed is not None:
        others, read = list(dict.fromkeys((*rules.others, *handed.unread))), dict(handed.vms)
        return [name for each in others for name in read.get(each, ())], [each for each in others if each not in read]
    path = host.layout.alias_file()
    try:
        content = aliases.read(path) if path is not None else None
    except aliases.Refused:
        return [], []
    found = proxmox.ssh_config_elsewhere(proxmox.ssh_config_blocks(content), rules.origin, list(rules.others))
    return [each["name"] for each in found], []


def _as_root(
    ctx: Context, reached: runner.Target, words: list[str], env: dict[str, str], password: remote.Password
) -> Awaitable[runner.Result | remote.NotRun]:
    return remote.run_as_root(ctx.job, reached, words, None, QUICK, env, password=password, become_exe=SUDO)


async def _paused(
    ctx: Context,
    host: fleet.Host,
    reached: runner.Target,
    env: dict[str, str],
    paused: Paused,
    password: remote.Password,
    before: str = BEFORE_SAVED,
) -> None:
    """Remote Control's path unit and service stopped as root, each where it is active, those stopped added to paused,
    in that order; none where the stop could not be run (§16.4: a pause that fails fails nothing). Once the run is
    stopping, the pause is waited for RESUMED seconds more; where what it stopped is not known, paused says why."""
    import asyncio

    service = release.service_of(host)
    pause = ["/bin/sh", "-c", PAUSE_UNITS, "pause", UNITS, service]
    work = asyncio.ensure_future(_as_root(ctx, reached, pause, env, password))
    try:
        ran = await _raced(ctx, asyncio.shield(work), before)
    except Failed as stopped:
        try:
            ran = await asyncio.wait_for(work, RESUMED)
        except TimeoutError:
            paused.unknown = PAUSE_CUT.format(seconds=RESUMED)
            raise stopped from None
        except asyncio.CancelledError:
            paused.unknown = ENDED
            raise
        paused.units.extend(_stopped_units(ran, service))
        raise
    except asyncio.CancelledError:
        work.cancel()
        await asyncio.wait({work})
        if work.cancelled() or work.exception() is not None:
            paused.unknown = ENDED
        else:
            paused.units.extend(_stopped_units(work.result(), service))
        raise
    paused.units.extend(_stopped_units(ran, service))


def _stopped_units(ran: runner.Result | remote.NotRun, service: str) -> list[str]:
    if not isinstance(ran, runner.Done):
        return []
    return [unit for unit in ran.lines if unit in (f"{service}.path", f"{service}.service")]


def sealed_line(made: Sealed) -> str:
    """The sessions line of a save sealed at a controller, in its words."""
    memory = f", with the auto memory of {made.memory} project(s)," if made.memory else ""
    return (
        f"Claude Code sessions: {made.sessions} saved ({made.started} started there, {made.continued} continued"
        f" there){memory} and sealed on the controller as save {made.name}, for the computer that holds its key to"
        " collect."
    )


def saved_line(saved: Saved) -> str:
    """The sessions line of a save that held, in its words."""
    projects = f"the auto memory of {len(saved.memory)} project(s)"
    if not saved.sessions:
        if saved.memory:
            return f"Claude Code sessions: none, but {projects} is saved in {saved.folder}."
        return "Claude Code sessions: none on it to save."
    memory = f", with {projects}," if saved.memory else ""
    newest = f", with Claude Code {saved.newest} or newer" if saved.newest else ""
    left = (
        f"; left out {saved.left_out} entries of the VM that were a link, not a plain file or folder, or not named as"
        " Claude Code names its own"
        if saved.left_out
        else ""
    )
    return (
        f"Claude Code sessions: {len(saved.sessions)} saved ({saved.started} started there, {saved.continued} continued"
        f" there){memory} in {saved.folder} - its sessions.json has the `claude --resume <path>` that continues each"
        f" here{newest}, and what they hold is the VM's writing{left}."
    )


async def _reached(
    ctx: Context,
    host: fleet.Host,
    target: fleet.Target,
    reach: routes.Route | str | None,
    started: bool,
    before: str = BEFORE_SAVED,
    account: str = "",
) -> runner.Target | str:
    """target reached over the route, `true` answered: its runner.Target, else why it goes unsaved (str), which only
    one whose sshd was tried and where nothing answered does, or a silent agent: Kept for any other (§16.4's table).
    One this run started is waited for, up to SSHD, or Failed once the run is stopping, but not past a login that no
    wait changes."""
    import asyncio
    import contextlib
    import time

    if isinstance(reach, str):
        raise Kept(reach, road=True)
    assert reach is not None
    name, address = target.name, target.address
    if not address:
        address = await _address(ctx, host, target, started, before)
        if not address:
            return "it had no address to reach it at"
        target = dataclasses.replace(target, address=address)
    logs_in = dataclasses.replace(target, user=account) if account else target
    try:
        [reached] = await reach.targets([logs_in])
    except routes.Unusable as unusable:
        raise Kept(unusable.sentence, road=True) from None
    except routes.Refused as refused:
        sentence = f"{one_line(refused.sentence, 300).rstrip('.')}, so nothing was dialled"
        raise Kept(sentence, unreached=True) from None
    end, why, spoke = time.monotonic() + (SSHD if started else 0.0), "", False

    async def answers() -> bool:
        nonlocal why, spoke
        why, heard = await _raced(ctx, _answer(ctx, host, reach, reached), before)
        spoke = spoke or heard
        return not why

    def unsaved(*given: Any) -> str:
        return f"{name} at {address} did not answer ({_short(why)}). {reach.gone(*given)}".rstrip()

    while True:
        if ctx.cancelled.is_set():
            raise Failed(f"the run was stopped {before}")
        if await answers():
            return reached
        if HOST_KEY_FAILED in why or runner.ended_at_once(name, address, why) or time.monotonic() >= end:
            break
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(ctx.cancelled.wait(), PAUSE)
    if account and runner.key_refused(why):
        raise Kept(FLEET_KEY_REFUSED.format(name=name, address=address, account=logs_in.user), unreached=True)
    if not spoke and reached.hop is None:
        jumped = await _raced(ctx, reach.jumped(reached), before)
        if jumped and reached.shared:
            alone = await _raced(ctx, reach.take(reached, alone=True), before)
            why, spoke = alone.said, alone.ok or alone.spoke
            if alone.ok and await answers():
                return reached
        if not spoke:
            if (_NOT_THERE in why and why.count(_JUMP_ENDED) == 1) if jumped else _NOTHING.search(why):
                return unsaved(False)
            raise Kept(NOT_REACHED.format(name=name, address=address, why=_short(why)), unreached=True)
    elif not spoke:
        verdict = await reach.verdict(reached)
        held: Mapping[str, object] | None = None
        again: Mapping[str, object] | None = None
        if verdict.get("why") in ("refused", "silent"):
            return unsaved(True, verdict)
        if verdict.get("why") == "answered":
            held = await reach.made_again()
            if held.get("ok"):
                if await answers():
                    return reached
                again = {"unreachable": True, "msg": why}
        if not spoke and (road := reach.kept(name, address, verdict, held, again)):
            raise Kept(road, road=True)
    changed = KEY_CHANGED.format(identity=target.identity) if HOST_KEY_FAILED in why else ""
    told = changed or runner.ended_at_once(name, address, why)
    raise Kept(told or NOT_LET_IN.format(name=name, address=address, why=_short(why)), unreached=True)


async def _address(ctx: Context, host: fleet.Host, target: fleet.Target, started: bool, before: str) -> str:
    """The address of a target that runs and gave none, asked for again for ASKED seconds, once where this run started
    it: "" where its guest agent is silent each time. Kept where the agent answered and gave none, another VM reports
    it, or the agent was not heard for a reason that is not the VM's (§16.4's table)."""
    import asyncio
    import contextlib
    import time

    from ..pve import agent

    owned = target.owned
    assert owned is not None
    end, why, shared = time.monotonic() + (0.0 if started else ASKED), NO_CARD, target.shared
    answered = False
    while target.mac and not shared:
        try:
            why = ""
            given = await _raced(ctx, _call(agent.reported, host.client, owned, target.mac), before)
            answered = answered or given is not None
            if given and (found := await _raced(ctx, _call(fleet.address, host, target), before)):
                return found
        except fleet.Shared as met:
            shared = met.address
        except (fleet.Refused, ProxmoxError, TransportError) as error:
            why = _short(fleet.sentence(error))
        if time.monotonic() >= end:
            break
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(ctx.cancelled.wait(), PAUSE)
    if shared or why or answered:
        sentence = NOT_ASKED.format(why=why) if why else NO_ADDRESS
        raise Kept(SHARED.format(address=shared) if shared else sentence, unreached=True)
    return ""


def _short(why: str) -> str:
    return one_line(why, 300).rstrip(".")


async def _answer(ctx: Context, host: fleet.Host, reach: routes.Route, reached: runner.Target) -> tuple[str, bool]:
    """One reach of reached, its master made sure of and `true` run, or the one login of a machine that takes no shared
    connection (Route.take): "" where it answered, else why not, as ssh said; and whether its sshd spoke."""
    master = await reach.ensure(reached)
    if master is None:
        master = await reach.take(reached)
        if master.ok:
            return "", True
    if not master.ok:
        return master.said or "its shared connection could not be made", master.spoke
    result = await runner.run(ctx.job, reached, ["true"], None, QUICK, dict(host.environ))
    if isinstance(result, runner.Done) and result.status == 0:
        return "", True
    return getattr(result, "said", "") or "a command on its open connection did not end", True


def _given_again(settings: Sequence[str]) -> str:
    """The sentence that names settings, the --set a VM's own line leaves out, by name alone: "" where none."""
    return SET_AGAIN.format(settings=", ".join(settings)) if settings else ""


def _not_deleted(
    ctx: Context, key: str, why: str, again: Line, stage: str = DELETE, settings: Sequence[str] = (), told: bool = False
) -> str:
    """The VM's one line where it was not deleted, and its end: cancelled where the run was stopped, else failed.
    again, its own line as the run was asked (_its), said with settings by name alone; told: why names its line."""
    text = said(STOOD if told else NOT_DELETED, {"why": why, "line": again, "given": _given_again(settings)})
    if ctx.cancelled.is_set():
        report.say(ctx, key, MATTER, text, line(again.verb, again.values, refused=False, host_flag=again.host_flag))
        ctx.emit("end", key, "stopped", outcome="cancelled")
        return "cancelled"
    ctx.emit("stage", key, stage, outcome="failed", why=text)
    ctx.emit("end", key, text, outcome="failed")
    return "failed"
