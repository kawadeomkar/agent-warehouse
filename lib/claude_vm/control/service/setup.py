"""The first run's second leg, the hosting plan's task list (its sections 19.3 and 19.5): five tasks, each one's
answers kept in the service's store and changeable later, and each one's status worked out at every read from those
answers, the key holder's names, the fleet's machines and whether the controller sends notifications
(docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import enum
import functools
import json
import re
import sqlite3
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from claude_vm.control.keys.store import GITHUB_APP_ID, GITHUB_LOGIN
from claude_vm.control.service import api
from claude_vm.control.service.audit import ADMITTED
from claude_vm.schema import patterns

if TYPE_CHECKING:
    from claude_vm.control.service.store import Store

TASKS: Final = "setup.tasks"
ANSWER: Final = "setup.answer"
KEPT: Final = "setup."
FIELDS: Final = "setup.fields"
API_KEY: Final = "anthropic_api_key"
GITHUB: Final = "github"
CLAUDE: Final = "claude"
DEFAULTS: Final = "defaults"
NOTIFICATIONS: Final = "notifications"
FIRST_VM: Final = "first_vm"
NEW: Final = "/new"
REFUSALS: Final = {FIELDS: api.Error(api.LIVE, "the answers given are not that task's own, each held to its form")}
SEALED: Final = "The store is locked: unlock it first."
UNREACHED: Final = "The key holder did not answer, so what the controller holds is not known."
AFTER: Final = "{title} first."
NO_NOTICES: Final = "This controller sends no notifications yet."
NONE_READ: Final = "No status read has landed yet."
WAITING_LOGIN: Final = "Waiting for the controller's sign-in to GitHub."
WAITING_APP: Final = "Waiting for your GitHub App to be made at the controller."
NO_KEY: Final = "No API key is in the controller's store: paste it again."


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
    """One answer of a task: its name, its label, and either the choices it takes or the pattern a value is held to
    (patterns.py's), and its default, "" for the fleet's own setting."""

    name: str
    label: str
    choices: tuple[Choice, ...] = ()
    pattern: str = ""
    default: str = ""

    def holds(self, value: str) -> bool:
        """Whether value is one of the field's choices, or holds to its pattern whole."""
        if self.choices:
            return value in {choice.value for choice in self.choices}
        return patterns.full(self.pattern, value)


@dataclass(frozen=True)
class Task:
    """One task of the list: its name, its title, what it is, whether it may be left, the tasks it needs completed, its
    answers, and the secret a choice of its own hands to the key holder (the choice, the secret's name), if any."""

    name: str
    title: str
    said: str
    optional: bool
    needs: tuple[str, ...]
    fields: tuple[Field, ...]
    secret: tuple[str, str] | None = None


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
                        "signin",
                        "Sign the controller in to GitHub as you",
                        "Your login stays on the controller, renewed there; each VM gets a token of at most eight "
                        "hours.",
                    ),
                    Choice(
                        "app",
                        "Use a GitHub App of your own",
                        "An app in your own account, private, that can read the repositories you choose and nothing "
                        "else; you can delete it at any time.",
                    ),
                    Choice("public", "Skip: public repositories only", "VMs clone public repositories alone."),
                ),
                default="signin",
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
        "The size and repositories a new VM gets where you give it none. Empty keeps the fleet's own.",
        True,
        (),
        (
            Field("cores", "Cores", pattern="cores"),
            Field("memory", "Memory", pattern="memory"),
            Field("disk", "Disk", pattern="disk"),
            Field("repos", "Repositories", pattern="repos"),
        ),
    ),
    Task(
        NOTIFICATIONS,
        "Turn on notifications",
        "A run that needs you, a run that ended, a credential about to expire. Asked only after a tap, and only in "
        "the Home Screen app.",
        True,
        (),
        (Field("on", "Notifications", (Choice("on", "Turn on", ""), Choice("off", "Not now", "")), default="on"),),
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
NAMES: Final = re.compile("|".join(BY_NAME))
FORMS: Final = {field.name: re.compile(r"[A-Za-z0-9._,-]{0,512}") for task in TASK_LIST for field in task.fields}

WANTED: Final = {
    (GITHUB, "signin"): (GITHUB_LOGIN, Status.IN_PROGRESS, WAITING_LOGIN),
    (GITHUB, "app"): (GITHUB_APP_ID, Status.IN_PROGRESS, WAITING_APP),
    (CLAUDE, "key"): (API_KEY, Status.PROBLEM, NO_KEY),
}


@dataclass(frozen=True)
class Facts:
    """What a status is worked out from: each task's answers kept; the key holder's names, None where it is sealed or
    did not answer, and sealed, which of the two; the machines the newest documents list, None where none landed; and
    whether the controller sends notifications."""

    answers: Mapping[str, Mapping[str, str]]
    held: frozenset[str] | None
    sealed: bool
    machines: int | None
    notifies: bool


def status(task: Task, facts: Facts) -> tuple[Status, str]:
    """task's status from facts, and the line that says why where one is due."""
    for need in task.needs:
        if status(BY_NAME[need], facts)[0] is not Status.COMPLETED:
            return Status.CANNOT, AFTER.format(title=BY_NAME[need].title)
    if task.name == NOTIFICATIONS and not facts.notifies:
        return Status.CANNOT, NO_NOTICES
    if task.name == FIRST_VM:
        if facts.machines is None:
            return Status.NOT_STARTED, NONE_READ
        return (Status.COMPLETED, "") if facts.machines else (Status.NOT_STARTED, "")
    answers = facts.answers.get(task.name)
    if answers is None:
        return Status.NOT_STARTED, ""
    wanted = WANTED.get((task.name, answers.get("way", "")))
    if wanted is None:
        return Status.COMPLETED, ""
    if facts.held is None:
        return (Status.CANNOT, SEALED) if facts.sealed else (Status.PROBLEM, UNREACHED)
    name, short, why = wanted
    return (Status.COMPLETED, "") if name in facts.held else (short, why)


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


Held = Callable[[], Awaitable[frozenset[str] | None]]
Counted = Callable[[], Awaitable[int | None]]
Act = Callable[[api.Caller, str, str, str | None], Awaitable[None]]


class Setup:
    """The task list over store: held, the key holder's names (None while sealed; raising where it does not answer);
    counted, the machines the newest documents list; notifies, whether notifications are sent; each answer one audit
    row, written by act (the trail's)."""

    def __init__(self, store: Store, act: Act, held: Held, counted: Counted, notifies: bool = False) -> None:
        self.store = store
        self.act = act
        self.held = held
        self.counted = counted
        self.notifies = notifies

    async def facts(self) -> Facts:
        """The facts each status is worked out from, read now."""
        kept = await self.store.read(_kept)
        try:
            held: frozenset[str] | None = await self.held()
            sealed = held is None
        except Exception:
            held, sealed = None, False
        try:
            counted = await self.counted()
        except Exception:
            counted = None
        return Facts(kept, held, sealed, counted, self.notifies)

    async def listed(self) -> dict[str, object]:
        """Each task with its status, why, answers and when they were kept, in the list's order; done, whether every
        task that may not be left is completed."""
        facts = await self.facts()
        when = await self.store.read(_when)
        tasks = []
        for task in TASK_LIST:
            said, why = status(task, facts)
            answers = dict(facts.answers.get(task.name, {}))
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
        task's own."""
        own = {"task": api.Own("value", NAMES.fullmatch, needed=True)}
        own |= {name: api.Own("value", form.fullmatch) for name, form in FORMS.items()}
        return (
            api.Operation(TASKS, None, self._listed),
            api.Operation(ANSWER, None, self._answered, refusals=REFUSALS, own=own),
        )

    async def _listed(self, arguments: Mapping[str, object], caller: api.Caller) -> object:
        return await self.listed()

    async def _answered(self, arguments: Mapping[str, object], caller: api.Caller) -> object:
        task = BY_NAME[str(arguments["task"])]
        given = {name: str(value) for name, value in arguments.items() if name != "task"}
        fields = {field.name: field for field in task.fields}
        if not fields or given.keys() != fields.keys() or not all(fields[n].holds(v) for n, v in given.items()):
            await self.act(caller, ANSWER, FIELDS, task.name)
            raise api.Refused(FIELDS)
        kept = json.dumps({"answers": given, "by": caller.device or ""}, sort_keys=True, separators=(",", ":"))
        await self.store.write(functools.partial(_keep, task.name, kept, int(time.time())))
        await self.act(caller, ANSWER, ADMITTED, task.name)
        return {"task": task.name, "answers": given}


def _kept(connection: sqlite3.Connection) -> dict[str, dict[str, str]]:
    rows = connection.execute("SELECT name, value FROM settings WHERE name LIKE 'setup.%'")
    found: dict[str, dict[str, str]] = {}
    for name, value in rows:
        task = str(name).removeprefix(KEPT)
        try:
            answers = json.loads(value).get("answers")
        except (ValueError, AttributeError):
            continue
        if task in BY_NAME and isinstance(answers, dict):
            found[task] = {str(key): str(said) for key, said in answers.items()}
    return found


def _when(connection: sqlite3.Connection) -> dict[str, int]:
    rows = connection.execute("SELECT name, changed_at FROM settings WHERE name LIKE 'setup.%'")
    return {str(name).removeprefix(KEPT): int(at) for name, at in rows}


def _keep(task: str, value: str, now: int, connection: sqlite3.Connection) -> None:
    connection.execute(
        "INSERT INTO settings (name, value, changed_at) VALUES (?, ?, ?) "
        "ON CONFLICT (name) DO UPDATE SET value = excluded.value, changed_at = excluded.changed_at",
        (f"{KEPT}{task}", value, now),
    )
