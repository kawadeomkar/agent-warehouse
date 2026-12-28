"""Search, /search: the machines, the operations and the fleet-wide settings whose words hold what a person typed,
each a link to its own screen, drawn as a page or answered as the palette's JSON where asked for it; each list read
only where the session may ask its method now, so that a search writes no refusal, and the words typed kept nowhere
(docs/architecture/engine/11-control.md §16.11)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from claude_vm.control.service import api
from claude_vm.control.service import settings as kept
from claude_vm.control.service.page import fleetwide, operations, screens, shell

if TYPE_CHECKING:
    from starlette.requests import Request
    from starlette.responses import Response
    from starlette.routing import Route

    from claude_vm.control.service.page.app import Page

SEARCH: Final = "/search"
JSON: Final = "application/json"
MOST: Final = 8
DESTROY: Final = "destroy"
READS: Final = (screens.STATUS, kept.SHOWN)
VM, DELETE, OPERATION, SETTING = "vm", "delete", "operation", "setting"

Caller = Callable[["Request"], Awaitable[api.Caller | None]]


@dataclass(frozen=True)
class Found:
    """One result: its title and the line under it, the path it links ("" where none may be made), what that path is
    made of (a machine's host and name, an operation's method or a setting's name), and an operation's command line's
    form and whether that line is whole."""

    title: str
    sub: str
    href: str
    host: str = ""
    name: str = ""
    line: str = ""
    whole: bool = False


@dataclass(frozen=True)
class Group:
    """A group of results under its name, its kind (VM, DELETE, OPERATION or SETTING), at most MOST of them."""

    name: str
    kind: str
    results: tuple[Found, ...]


def reading(caller: api.Caller) -> tuple[str, ...]:
    """The methods of READS a search reads as caller: those it may ask now (shell.may)."""
    return tuple(method for method in READS if shell.may(caller, method))


def results(
    q: str,
    caller: api.Caller,
    registry: Mapping[str, api.Operation],
    answers: Mapping[str, Mapping[str, object]],
    now: float,
) -> tuple[Group, ...]:
    """What q, case-folded, finds for caller: the machines of the status answer, the Delete of each deletable one where
    caller may ask destroy, the operations of registry operations.listed gives it, and the settings of the settings
    answer, each answer used only where caller may ask its method; the groups that hold none left out."""
    wanted = q.casefold()
    if not wanted:
        return ()
    status = answers.get(screens.STATUS) if shell.may(caller, screens.STATUS) else None
    fleet = screens.fleet(status, now).groups if status is not None else ()
    machines = [one for group in fleet for one in group.machines]
    vms = [one for one in machines if wanted in one.name.casefold() or wanted in one.host.casefold()]
    doomed = [one for one in machines if one.deletable and wanted in f"delete {one.name} {one.host}".casefold()]
    groups = [
        Group("VMs", VM, tuple(_machine(one) for one in vms[:MOST])),
        Group("Actions", DELETE, tuple(_delete(one) for one in doomed[:MOST] if shell.may(caller, DESTROY))),
        Group("Operations", OPERATION, _operations(wanted, caller, registry)),
        Group("Settings", SETTING, _settings(q, answers.get(kept.SHOWN) if shell.may(caller, kept.SHOWN) else None)),
    ]
    return tuple(group for group in groups if group.results)


def _machine(machine: screens.Machine) -> Found:
    sub = f"{machine.host} · {machine.state}"
    href = screens.path(machine.host, machine.name) if machine.linked else ""
    return Found(machine.name, sub, href, machine.host, machine.name)


def _delete(machine: screens.Machine) -> Found:
    href = screens.delete_path(machine.name, machine.host)
    return Found(f"Delete {machine.name}", machine.host, href, machine.host, machine.name)


def _operations(wanted: str, caller: api.Caller, registry: Mapping[str, api.Operation]) -> tuple[Found, ...]:
    here = operations.listed(registry, caller)[0]
    found = [one for one in here if wanted in one.method.casefold() or wanted in one.about.casefold()]
    return tuple(
        Found(one.method, one.about, operations.path(one.method), name=one.method, line=one.line, whole=one.whole)
        for one in found[:MOST]
    )


def _settings(q: str, answer: Mapping[str, object] | None) -> tuple[Found, ...]:
    result = None if answer is None else answer.get("result")
    held = result.get("settings") if isinstance(result, Mapping) else None
    if not isinstance(held, Mapping):
        return ()
    found = [(group.label, one) for group in fleetwide.groups(held, q) for one in group.settings]
    return tuple(
        Found(one.name, label, fleetwide.settings_path(one.name), name=one.name) for label, one in found[:MOST]
    )


def answered(q: str, groups: tuple[Group, ...]) -> dict[str, object]:
    """The palette's JSON of q's groups: each result's title, sub and href, and an operation's line and whole."""
    return {
        "q": q,
        "groups": [
            {
                "name": group.name,
                "results": [
                    {
                        "title": one.title,
                        "sub": one.sub,
                        "href": one.href,
                        **({"line": one.line, "whole": one.whole} if group.kind == OPERATION else {}),
                    }
                    for one in group.results
                ],
            }
            for group in groups
        ],
    }


def routes(page: Page, caller_of: Caller, clock: Callable[[], float]) -> list[Route]:
    """GET /search, served to a session's caller alone: the page, or the palette's JSON where Accept asks for JSON
    alone, every list read through the API's one dispatch as that caller."""
    from starlette.responses import JSONResponse, PlainTextResponse, RedirectResponse
    from starlette.routing import Route

    from claude_vm.control.service.page.app import render

    async def searched(request: Request) -> Response:
        scripted = request.headers.get("accept") == JSON
        caller = await caller_of(request)
        if caller is None:
            return PlainTextResponse("Not admitted.\n", 401) if scripted else RedirectResponse("/signin", 303)
        q = fleetwide.found(request.query_params)[0]
        answers = {method: await shell.read(page.api, caller, method) for method in (reading(caller) if q else ())}
        groups = results(q, caller, page.api.operations, answers, clock())
        if scripted:
            return JSONResponse(answered(q, groups))
        said = {"ceremony": "", "title": "Search", "q": q, "groups": groups}
        return await render(request, "search.html", said, active="search")

    return [Route(SEARCH, searched, methods=["GET"])]
