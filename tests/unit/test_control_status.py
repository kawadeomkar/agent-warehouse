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
NEWEST_HOSTS = ("lab", "far", "odd")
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
UNTAKEN_VM = "agent-warehouse-4567abcd-0123-4567-89ab-0123456789ab"
KEPT_HOSTS = ("name", "current", "exit", "failed", "report", "age_seconds", "read_job")
KEPT_ROWS = ("host", "age_seconds")


def _report(now: float) -> dict[str, Any]:
    return model.status_report(scheduled._found(), read_at="2026-12-16 10:00 UTC", now=now)


def _body(host: str, report: Mapping[str, object], landed: bool = True) -> str:
    said = {"format": status_read.FORMAT, "host": host, "read_at": {} if landed else None, "report": report}
    return json.dumps(said)


async def _ended(
    opened: store.Store, job: str, ended: int, state_: str = "succeeded", hosts: tuple[str, ...] = ()
) -> None:
    given = json.dumps(status_read.arguments(dict.fromkeys(hosts, {})))
    kind = names.READ_STATUS if hosts else names.BUILD_IMAGES
    await opened.write(
        lambda connection: connection.execute(
            "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at, ended_at)"
            " VALUES (?, ?, ?, ?, ?, 0, ?)",
            (job, kind, state_, job, given, ended),
        )
    )


def _code(reply: Mapping[str, Any]) -> object:
    return reply["error"]["data"]["code"]


def _size(report: Mapping[str, object]) -> int:
    return len(json.dumps(report, separators=(",", ":")))


@pytest.mark.anyio
async def test_the_controller_answers_each_host_s_newest_landed_document_with_when_it_was_read_and_starts_no_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Of the newest read jobs that succeeded, each host the newest was asked is its newest document of a job asked it
    that landed a read (read when its report was made), else the newest's unread line; a read that failed since is
    answered with its hosts' lines; a host no job was asked, another kind's job and a document of no finite number are
    not read; no folder is read once every host has landed; nothing is written; --set is refused; a document past what
    the answer holds for a host, or past what is left of it, is its unread line, each said so."""
    folder = tmp_path / "jobs"
    lab_new, lab_old, far = _report(1090.0), _report(890.0), _report(990.0)
    hung = status_read.unread("not read: it took longer than 60 s")
    written = {
        NEWEST: {
            "lab": _body("lab", lab_new),
            "far": _body("far", status_read.unread("not read: it hung"), False),
            "stray": _body("stray", far),
        },
        OLDER: {"far": _body("far", far), "gone": _body("gone", far)},
        OLDEST: {"lab": _body("lab", lab_old), "far": _body("far", lab_old)},
        FAILED: {"lab": _body("lab", hung, False), "far": _body("far", hung, False)},
    }
    for job, documents in written.items():
        (folder / job).mkdir(parents=True)
        for host, body in documents.items():
            (folder / job / status_read.document(host)).write_text(body)
    (folder / NEWEST / status_read.document("odd")).write_text(_body("odd", far).replace("990.0", "1e999", 1))
    read: list[str] = []
    bodies = status_read._bodies
    monkeypatch.setattr(status_read, "_bodies", lambda path, *rest: read.append(path.name) or bodies(path, *rest))
    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        served = api.Api("3.1.0", (status_read.shown(opened, status_read.Documents(folder), lambda: 1200.0),))
        empty = await served.dispatch(api.Request(status_read.SHOWN, {}), ASKER)
        await _ended(opened, OLDEST, 900, hosts=("lab", "far"))
        await _ended(opened, OLDER, 1000, hosts=("far", "gone"))
        await _ended(opened, NEWEST, 1100, hosts=NEWEST_HOSTS)
        await _ended(opened, FAILED, 1150, "failed", hosts=("lab", "far"))
        await _ended(opened, "000000000000000e", 1160)
        before = await opened.read(lambda connection: connection.execute("SELECT * FROM jobs").fetchall())
        reply = await served.dispatch(api.Request(status_read.SHOWN, {"names": ["alpha"], "json": True}), ASKER)
        refused = await served.dispatch(api.Request(status_read.SHOWN, {"set": ["vm_cores=4"]}), ASKER)
        after = await opened.read(lambda connection: connection.execute("SELECT * FROM jobs").fetchall())
        monkeypatch.setattr(status_read, "SHOWN_MOST", 64)
        small = await served.dispatch(api.Request(status_read.SHOWN, {}), ASKER)
        monkeypatch.setattr(status_read, "SHOWN_MOST", 1 << 19)
        monkeypatch.setattr(status_read, "ANSWER_MOST", _size(far) + _size(lab_new) // 2)
        full = await served.dispatch(api.Request(status_read.SHOWN, {}), ASKER)
    assert empty == {"result": {"now": 1200.0, "read_job": None, "hosts": {}, "failed": None}}
    assert reply["result"] == {
        "now": 1200.0,
        "read_job": NEWEST,
        "hosts": {
            "far": {"read_job": OLDER, "read_at": 990.0, "report": json.loads(json.dumps(far))},
            "lab": {"read_job": NEWEST, "read_at": 1090.0, "report": json.loads(json.dumps(lab_new))},
        },
        "failed": {"read_job": FAILED, "ended_at": 1150, "hosts": {"far": hung, "lab": hung}},
    }
    assert OLDEST not in read and before == after and _code(refused) == status_read.UNSET
    unsent = status_read.unread(status_read.UNSENT.format(most=64))
    assert {host: one["report"] for host, one in small["result"]["hosts"].items()} == dict.fromkeys(
        NEWEST_HOSTS, unsent
    )
    taken = status_read.unread(status_read.FULL.format(most=_size(far) + _size(lab_new) // 2))
    assert {host: one["report"] for host, one in full["result"]["hosts"].items()} == {"far": far, "lab": taken}
    assert client.SHOWN == status_read.SHOWN and "status" in VERBS


def _answer(**hosts: tuple[float, Mapping[str, object]]) -> dict[str, object]:
    said = {
        host: {"read_job": NEWEST, "read_at": at, "report": json.loads(json.dumps(report))}
        for host, (at, report) in hosts.items()
    }
    return {"now": 1300.0, "read_job": NEWEST, "hosts": said, "failed": None}


def _drawn(answer: object, **values: object) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    got = client.drawn(answer, values, CONTROLLER, out, err)
    return got, out.getvalue(), err.getvalue()


def test_one_host_s_documents_are_drawn_as_aw_status_draws_its_report_with_how_long_ago_it_was_read() -> None:
    """The report's every line as aw status prints it at a computer, its title saying how long ago it was read and its
    reading line which job read it; the same exit; with --json status/hosts.py's document, each key KEPT there, each
    row's age and the host's job; DEFAULTS is every key of status's report."""
    report = _report(1000.0)
    assert set(client.DEFAULTS) == set(report)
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
    assert whole["age_seconds"] == whole["hosts"][0]["age_seconds"] == 300 and whole["hosts"][0]["read_job"] == NEWEST
    assert whole["vms"] and whole["attention"]
    for key in client.ROWS:
        assert all(set(KEPT_ROWS) <= set(row) and row["age_seconds"] == 300 for row in whole[key])
    assert whole["controller"] == {"name": CONTROLLER, "read_job": NEWEST, "failed": None, "now": 1300.0}
    assert whole["hosts"][0]["report"]["vms"] == [{**vm, "age_seconds": 300} for vm in report["vms"]]


def test_several_hosts_are_reconciled_and_each_says_its_age_and_its_job_as_at_a_computer() -> None:
    """Several hosts: each its block, its title its host, its age and, where an older read read it, its job; a host
    not read is said tried; a VM name two hosts each have a problem on both, as at a computer; --json's hosts and rows
    each with their host, age and job; a time to come is now; a host's name and a job's are drawn one line each."""
    report = _report(1000.0)
    calm = {**report, "attention": [item for item in report["attention"] if item["level"] == "todo"]}
    assert _drawn(_answer(lab=(1000.0, calm)), json=True)[0] == 0
    answer = _answer(lab=(1000.0, calm), far=(1250.0, calm), ghost=(-2300.0, status_read.unread("not read: it hung")))
    answer["hosts"]["far"]["read_job"] = OLDER
    got, out, _ = _drawn(answer)
    blocks = [line for line in out.splitlines() if line.startswith(("lab · ", "far · ", "ghost · "))]
    assert blocks == [
        f"far · pve, Proxmox VE 9.1 · 2 VMs · read just now by job {OLDER}",
        "ghost · not read · tried 1 h ago",
        "lab · pve, Proxmox VE 9.1 · 2 VMs · read 5 m ago",
    ]
    assert got == 1 and out.splitlines()[-1] == f"read by the controller's status reads, the newest job {NEWEST}"
    got, out, _ = _drawn(answer, json=True)
    whole = json.loads(out)
    rows = sorted((row["name"], row["age_seconds"], row["read_job"]) for row in whole["hosts"])
    assert rows == [("far", 50, OLDER), ("ghost", 3600, NEWEST), ("lab", 300, NEWEST)]
    assert sorted({(vm["host"], vm["age_seconds"]) for vm in whole["vms"]}) == [("far", 50), ("lab", 300)]
    twice = sorted(
        (item["host"], item["text"].split(" a VM")[0]) for item in whole["attention"] if "VM name" in item["text"]
    )
    assert twice == [("far", "lab has"), ("far", "lab has"), ("lab", "far has"), ("lab", "far has")]
    _, out, _ = _drawn(_answer(lab=(1000.0, calm), far=(1000.0, calm)), json=True)
    assert json.loads(out)["exit"] == 1
    lying = _answer(**{"lab\x1b[2J\nx": (1400.0, report)})
    lying["hosts"]["lab\x1b[2J\nx"]["read_job"] = "0b\x1b]0;t\x07\nz"
    _, out, _ = _drawn(lying)
    assert "read just now by the controller's status read, job 0b z" in out.splitlines()
    _, out, _ = _drawn(lying, json=True)
    assert [(row["name"], row["age_seconds"]) for row in json.loads(out)["hosts"]] == [("lab x", 0)]


def test_names_only_and_host_choose_as_at_a_computer_and_what_cannot_be_drawn_is_one_line() -> None:
    """Names keep their VMs, their items and the items of no VM (a storage's), the title naming them; a name no host
    holds is said unread, first; --only its sections, --host its host or a refusal; no read yet, an answer of another
    form or of a time no number, and a document status cannot draw, even past its shape, are each one line."""
    report = _report(1000.0)
    report["attention"].append(
        {
            "level": "todo",
            "vm": "local-lvm",
            "source": "status",
            "subject": "local-lvm",
            "text": "nearly full",
            "command": "",
        }
    )
    got, out, _ = _drawn(_answer(lab=(1000.0, report)), names=["alpha"], json=True)
    whole = json.loads(out)
    kept = {item["vm"] for item in whole["attention"]}
    assert [vm["name"] for vm in whole["vms"]] == ["alpha"] and "local-lvm" in kept and "beta" not in kept
    assert whole["title"].endswith(" · alpha")
    got, out, _ = _drawn(_answer(lab=(1000.0, report)), names=["ghost"], json=True)
    first = json.loads(out)["attention"][0]
    assert got == 2 and (first["vm"], first["text"]) == ("ghost", "no VM tagged agent-warehouse is named ghost")
    assert first["command"] == "aw status lists every VM this project created"
    _, out, _ = _drawn(_answer(lab=(1000.0, report)), only="vms,access", json=True)
    assert json.loads(out)["sections"] == ["vms", "access"]
    assert _drawn(_answer(lab=(1000.0, report)), host="far") == (
        EXITS["refused"],
        "",
        "error: the controller's newest status read holds no host far: aw status shows each host it reads\n",
    )
    assert _drawn({"now": 1300.0, "read_job": None, "hosts": {}, "failed": None})[::2] == (
        STATUS_EXITS["unread"],
        f"error: the controller {CONTROLLER} holds no status read yet: its read job reads every host on its schedule,"
        " and aw status shows the newest once one has\n",
    )
    assert _drawn({"now": "soon", "hosts": {}})[0] == STATUS_EXITS["failed"]
    for infinite in ({"now": float("inf")}, {"hosts": {"lab": {"read_at": float("inf"), "report": report}}}):
        assert _drawn({**_answer(lab=(1000.0, report)), **infinite})[0] == STATUS_EXITS["failed"]
    unsectioned = {**report, "sections": [], "vms": [{**report["vms"][0], "vcpus": "x"}]}
    odd = ({"vms": "not a list", "title": "x"}, {"attention": [{"level": "grave"}]}, {"exit": "0"}, unsectioned)
    for each in odd:
        for json_ in (True, False):
            got, out, err = _drawn(_answer(lab=(1000.0, {**report, **each})), json=json_)
            assert (got, err) == (2, "") and client.NOT_STATUS in out


def test_a_read_that_failed_is_said_beside_the_last_success_and_alone_where_none_succeeded() -> None:
    """The newest read failed after a success: each host's report keeps the success's, with an unread item naming the
    failed job, when and its words for the host, and --json names it; no success: the failed read's lines are the
    hosts', tried then; no line either: one sentence naming the job and its log."""
    report = _report(1000.0)
    hung = status_read.unread("not read: it took longer than 60 s")
    answer = {**_answer(lab=(1000.0, report)), "failed": {"read_job": FAILED, "ended_at": 1180, "hosts": {"lab": hung}}}
    got, out, _ = _drawn(answer, json=True)
    whole = json.loads(out)
    said = f"the controller's newest status read, job {FAILED}, failed 2 m ago: not read: it took longer than 60 s"
    assert (
        got == 2 and whole["attention"][0]["text"] == said and whole["attention"][0]["command"] == f"aw logs {FAILED}"
    )
    assert whole["controller"]["failed"] == {"read_job": FAILED, "ended_at": 1180, "age_seconds": 120}
    assert whole["vms"] == [{**vm, "host": "lab", "age_seconds": 300} for vm in report["vms"]]
    alone = {**answer, "read_job": None, "hosts": {}}
    got, out, _ = _drawn(alone)
    assert got == 2 and out.splitlines()[0] == "agent-warehouse  lab · tried 2 m ago"
    assert f"tried 2 m ago by the controller's status read, job {FAILED}" in out.splitlines()
    unwritten = {**alone, "failed": {"read_job": FAILED, "ended_at": 1180, "hosts": {}}}
    assert _drawn(unwritten) == (
        STATUS_EXITS["unread"],
        "",
        f"error: the controller's status read, job {FAILED}, failed 2 m ago before it read any host:"
        f" aw logs {FAILED}\n",
    )


def test_every_string_the_controller_sent_is_drawn_one_line_of_plain_text() -> None:
    """A VM's name, an item's text and the title holding an escape sequence, a newline and a bidi character are drawn
    each one line with none of them, on screen and in --json."""
    report = _report(1000.0)
    report["vms"][0]["name"] = "alpha\x1b[2J\nrm -rf‮"
    report["attention"][0]["text"] = "line one\x1b]0;title\x07\nline two"
    report["title"] = report["title"].replace("agent-warehouse", "agent\x1b[31m\nwarehouse‮")
    _, out, _ = _drawn(_answer(lab=(1000.0, report)))
    _, said, _ = _drawn(_answer(lab=(1000.0, report)), json=True)
    for drawn in (out, json.dumps(json.loads(said), ensure_ascii=False)):
        assert not re.search("[\x00-\x08\x0b-\x1f\x7f‪-‮]", drawn.replace("\n", ""))
    assert "line one line two" in out and out.startswith("agent")


class Fake:
    """A session stood in: SHOWN's call recorded and answered by answer (raised where an exception)."""

    def __init__(self, answer: object) -> None:
        self.answer, self.calls, self.closed, self.ended = answer, [], False, False
        self.hello = SimpleNamespace(release="3.0.4")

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
    report drawn with its exit; a refusal (1), its words one line, an older controller's no such method, a connection
    lost or never made (3) and a Ctrl-C (130) one line each."""
    report = _report(1000.0)
    session = Fake(_answer(lab=(1000.0, report)))
    got, out, err = _asked(tmp_path, session, {"names": ["alpha"], "only": None, "json": False}, set=("vm_cores=4",))
    assert (got, err) == (1, "") and out.startswith(report["title"].rsplit(" · ", 1)[0] + " · alpha · read 5 m ago")
    assert session.calls == [(status_read.SHOWN, {"names": ["alpha"], "set": ["vm_cores=4"]})] and session.closed
    refused = transport.Answered(status_read.UNSET, status_read.SHOWN_REFUSALS[status_read.UNSET].message, {})
    message = status_read.SHOWN_REFUSALS[status_read.UNSET].message
    said = remote.REFUSED.format(command="aw status", message=message) + "\n"
    assert _asked(tmp_path, Fake(refused), {}) == (EXITS["refused"], "", said)
    dirty = transport.Answered(status_read.UNSET, "no\x1b]0;owned\x07 \x1b[2Jmore\nthan that", {})
    cleaned = remote.REFUSED.format(command="aw status", message="no more than that") + "\n"
    assert _asked(tmp_path, Fake(dirty), {})[2] == cleaned
    unknown = transport.Answered("method.unknown", "no such method", {})
    older = remote.UNKNOWN.format(controller=CONTROLLER, release="3.0.4", command="aw status") + "\n"
    assert _asked(tmp_path, Fake(unknown), {}) == (EXITS["refused"], "", older)
    lost = _asked(tmp_path, Fake(transport.Lost("it hung up")), {})
    unreached = _asked(tmp_path, transport.Lost("no route"), {})
    assert (lost[0], unreached[0]) == (STATUS_EXITS["failed"], STATUS_EXITS["failed"])
    hung = transport.UNREACHABLE.format(controller=CONTROLLER, address="ctl.example", why="it hung up") + "\n"
    assert lost[2] == hung
    interrupted = Fake(KeyboardInterrupt())
    assert _asked(tmp_path, interrupted, {}) == (STATUS_EXITS["cancelled"], "", "aw status: interrupted\n")
    assert interrupted.ended
    # test: finding 32 of card L43, a VM handed over and not taken yet is a line to do naming the take, exit as before
    kept = {"format": 1, "vmid": 100, "tpm": False, "mark": "m1", "handed": [UNTAKEN_VM], "imported": "0" * 64}
    kept |= dict.fromkeys(("host", "node", "name", "address", "gateway", "nameserver"), "x")
    kept["handed_names"] = {UNTAKEN_VM: "m2"}
    (tmp_path / "bootstrap.json").write_text(json.dumps(kept))
    got, out, err = _asked(tmp_path, Fake(_answer(lab=(1000.0, report))), {"names": ["alpha"]})
    todo = client.UNTAKEN_TODO.format(machine=f"m2 ({UNTAKEN_VM})")
    assert (got, err) == (1, "") and todo in " ".join(out.split()) and "→ aw control take" in out, out
