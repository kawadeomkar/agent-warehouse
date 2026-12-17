"""The first run's second leg on the page, /setup: the task list with each task's status, and one form a task that keeps
its answers through the API's one dispatch, a secret a choice needs handed to the key holder's secret.put and kept
nowhere (docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

import urllib.parse
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Final

from claude_vm.control.keys.service import DEVICE_METHODS, PUT
from claude_vm.control.service import api, setup
from claude_vm.control.service.audit import ADMITTED

if TYPE_CHECKING:
    from starlette.requests import Request
    from starlette.responses import Response
    from starlette.routing import Route

    from claude_vm.control.service.page.app import Page

FIELDS_MOST: Final = 8
SECRET: Final = "secret"
PASTE: Final = "Paste the API key, or choose another way."
UNREAD: Final = "The controller did not answer what the tasks are: {said}"
PILLS: Final = {setup.Status.COMPLETED: "ok", setup.Status.PROBLEM: "bad", setup.Status.IN_PROGRESS: "warn"}

Caller = Callable[["Request"], Awaitable[api.Caller | None]]
Posted = Callable[["Request", str], "int | None"]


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


def fields(body: bytes) -> dict[str, str] | None:
    """The fields of a form's body, each given once, at most FIELDS_MOST; None otherwise."""
    try:
        pairs = urllib.parse.parse_qsl(
            body.decode("ascii"), keep_blank_values=True, strict_parsing=True, max_num_fields=FIELDS_MOST
        )
    except (UnicodeDecodeError, ValueError):
        return None
    given = dict(pairs)
    return given if len(given) == len(pairs) else None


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
        answers = line.get("answers")
        kept = {str(k): str(v) for k, v in answers.items()} if isinstance(answers, Mapping) else {}
        why = str(line.get("why") or "")
        drawn.append(Shown(task, str(status), PILLS.get(status, ""), why, kept, problem.get(task.name, "")))
    first = next((at for at, one in enumerate(drawn) if one.problem), None)
    if first is None:
        idle = (setup.Status.COMPLETED, setup.Status.CANNOT)
        first = next((at for at, one in enumerate(drawn) if one.status not in idle), None)
    if first is not None:
        drawn[first] = replace(drawn[first], opened=True)
    done = sum(one.status == setup.Status.COMPLETED for one in drawn)
    return drawn, "", done


def routes(page: Page, caller_of: Caller, posted: Posted) -> list[Route]:
    """GET /setup, the list as the session's caller reads it through setup.tasks; POST /setup, one task's form, kept
    through setup.answer as that caller, then the list again."""
    from starlette.responses import PlainTextResponse, RedirectResponse
    from starlette.routing import Route

    from claude_vm.control.service.page.app import FORM, INTERNAL, refusal

    def refused(status: int) -> Response:
        return PlainTextResponse("Not admitted.\n" if status in (401, 403) else "Refused.\n", status)

    async def drawn(request: Request, caller: api.Caller, problem: Mapping[str, str] | None = None) -> Response:
        answer = await page.api.dispatch(api.Request(setup.TASKS, {}), caller)
        tasks, notice, done = shown(answer, problem)
        context = {"ceremony": "", "title": "Set up", "tasks": tasks, "notice": notice, "done": done}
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

    async def answered(request: Request) -> Response:
        caller = await caller_of(request)
        if caller is None:
            return refused(401)
        status = posted(request, FORM)
        if status is not None:
            return refused(status)
        given = fields(await request.body())
        task = setup.BY_NAME.get(given.get("task", "")) if given is not None else None
        if given is None or task is None:
            return refused(400)
        wanted = {"task", *(one.name for one in task.fields), *((SECRET,) if task.secret else ())}
        if given.keys() != wanted:
            return refused(400)
        secret = given.pop(SECRET, "")
        handing = task.secret is not None and given.get("way") == task.secret[0]
        if handing:
            kind = None if caller.device is None else await page.admission.kind(caller.device)
            if kind is None or PUT not in DEVICE_METHODS[kind]:
                return refused(403)
            if not secret:
                return await drawn(request, caller, {task.name: PASTE})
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
