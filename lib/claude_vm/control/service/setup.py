"""The first run's second leg, the hosting plan's task list (its sections 19.3 and 19.5): five tasks, each changeable
later; the VM defaults are the fleet's own settings, which settings.set writes, and every other answer is kept in the
service's store, notifications' for each device alone; each status is worked out at every read, for the device that
reads, from those, the key holder's names, the fleet's machines and whether the controller sends notifications
(docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import enum
import functools
import json
import re
import sqlite3
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final

from claude_vm.control.keys.store import GITHUB_APP_ID, GITHUB_LOGIN
from claude_vm.control.service import api, jobs, settings
from claude_vm.control.service.audit import ADMITTED

if TYPE_CHECKING:
    from claude_vm.control.service.holder import Names
    from claude_vm.control.service.store import Store

TASKS: Final = "setup.tasks"
ANSWER: Final = "setup.answer"
KEPT: Final = "setup."
FIELDS: Final = "setup.fields"
SECRET: Final = "setup.secret"
UNSET: Final = "secret.unset"
INTERNAL: Final = "internal"
API_KEY: Final = "anthropic_api_key"
GITHUB: Final = "github"
SIGN_IN: Final = "signin"
CLAUDE: Final = "claude"
DEFAULTS: Final = "defaults"
NOTIFICATIONS: Final = "notifications"
FIRST_VM: Final = "first_vm"
NEW: Final = "/new"
MODE: Final = re.compile(r"[A-Za-z]{1,32}")
REFUSALS: Final = {
    FIELDS: api.Error(api.LIVE, "the answers given are not that task's own, each held to its form"),
    SECRET: settings.REFUSALS[settings.SECRET],
}
SEALED: Final = "The store is locked: unlock it first."
UNREACHED: Final = "The key holder did not answer, so what the controller holds is not known."
AFTER: Final = "{title} first."
NO_NOTICES: Final = "This controller sends no notifications yet."
NONE_READ: Final = "No status read has landed yet."
WAITING_LOGIN: Final = "Waiting for the controller's sign-in to GitHub: save this way again to start it."
WAITING_APP: Final = "Waiting for your GitHub App to be made at the controller."
NO_KEY: Final = "No API key is in the controller's store: paste it again."
REFUSED_LOGIN: Final = "GitHub refused the controller's sign-in: save this way again to sign it in."
OUTRANKS: Final = (
    "An API key is still in the controller's store, and it outranks each VM's own sign-in: choose this way again to"
    " take it out."
)


class Status(enum.StrEnum):
    """A task's status, in the hosting plan's words (its section 19.3)."""

    NOT_STARTED = "Not started"
    IN_PROGRESS = "In progress"
    COMPLETED = "Completed"
    CANNOT = "Cannot start yet"
    PROBLEM = "There is a problem"


@dataclass(frozen=True)
class Choice:
    """One answer a field takes: its value, its label, and what it costs."""

    value: str
    label: str
    said: str


@dataclass(frozen=True)
class Field:
    """One answer of a task: its name (a fleet setting's where its task's are rows), its label, the choices it takes,
    its default, the registry's own where it is a setting, the form a value of it takes where one is given, and the
    task and way whose answer leaves it unasked."""

    name: str
    label: str
    choices: tuple[Choice, ...] = ()
    default: str = ""
    shape: re.Pattern[str] | None = None
    off: tuple[str, str] | None = None

    def holds(self, value: str) -> bool:
        """Whether value is one of the field's choices."""
        return value in {choice.value for choice in self.choices}


@dataclass(frozen=True)
class Task:
    """One task of the list: its name, its title, what it is, whether it may be left, the tasks it needs completed, its
    answers, the secret a choice of its own hands to the key holder (the choice, the secret's name), if any; whether
    its answers are fleet settings, which settings.set writes and setup.answer keeps only the mark of (a save of its
    form, with no answer); and whether they are each device's own, kept under the device's row ID."""

    name: str
    title: str
    said: str
    optional: bool
    needs: tuple[str, ...]
    fields: tuple[Field, ...]
    secret: tuple[str, str] | None = None
    rows: bool = False
    own: bool = False


TASK_LIST: Final = (
    Task(
        GITHUB,
        "Connect GitHub",
        "So the VMs can clone your private repositories.",
        True,
        (),
        (
            Field(
                "way",
                "How",
                (
                    Choice(
                        SIGN_IN,
                        "Sign the controller in to GitHub as you",
                        "Your login stays on the controller, renewed there; each VM gets a token of at most eight "
                        "hours. Where the controller holds no login, saving this starts the sign-in: a code to enter "
                        "at GitHub's page.",
                    ),
                    Choice(
                        "app",
                        "Use a GitHub App of your own",
                        "An app in your own account, private, that can read the repositories you choose and nothing "
                        "else; you can delete it at any time.",
                    ),
                    Choice("public", "Skip: public repositories only", "VMs clone public repositories alone."),
                ),
                default=SIGN_IN,
            ),
        ),
    ),
    Task(
        CLAUDE,
        "Choose how Claude signs in",
        "How Claude Code on each VM is signed in, and billed.",
        False,
        (),
        (
            Field(
                "way",
                "How",
                (
                    Choice(
                        "each",
                        "Each VM signs in with your Claude account",
                        "The only way Remote Control works. Nothing is kept on the controller.",
                    ),
                    Choice(
                        "key",
                        "An Anthropic API key",
                        "Billed to API credits, and Remote Control is off on every VM. The key is kept in the "
                        "controller's store.",
                    ),
                ),
                default="each",
            ),
        ),
        ("key", API_KEY),
    ),
    Task(
        DEFAULTS,
        "Choose VM defaults",
        "The size, repositories and Remote Control's permission mode a new VM gets where you give it none: the"
        " fleet's own settings, which every client's settings shows. Empty puts a setting back to the fleet's"
        " default; a change of the repositories or of the mode waits for an approval. The mode is asked only where VMs"
        " sign in to Claude, since an API key turns Remote Control off.",
        True,
        (),
        (
            Field("vm_cores", "Cores", default="2"),
            Field("vm_memory_mb", "Memory, in MB", default="4096"),
            Field("vm_disk_size", "Disk", default="32G"),
            Field("github_projects", "Repositories (empty: every one of the account's)"),
            Field(
                "claude_code_remote_control_permission_mode",
                "Remote Control's permission mode",
                default="default",
                shape=MODE,
                off=(CLAUDE, "key"),
            ),
        ),
        rows=True,
    ),
    Task(
        NOTIFICATIONS,
        "Turn on notifications",
        "An approval another device asked, a sign-in of this device's or an agent's that waits, a run that ended: "
        "told to this device by its own answer. Asked only after a tap, and only in the Home Screen app.",
        True,
        (),
        (
            Field(
                "on",
                "Notifications",
                (Choice("on", "Turn on", ""), Choice("off", "Not now", "This device is not told")),
                default="on",
            ),
        ),
        own=True,
    ),
    Task(
        FIRST_VM,
        "Create your first VM",
        "A name, the defaults, then the run and its sign-ins.",
        False,
        (CLAUDE,),
        (),
    ),
)
BY_NAME: Final = {task.name: task for task in TASK_LIST}
FORMS: Final = frozenset(field.name for task in TASK_LIST if not task.rows for field in task.fields)
ROWS: Final = tuple(field.name for task in TASK_LIST if task.rows for field in task.fields)

WANTED: Final = {
    (GITHUB, SIGN_IN): (GITHUB_LOGIN, Status.IN_PROGRESS, WAITING_LOGIN),
    (GITHUB, "app"): (GITHUB_APP_ID, Status.IN_PROGRESS, WAITING_APP),
    (CLAUDE, "key"): (API_KEY, Status.PROBLEM, NO_KEY),
}


@dataclass(frozen=True)
class Facts:
    """What a status is worked out from: each task's answers kept; the key holder's names, None where it is sealed or
    did not answer, and sealed, which of the two; the machines the newest documents list, None where none landed;
    whether the controller sends notifications; and the fleet settings of ROWS it keeps."""

    answers: Mapping[str, Mapping[str, str]]
    held: Names | None
    sealed: bool
    machines: int | None
    notifies: bool
    rows: Mapping[str, object] = field(default_factory=dict[str, object])


def asked(task: Task, answers: Mapping[str, Mapping[str, str]]) -> tuple[Field, ...]:
    """The fields of task asked given each task's answers: each but those whose task's way leaves them unasked."""
    return tuple(one for one in task.fields if one.off is None or answers.get(one.off[0], {}).get("way") != one.off[1])


def status(task: Task, facts: Facts) -> tuple[Status, str]:
    """task's status from facts, and the line that says why where one is due; GitHub's, unanswered with the
    controller's login kept, is the sign-in's, which a person made elsewhere."""
    for need in task.needs:
        said, why = status(BY_NAME[need], facts)
        if said is not Status.COMPLETED:
            return Status.CANNOT, why or AFTER.format(title=BY_NAME[need].title)
    if task.name == NOTIFICATIONS and not facts.notifies:
        return Status.CANNOT, NO_NOTICES
    if task.name == FIRST_VM:
        if facts.machines is None:
            return Status.NOT_STARTED, NONE_READ
        return (Status.COMPLETED, "") if facts.machines else (Status.NOT_STARTED, "")
    if task.rows:
        kept = task.name in facts.answers or any(one.name in facts.rows for one in task.fields)
        return (Status.COMPLETED, "") if kept else (Status.NOT_STARTED, "")
    answers = facts.answers.get(task.name)
    if answers is None and task.name == GITHUB and facts.held is not None and GITHUB_LOGIN in facts.held.kept:
        answers = {"way": SIGN_IN}
    if answers is None:
        return Status.NOT_STARTED, ""
    way = answers.get("way", "")
    if (
        task.secret is not None
        and way != task.secret[0]
        and facts.held is not None
        and task.secret[1] in facts.held.kept
    ):
        return Status.PROBLEM, OUTRANKS
    wanted = WANTED.get((task.name, way))
    if wanted is None:
        return Status.COMPLETED, ""
    if facts.held is None:
        return (Status.CANNOT, SEALED) if facts.sealed else (Status.PROBLEM, UNREACHED)
    name, short, why = wanted
    if name in facts.held.refused:
        return Status.PROBLEM, REFUSED_LOGIN
    return (Status.COMPLETED, "") if name in facts.held.kept else (short, why)


def unsigned(answer: object) -> bool:
    """Whether what TASKS answers says that the sign-in GitHub's task chose is still to be made."""
    tasks = answer.get("tasks") if isinstance(answer, Mapping) else None
    lines = [one for one in tasks if isinstance(one, Mapping)] if isinstance(tasks, list) else []
    return any(one.get("task") == GITHUB and one.get("why") in (WAITING_LOGIN, REFUSED_LOGIN) for one in lines)


def rendered(value: object) -> str:
    """A fleet setting's value as its form's field shows it: a list's items joined by commas."""
    return ",".join(str(each) for each in value) if isinstance(value, (list, tuple)) else str(value)


def foreign(text: str) -> bool:
    """Whether text holds the shape of a secret settings.secret refuses that is no Anthropic key: a GitHub token, a
    Tailscale key or an age key."""
    from claude_vm.fleet import secrets

    found = (match.group() for match in settings.SHAPES.finditer(text))
    return secrets.typed_in([text]) or any(not each.startswith("sk-ant-") for each in found)


def machines(answer: object) -> int | None:
    """The machines the status operation's answer lists, over every host's newest document; None where none landed."""
    hosts = answer.get("hosts") if isinstance(answer, Mapping) else None
    if not isinstance(hosts, Mapping) or not hosts:
        return None
    found = 0
    for entry in hosts.values():
        report = entry.get("report") if isinstance(entry, Mapping) else None
        vms = report.get("vms") if isinstance(report, Mapping) else None
        found += len(vms) if isinstance(vms, list) else 0
    return found


Held = Callable[[], Awaitable["Names | None"]]
Counted = Callable[[], Awaitable[int | None]]
Removed = Callable[[str], Awaitable[None]]
Act = Callable[[api.Caller, str, str, str | None], Awaitable[None]]


class Setup:
    """The task list over store: held, the key holder's names (None while sealed; raising where it does not answer);
    counted, the machines the newest documents list; remove, a secret taken out of the key holder's store; notifies,
    whether notifications are sent; each answer, and each removal, one audit row, written by act (the trail's)."""

    def __init__(
        self, store: Store, act: Act, held: Held, counted: Counted, remove: Removed, notifies: bool = False
    ) -> None:
        self.store = store
        self.act = act
        self.held = held
        self.counted = counted
        self.remove = remove
        self.notifies = notifies

    async def facts(self, device: str | None = None) -> Facts:
        """The facts each status is worked out from, read now, for device (with none, no task of a device's own)."""
        kept, rows = await self.store.read(lambda connection: (_kept(connection, device), _rows(connection)))
        try:
            held: Names | None = await self.held()
            sealed = held is None
        except Exception:
            held, sealed = None, False
        try:
            counted = await self.counted()
        except Exception:
            counted = None
        return Facts(kept, held, sealed, counted, self.notifies, {name: value for name, (value, _) in rows.items()})

    async def listed(self, device: str | None = None) -> dict[str, object]:
        """Each task with its status, why, answers and when they were kept, in the list's order, as device reads it;
        done, whether every task that may not be left is completed."""
        facts = await self.facts(device)
        when, rows = await self.store.read(lambda connection: (_when(connection, device), _rows(connection)))
        settled = [at for _, at in rows.values()]
        when |= {one.name: max(settled) for one in TASK_LIST if one.rows and settled}
        tasks = []
        for task in TASK_LIST:
            said, why = status(task, facts)
            answers = dict(facts.answers.get(task.name, {}))
            if task.rows:
                answers = {name: rendered(value) for name, (value, _) in rows.items()}
            tasks.append(
                {
                    "task": task.name,
                    "status": str(said),
                    "why": why,
                    "answers": answers,
                    "changed_at": when.get(task.name),
                }
            )
        needed = [line for line, task in zip(tasks, TASK_LIST, strict=True) if not task.optional]
        done = all(line["status"] == Status.COMPLETED for line in needed)
        return {"tasks": tasks, "done": done}

    def operations(self) -> tuple[api.Operation, ...]:
        """setup.tasks, the list; setup.answer, one task's answers kept, each held to its field and all of them that
        task's own (none for a task of settings, whose save it marks), a refusal of a value audited as the answer
        is."""
        own = {"task": api.Own("value", needed=True)} | {name: api.Own("value") for name in FORMS}
        return (
            api.Operation(TASKS, None, self._listed),
            api.Operation(ANSWER, None, self._answered, refusals=REFUSALS, own=own),
        )

    async def _listed(self, arguments: Mapping[str, object], caller: api.Caller) -> object:
        return await self.listed(caller.device)

    async def _answered(self, arguments: Mapping[str, object], caller: api.Caller) -> object:
        task = BY_NAME.get(str(arguments["task"]))
        given = {name: str(value) for name, value in arguments.items() if name != "task"}
        if settings.secret([str(arguments["task"]), *given.values()]):
            await self.act(caller, ANSWER, SECRET, None if task is None else task.name)
            raise api.Refused(SECRET)
        fields = {} if task is None or task.rows else {one.name: one for one in task.fields}
        if (
            task is None
            or (task.own and caller.device is None)
            or not (fields or task.rows)
            or given.keys() != fields.keys()
            or not all(fields[n].holds(v) for n, v in given.items())
        ):
            await self.act(caller, ANSWER, FIELDS, None if task is None else task.name)
            raise api.Refused(FIELDS)
        removes = task.secret is not None and given.get("way") != task.secret[0]
        if removes and await self.store.read(jobs.holder) is not None:
            await self.act(caller, ANSWER, api.HELD, task.name)
            raise api.Refused(api.HELD)
        kept = json.dumps({"answers": given, "by": caller.device or ""}, sort_keys=True, separators=(",", ":"))
        await self.store.write(functools.partial(_keep, task.name, kept, int(time.time()), device=caller.device))
        await self.act(caller, ANSWER, ADMITTED, task.name)
        if task.secret is not None and removes:
            await self._removed(caller, task.secret[1])
        return {"task": task.name, "answers": given}

    async def _removed(self, caller: api.Caller, name: str) -> None:
        from claude_vm.control.keys.service import REMOVE

        try:
            await self.remove(name)
            outcome = ADMITTED
        except api.Refused as error:
            if error.code == UNSET:
                return
            outcome = error.code
        except Exception:
            outcome = INTERNAL
        await self.act(caller, REMOVE, outcome, name)


def github_way(connection: sqlite3.Connection) -> str | None:
    """The way setup's GitHub task was answered (SIGN_IN, app or public), None where it was not."""
    return _kept(connection).get(GITHUB, {}).get("way")


def _named(connection: sqlite3.Connection, device: str | None) -> dict[str, str]:
    """The task each row of setup's is kept under, by its name: a task of each device's own under device's row ID."""
    row = connection.execute("SELECT id FROM devices WHERE name = ? AND revoked_at IS NULL", (device,)).fetchone()
    own = {} if row is None else {f"{KEPT}{task.name}.{row[0]}": task.name for task in TASK_LIST if task.own}
    return {f"{KEPT}{task.name}": task.name for task in TASK_LIST if not task.own} | own


def _kept(connection: sqlite3.Connection, device: str | None = None) -> dict[str, dict[str, str]]:
    named = _named(connection, device)
    rows = connection.execute("SELECT name, value FROM settings WHERE name LIKE 'setup.%'")
    found: dict[str, dict[str, str]] = {}
    for name, value in rows:
        task = named.get(str(name))
        try:
            answers = json.loads(value).get("answers")
        except (ValueError, AttributeError):
            continue
        if task is not None and isinstance(answers, dict):
            found[task] = {str(key): str(said) for key, said in answers.items()}
    return found


def _rows(connection: sqlite3.Connection) -> dict[str, tuple[object, int]]:
    rows = connection.execute("SELECT name, value, changed_at FROM settings")
    return {str(name): (json.loads(value), int(at)) for name, value, at in rows if name in ROWS}


def _when(connection: sqlite3.Connection, device: str | None = None) -> dict[str, int]:
    named = _named(connection, device)
    rows = connection.execute("SELECT name, changed_at FROM settings WHERE name LIKE 'setup.%'")
    return {named[str(name)]: int(at) for name, at in rows if str(name) in named}


def _keep(task: str, value: str, now: int, connection: sqlite3.Connection, device: str | None = None) -> None:
    for name in [stored for stored, kept in _named(connection, device).items() if kept == task]:
        connection.execute(
            "INSERT INTO settings (name, value, changed_at) VALUES (?, ?, ?) "
            "ON CONFLICT (name) DO UPDATE SET value = excluded.value, changed_at = excluded.changed_at",
            (name, value, now),
        )
