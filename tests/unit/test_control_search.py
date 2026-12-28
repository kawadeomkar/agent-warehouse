"""Search, page/search.py and templates/search.html (docs/architecture/engine/11-control.md §16.11): the machines,
operations and fleet-wide settings a q finds, each linked by its screen's maker, as a page and as the palette's JSON,
a machine's printed words text on both; listed, read and linked only where the session may ask their method now, its
seat's and, while a rebuild's review is owed, the review's alone, so that a search writes no refusal.
"""

from __future__ import annotations

import urllib.parse
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st
from test_control_screens import NOW, _fleet, _vm
from test_control_shell import _world

from claude_vm.control.names import Role
from claude_vm.control.service import admission, api
from claude_vm.control.service import settings as kept
from claude_vm.control.service.page import fleetwide, operations, screens, search
from claude_vm.schema import printer
from claude_vm.schema.words import VERBS

PRINTED = '<img src=x onerror="go()">'
SCRIPTED = {"accept": "application/json"}


class _Found(HTMLParser):
    """The groups of a page's main region by their headings, each result's link and title, the field q's value, and
    every tag drawn there."""

    def __init__(self) -> None:
        super().__init__()
        self.main = False
        self.groups: dict[str, list[tuple[str | None, str]]] = {}
        self.q: str | None = None
        self.tags: set[str] = set()
        self._heading: list[str] | None = None
        self._href: str | None = None
        self._title: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        given = dict(attrs)
        self.main = self.main or tag == "main"
        if not self.main:
            return
        self.tags.add(tag)
        if tag == "input" and given.get("name") == "q":
            self.q = given.get("value") or ""
        if tag == "h2":
            self._heading = []
        if tag == "li":
            self._href = None
        if tag == "a":
            self._href = given.get("href")
        if tag == "b":
            self._title = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "main":
            self.main = False
        if tag == "h2" and self._heading is not None:
            self.groups["".join(self._heading).strip()] = []
            self._heading = None
        if tag == "b" and self._title is not None:
            list(self.groups.values())[-1].append((self._href, "".join(self._title)))
            self._title = None

    def handle_data(self, data: str) -> None:
        for into in (self._heading, self._title):
            if into is not None:
                into.append(data)


def _found(body: str) -> _Found:
    found = _Found()
    found.feed(body)
    found.close()
    return found


@pytest.mark.anyio
async def test_a_search_finds_machines_operations_and_settings_as_a_page_and_as_json_each_linked_by_its_maker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each q answers the same groups on both roads, each link its screen's maker's; a machine's printed name is text
    on both, unlinked; no q draws the form alone, and a q past the field's length is clipped, never refused."""
    fleet = _fleet()
    fleet["hosts"]["pve"]["report"]["vms"].append(_vm(PRINTED, 109))
    asked = ("alpha", "logs", "vm_cores", "onerror")
    async with _world(tmp_path, monkeypatch, fleet) as world:

        async def answered(q: str, **more: str) -> Any:
            return await world.client.get(f"/search?{urllib.parse.urlencode({'q': q})}", headers=world.headers(**more))

        pages = {q: _found((await answered(q)).text) for q in asked}
        scripted = {q: (await answered(q, **SCRIPTED)).json() for q in asked}
        bare = _found((await world.client.get("/search", headers=world.headers())).text)
        long = await answered("a" * 200)
    for q in asked:
        listed = {
            group["name"]: [(one["href"] or None, one["title"]) for one in group["results"]]
            for group in scripted[q]["groups"]
        }
        assert scripted[q]["q"] == q and pages[q].groups == listed, q
    assert (screens.path("pve", "alpha"), "alpha") in pages["alpha"].groups["VMs"]
    assert (screens.delete_path("alpha", "pve"), "Delete alpha") in pages["alpha"].groups["Actions"]
    assert (operations.path("logs"), "logs") in pages["logs"].groups["Operations"]
    (logs,) = [one for group in scripted["logs"]["groups"] for one in group["results"] if one["title"] == "logs"]
    assert (logs["line"], logs["whole"]) == (operations.form_line("logs"), True)
    assert (fleetwide.settings_path("vm_cores"), "vm_cores") in pages["vm_cores"].groups["Settings"]
    assert pages["onerror"].groups == {"VMs": [(None, PRINTED)]} and "img" not in pages["onerror"].tags
    assert (bare.q, bare.groups) == ("", {})
    assert long.status_code == 200 and _found(long.text).q == "a" * fleetwide.FIND_MOST


LETTERS = st.sampled_from("alphve")


@pytest.mark.anyio
async def test_a_search_lists_reads_and_links_nothing_outside_the_session_s_seat_or_its_review(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Over the wired registry's operations, a caller of any methods and any review: the search asks only what the
    caller may ask now, finds the same with every answer given as with those, and lists the machines, their Delete,
    each operation and the settings exactly where that caller may ask their method."""
    async with _world(tmp_path, monkeypatch) as world:
        registry = dict(world.page.api.operations)
    every = frozenset(registry)
    answers = {screens.STATUS: {"result": _fleet()}, kept.SHOWN: {"result": {"settings": {"vm_cores": 4}}}}
    seats = st.sets(st.sampled_from(sorted(every))).map(frozenset)
    about = {method: printer.said(VERBS[one.verb].doc).casefold() for method, one in registry.items() if one.verb}
    callers = st.builds(lambda methods, review: api.Caller(methods, review=review), seats, st.none() | seats)

    @given(caller=callers, q=LETTERS)
    @example(caller=api.Caller(every, role=Role.SERVICE), q="a")
    @example(caller=api.Caller(every, role=Role.SERVICE, review=admission.REVIEWING), q="e")
    @example(caller=api.Caller(every, role=Role.SERVICE, review=frozenset()), q="a")
    @settings(deadline=None, max_examples=60)
    def holds(caller: api.Caller, q: str) -> None:
        may = {method for method in caller.methods if caller.review is None or method in caller.review}
        asked: list[str] = []

        def dispatch(method: str) -> dict[str, object]:
            asked.append(method)
            return answers[method]

        read = {method: dispatch(method) for method in search.reading(caller)}
        found = {group.kind: group.results for group in search.results(q, caller, registry, read, NOW)}
        assert set(asked) <= may
        assert {group.kind: group.results for group in search.results(q, caller, registry, answers, NOW)} == found
        assert (search.VM in found, search.SETTING in found) == (screens.STATUS in may, kept.SHOWN in may)
        assert (search.DELETE in found) == ({screens.STATUS, search.DESTROY} <= may)
        wanted = sorted(m for m in may if m in about and (q in m.casefold() or q in about[m]))
        made = [(one.name, one.href) for one in found.get(search.OPERATION, ())]
        assert made == [(method, operations.path(method)) for method in wanted[: search.MOST]]
        assert all(one.href == fleetwide.settings_path(one.name) for one in found.get(search.SETTING, ()))

    holds()
