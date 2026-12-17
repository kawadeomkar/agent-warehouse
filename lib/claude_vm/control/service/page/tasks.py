"""The first run's second leg on the page, /setup: the task list with each task's status, and one form a task: the VM
defaults written through settings.set, each other task's answers kept through setup.answer, under the session's
caller, and a secret a choice needs handed to the key holder's secret.put and kept nowhere
(docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import re
import secrets
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Final

from claude_vm.control.keys.service import DEVICE_METHODS, PUT
from claude_vm.control.service import api, approvals, settings, setup
from claude_vm.control.service.audit import ADMITTED

if TYPE_CHECKING:
    from starlette.requests import Request
    from starlette.responses import Response
    from starlette.routing import Route

    from claude_vm.control.service.page.app import Page

SECRET: Final = "secret"
REQUEST: Final = "request"
REQUESTS: Final = re.compile(r"[0-9a-f]{16}")
PASTE: Final = "Paste the API key, or choose another way."
FOREIGN: Final = (
    "That is not an Anthropic API key: it has the shape of another secret, so it was neither kept nor said back."
)
WAITS: Final = "{label} waits for a person's approval ({approval}): once it is approved, save again."
UNKEPT: Final = "{label}: not kept: {message}."
UNREAD: Final = "The controller did not answer what the tasks are: {said}"
PILLS: Final = {setup.Status.COMPLETED: "ok", setup.Status.PROBLEM: "bad", setup.Status.IN_PROGRESS: "warn"}

Caller = Callable[["Request"], Awaitable[api.Caller | None]]
Posted = Callable[["Request", str], "int | None"]
Refused = Callable[[int], "Response"]


@dataclass(frozen=True)
class Shown:
    """A task as the list draws it: its definition, its status and pill, why, its answers, the problem its last answer
    met, and whether it opens in place."""

    task: setup.Task
    status: str
    pill: str
    why: str
    answers: Mapping[str, str] = field(default_factory=dict[str, str])
    problem: str = ""
    opened: bool = False


def wanted(given: Mapping[str, str]) -> tuple[str, ...]:
    """The names a form of the task given names holds: its fields, its secret's and, for settings, its request's;
    none for no task."""
    task = setup.BY_NAME.get(given.get("task", ""))
    if task is None:
        return ()
    more = (SECRET,) if task.secret else (REQUEST,) if task.rows else ()
    return ("task", *(one.name for one in task.fields), *more)


def shown(answer: Mapping[str, object], problem: Mapping[str, str] | None = None) -> tuple[list[Shown], str, int]:
    """The list from what setup.tasks answers: each task drawn, the one whose answer met problem ({task: words}) open,
    else the first that may be done; the page's own notice where the answer is an error; and how many tasks are done."""
    result = answer.get("result")
    lines = result.get("tasks") if isinstance(result, Mapping) else None
    if not isinstance(lines, list):
        said = answer.get("error")
        message = said.get("message") if isinstance(said, Mapping) else None
        return [], UNREAD.format(said=message if isinstance(message, str) else "no answer"), 0
    by_task = {str(line.get("task")): line for line in lines if isinstance(line, Mapping)}
    problem = problem or {}
    drawn: list[Shown] = []
    for task in setup.TASK_LIST:
        line = by_task.get(task.name, {})
        status = next((one for one in setup.Status if one == line.get("status")), setup.Status.NOT_STARTED)
        drawn.append(
            Shown(
                task,
                str(status),
                PILLS.get(status, ""),
                str(line.get("why") or ""),
                kept(line),
                problem.get(task.name, ""),
            )
        )
    first = next((at for at, one in enumerate(drawn) if one.problem), None)
    if first is None:
        idle = (setup.Status.COMPLETED, setup.Status.CANNOT)
        first = next((at for at, one in enumerate(drawn) if one.status not in idle), None)
    if first is not None:
        drawn[first] = replace(drawn[first], opened=True)
    done = sum(one.status == setup.Status.COMPLETED for one in drawn)
    return drawn, "", done


def kept(line: Mapping[str, object]) -> dict[str, str]:
    """The answers a line of setup.tasks holds, as strings."""
    answers = line.get("answers")
    return {str(key): str(value) for key, value in answers.items()} if isinstance(answers, Mapping) else {}


def routes(page: Page, caller_of: Caller, posted: Posted, refused: Refused) -> list[Route]:
    """GET /setup, the list as the session's caller reads it through setup.tasks; POST /setup, one task's form, its
    settings set through settings.set or its answers kept through setup.answer as that caller, then the list again."""
    from starlette.responses import RedirectResponse
    from starlette.routing import Route

    from claude_vm.control.service.page.app import FORM, INTERNAL, form, refusal

    async def drawn(
        request: Request,
        caller: api.Caller,
        problem: Mapping[str, str] | None = None,
        echoed: tuple[str, Mapping[str, str], str] | None = None,
    ) -> Response:
        answer = await page.api.dispatch(api.Request(setup.TASKS, {}), caller)
        tasks, notice, done = shown(answer, problem)
        asking = secrets.token_hex(8)
        if echoed is not None:
            name, values, asking = echoed
            tasks = [replace(one, answers=values) if one.task.name == name else one for one in tasks]
        context = {"ceremony": "", "title": "Set up", "tasks": tasks, "notice": notice, "done": done}
        context |= {"request_id": asking}
        templates = request.app.state.templates
        return templates.TemplateResponse(request, "setup.html", context, status_code=400 if problem else 200)

    async def listed(request: Request) -> Response:
        caller = await caller_of(request)
        if caller is None:
            return RedirectResponse("/signin", 303)
        return await drawn(request, caller)

    async def handed(caller: api.Caller, name: str, value: str) -> str:
        try:
            await page.holder.put(name, value)
            outcome = ADMITTED
        except api.Refused as error:
            outcome = error.code
        except Exception as error:
            outcome = INTERNAL
            if page.fault is not None:
                page.fault(PUT, error)
        await page.act(caller, PUT, outcome, name if outcome == ADMITTED else None)
        message = refusal(outcome)["message"]
        return "" if outcome == ADMITTED else f"The controller's store did not take the key: {message}."

    async def settled(request: Request, caller: api.Caller, task: setup.Task, given: dict[str, str]) -> Response:
        asking = given.pop(REQUEST)
        if not REQUESTS.fullmatch(asking):
            return refused(400)
        before = await page.api.dispatch(api.Request(setup.TASKS, {}), caller)
        result = before.get("result")
        lines = result.get("tasks") if isinstance(result, Mapping) else None
        line = next((one for one in lines or () if isinstance(one, Mapping) and one.get("task") == task.name), {})
        held = kept(line)
        waits: list[str] = []
        problems: list[str] = []
        for one in task.fields:
            value = given[one.name]
            if value == held.get(one.name, ""):
                continue
            asked: dict[str, object] = {"name": one.name, "request_id": f"{asking}.{one.name}"}
            asked |= {"value": value} if value else {"reset": True}
            said = (await page.api.dispatch(api.Request(settings.SET, asked), caller)).get("error")
            if not isinstance(said, Mapping):
                continue
            data = said.get("data")
            facts = data if isinstance(data, Mapping) else {}
            if facts.get("code") == approvals.REQUIRED:
                waits.append(WAITS.format(label=one.label, approval=facts.get(approvals.APPROVAL)))
            else:
                problems.append(UNKEPT.format(label=one.label, message=said.get("message")))
        if not waits and not problems:
            return RedirectResponse("/setup", 303)
        echoed = None if problems else (task.name, {one.name: given[one.name] for one in task.fields}, asking)
        return await drawn(request, caller, {task.name: " ".join([*problems, *waits])}, echoed)

    async def answered(request: Request) -> Response:
        caller = await caller_of(request)
        if caller is None:
            return refused(401)
        status = posted(request, FORM)
        if status is not None:
            return refused(status)
        given = form(await request.body(), wanted)
        if given is None:
            return refused(400)
        task = setup.BY_NAME[given["task"]]
        if task.rows:
            return await settled(request, caller, task, given)
        secret = given.pop(SECRET, "")
        handing = task.secret is not None and given.get("way") == task.secret[0]
        if handing:
            kind = None if caller.device is None else await page.admission.kind(caller.device)
            if kind is None or PUT not in DEVICE_METHODS[kind]:
                return refused(403)
            if not secret:
                return await drawn(request, caller, {task.name: PASTE})
            if setup.foreign(secret):
                return await drawn(request, caller, {task.name: FOREIGN})
        answer = await page.api.dispatch(api.Request(setup.ANSWER, given), caller)
        said = answer.get("error")
        if isinstance(said, Mapping):
            return await drawn(request, caller, {task.name: f"Not kept: {said.get('message')}."})
        if handing and task.secret is not None:
            problem = await handed(caller, task.secret[1], secret)
            if problem:
                return await drawn(request, caller, {task.name: problem})
        return RedirectResponse("/setup", 303)

    return [Route("/setup", listed, methods=["GET"]), Route("/setup", answered, methods=["POST"])]
