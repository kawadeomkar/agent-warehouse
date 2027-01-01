"""The first run's second leg on the page, /setup: the task list with each task's status, and one form a task: the VM
defaults written through settings.set, each other task's answers kept through setup.answer, under the session's
caller, and a secret a choice needs checked first by a job of names.CHECK_API_KEY, its input, then handed to the key
holder's secret.put once secret.replace's approval of it is spent, and kept nowhere; GitHub's sign-in, where it is
chosen and still to be made, started at the save, its run's page next (§16.11)."""

from __future__ import annotations

import contextlib
import re
import secrets
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Final

from claude_vm.control import names
from claude_vm.control.job import apikey
from claude_vm.control.keys.service import DEVICE_METHODS, INPUT_PUT, PUT
from claude_vm.control.service import api, approvals, controls, credentials, jobs, settings, setup
from claude_vm.control.service.audit import ADMITTED
from claude_vm.control.service.page import control, runs, screens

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
KEY_WAITS: Final = (
    "Replacing the API key waits for a person's approval ({approval}), so it was not kept: once it is approved, paste"
    " it and save again."
)
UNSPENT: Final = "The key was not kept: {message}."
UNAPPROVED: Final = (
    "A second approver is still missing: a phone with a passkey of its own approves, and signs you in to this page,"
    " when this computer cannot."
)
UNCOMPUTED: Final = (
    "A second approver is still missing: your phone approves alone, and a computer with a passkey of its own approves,"
    " and signs you in to this page, when the phone cannot."
)
PHONES: Final = "Your phone approves too: {names}, with a passkey of its own."
SECOND: Final = "A second approver approves too: {names}, with a passkey of its own."
UNFIT: Final = "The controller's store did not take the key: {message}."
UNKEPT: Final = "{label}: not kept: {message}."
UNSHAPED: Final = "{label}: not kept: one word of letters alone, at most 32."
UNREAD: Final = "The controller did not answer what the tasks are: {said}"
CHECKS: Final = 60.0
UNSTARTED: Final = "The key's check did not start, so the key was not kept: {message}."
UNHANDED: Final = "The key holder did not take the key for its check, so it was not kept: {message}."
UNANSWERED: Final = "The key's check ended with no answer, so the key was not kept: paste it again."
UNSIGNED: Final = "Your answer is kept, but the sign-in to GitHub did not start: {message}."
LATE: Final = "The key's check did not end within {seconds:.0f} seconds, so the key was not kept: paste it again."
PILLS: Final = {setup.Status.COMPLETED: "ok", setup.Status.PROBLEM: "bad", setup.Status.IN_PROGRESS: "warn"}

Caller = Callable[["Request"], Awaitable[api.Caller | None]]
Posted = Callable[["Request", str], "int | None"]
Refused = Callable[[int], "Response"]


@dataclass(frozen=True)
class Shown:
    """A task as the list draws it: its definition, its status and pill, why, its answers, the problem its last answer
    met, whether it opens in place, and the fields it asks."""

    task: setup.Task
    status: str
    pill: str
    why: str
    answers: Mapping[str, str] = field(default_factory=dict[str, str])
    problem: str = ""
    opened: bool = False
    fields: tuple[setup.Field, ...] = ()


def wanted(given: Mapping[str, str]) -> tuple[str, ...]:
    """The names a form of the task given names holds: its fields (one another answer may leave unasked, where given),
    its secret's and, for settings, its request's; none for no task."""
    task = setup.BY_NAME.get(given.get("task", ""))
    if task is None:
        return ()
    more = (SECRET, REQUEST) if task.secret else (REQUEST,) if task.rows else ()
    return ("task", *(one.name for one in task.fields if one.off is None or one.name in given), *more)


@dataclass(frozen=True)
class Approvers:
    """Set up's line on the approvers: what it says, and the kind of device a second one is missing as ("" where none
    is), which its Add a phone or Add a computer adds."""

    said: str
    missing: str


def approvers(answer: Mapping[str, object]) -> Approvers | None:
    """The line from what device.list answers: a second approver missing where fewer than two devices hold a passkey (a
    computer where the one is a phone: no SSH key), else the phones among them or the others; None where unread."""
    result = answer.get("result")
    if not isinstance(result, Mapping):
        return None
    devices, keys = (result.get(key) for key in ("devices", "passkeys"))
    keyed = {str(one.get("device")) for one in keys if isinstance(one, Mapping)} if isinstance(keys, list) else set()
    listed = [one for one in devices if isinstance(one, Mapping)] if isinstance(devices, list) else []
    named = [(str(one.get("name")), control.phone(one)) for one in listed if str(one.get("name")) in keyed]
    phones = [name for name, phone in named if phone]
    if len(named) < 2:
        return Approvers(UNCOMPUTED, "computer") if phones else Approvers(UNAPPROVED, "phone")
    if phones:
        return Approvers(PHONES.format(names=", ".join(phones)), "")
    return Approvers(SECOND.format(names=", ".join(name for name, _ in named)), "")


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
    answers = {name: kept(line) for name, line in by_task.items()}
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
                fields=setup.asked(task, answers),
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


async def verdict(following: AsyncIterator[jobs.Notice]) -> tuple[str, str] | None:
    """The first verdict a job of names.CHECK_API_KEY says, and its text; None where its job ends with none. A loop of
    its own, out of the with that closes following (test_aw_back_edges.py)."""
    async for notice in following:
        event = notice.event
        data = event.get("data")
        said = data.get("verdict") if isinstance(data, Mapping) else None
        if event.get("kind") == apikey.EVENT and said in apikey.VERDICTS:
            return str(said), str(event.get("text") or "")
    return None


def routes(page: Page, caller_of: Caller, posted: Posted, refused: Refused) -> list[Route]:
    """GET /setup, the list as the session's caller reads it through setup.tasks; POST /setup, one task's form, its
    settings set through settings.set or its answers kept through setup.answer as that caller, then the list again."""
    import asyncio

    from starlette.responses import RedirectResponse
    from starlette.routing import Route

    from claude_vm.control.service.page.app import FORM, INTERNAL, form, refusal, render

    async def drawn(
        request: Request,
        caller: api.Caller,
        problem: Mapping[str, str] | None = None,
        echoed: tuple[str, Mapping[str, str], str] | None = None,
        holding: str = "",
    ) -> Response:
        answer = await page.api.dispatch(api.Request(setup.TASKS, {}), caller)
        tasks, notice, done = shown(answer, problem)
        asking = secrets.token_hex(8)
        if echoed is not None:
            name, values, asking = echoed
            tasks = [replace(one, answers=values) if one.task.name == name else one for one in tasks]
        listed = await page.api.dispatch(api.Request(controls.DEVICES, {}), caller)
        context = {"ceremony": "", "title": "Set up", "tasks": tasks, "notice": notice, "done": done}
        context |= {"approvers": approvers(listed), "holding": holding}
        context |= {"request_id": asking, "push_key": page.push_key or ""}
        return await render(request, "setup.html", context, active="setup", code=400 if problem else 200)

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
        return "" if outcome == ADMITTED else UNFIT.format(message=message)

    async def replaced(caller: api.Caller, name: str, asking: str) -> str:
        params = {credentials.NAME: name, jobs.REQUEST_ID: asking}
        said = (await page.api.dispatch(api.Request(credentials.REPLACE, params), caller)).get("error")
        if not isinstance(said, Mapping):
            return ""
        facts = said.get("data")
        if isinstance(facts, Mapping) and facts.get("code") == approvals.REQUIRED:
            return KEY_WAITS.format(approval=facts.get(approvals.APPROVAL))
        message = said.get("message")
        return UNSPENT.format(message=message if isinstance(message, str) else "no answer")

    async def heard(job: str) -> tuple[str, str] | None:
        async with contextlib.aclosing(page.jobs.follow(job)) as following:
            return await verdict(following)

    async def checked(caller: api.Caller, key: str) -> str:
        asked = {jobs.REQUEST_ID: secrets.token_hex(8)}
        answer = await page.api.dispatch(api.Request(names.CHECK_API_KEY, asked), caller)
        result, said = answer.get("result"), answer.get("error")
        job = result.get("id") if isinstance(result, Mapping) else None
        if not isinstance(job, str):
            message = said.get("message") if isinstance(said, Mapping) else None
            return UNSTARTED.format(message=message if isinstance(message, str) else "no job")
        try:
            await page.holder.input(job, apikey.INPUT, key)
            outcome = ADMITTED
        except api.Refused as error:
            outcome = error.code
        except Exception as error:
            outcome = INTERNAL
            if page.fault is not None:
                page.fault(INPUT_PUT, error)
        await page.act(caller, INPUT_PUT, outcome, apikey.INPUT if outcome == ADMITTED else None)
        if outcome != ADMITTED:
            return UNHANDED.format(message=refusal(outcome)["message"])
        try:
            verdict = await asyncio.wait_for(heard(job), CHECKS)
        except TimeoutError:
            return LATE.format(seconds=CHECKS)
        if verdict is None:
            return UNANSWERED
        return "" if verdict[0] == apikey.ACCEPTED else verdict[1] or UNANSWERED

    async def settled(request: Request, caller: api.Caller, task: setup.Task, given: dict[str, str]) -> Response:
        asking = given.pop(REQUEST)
        if not REQUESTS.fullmatch(asking):
            return refused(400)
        before = await page.api.dispatch(api.Request(setup.TASKS, {}), caller)
        result = before.get("result")
        lines = result.get("tasks") if isinstance(result, Mapping) else None
        answers = {str(one.get("task")): kept(one) for one in lines or () if isinstance(one, Mapping)}
        held = answers.get(task.name, {})
        waits: list[str] = []
        problems: list[str] = []
        for one in setup.asked(task, answers):
            value, before = given.get(one.name), held.get(one.name)
            if value is None or value == before or (before is None and value in ("", one.default)):
                continue
            if value and one.shape is not None and not one.shape.fullmatch(value):
                problems.append(UNSHAPED.format(label=one.label))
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
            marked = await page.api.dispatch(api.Request(setup.ANSWER, {"task": task.name}), caller)
            said = marked.get("error")
            if not isinstance(said, Mapping):
                return RedirectResponse("/setup", 303)
            problems.append(UNKEPT.format(label=task.title, message=said.get("message")))
        echoed = None if problems else (task.name, {name: given[name] for name in given if name != "task"}, asking)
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
        secret, asking = given.pop(SECRET, ""), given.pop(REQUEST, "")
        handing, due = task.secret is not None and given.get("way") == task.secret[0], False
        if task.secret is not None and not REQUESTS.fullmatch(asking):
            return refused(400)
        if handing and task.secret is not None:
            kind = None if caller.device is None else await page.admission.kind(caller.device)
            if kind is None or not {PUT, INPUT_PUT} <= DEVICE_METHODS[kind]:
                return refused(403)
            name, replacing = task.secret[1], f"{asking}.{task.secret[1]}"
            if not secret:
                return await drawn(request, caller, {task.name: PASTE})
            if setup.foreign(secret):
                return await drawn(request, caller, {task.name: FOREIGN})
            if not credentials.fits(name, secret):
                unfit = UNFIT.format(message=refusal("secret.value")["message"])
                return await drawn(request, caller, {task.name: unfit})
            due = page.ready is not None and await page.ready(caller, name, replacing)
            if not due:
                problem = await replaced(caller, name, replacing)
                if problem:
                    echoed = (task.name, {one: given[one] for one in given if one != "task"}, asking)
                    return await drawn(request, caller, {task.name: problem}, echoed)
            problem = await checked(caller, secret)
            if problem:
                return await drawn(request, caller, {task.name: problem})
        answer = await page.api.dispatch(api.Request(setup.ANSWER, given), caller)
        said = answer.get("error")
        if isinstance(said, Mapping):
            return await drawn(request, caller, {task.name: f"Not kept: {said.get('message')}."})
        if handing and task.secret is not None:
            problem = await replaced(caller, task.secret[1], f"{asking}.{task.secret[1]}") if due else ""
            problem = problem or await handed(caller, task.secret[1], secret)
            if problem:
                return await drawn(request, caller, {task.name: problem})
        if task.name == setup.GITHUB and given["way"] == setup.SIGN_IN:
            return await signed(request, caller, task)
        return RedirectResponse("/setup", 303)

    async def signed(request: Request, caller: api.Caller, task: setup.Task) -> Response:
        answer = await page.api.dispatch(api.Request(setup.TASKS, {}), caller)
        if not setup.unsigned(answer.get("result")):
            return RedirectResponse("/setup", 303)
        asked = {setup.SIGN_IN: True, jobs.REQUEST_ID: secrets.token_hex(16)}
        answer = await page.api.dispatch(api.Request(names.RENEW_GITHUB, asked), caller)
        job, error = screens._job(answer), screens._mapping(answer.get("error"))
        if job:
            return RedirectResponse(runs.path(job), 303)
        message = screens._text(error.get("message"), screens.LINE_MOST) or "no answer"
        return await drawn(request, caller, {task.name: UNSIGNED.format(message=message)}, holding=runs.holding(answer))

    return [Route("/setup", listed, methods=["GET"]), Route("/setup", answered, methods=["POST"])]
