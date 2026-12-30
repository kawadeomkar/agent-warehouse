"""aw logs at a controller's client (docs/architecture/engine/11-control.md §16.11, card L21d): the controller's logs,
control/service/listing.py, lists the jobs its caller may follow, newest first, and answers a job's events page by page
from a byte offset; the client, control/client/logs.py, draws the list and a job's events as its run said them, and
with --save keeps that copy in this computer's logs folder.
"""

from __future__ import annotations

import io
import json
import os
import time
import types
from pathlib import Path

import pytest
from test_control_approvals import BY_COMPUTER

from claude_vm.control import names
from claude_vm.control.client import remote, state, transport
from claude_vm.control.job import verbs
from claude_vm.control.names import Role
from claude_vm.control.service import api, listing, signins, store
from claude_vm.fleet import paths
from claude_vm.runs import listing as runs_listing
from claude_vm.runs import textlog
from claude_vm.schema.words import EXITS, VERBS

OLDER, NEWER, THEIRS = "000000000000000a", "000000000000000b", "000000000000000c"
CONTROLLER = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b"
LAPTOP = api.Caller(frozenset({listing.LOGS}), role=Role.BRIDGE, device="laptop1")
AGENT = api.Caller(frozenset({listing.LOGS}), role=Role.BRIDGE, device="agent1")
RUN = types.SimpleNamespace(detach=False, detached_run=False, set=(), verbosity=0)


def _line(seq: int, kind: str, text: str, data: dict[str, object] | None = None) -> bytes:
    event = {"seq": seq, "time": 0, "kind": kind, "machine": None, "text": text, "data": data or {}}
    return json.dumps(event).encode() + b"\n"


def _filled(connection: object) -> None:
    execute = connection.execute  # type: ignore[attr-defined]
    for name, kind in (("laptop1", "computer"), ("agent1", "agent")):
        execute(
            "INSERT INTO devices (name, kind, public_key, fingerprint, added_at, enrolled_by)"
            f" VALUES (?, ?, ?, ?, 0, {BY_COMPUTER})",
            (name, kind, f"ssh-ed25519 {name}", f"SHA256:{name}"),
        )
    for job, kind, made, device, given in (
        (OLDER, "deploy", 10, 1, {"names": ["box"], "request_id": "r1"}),
        (NEWER, "status-read", 30, 1, {}),
        (THEIRS, "deploy", 20, 2, {}),
    ):
        execute(
            "INSERT INTO jobs (id, kind, state, device, request_id, arguments, created_at, ended_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (job, kind, "succeeded" if made < 30 else "running", device, job, json.dumps(given), made, made + 5),
        )


@pytest.mark.anyio
async def test_the_controller_lists_the_jobs_its_caller_may_follow_and_pages_a_job_s_events(tmp_path: Path) -> None:
    folder = tmp_path / "jobs"
    (folder / OLDER).mkdir(parents=True)
    said = _line(1, "run.said", "made box", {"stream": "stdout"})
    long = b"x" * (listing.PAGE_MOST + 9) + b"\n"
    (folder / OLDER / "events.jsonl").write_bytes(said + long + _line(2, "step", "two"))
    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        await opened.write(_filled)
        served = api.Api("3.1.0", (listing.operation(opened, folder),))

        async def ask(caller: api.Caller, **params: object) -> dict[str, object]:
            return await served.dispatch(api.Request(listing.LOGS, params), caller)

        everyone = (await ask(LAPTOP))["result"]
        own = (await ask(AGENT))["result"]
        first = (await ask(LAPTOP, job=OLDER))["result"]
        inside = (await ask(LAPTOP, job=OLDER, at=first["at"]))["result"]
        passed = (await ask(LAPTOP, job=OLDER, at=inside["at"]))["result"]
        refused = [await ask(AGENT, job=OLDER), await ask(LAPTOP, job=OLDER, follow=True)]
        await opened.write(_many)
        most = (await ask(LAPTOP))["result"]["jobs"]
    assert [each["id"] for each in everyone["jobs"]] == [NEWER, THEIRS, OLDER]
    assert everyone["jobs"][2] | {"command": None} == {
        "id": OLDER, "kind": "deploy", "state": "succeeded", "started": 10, "ended": 15, "device": "laptop1",
        "command": None, "host": None, "machines": ["box"],
    }  # fmt: skip
    assert everyone["jobs"][2]["command"] == "aw deploy box"
    assert [each["id"] for each in own["jobs"]] == [THEIRS]
    event = json.loads(said)
    del event["seq"]
    assert (first["events"], first["at"]) == ([{"seq": 1, "event": event}], len(said))
    assert (inside["events"], inside["at"]) == ([], len(said) + listing.PAGE_MOST)
    assert [each["seq"] for each in passed["events"]] == [2]
    assert [reply["error"]["data"]["code"] for reply in refused] == [listing.UNKNOWN, listing.HERE]
    assert len(most) == listing.LISTED_MOST and max(len(each["command"]) for each in most) <= listing.COMMAND_MOST
    assert max(sum(map(len, each["machines"])) for each in most) <= listing.COMMAND_MOST


FACTS: tuple[tuple[str, str, int, int, object, str | None, list[str]], ...] = (
    ("1" * 16, names.DEPLOY, 1, 1, {"names": ["alpha"], verbs.HOSTED: "pve"}, "pve", ["alpha"]),
    ("2" * 16, names.DEPLOY, 1, 2, {"names": ["beta"], verbs.HOSTED: "pve"}, "pve", ["beta"]),
    ("3" * 16, names.DEPLOY, 1, 3, {"names": ["alpha"], verbs.HOSTED: "lab2"}, "lab2", ["alpha"]),
    ("4" * 16, names.DESTROY, 2, 4, {"names": ["alpha", "beta"], verbs.HOSTED: "pve"}, "pve", ["alpha", "beta"]),
    ("5" * 16, signins.START, 1, 5, {signins.MACHINE: "alpha", signins.IDENTITY: CONTROLLER}, None, []),
    ("6" * 16, names.RENEW_GITHUB, 1, 6, {"names": ["alpha"], verbs.HOSTED: "pve"}, None, []),
    ("7" * 16, names.DEPLOY, 1, 7, "{not json", None, []),
    ("8" * 16, names.DESTROY, 1, 8, {"names": "alpha", verbs.HOSTED: 7}, None, []),
    ("9" * 16, names.DEPLOY, 1, 9, {"names": ["box"], verbs.HOSTED: verbs.ALONE}, None, ["box"]),
)
CHOSEN: tuple[tuple[dict[str, object], api.Caller, list[str] | str], ...] = (
    ({listing.MACHINE: "alpha"}, LAPTOP, ["4" * 16, "3" * 16, "1" * 16]),
    ({listing.HOST: "pve"}, LAPTOP, ["4" * 16, "2" * 16, "1" * 16]),
    ({listing.MACHINE: "alpha", listing.HOST: "pve"}, LAPTOP, ["4" * 16, "1" * 16]),
    ({listing.MACHINE: "alpha"}, AGENT, ["4" * 16]),
    ({listing.HOST: "lab2"}, AGENT, []),
    ({listing.HOST: verbs.ALONE}, LAPTOP, []),
    ({listing.MACHINE: "-alpha"}, LAPTOP, "logs.machine:value"),
    ({listing.HOST: "PVE"}, LAPTOP, "logs.host:value"),
    ({listing.MACHINE: 7}, LAPTOP, "logs.machine:type"),
)


@pytest.mark.anyio
async def test_the_controller_lists_a_verb_s_host_and_machines_from_its_record_and_keeps_one_machine_s_or_host_s(
    tmp_path: Path,
) -> None:
    """Card B9: each job listed says a verb's host and machines as its stored arguments hold them (FACTS: id, kind,
    device, start, arguments, host, machines), none for another kind or arguments out of form; a machine or host given
    keeps the jobs that name it before the cap, an agent's device its own alone, and a value out of its pattern is
    refused (CHOSEN: the filter, its caller, the jobs kept newest first or the refusal's code)."""

    def facts(connection: object) -> None:
        for job, kind, device, made, given, _, _ in FACTS:
            stored = given if isinstance(given, str) else json.dumps(given)
            connection.execute(  # type: ignore[attr-defined]
                "INSERT INTO jobs (id, kind, state, device, request_id, arguments, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (job, kind, "succeeded", device, job, stored, made),
            )

    async with await store.Store.open(tmp_path / "store.sqlite") as opened:
        await opened.write(_filled)
        await opened.write(facts)
        served = api.Api("3.1.0", (listing.operation(opened, tmp_path / "jobs"),))

        async def ask(caller: api.Caller, **params: object) -> dict[str, object]:
            return await served.dispatch(api.Request(listing.LOGS, params), caller)

        listed = (await ask(LAPTOP))["result"]["jobs"]
        await opened.write(_many)
        cut = (await ask(LAPTOP))["result"]["jobs"]
        chosen = [await ask(caller, **given) for given, caller, _ in CHOSEN]
    reached = {each["id"]: (each["host"], each["machines"]) for each in listed}
    assert {job: reached[job] for job, *_ in FACTS} == {job: (host, kept) for job, *_, host, kept in FACTS}
    assert not {job for job, *_ in FACTS} & {each["id"] for each in cut}
    got = [
        [each["id"] for each in reply["result"]["jobs"]] if "result" in reply else reply["error"]["data"]["code"]
        for reply in chosen
    ]
    assert got == [kept for *_, kept in CHOSEN]


def _many(connection: object) -> None:
    named = json.dumps({"names": [f"box-{n:04}" for n in range(400)]})
    query = (
        "INSERT INTO jobs (id, kind, state, request_id, arguments, created_at) VALUES (?, 'deploy', 'running', ?, ?, ?)"
    )
    execute = connection.execute  # type: ignore[attr-defined]
    execute(query, ("f" * 16, "big", named, 40))
    for n in range(197):
        execute(query, (f"e{n:015x}", f"r{n}", "{}", 50))


class _Session:
    """A session stood in: each call answered by the next of answers, recorded."""

    def __init__(self, *answers: object) -> None:
        self.hello = transport.Hello("3.1.0", 1, frozenset())
        self.answers, self.calls, self.closed = list(answers), [], False

    def call(self, method: str, params: dict[str, object]) -> object:
        self.calls.append((method, dict(params)))
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    def close(self) -> None:
        self.closed = True

    def end(self) -> None:
        self.closed = True


def _asked(tmp_path: Path, values: dict[str, object], session: _Session) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    controller = state.Controller(CONTROLLER, "ctl.example", "laptop1", tmp_path)
    got = remote.asked(controller, tmp_path, VERBS["logs"], RUN, values, connect=lambda *_: session, out=out, err=err)
    return got, out.getvalue(), err.getvalue()


def test_a_client_lists_the_controller_s_jobs_and_says_one_job_s_log_as_its_run_said_it(tmp_path: Path) -> None:
    listed = {"jobs": [{"id": OLDER, "kind": "deploy", "state": "succeeded", "started": 10, "ended": 15,
                        "device": "laptop1", "command": "aw deploy box\x1b[2J"}]}  # fmt: skip
    got, out, _ = _asked(tmp_path, {}, _Session(listed))
    assert got == EXITS["done"]
    head, row = out.splitlines()
    assert head.split() == ["JOB", "STATE", "STARTED", "LENGTH", "COMMAND", "ASKED", "BY"]
    assert row.split()[:2] == [OLDER, "succeeded"] and "aw deploy box" in row and "\x1b" not in row
    said = _line(1, "run.said", "made \x1b[2Jb\rox", {"stream": "stdout"})
    events = [said, _line(2, "step", "t\x1b[2Jw\ro", {"n": 1})]
    page = {"events": [{"seq": n, "event": json.loads(line)} for n, line in enumerate(events, 1)], "at": 90}
    end = {"events": [], "at": 90}
    session = _Session(page, end)
    got, out, _ = _asked(tmp_path, {"job": OLDER}, session)
    assert (got, out) == (EXITS["done"], "made box\nstep: two · n=1\n")
    assert [params["at"] for _, params in session.calls] == [0, 90]
    folder = textlog.default_folder(paths.home(runs_listing.PROGRAM_ROOT, os.environ))
    folder.mkdir(parents=True, exist_ok=True)
    named = f"{time.strftime(textlog.STAMP, time.localtime(10))}-job-{OLDER}"
    (folder / f"{named}.log").write_text("keep\n")
    (tmp_path / "target").write_text("mine\n")
    (folder / f"{named}-2.log").symlink_to(tmp_path / "target")
    session = _Session(page | {"started": 10}, end | {"started": 10})
    got, out, _ = _asked(tmp_path, {"job": OLDER, "save": True}, session)
    kept = Path(out.rsplit(" is kept at ", 1)[1].strip())
    assert got == EXITS["done"] and kept.read_text() == "made box\nstep: two · n=1\n"
    assert kept.name == f"{named}-3.log" and kept.stat().st_mode & 0o777 == 0o600
    assert (folder / f"{named}.log").read_text() == "keep\n" and (tmp_path / "target").read_text() == "mine\n"


def test_a_client_refuses_save_without_a_job_and_says_a_refusal_or_an_answer_out_of_form(tmp_path: Path) -> None:
    session = _Session()
    got, _, err = _asked(tmp_path, {"save": True}, session)
    assert (got, session.calls) == (EXITS["refused"], []) and "--save is for one job" in err
    got, _, err = _asked(tmp_path, {"job": OLDER, "follow": True, "save": True}, session)
    assert (got, session.calls) == (EXITS["refused"], []) and "one at a time" in err
    unknown = transport.Answered(listing.UNKNOWN, "no job of that ID", {})
    got, _, err = _asked(tmp_path, {"job": OLDER}, _Session(unknown))
    assert got == EXITS["refused"] and "no job of that ID" in err and err.count("\n") == 1
    got, _, err = _asked(tmp_path, {"job": OLDER}, _Session({"events": "no", "at": 0}))
    assert got == EXITS["failed"] and "in a form this aw does not read" in err


def test_at_a_client_logs_lists_its_own_runs_after_the_controller_s_jobs_and_reads_and_cancels_one_here(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Review 700's L8 (card L44d): at a client, aw logs lists the controller's jobs, then this computer's own runs
    under a heading that says so alone (review 716's L2), nothing where it has none; logs and cancel of one read it
    here (runs/listing.py's logs, runs/stop.py's cancel), never asking the controller; another job's ID is the
    controller's."""
    import dataclasses

    from claude_vm.fleet import record
    from claude_vm.runs import job as jobs
    from claude_vm.runs import stop

    home = paths.Home(tmp_path, tmp_path / "state", tmp_path / "key", "variable")
    client = dataclasses.replace(record.first(record.new_id()), format=record.CONTROLLED, controller=CONTROLLER)
    record.write(home, client)
    events: list[tuple[str, object]] = []

    def asked(controller, at, verb, run, values, **_):
        events.append(("asked", values.get(remote.JOB)))
        print("the controller's jobs")
        return EXITS["done"]

    monkeypatch.setattr(state, "switch", lambda *given: "c")
    monkeypatch.setattr(remote, "agents_device", lambda controller: False)
    monkeypatch.setattr(remote, "asked", asked)
    monkeypatch.setattr(runs_listing, "logs", lambda run, **given: events.append(("here", given)) or EXITS["done"])
    monkeypatch.setattr(stop, "cancel", lambda run, **given: events.append(("cancelled", given)) or EXITS["done"])

    def client_run(verb: str, **values: object) -> int:
        return remote.client(home, client, VERBS[verb], RUN, values, environ={})  # type: ignore[arg-type]

    assert client_run("logs") == EXITS["done"]
    assert capsys.readouterr().out == "the controller's jobs\n" and events == [("asked", None)]
    paths.jobs_dir(home).mkdir(parents=True, exist_ok=True)
    own = jobs.create(paths.jobs_dir(home), "deploy", "aw deploy pi", "listed", ["pi"], {"kind": "detach"}, True)
    assert client_run("logs") == EXITS["done"]
    printed = capsys.readouterr().out.splitlines()
    assert printed[:3] == ["the controller's jobs", "", "This computer's own runs:"], printed
    assert printed[3].split()[0] == "JOB", printed
    assert printed[4].split()[0] == own.id and "aw deploy pi" in printed[4], printed
    events.clear()
    assert client_run("logs", job=own.id, follow=True) == client_run("cancel", job=own.id) == EXITS["done"]
    assert client_run("logs", job=OLDER) == EXITS["done"]
    here = {"job": own.id, "follow": True, "save": False}
    assert events == [("here", here), ("cancelled", {"job": own.id}), ("asked", OLDER)], events
