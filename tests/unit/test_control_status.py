"""aw status at a controller's client (docs/architecture/engine/11-control.md §16.11, card L21b): the controller's own
operation, control/job/status_read.py's SHOWN, answers from the newest status read jobs' documents, each host's newest
that landed a read with when it was read, starting no read; the client, control/client/status.py, draws what it answers
as aw status draws a report, each host's saying how long ago it was read, and with --json gives status/hosts.py's
document with each row's age, its keys ones a release never removes.
"""

from __future__ import annotations

import io
import json
import re
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import test_control_schedule as scheduled

from claude_vm.cli import status_inputs
from claude_vm.control import names
from claude_vm.control.client import remote, state, transport
from claude_vm.control.client import status as client
from claude_vm.control.job import status_read
from claude_vm.control.names import Role
from claude_vm.control.service import api, store
from claude_vm.schema.words import EXITS, STATUS_EXITS, VERBS
from claude_vm.status import model
from claude_vm.tui import status as status_view

NEWEST, OLDER, OLDEST, FAILED = "000000000000000c", "000000000000000b", "000000000000000a", "000000000000000d"
CONTROLLER = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
ASKER = api.Caller(frozenset({status_read.SHOWN}), role=Role.BRIDGE, device="laptop1")
KEPT = (
    "attention",
    "capacity",
    "controller",
    "counts",
    "exit",
    "fleet_pending",
    "goldens",
    "hosts",
    "live",
    "now",
    "others",
    "proxmox",
    "read_at",
    "sections",
    "settings",
    "storages",
    "template",
    "title",
    "vms",
    "age_seconds",
)
KEPT_HOSTS = ("name", "current", "exit", "failed", "report", "age_seconds")
KEPT_ROWS = ("host", "age_seconds")


def _report(now: float) -> dict[str, Any]:
    return model.status_report(scheduled._found(), read_at="2026-12-16 10:00 UTC", now=now)


def _body(host: str, report: Mapping[str, object], landed: bool = True) -> str:
    said = {"format": status_read.FORMAT, "host": host, "read_at": {} if landed else None, "report": report}
    return json.dumps(said)


async def _ended(opened: store.Store, job: str, ended: int, state_: str = "succeeded", kind: str = "") -> None:
    await opened.write(
        lambda connection: connection.execute(
            "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at, ended_at) "
            "VALUES (?, ?, ?, ?, '{}', 0, ?)",
            (job, kind or names.READ_STATUS, state_, job, ended),
        )
    )


def _code(reply: Mapping[str, Any]) -> object:
    return reply["error"]["data"]["code"]


@pytest.mark.anyio
async def test_the_controller_answers_each_host_s_newest_landed_document_with_when_it_was_read_and_starts_no_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Of the newest read jobs that succeeded, each host of the newest's is its newest document that landed a read
    (read when its report was made), else the newest's unread line (read when that job ended); a host only an older
    read had, a failed read and another kind's job are not read; nothing is written; --set is refused; a document
    past what an answer holds is its unread line."""
    folder = tmp_path / "jobs"
    lab_new, lab_old, far = _report(1090.0), _report(890.0), _report(990.0)
    written = {
        NEWEST: {"lab": _body("lab", lab_new), "far": _body("far", status_read.unread("not read: it hung"), False)},
        OLDER: {"far": _body("far", far), "gone": _body("gone", far)},
        OLDEST: {"lab": _body("lab", lab_old)},
        FAILED: {"lab": _body("lab", lab_old), "far": _body("far", lab_old)},
    }
    for job, documents in written.items():
        (folder / job).mkdir(parents=True)
        for host, body in documents.items():
            (folder / job / status_read.document(host)).write_text(body)
    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        served = api.Api("3.1.0", (status_read.shown(opened, status_read.Documents(folder), lambda: 1200.0),))
        empty = await served.dispatch(api.Request(status_read.SHOWN, {}), ASKER)
        for job, ended in ((OLDEST, 900), (OLDER, 1000), (NEWEST, 1100)):
            await _ended(opened, job, ended)
        await _ended(opened, FAILED, 1150, "failed")
        await _ended(opened, "000000000000000e", 1160, kind=names.DEPLOY)
        before = await opened.read(lambda connection: connection.execute("SELECT * FROM jobs").fetchall())
        reply = await served.dispatch(api.Request(status_read.SHOWN, {"names": ["alpha"], "json": True}), ASKER)
        refused = await served.dispatch(api.Request(status_read.SHOWN, {"set": ["vm_cores=4"]}), ASKER)
        after = await opened.read(lambda connection: connection.execute("SELECT * FROM jobs").fetchall())
        monkeypatch.setattr(status_read, "SHOWN_MOST", 64)
        small = await served.dispatch(api.Request(status_read.SHOWN, {}), ASKER)
    assert empty == {"result": {"now": 1200.0, "read_job": None, "hosts": {}}}
    assert reply["result"] == {
        "now": 1200.0,
        "read_job": NEWEST,
        "hosts": {
            "far": {"read_job": OLDER, "read_at": 990.0, "report": json.loads(json.dumps(far))},
            "lab": {"read_job": NEWEST, "read_at": 1090.0, "report": json.loads(json.dumps(lab_new))},
        },
    }
    assert before == after and _code(refused) == status_read.UNSET
    unsent = status_read.unread(status_read.UNSENT.format(most=64))
    assert {host: one["report"] for host, one in small["result"]["hosts"].items()} == {"far": unsent, "lab": unsent}
    assert client.SHOWN == status_read.SHOWN and "status" in VERBS


def _answer(**hosts: tuple[float, Mapping[str, object]]) -> dict[str, object]:
    said = {
        host: {"read_job": NEWEST, "read_at": at, "report": json.loads(json.dumps(report))}
        for host, (at, report) in hosts.items()
    }
    return {"now": 1300.0, "read_job": NEWEST, "hosts": said}


def _drawn(answer: object, **values: object) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    got = client.drawn(answer, values, CONTROLLER, out, err)
    return got, out.getvalue(), err.getvalue()


def test_one_host_s_documents_are_drawn_as_aw_status_draws_its_report_with_how_long_ago_it_was_read() -> None:
    """The report's every line as aw status prints it at a computer, its title saying how long ago it was read and its
    reading line which read it is; the same exit; with --json status/hosts.py's document, each key KEPT there, each
    row's age."""
    report = _report(1000.0)
    got, out, err = _drawn(_answer(lab=(1000.0, report)))
    computer = status_view.status_text(report, False, lines=status_inputs.lines("")).splitlines()
    said = out.splitlines()
    assert (got, err) == (report["exit"], "") and report["exit"] == 1
    assert said[0] == f"{report['title']} · read 5 m ago"
    assert [line for line in said[1:] if line in computer[1:]] == computer[1:]
    assert f"read 5 m ago by the controller's status read, job {NEWEST}" in said
    got, out, _ = _drawn(_answer(lab=(1000.0, report)), json=True)
    whole = json.loads(out)
    assert got == report["exit"] and set(KEPT) <= set(whole) and set(report) <= set(whole)
    assert [set(KEPT_HOSTS) <= set(row) for row in whole["hosts"]] == [True]
    assert whole["age_seconds"] == whole["hosts"][0]["age_seconds"] == 300
    assert whole["vms"] and whole["attention"]
    for key in client.ROWS:
        assert all(set(KEPT_ROWS) <= set(row) and row["age_seconds"] == 300 for row in whole[key])
    assert whole["controller"] == {"name": CONTROLLER, "read_job": NEWEST, "now": 1300.0}
    assert whole["hosts"][0]["report"]["vms"] == [{**vm, "age_seconds": 300} for vm in report["vms"]]


def test_several_hosts_each_say_their_age_and_names_only_and_host_choose_as_at_a_computer() -> None:
    """Several hosts: each its block, its title its host and its age, an unread host's line its own; --json's hosts and
    rows each with their host and age. Names keep their VMs and items (a name no host holds said unread), --only its
    sections, --host its host or a refusal; no read yet, an answer of another form, and a document status cannot
    draw are each one line."""
    report = _report(1000.0)
    got, out, _ = _drawn(_answer(lab=(1000.0, report), far=(-2300.0, status_read.unread("not read: it hung"))))
    blocks = [line for line in out.splitlines() if line.startswith(("lab · ", "far · "))]
    assert blocks == ["far · not read · read 1 h ago", "lab · pve, Proxmox VE 9.1 · 2 VMs · read 5 m ago"]
    reading = f"read by the controller's status reads, the newest job {NEWEST}"
    assert got == 1 and out.splitlines()[-1] == reading
    _, out, _ = _drawn(_answer(lab=(1000.0, report), far=(1250.0, report)), json=True)
    whole = json.loads(out)
    assert sorted((row["name"], row["age_seconds"]) for row in whole["hosts"]) == [("far", 50), ("lab", 300)]
    assert sorted({(vm["host"], vm["age_seconds"]) for vm in whole["vms"]}) == [("far", 50), ("lab", 300)]
    assert whole["age_seconds"] == 300
    got, out, _ = _drawn(_answer(lab=(1000.0, report)), names=["alpha"], json=True)
    whole = json.loads(out)
    assert [vm["name"] for vm in whole["vms"]] == ["alpha"] and {item["vm"] for item in whole["attention"]} <= {"alpha"}
    got, out, _ = _drawn(_answer(lab=(1000.0, report)), names=["ghost"], json=True)
    ghost = [item for item in json.loads(out)["attention"] if item["vm"] == "ghost"]
    assert got == 2 and [item["text"] for item in ghost] == ["no VM tagged agent-warehouse is named ghost"]
    assert ghost[0]["command"] == "aw status lists every VM this project created"
    _, out, _ = _drawn(_answer(lab=(1000.0, report)), only="vms,access", json=True)
    assert json.loads(out)["sections"] == ["vms", "access"]
    assert _drawn(_answer(lab=(1000.0, report)), host="far") == (
        EXITS["refused"],
        "",
        "error: the controller's newest status read holds no host far: aw status shows each host it reads\n",
    )
    assert _drawn({"now": 1300.0, "read_job": None, "hosts": {}})[::2] == (
        STATUS_EXITS["unread"],
        f"error: the controller {CONTROLLER} holds no status read yet: its read job reads every host on its schedule,"
        " and aw status shows the newest once one has\n",
    )
    assert _drawn({"now": "soon", "hosts": {}})[0] == STATUS_EXITS["failed"]
    for odd in ({"vms": "not a list", "title": "x"}, {"attention": [{"level": "grave"}]}, {"exit": "0"}):
        got, out, _ = _drawn(_answer(lab=(1000.0, {**report, **odd})), json=True)
        assert (got, json.loads(out)["attention"][0]["text"]) == (2, client.NOT_STATUS)


def test_every_string_the_controller_sent_is_drawn_one_line_of_plain_text() -> None:
    """A VM's name and an item's text holding an escape sequence, a newline and a bidi character are drawn each one
    line with none of them, on screen and in --json."""
    report = _report(1000.0)
    report["vms"][0]["name"] = "alpha\x1b[2J\nrm -rf‮"
    report["attention"][0]["text"] = "line one\x1b]0;title\x07\nline two"
    _, out, _ = _drawn(_answer(lab=(1000.0, report)))
    _, said, _ = _drawn(_answer(lab=(1000.0, report)), json=True)
    for drawn in (out, json.dumps(json.loads(said), ensure_ascii=False)):
        assert not re.search("[\x00-\x08\x0b-\x1f\x7f‪-‮]", drawn.replace("\n", ""))
    assert "line one line two" in out


class Fake:
    """A session stood in: SHOWN's call recorded and answered by answer (raised where an exception)."""

    def __init__(self, answer: object) -> None:
        self.answer, self.calls, self.closed, self.ended = answer, [], False, False

    def call(self, method: str, params: Mapping[str, object]) -> object:
        self.calls.append((method, dict(params)))
        if isinstance(self.answer, BaseException):
            raise self.answer
        return self.answer

    def close(self) -> None:
        self.closed = True

    def end(self) -> None:
        self.ended = True


def _asked(
    tmp_path: Path, session: Fake | BaseException, values: Mapping[str, object], **run: object
) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()

    def connect(controller: state.Controller, folder: Path) -> Fake:
        if isinstance(session, BaseException):
            raise session
        return session

    words = SimpleNamespace(**{"detach": False, "detached_run": False, "set": (), "verbosity": 0, **run})
    controller = state.Controller(CONTROLLER, "ctl.example", "laptop1", tmp_path)
    got = remote.asked(controller, tmp_path, VERBS["status"], words, values, connect=connect, out=out, err=err)
    return got, out.getvalue(), err.getvalue()


def test_status_at_a_client_is_one_call_of_the_controller_s_status_and_each_end_is_one_line(tmp_path: Path) -> None:
    """remote.asked hands status to the client's own: one call of SHOWN with the words given, the session closed, the
    report drawn with its exit; a refusal (1), a connection lost or never made (3) and a Ctrl-C (130) one line each."""
    report = _report(1000.0)
    session = Fake(_answer(lab=(1000.0, report)))
    got, out, err = _asked(tmp_path, session, {"names": ["alpha"], "only": None, "json": False}, set=("vm_cores=4",))
    assert (got, err) == (report["exit"], "") and out.startswith(report["title"])
    assert session.calls == [(status_read.SHOWN, {"names": ["alpha"], "set": ["vm_cores=4"]})] and session.closed
    refused = transport.Answered(status_read.UNSET, status_read.SHOWN_REFUSALS[status_read.UNSET].message, {})
    message = status_read.SHOWN_REFUSALS[status_read.UNSET].message
    said = f"error: the controller refused aw status: {message}\n"
    assert _asked(tmp_path, Fake(refused), {}) == (EXITS["refused"], "", said)
    lost = _asked(tmp_path, Fake(transport.Lost("it hung up")), {})
    unreached = _asked(tmp_path, transport.Lost("no route"), {})
    assert (lost[0], unreached[0]) == (STATUS_EXITS["failed"], STATUS_EXITS["failed"])
    unreachable = f"error: the controller {CONTROLLER} cannot be reached at ctl.example: it hung up."
    assert lost[2] == unreachable + " Nothing was asked of it\n"
    interrupted = Fake(KeyboardInterrupt())
    assert _asked(tmp_path, interrupted, {}) == (STATUS_EXITS["cancelled"], "", "aw status: interrupted\n")
    assert interrupted.ended
