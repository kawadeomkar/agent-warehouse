"""inbox.read, lib/claude_vm/control/service/inbox.py: the page's one read of what waits for a person
(docs/architecture/engine/11-control.md §16.11; card B3).

Each section comes from its own producer over one store: an agent's create waiting for its approval, a sign-in that
signins.start began and its job moved to waiting, a status read's report with one of its problems dismissed, and the
setup list of a new controller. The answer holds each once, the dismissed problem and the tasks not left out, and its
counts are its sections'. An agent's device is refused the method by admission, which is ADMITTED's row in
test_control_grants.py, not a case here.
"""

from __future__ import annotations

import functools
import tempfile
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest
from test_control_schedule import _found
from test_control_signins import AGENT, LAPTOP, Gated, _code, _polled, _service

from claude_vm.control import names
from claude_vm.control.job import main
from claude_vm.control.names import Role
from claude_vm.control.service import api, approvals, attention, inbox, jobs, setup
from claude_vm.status import model


def _unread() -> dict[str, Any]:
    """_found's fleet with a VM Proxmox did not answer for too, whose item is of level unread, which the inbox leaves
    out."""
    found: dict[str, Any] = _found()
    found["localhost"]["fleet"]["vms"].append({"name": "gamma", "vmid": 103, "read": True, "config": {}})
    return found


REPORT = model.status_report(_unread(), read_at="12:00", now=1000)
READ = jobs.Plan(lambda arguments: {}, lambda arguments: ["read"])


class _Documents:
    async def read(self, job: str) -> Mapping[str, object]:
        return {"pve": REPORT}


async def _sealed() -> bool:
    return True


async def _unheld() -> None:
    return None


async def _uncounted() -> int | None:
    return None


async def _unacted(caller: api.Caller, method: str, outcome: str, subject: str | None) -> None:
    raise AssertionError("a read audits nothing")


async def _unremoved(name: str) -> None:
    raise AssertionError("a read removes nothing")


async def _read(ctx: main.Context) -> str:
    return "succeeded"


@pytest.fixture
def short() -> Iterator[Path]:
    """A folder short enough for the key holder stand-in's socket."""
    with tempfile.TemporaryDirectory(prefix="b3-", dir="/tmp") as folder:
        yield Path(folder)


def _page(device: str) -> api.Caller:
    return api.Caller(frozenset({inbox.READ, approvals.WAITING}), None, Role.SERVICE, device)


@pytest.mark.anyio
async def test_the_inbox_holds_each_thing_that_waits_once_leaves_the_dismissed_out_and_counts_its_sections(
    tmp_path: Path, short: Path
) -> None:
    """A computer's page reads the approval that waits as approval.list gives it, the waiting sign-in by its machine,
    job and expiry alone from its start's end to its expiry, the problems and to-dos but the one dismissed (no unread
    line), and the setup tasks not started or with a problem, writing nothing; a device that is no computer reads the
    same but no approval. Past approvals.LISTED_MOST waiting, the approvals' count stops there, said capped."""
    gated = Gated()
    gated.gates["start-before"].clear()
    kinds = {**gated.works(), names.READ_STATUS: _read}
    async with _service(tmp_path, short, None, kinds, approving=True) as service:
        assert service.approving is not None
        asked = {"names": ["alpha"], "start": True, "request_id": "create-1"}
        waits = _code(await service.api.dispatch(api.Request("deploy", asked), AGENT))
        assert isinstance(waits, dict) and waits["code"] == approvals.REQUIRED, waits
        attempt, start = await service.started()
        starting = await service.signins.waiting()
        gated.opened()
        shown = await service.until(attempt, "waiting")
        reading = service.jobs.operation(names.READ_STATUS, None, READ)
        read = await reading.handler({jobs.REQUEST_ID: "read-1"}, LAPTOP)
        assert isinstance(read, dict), read

        async def landed() -> bool:
            return await service.jobs.state(str(read["id"])) == "succeeded"

        assert await _polled(landed)
        listed = attention.Attention(service.store, _Documents(), _sealed)
        items = await listed.items()
        problems = [item for item in items if item.line["level"] == "problem" and item.kind != attention.SEALED]
        assert problems, [item.line for item in items]
        assert await listed.dismiss(problems[0].kind, problems[0].machine)
        tasks = setup.Setup(service.store, _unacted, _unheld, _uncounted, _unremoved)
        operation = inbox.operation(service.approving.waiting, service.signins.waiting, listed.items, tasks.listed)
        waiting = next(one for one in service.approving.operations(service.jobs) if one.method == approvals.WAITING)
        served = api.Api("3.1.0", (operation, waiting))
        audited = await service.rows("SELECT count(*) FROM audit")
        laptop = (await served.dispatch(api.Request(inbox.READ, {}), _page("laptop1")))["result"]
        agent = (await served.dispatch(api.Request(inbox.READ, {}), _page("agent1")))["result"]
        approval_list = (await served.dispatch(api.Request(approvals.WAITING, {}), _page("laptop1")))["result"]
        unchanged = await service.rows("SELECT count(*) FROM audit")
        setup_listed = (await tasks.listed())["tasks"]
        service.now[0] = int(shown["expires_at"])
        lapsed = (await served.dispatch(api.Request(inbox.READ, {}), _page("laptop1")))["result"]
        for number in range(2, approvals.LISTED_MOST + 2):
            again = api.Request("deploy", {**asked, "request_id": f"create-{number}"})
            more = _code(await service.api.dispatch(again, AGENT))
            assert isinstance(more, dict) and more["code"] == approvals.REQUIRED, more
        pending = await service.rows("SELECT count(*) FROM approvals WHERE state = 'pending'")
        crowded = (await served.dispatch(api.Request(inbox.READ, {}), _page("laptop1")))["result"]
        offering = setup.Setup(service.store, _unacted, _unheld, _uncounted, _unremoved, notifies=True)
        on = '{"answers":{"on":"on"}}'
        await service.store.write(functools.partial(setup._keep, setup.NOTIFICATIONS, on, 0, device="laptop1"))
        offer = inbox.operation(service.approving.waiting, service.signins.waiting, listed.items, offering.listed)
        offered = api.Api("3.1.0", (offer,))
        told, untold = [
            (await offered.dispatch(api.Request(inbox.READ, {}), _page(device)))["result"]
            for device in ("laptop1", "agent1")
        ]
    assert isinstance(laptop, dict) and isinstance(agent, dict) and isinstance(approval_list, dict), (laptop, agent)
    assert audited == unchanged
    assert laptop["approvals"] == approval_list["approvals"]
    assert [item["approval"] for item in laptop["approvals"]] == [waits["approval"]]
    assert laptop["waiting"] == [{"machine": "alpha", "job_id": start, "expires_at": shown["expires_at"]}]
    dismissed = dict(problems[0].line)
    assert dismissed in REPORT["attention"]
    todo = [attention.line("problem", attention.SEALED_SAID)]
    todo += [line for line in REPORT["attention"] if line != dismissed and line["level"] in {"problem", "todo"}]
    assert sorted(laptop["todo"], key=repr) == sorted(todo, key=repr)
    assert {line["level"] for line in laptop["todo"]} == {"problem", "todo"}
    assert "unread" in {line["level"] for line in REPORT["attention"]}
    left = {setup.Status.NOT_STARTED, setup.Status.PROBLEM}
    assert {task["status"] for task in setup_listed} - left, setup_listed
    assert laptop["setup"] == [
        {"task": task["task"], "status": task["status"]} for task in setup_listed if task["status"] in left
    ]
    sections = {"approvals": 1, "waiting": 1, "todo": len(todo), "setup": len(laptop["setup"])}
    assert laptop["counts"] == {**sections, "total": sum(sections.values())}
    unasked = {**sections, "approvals": 0, "total": sum(sections.values()) - 1}
    assert agent == {**laptop, "approvals": [], "counts": unasked}
    assert lapsed["waiting"] == [] and lapsed["counts"]["waiting"] == 0
    assert starting == [] and laptop["capped"] is False
    assert pending == [(approvals.LISTED_MOST + 1,)]
    assert crowded["counts"]["approvals"] == approvals.LISTED_MOST and crowded["capped"] is True
    offered_left = {"task": setup.NOTIFICATIONS, "status": setup.Status.NOT_STARTED}
    assert [task for task in untold["setup"] if task not in told["setup"]] == [offered_left]
    assert told["counts"]["setup"] == untold["counts"]["setup"] - 1
