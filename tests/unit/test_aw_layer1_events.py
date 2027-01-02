"""Layer 1's events (lib/claude_vm/guest/ansible/callback_plugins/aw_events.py, lib/claude_vm/guest/events.py;
docs/architecture/engine/10-guest.md §16.10).

Every play here is a real ansible-playbook on the pinned ansible-core, against a stand-in machine
(tests/unit/aw_machine.py) over F3's test-only local connection: started by layer1.run, whose events reach the job's
emit, or, where a test reads the pipe as the child wrote it, started by the test as layer 1 starts it, with the pipe's
read end the test's own. The job's text log is card C12's, a listener of emit that is not written yet: here a listener
of the test's own stands for it, writing each event's text and strings a line each, as a text log would.

What is held: a play of one ping hands its events to emit, writes its lines in the text log and prints nothing on the
terminal; a no_log task that fails leaves its message and its exception text in none of the pipe, emit and the text log,
where the same task without no_log has both; a secret of the run's redaction list, printed by a task, named in a task's
name and split by an escape sequence, is in no event, no text log, no record and nothing the child printed; a secret
holding what JSON escapes, in a message or a loop's item that is a mapping or a list, is struck in every form; of two
secrets one inside the other the longer is struck whole; a value Ansible itself holds secret, in no redaction list or
the become password the run's own lookup registers (aw_secret), is
masked by ansible-core's mask_secrets() in a play's and a task's name, a message and an exception, on the pipe, in
emit's events and in the run's own text log, and is the mask alone where the masking fails, said once; the callback's
own words are never masked, so a short registered value leaves every event and the recap's counts whole; one machine's
steps and its end carry the one key, its identity, that the run's record names, with the name a person chose beside it;
a control sequence reaches the text log as plain text; a diff is written only in a run given --diff, and never for a
no_log task; the pipe closed by its reader, or by a kill -9 of a parent that holds it, ends the play after the task in
flight, with no task past it and nothing of its tree left, in rounds with the stop at any hook; the first failed write
makes every hook of the main thread from then on raise KeyboardInterrupt, with no signal sent; a listener that fails
ends the child; and the reader's own rules - a line that is no event, one too long, a line cut at
the pipe's end, the counts, the fields kept - on lines of the test's own."""

from __future__ import annotations

import asyncio
import concurrent.futures
import importlib.util
import json
import os
import random
import select
import selectors
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Coroutine
from pathlib import Path

import pytest
from aw_kit import searched_for
from aw_machine import Machine, layer1_host, machine, target
from harness import REPO
from hypothesis import assume, example, given
from hypothesis import strategies as st
from test_aw_layer1 import _alpha, _filed, _play, _still

from claude_vm import proc
from claude_vm.fleet import paths
from claude_vm.guest import events, layer1
from claude_vm.runs import children, rundir, textlog
from claude_vm.runs import job as jobs
from claude_vm.secret import MARK, Secret, struck_all
from claude_vm.ssh import runner
from claude_vm.text import plain_text

CALLBACK_FILE = layer1.CALLBACKS / f"{layer1.CALLBACK}.py"
# The canned values of these tests: one of the run's redaction list, one a no_log task fails with, and one a task
# without no_log says, which must be there for the others' absence to mean anything.
REDACTED = "f5-canned-value-struck"
CENSORED = "f5-canned-value-hidden"
VISIBLE = "f5-plain-value-said"
# Made-up secrets of the run's redaction list that JSON's text of them escapes: a quote and a backslash, a line break,
# characters outside ASCII, and all of them at once.
QUOTED = 'f5-quo"te\\slash-AA'
LINED = "f5-line\nbreak-BB"
ACCENTED = "f5-\u00fcn\u00efc\u00f8d\u00e9-CC"
MIXED = 'f5-"mix\\ed\n\u00e9-DD'
ESCAPED = (QUOTED, LINED, ACCENTED, MIXED)
# Made-up values Ansible itself holds secret: one given register_secret, one a module's no_log argument receives, one
# the become password the run's own lookup gives (aw_secret, card F24a), and one registered in this process.
HELD = "f5a-canned-held-by-ansible"
TAKEN = "f5a-canned-taken-as-no-log"
BECOME = "f5a-canned-become-password"
IN_PROCESS = "f5a-canned-in-process"
HALF = "f47-canned-half"
QUOTED_HELD = HALF + "q\"\\\u00e9'"
# A module beside a play whose one argument is no_log, as ansible.builtin.user's password is: Ansible registers what it
# receives.
TAKES = """#!/usr/bin/python
from ansible.module_utils.basic import AnsibleModule


def main():
    module = AnsibleModule(argument_spec={"token": {"type": "str", "no_log": True}})
    module.exit_json(changed=False)


if __name__ == "__main__":
    main()
"""
# A machine's identity, as the reader's own tests key its events.
IDENTITY = "agent-warehouse-00000000-0000-4000-8000-00000000f005"
# How long a play here may take.
PLAY_MOST = 120
# An action plugin beside a play, which raises with what its task says: a failure with an exception, as a module that
# breaks gives one.
RAISES = """from ansible.plugins.action import ActionBase


class ActionModule(ActionBase):
    def run(self, tmp=None, task_vars=None):
        raise RuntimeError(self._task.args["say"])
"""


@pytest.fixture
def made(home: Path):
    """A job of this process's own with its run's directory, as the run that starts layer 1 has; both gone after."""
    job = jobs.create(
        paths.jobs_dir(paths.home(REPO)), "deploy", "deploy alpha", "pve", ["alpha"], {"kind": "terminal"}, True
    )
    rundir.make(job)
    yield job
    rundir.remove(job)
    jobs.drop(job)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return tmp_path / "machines"


def _heard(job: jobs.Job, log: Path) -> list[jobs.Event]:
    """Every event the job's run emits from now on, recorded; and each written to log as a text log would write it,
    a line for its text and one for each line of its strings."""
    heard: list[jobs.Event] = []

    def text_log(event: jobs.Event) -> None:
        # The machine by the name a person chose, which rides beside its identity for what is drawn.
        lines = [f"{event.data.get('name')} {event.data.get('status')} {event.data.get('part') or '-'}: {event.text}"]
        for key in ("item", "message", "stdout", "stderr", "exception", "diff"):
            value = event.data.get(key)
            if isinstance(value, str):
                lines += [f"  {key}: {line}" for line in value.splitlines()]
        lines += [f"  warning: {warning}" for warning in event.data.get("warnings") or []]
        with log.open("a", encoding="utf-8") as out:
            out.write("\n".join(lines) + "\n")

    job.listen(heard.append)
    job.listen(text_log)
    return heard


def _dumped(heard: list[jobs.Event], where: Path) -> Path:
    """Every event heard, written whole as JSON, for a search of every field."""
    where.write_text(json.dumps([[event.kind, event.machine, event.text, dict(event.data)] for event in heard]))
    return where


def _statuses(heard: list[jobs.Event]) -> list[str]:
    return [str(event.data.get("status")) for event in heard]


def _of(heard: list[jobs.Event], task: str) -> list[jobs.Event]:
    return [event for event in heard if event.data.get("task") == task]


def _run(job: jobs.Job, made_machine: Machine, play: Path, redacted=(), **given) -> layer1.Ended:
    """play run on made_machine by layer 1's child, redacted (secrets the run opened) in the job's redaction list."""
    job.redact(*redacted)
    given.setdefault("env", dict(os.environ))
    return asyncio.run(
        asyncio.wait_for(
            layer1.run(
                job,
                target(made_machine),
                play,
                name="alpha",
                host_flag="",
                test_connection=layer1_host(made_machine),
                **given,
            ),
            PLAY_MOST,
        )
    )


def _raises_beside(folder: Path) -> None:
    (folder / "action_plugins").mkdir(parents=True, exist_ok=True)
    (folder / "action_plugins" / "aw_raise.py").write_text(RAISES)


def _command(name: str, made_machine: Machine, script: str, **more) -> dict:
    return {
        "name": name,
        "ansible.builtin.command": {"argv": ["/bin/sh", "-c", script], "chdir": str(made_machine.home)},
        **more,
    }


# ---------------------------------------------------------------- the pipe as the child wrote it ----


class _Serving:
    """layer1's own socket at path, answering become with value, served on an event loop of a thread of its own."""

    def __init__(self, path: Path, value: str) -> None:
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.thread.start()
        made = asyncio.run_coroutine_threadsafe(layer1._serve(path, {layer1.BECOME: Secret(value)}), self.loop)
        self.server = made.result(PLAY_MOST)

    def close(self) -> None:
        async def closed() -> None:
            self.server.close()
            await self.server.wait_closed()

        asyncio.run_coroutine_threadsafe(closed(), self.loop).result(PLAY_MOST)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(PLAY_MOST)
        self.loop.close()


def _prepared(job: jobs.Job, made_machine: Machine, asked: bool = False) -> tuple[Path, Path]:
    """Layer 1's configuration and inventory of one host, written into job's run directory, as layer 1 writes them."""
    directory = rundir.made(job)
    assert directory is not None
    config = directory / layer1.CONFIG
    config.write_text(layer1.configuration_text(directory))
    inventory = directory / "inventory.yml"
    document = layer1.inventory_document(target(made_machine), "alpha", layer1_host(made_machine), asked)
    inventory.write_text(json.dumps(document))
    return config, inventory


class Raw:
    """ansible-playbook started by the test as layer 1 starts it - its configuration, inventory, environment and
    words - with the events pipe's read end the test's own; given become, the run's socket answering it."""

    def __init__(
        self,
        job: jobs.Job,
        made_machine: Machine,
        play: Path,
        folder: Path,
        *,
        events_pipe: bool = True,
        become: str | None = None,
    ):
        asked = become is not None
        config, inventory = _prepared(job, made_machine, asked)
        secrets = config.parent / "aw-secrets-raw.sock" if asked else None
        self.serving = _Serving(secrets, become) if secrets is not None and become is not None else None
        self.reading, writing = os.pipe()
        env = layer1.environment(dict(os.environ), config, writing, secrets=secrets)
        if not events_pipe:
            del env[layer1.EVENTS_VARIABLE]
        self.printed = folder / "printed.txt"
        with self.printed.open("wb") as out:
            self.child = subprocess.Popen(
                layer1.argv(inventory, play),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=subprocess.STDOUT,
                pass_fds=(writing,),
                start_new_session=True,
            )
        os.close(writing)
        self.data = b""

    def read(self, until=None) -> bool:
        """The pipe read until its end (True) or until(data) holds (False), within PLAY_MOST seconds."""
        deadline = time.monotonic() + PLAY_MOST
        while time.monotonic() < deadline:
            ready, _, _ = select.select([self.reading], [], [], 0.2)
            if ready:
                chunk = os.read(self.reading, 65536)
                if not chunk:
                    return True
                self.data += chunk
                if until is not None and until(self.data):
                    return False
        pytest.fail(f"the pipe did not end within {PLAY_MOST} s: {self.data[-2000:]!r}")

    def close(self) -> None:
        if self.reading >= 0:
            os.close(self.reading)
            self.reading = -1

    def ended(self) -> int:
        try:
            return self.child.wait(PLAY_MOST)
        finally:
            self.close()
            if self.child.poll() is None:
                proc.end(self.child.pid)
                self.child.wait()
            if self.serving is not None:
                self.serving.close()
                self.serving = None

    def lines(self) -> list[dict]:
        return [json.loads(line) for line in self.data.splitlines() if line]


# ---------------------------------------------------------------- what the card is done by ----


def test_a_ping_through_layer1_hands_its_events_to_emit_writes_the_text_log_and_prints_nothing(
    made, root, tmp_path, capfd
) -> None:
    alpha = _alpha(root)
    log = tmp_path / "text.log"
    heard = _heard(made, log)
    ended = _run(made, alpha, _play(tmp_path, {"name": "ping", "ansible.builtin.ping": {}}))
    assert ended.status == 0, ended.said
    assert ended.counts == events.Counts(failed=0, unreachable=0, changed=0, recap=True)
    # Each a step of the machine, keyed by its identity with the name a person chose beside it, as it came: the play,
    # the task, its result, the recap.
    assert _statuses(heard) == ["play", "task", "ok", "recap"]
    assert {(event.kind, event.machine, event.data["name"]) for event in heard} == {("step", alpha.identity, "alpha")}
    assert [event.text for event in heard[1:3]] == ["ping", "ping"]
    assert heard[2].data == {"name": "alpha", "status": "ok", "part": None, "task": "ping"}
    assert heard[3].data["counts"] == {
        "ok": 1,
        "changed": 0,
        "unreachable": 0,
        "failed": 0,
        "skipped": 0,
        "rescued": 0,
        "ignored": 0,
    }
    assert log.read_text().splitlines() == [
        "alpha play -: all",
        "alpha task -: ping",
        "alpha ok -: ping",
        "alpha recap -: ok=1 changed=0 unreachable=0 failed=0 skipped=0 rescued=0 ignored=0",
    ]
    # Nothing on this process's terminal, and nothing of Ansible's own output for a play that went as it should.
    out, err = capfd.readouterr()
    assert out + err == ""
    assert "PLAY" not in ended.said and "ok=1" not in ended.said, ended.said
    # A step keeps nothing in the record.
    assert "step" not in made.record.read_text() and children.live(made) == []


def test_a_role_s_task_says_its_part_and_its_name_without_the_role(made, root, tmp_path) -> None:
    alpha = _alpha(root)
    role = tmp_path / "roles" / "probe_role" / "tasks"
    role.mkdir(parents=True)
    (role / "main.yml").write_text(json.dumps([{"name": "say it", "ansible.builtin.debug": {"msg": VISIBLE}}]))
    play = tmp_path / "play.yml"
    play.write_text(json.dumps([{"hosts": "all", "gather_facts": False, "roles": ["probe_role"]}]))
    heard = _heard(made, tmp_path / "text.log")
    assert _run(made, alpha, play).status == 0
    [said] = [event for event in heard if event.data.get("status") == "ok"]
    assert (said.text, said.data["part"], said.data["task"], said.data["message"]) == (
        "say it",
        "probe_role",
        "say it",
        VISIBLE,
    )


def test_one_machine_s_steps_and_its_end_carry_the_one_key_its_record_names(home, root, tmp_path) -> None:
    alpha = _alpha(root)
    job = jobs.create(
        paths.jobs_dir(paths.home(REPO)), "deploy", "deploy alpha", "pve", [alpha.identity], {"kind": "terminal"}, True
    )
    rundir.make(job)
    try:
        heard = _heard(job, tmp_path / "text.log")
        ended = _run(job, alpha, _play(tmp_path, {"name": "ping", "ansible.builtin.ping": {}}))
        assert ended.status == 0, ended.said
        # The machine's end, as the verb that ran layer 1 emits it (G4), by the identity of the target it was handed.
        job.emit("end", target(alpha).identity, "configured", outcome="succeeded")
        record = json.loads(job.record.read_text())
        assert record["machines"] == [alpha.identity]
        assert {event.machine for event in heard} == {alpha.identity} == set(record["machine_outcomes"])
        # The name a person chose rides beside the key in every step, for what is drawn.
        steps = [event for event in heard if event.kind == "step"]
        assert len(steps) == 4 and {event.data["name"] for event in steps} == {"alpha"}
        # A name where the identity goes is refused.
        with pytest.raises(TypeError):
            events.Heard(job, "alpha", "alpha")
    finally:
        rundir.remove(job)
        jobs.drop(job)


# ---------------------------------------------------------------- what is never written ----


def _failing_play(folder: Path, made_machine: Machine) -> Path:
    """A play whose no_log tasks fail with CENSORED in their message, output and exception, and whose last task fails
    the same way without no_log, with VISIBLE: every failure ignored, so that the play goes on to its recap."""
    _raises_beside(folder)
    return _play(
        folder,
        {"name": "raises hidden", "aw_raise": {"say": CENSORED}, "no_log": True, "ignore_errors": True},
        _command(
            "prints hidden",
            made_machine,
            f"echo {CENSORED}; echo {CENSORED} >&2; exit 3",
            no_log=True,
            ignore_errors=True,
        ),
        {
            "name": "loops hidden",
            "ansible.builtin.fail": {"msg": "{{ item }}"},
            "loop": [CENSORED],
            "no_log": True,
            "ignore_errors": True,
        },
        {"name": "raises said", "aw_raise": {"say": VISIBLE}, "ignore_errors": True},
    )


def test_a_no_log_task_that_fails_writes_no_message_or_exception_on_the_pipe(made, root, tmp_path) -> None:
    alpha = _alpha(root)
    raw = Raw(made, alpha, _failing_play(tmp_path, alpha), tmp_path)
    assert raw.read() is True
    assert raw.ended() == 0, raw.printed.read_text()
    assert CENSORED.encode() not in raw.data
    lines = raw.lines()
    hidden = [line for line in lines if line["event"] == "failed" and line["task"].endswith("hidden")]
    # Each censored failure, the loop's item and the loop itself: its kind, its task and its part alone, and whether
    # it was ignored, which Ansible says of a task and never of an item.
    assert len(hidden) == 4, lines
    for line in hidden:
        if "item" in line:
            assert line == {"event": "failed", "task": "loops hidden", "part": None, "item": None, "censored": True}
        else:
            assert set(line) == {"event", "task", "part", "ignored", "censored"}, line
    # The same failure without no_log says its message and its exception: the absence above is the censoring's.
    [said] = [line for line in lines if line["event"] == "failed" and line["task"] == "raises said"]
    assert VISIBLE in said["msg"] and VISIBLE in said["exception"], said
    assert CENSORED not in raw.printed.read_text()


def test_a_no_log_task_that_fails_reaches_neither_emit_nor_the_text_log(made, root, tmp_path) -> None:
    alpha = _alpha(root)
    log = tmp_path / "text.log"
    heard = _heard(made, log)
    ended = _run(made, alpha, _failing_play(tmp_path, alpha))
    assert ended.status == 0, ended.said
    # Ignored failures: Ansible's recap counts none, and the command that failed as changed, as command says it.
    assert ended.counts == events.Counts(failed=0, unreachable=0, changed=1, recap=True)
    hidden = [event for event in heard if event.data.get("status") == "failed" and event.text.endswith("hidden")]
    assert len(hidden) == 4 and all(event.data.get("censored") is True for event in hidden), hidden
    assert not [event for event in hidden if {"message", "exception", "stdout", "stderr", "warnings"} & set(event.data)]
    [said] = [event for event in heard if event.data.get("status") == "failed" and event.text == "raises said"]
    assert VISIBLE in said.data["message"] and VISIBLE in said.data["exception"]
    assert said.data["ignored"] is True
    dumped = _dumped(heard, tmp_path / "events.json")
    assert searched_for([CENSORED], dumped, log, made.folder) == []
    assert CENSORED not in ended.said


def test_a_secret_of_the_redaction_list_printed_by_a_task_is_struck_from_every_event(made, root, tmp_path) -> None:
    alpha = _alpha(root)
    split = f"{REDACTED[:5]}\x1b[0m{REDACTED[5:]}"
    play = _play(
        tmp_path,
        {"name": f"names {REDACTED}", "ansible.builtin.debug": {"msg": f"says {REDACTED}"}},
        _command("prints it", alpha, f"echo {REDACTED}; echo {REDACTED} >&2"),
        {"name": "prints it split", "ansible.builtin.debug": {"msg": split}},
        _command("fails with it", alpha, f"echo {REDACTED}; exit 4", ignore_errors=True),
        {"name": "loops on it", "ansible.builtin.debug": {"msg": "{{ item }}"}, "loop": [REDACTED]},
    )
    log = tmp_path / "text.log"
    heard = _heard(made, log)
    # At -v, so that each result says its output too.
    ended = _run(made, alpha, play, verbosity=1, redacted=[Secret(REDACTED)])
    assert ended.status == 0, ended.said
    dumped = _dumped(heard, tmp_path / "events.json")
    assert searched_for([REDACTED], dumped, log, made.folder) == []
    assert REDACTED not in ended.said
    # It was there to strike: in a task's name, a message, an output, an item and the message split by an escape.
    struck = [event for event in heard if MARK in json.dumps([event.text, dict(event.data)])]
    assert {event.data.get("task") for event in struck} >= {
        f"names {MARK}",
        "prints it",
        "prints it split",
        "fails with it",
        "loops on it",
    }
    [split_said] = [event for event in _of(heard, "prints it split") if event.data.get("status") == "ok"]
    assert split_said.data["message"] == MARK
    [printed] = [event for event in _of(heard, "prints it") if event.data.get("status") == "changed"]
    assert (printed.data["stdout"], printed.data["stderr"]) == (MARK, MARK)


def _forms(secret: str) -> set[str]:
    """secret as it is, and as JSON's text of it escapes it: ASCII alone, and not."""
    return {secret, json.dumps(secret)[1:-1], json.dumps(secret, ensure_ascii=False)[1:-1]}


def _strings(value: object) -> list[str]:
    """Every string of value, a mapping's keys among them, at any depth."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [found for key, each in value.items() for found in _strings(key) + _strings(each)]
    if isinstance(value, (list, tuple)):
        return [found for each in value for found in _strings(each)]
    return []


def test_a_secret_in_a_message_or_an_item_that_is_a_structure_is_struck_in_every_form(made, root, tmp_path) -> None:
    # Each secret holds what JSON's text of it escapes - a quote, a backslash, a line break, characters outside ASCII -
    # in a debug and a fail whose message is a mapping or a list, and in a loop over mappings: the shapes review 24
    # found reaching emit escaped, which a strike by exact text never met.
    alpha = _alpha(root)
    keyed = {"k": QUOTED, "l": LINED, "u": ACCENTED, "m": MIXED}
    play = _play(
        tmp_path,
        {"name": "says a mapping", "ansible.builtin.debug": {"msg": keyed}},
        {"name": "says a list", "ansible.builtin.debug": {"msg": list(ESCAPED)}},
        {
            "name": "loops on mappings",
            "ansible.builtin.debug": {"msg": "looped"},
            "loop": [{"pw": secret} for secret in ESCAPED],
        },
        {"name": "fails with a mapping", "ansible.builtin.fail": {"msg": {"why": keyed}}, "ignore_errors": True},
    )
    heard = _heard(made, tmp_path / "text.log")
    ended = _run(made, alpha, play, verbosity=1, redacted=[Secret(secret) for secret in ESCAPED])
    assert ended.status == 0, ended.said
    # It was there to strike, and each string is struck before the structure is made text.
    struck = f'{{"k": "{MARK}", "l": "{MARK}", "u": "{MARK}", "m": "{MARK}"}}'
    [mapping] = [event for event in _of(heard, "says a mapping") if event.data.get("status") == "ok"]
    assert mapping.data["message"] == struck
    [listed] = [event for event in _of(heard, "says a list") if event.data.get("status") == "ok"]
    assert listed.data["message"] == f'["{MARK}", "{MARK}", "{MARK}", "{MARK}"]'
    looped = [event.data for event in _of(heard, "loops on mappings") if event.data.get("status") == "ok"]
    assert [data["item"] for data in looped if "item" in data] == [f'{{"pw": "{MARK}"}}'] * 4
    [failed] = [event for event in _of(heard, "fails with a mapping") if event.data.get("status") == "failed"]
    assert failed.data["message"] == f'{{"why": {struck}}}'
    # In no form, raw or escaped, in any string of any event; but an exception's text, which Ansible writes through
    # repr (a line break as two characters, as JSON writes it), where the strike promises the raw form alone (§16.10).
    for event in heard:
        for field, value in [("text", event.text), ("machine", event.machine), *event.data.items()]:
            for string in _strings(value):
                for secret in ESCAPED:
                    forms = {secret} if field == "exception" else _forms(secret)
                    assert not [form for form in forms if form in string], (event.text, field)
    every = [form for secret in ESCAPED for form in _forms(secret)]
    assert not [form for form in every if form in ended.said]
    assert searched_for(every, made.folder) == []


def test_a_task_that_prints_a_control_sequence_reaches_the_text_log_as_plain_text(made, root, tmp_path) -> None:
    alpha = _alpha(root)
    sequences = "\x1b]0;retitled\x07plain \x1b[31mred\x1b[0m and \x1b]52;c;Y2xpcA==\x07clipboard\x9b2J"
    play = _play(
        tmp_path,
        {"name": "says escapes", "ansible.builtin.debug": {"msg": sequences}},
        _command(
            "prints escapes",
            alpha,
            r"printf '\033]0;retitled\007plain \033[31mred\033[0m\n' >&2; exit 2",
            ignore_errors=True,
        ),
    )
    log = tmp_path / "text.log"
    heard = _heard(made, log)
    assert _run(made, alpha, play).status == 0
    written = log.read_bytes()
    assert not [byte for byte in written if byte < 0x20 and byte not in b"\t\n"], written
    assert "\x9b".encode() not in written and b"retitled" not in written and b"Y2xpcA" not in written
    text = written.decode()
    assert "message: plain red and clipboard" in text and "stderr: plain red" in text, text
    [said] = [event for event in heard if event.data.get("status") == "ok"]
    assert said.data["message"] == "plain red and clipboard"


def test_what_the_child_printed_is_struck_and_plain_too(made, root, tmp_path) -> None:
    # A play Ansible refuses before it starts quotes its line, a secret of the run's among it: its own words, which no
    # event carries.
    alpha = _alpha(root)
    play = _play(tmp_path, {"name": "unknown", REDACTED: {}})
    heard = _heard(made, tmp_path / "text.log")
    ended = _run(made, alpha, play, redacted=[Secret(REDACTED)])
    assert ended.status != 0 and heard == []
    assert REDACTED not in ended.said and MARK in ended.said, ended.said
    assert ended.counts == events.Counts(failed=0, unreachable=0, changed=0, recap=False)


def test_the_end_of_what_the_child_printed_starts_at_a_line_never_inside_a_secret(made, tmp_path) -> None:
    # The window of the last MOST bytes begins five bytes into a line that holds the secret: that line is left out
    # whole, never handed on with the secret's end alone, which no strike by its exact text would find.
    first = f"{REDACTED}\n".encode()
    body = b"y" * (layer1.MOST + 5 - len(first) - 1) + b"\n"
    printed = tmp_path / "printed"
    printed.write_bytes(first + body)
    with printed.open("rb") as stream:
        said = layer1._said(stream, events.Heard(made, IDENTITY, "alpha", [Secret(REDACTED)]))
    assert REDACTED[5:] not in said and set(said) == {"y"}, said[:80]
    # Short of the bound, all of it, struck.
    printed.write_bytes(first + b"z\n")
    with printed.open("rb") as stream:
        assert layer1._said(stream, events.Heard(made, IDENTITY, "alpha", [Secret(REDACTED)])) == f"{MARK}\nz"


# ---------------------------------------------------------------- the diff ----


def _diffing_play(folder: Path, made_machine: Machine, *, keyword: bool = False) -> Path:
    shown = {
        "name": "shown",
        "ansible.builtin.lineinfile": {"path": str(made_machine.home / "shown.txt"), "line": VISIBLE, "create": True},
    }
    if keyword:
        shown["diff"] = True
    hidden = {
        "name": "hidden",
        "ansible.builtin.lineinfile": {"path": str(made_machine.home / "hidden.txt"), "line": CENSORED, "create": True},
        "no_log": True,
    }
    return _play(folder, shown, hidden)


def test_a_diff_is_written_in_a_run_given_diff_and_never_for_a_no_log_task(made, root, tmp_path) -> None:
    alpha = _alpha(root)
    log = tmp_path / "text.log"
    heard = _heard(made, log)
    ended = _run(made, alpha, _diffing_play(tmp_path, alpha), check=True, diff=True)
    assert ended.status == 0, ended.said
    diffs = [event for event in heard if event.data.get("status") == "diff"]
    assert [event.text for event in diffs] == ["shown"]
    assert f"+{VISIBLE}" in diffs[0].data["diff"]
    assert searched_for([CENSORED], _dumped(heard, tmp_path / "events.json"), log) == []
    # Check mode: nothing was written on the machine.
    assert not (alpha.home / "shown.txt").exists()


def test_a_task_s_own_diff_keyword_writes_no_diff_in_a_run_not_given_diff(made, root, tmp_path) -> None:
    alpha = _alpha(root)
    heard = _heard(made, tmp_path / "text.log")
    ended = _run(made, alpha, _diffing_play(tmp_path, alpha, keyword=True), check=True)
    assert ended.status == 0, ended.said
    assert "diff" not in _statuses(heard) and not [event for event in heard if "diff" in event.data]
    assert [event.data.get("status") for event in _of(heard, "shown")] == ["task", "changed"]


# ---------------------------------------------------------------- the pipe's end ----


INTERRUPTED = "User interrupted execution"
# The exit status ansible-core's command line gives a KeyboardInterrupt (ExitCode.KEYBOARD_INTERRUPT).
INTERRUPTED_STATUS = 99


def _waiting_play(folder: Path, made_machine: Machine) -> Path:
    """A first task, one that waits for the file go in the machine's home (it says it began with waiting), and two after
    it, the first of which leaves the file after."""
    return _play(
        folder,
        _command("first", made_machine, "touch first"),
        _command(
            "wait",
            made_machine,
            "touch waiting; n=0; while [ ! -e go ] && [ $n -lt 600 ]; do sleep 0.1; n=$((n+1)); done; test -e go",
        ),
        _command("after", made_machine, "touch after"),
        {"name": "says after", "ansible.builtin.debug": {"msg": "after"}},
    )


def _waited(path: Path) -> None:
    deadline = time.monotonic() + PLAY_MOST
    while not path.exists():
        if time.monotonic() > deadline:
            pytest.fail(f"{path.name} did not appear within {PLAY_MOST} s")
        time.sleep(0.05)


def _gone(remembered: dict[int, str]) -> list[int]:
    """The remembered processes still running after PLAY_MOST seconds at most; none once every one has ended."""
    deadline = time.monotonic() + PLAY_MOST
    while (left := _still(remembered)) and time.monotonic() < deadline:
        pass
    return left


def _started(pid: int) -> str:
    """pid's start as proc reads one: lstart's five words in C's locale, one space between."""
    asked = ["ps", "-o", "lstart=", "-p", str(pid)]
    shown = subprocess.run(asked, capture_output=True, text=True, env={**os.environ, "LC_ALL": "C"})
    return " ".join(shown.stdout.split())


@pytest.mark.parametrize("when", ["before the play", "in the play"])
def test_the_pipe_closed_by_its_reader_ends_the_play_after_the_task_in_flight(made, root, tmp_path, when) -> None:
    """The first write that fails ends the play as a Ctrl-C does: before the play, no task runs; in it, the task in
    flight runs to its end and no task starts after it (X39). The child's tree is gone when it has ended."""
    alpha = _alpha(root)
    play = _waiting_play(tmp_path, alpha)
    if when == "before the play":
        (alpha.home / "go").touch()
    raw = Raw(made, alpha, play, tmp_path)
    if when == "before the play":
        raw.close()
        remembered = {raw.child.pid: _started(raw.child.pid)}
    else:
        assert raw.read(until=lambda data: b'"task":"wait"' in data) is False
        _waited(alpha.home / "waiting")
        remembered = {raw.child.pid: _started(raw.child.pid), **proc.snapshot(raw.child.pid)}
        raw.close()
        (alpha.home / "go").touch()
    printed = raw.printed
    assert raw.ended() == INTERRUPTED_STATUS, printed.read_text()
    assert not (alpha.home / "after").exists()
    assert (alpha.home / "first").exists() is (when == "in the play")
    said = printed.read_text()
    assert INTERRUPTED in said and "Traceback" not in said and "pipe" not in said, said
    assert _gone(remembered) == []


HOLDER = r"""
import json, os, subprocess, sys
spec = json.loads(sys.argv[1])
reading, writing = os.pipe()
env = dict(spec["env"], **{spec["variable"]: str(writing)})
with open(spec["printed"], "wb") as out:
    child = subprocess.Popen(
        spec["argv"], env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, pass_fds=(writing,),
        start_new_session=True,
    )
os.close(writing)
with open(spec["pid"] + ".part", "w") as said:
    said.write(str(child.pid))
os.rename(spec["pid"] + ".part", spec["pid"])
with open(spec["heard"], "ab", buffering=0) as heard:
    while chunk := os.read(reading, 65536):
        heard.write(chunk)
sys.exit(child.wait())
"""


@pytest.mark.parametrize("holder", ["killed", "alive"])
def test_a_child_whose_reader_dies_with_its_parent_s_kill_9_ends_after_the_task_in_flight(
    made, root, tmp_path, holder
) -> None:
    """X39's case: the run that holds the pipe's read end and started the child in a session of its own dies of
    kill -9 while a task runs. The orphan ends at that task's end, starts no task after it and leaves nothing of its
    tree; with its run alive, the same play runs to its end."""
    alpha = _alpha(root)
    play = _waiting_play(tmp_path, alpha)
    config, inventory = _prepared(made, alpha)
    env = layer1.environment(dict(os.environ), config, 0)
    printed, heard, said = tmp_path / "printed.txt", tmp_path / "heard.jsonl", tmp_path / "child.pid"
    spec = {
        "argv": layer1.argv(inventory, play),
        "env": env,
        "variable": layer1.EVENTS_VARIABLE,
        "printed": str(printed),
        "heard": str(heard),
        "pid": str(said),
    }
    parent = subprocess.Popen([sys.executable, "-c", HOLDER, json.dumps(spec)], start_new_session=True)
    try:
        _waited(said)
        _waited(alpha.home / "waiting")
        child = int(said.read_text())
        remembered = {child: _started(child), **proc.snapshot(child)}
        assert len(remembered) >= 2, remembered
        if holder == "killed":
            os.kill(parent.pid, signal.SIGKILL)
            assert parent.wait(PLAY_MOST) == -signal.SIGKILL
        (alpha.home / "go").touch()
        if holder == "alive":
            assert parent.wait(PLAY_MOST) == 0, printed.read_text()
        assert _gone(remembered) == [], printed.read_text()
    finally:
        if parent.poll() is None:
            parent.kill()
            parent.wait()
    text = printed.read_text()
    assert "Traceback" not in text, text
    if holder == "killed":
        assert not (alpha.home / "after").exists() and INTERRUPTED in text, text
    else:
        assert (alpha.home / "after").exists() and INTERRUPTED not in text, text
        assert [json.loads(line)["event"] for line in heard.read_bytes().splitlines()][-1] == "stats"


ROUNDS = 40
AT_ONCE = 4
GROUPS = 8
ITEMS = 3
_CREATING = threading.Lock()


def _rounds_play(folder: Path, made_machine: Machine, prefix: str) -> tuple[Path, list[str]]:
    """GROUPS pairs of tasks, a command and a loop of ITEMS commands, whose items Ansible's results thread hands the
    callback; each leaves a mark named prefix, its task and its item. The play and its tasks' names in order."""
    tasks = []
    for group in range(1, GROUPS + 1):
        tasks.append(_command(f"m{group}", made_machine, f"touch {prefix}m{group}."))
        looped = _command(f"l{group}", made_machine, f"touch {prefix}l{group}.{{{{ item }}}}")
        tasks.append({**looped, "loop": list(range(ITEMS))})
    return _play(folder, *tasks), [task["name"] for task in tasks]


def _a_round(made_machine: Machine, folder: Path, number: int, seed: int) -> None:
    chosen = random.Random(seed)
    prefix = f"r{number}-"
    play, order = _rounds_play(folder, made_machine, prefix)
    with _CREATING:
        job = jobs.create(
            paths.jobs_dir(paths.home(REPO)), "deploy", "deploy alpha", "pve", ["alpha"], {"kind": "terminal"}, True
        )
        rundir.make(job)
    try:
        raw = Raw(job, made_machine, play, folder)
        stop_after = chosen.randint(1, 20)
        assert raw.read(until=lambda data: data.count(b"\n") >= stop_after) is False
        time.sleep(chosen.uniform(0, 0.25))
        os.kill(raw.child.pid, signal.SIGSTOP)
        try:
            os.set_blocking(raw.reading, False)
            try:
                while chunk := os.read(raw.reading, 65536):
                    raw.data += chunk
            except BlockingIOError:
                pass
            raw.close()
            remembered = {raw.child.pid: _started(raw.child.pid), **proc.snapshot(raw.child.pid)}
        finally:
            os.kill(raw.child.pid, signal.SIGCONT)
        try:
            raw.child.wait(PLAY_MOST)
        except subprocess.TimeoutExpired:
            shown = subprocess.run(
                ["ps", "-o", "pid,ppid,stat,args", "-p", ",".join(str(pid) for pid in remembered)],
                capture_output=True,
                text=True,
            ).stdout
            raw.ended()
            said = raw.printed.read_text()
            pytest.fail(f"round {number} (seed {seed}): no end within {PLAY_MOST} s\n{shown}\n{said}")
        status = raw.ended()
        whole = raw.data[: raw.data.rfind(b"\n") + 1]
        read = [json.loads(line) for line in whole.splitlines()]
        tasks = [event["task"] for event in read if event["event"] == "task"]
        last = order.index(tasks[-1]) if tasks else -1
        past = [name for name in order[last + 1 :] if list(made_machine.home.glob(f"{prefix}{name}.*"))]
        said = raw.printed.read_text()
        where = f"round {number} (seed {seed}), stopped after {stop_after} lines at {tasks[-1:]}"
        assert status == INTERRUPTED_STATUS and INTERRUPTED in said and "Traceback" not in said, f"{where}: {said}"
        assert past == [], f"{where}: tasks past the one in flight ran: {past}"
        assert _gone(remembered) == [], where
    finally:
        rundir.remove(job)
        jobs.drop(job)


def test_in_rounds_with_the_stop_at_any_hook_no_task_starts_past_the_one_in_flight(home, root, tmp_path) -> None:
    """ROUNDS plays, AT_ONCE at a time, each frozen (SIGSTOP) at a random moment, its pipe read whole and closed, then
    let go: the failed write lands on a play's or a task's start, a result in the main thread or a loop's item in the
    results thread, while a worker is forked or runs. Every one ends interrupted, with no task past the last whose
    start was written (in flight) and nothing of its tree left. A SIGINT of the callback's to its own process hung
    plays for good: Ansible's handler of it ends the worker at once, holding the results queue's write lock, on which
    the play's cleanup then waits."""
    alpha = _alpha(root)
    seeds = random.Random().sample(range(10**6), ROUNDS)
    with concurrent.futures.ThreadPoolExecutor(AT_ONCE) as pool:
        ran = [
            pool.submit(_a_round, alpha, tmp_path / f"round-{number}", number, seed)
            for number, seed in enumerate(seeds)
        ]
        for each in ran:
            each.result()


def test_a_listener_that_fails_ends_the_child_with_its_tree_and_its_error_is_raised(made, root, tmp_path) -> None:
    alpha = _alpha(root)
    play = _play(tmp_path, _command("wait", alpha, "touch started && exec sleep 600"))
    held: dict[str, object] = {}
    remembered: dict[int, str] = {}

    class Broken(Exception):
        pass

    def breaks(event: jobs.Event) -> None:
        if event.data.get("status") != "task":
            return
        # Once the task's command runs, so that the child has a tree to end: remembered, then the fault.
        deadline = time.monotonic() + PLAY_MOST
        while not (alpha.home / "started").exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        process = held["process"]
        remembered.update(proc.snapshot(process.pid))
        raise Broken("a listener's own fault")

    made.listen(breaks)
    # Its command sleeps 600 s and the call is given PLAY_MOST: a child left to run would time the call out.
    with pytest.raises(Broken):
        _run(made, alpha, play, started=lambda process: held.setdefault("process", process))
    assert len(remembered) >= 2, remembered
    assert _still(remembered) == [] and children.live(made) == []
    process = held["process"]
    assert process.returncode is not None


# ---------------------------------------------------------------- the callback, by itself ----


# ---------------------------------------------------------------- what Ansible holds secret ----


def _held_play(folder: Path, made_machine: Machine) -> Path:
    """A play that gives Ansible a secret three ways and names each in a play's or a task's name, a message and an
    exception: HELD through register_secret, TAKEN as a module's no_log argument, and BECOME as the become password,
    the run's own lookup's (aw_secret, which the inventory names it by); then fails with a list of QUOTED_HELD, and
    without no_log and with it, quoting the first three."""
    _raises_beside(folder)
    (folder / "library").mkdir(parents=True, exist_ok=True)
    (folder / "library" / "aw_takes.py").write_text(TAKES)
    every = "{{ held }} {{ taken }} {{ ansible_become_password }}"
    play = folder / "play.yml"
    play.write_text(
        json.dumps(
            [
                {
                    "name": "plays {{ held }}",
                    "hosts": "all",
                    "gather_facts": False,
                    "vars": {
                        "held": "{{ '" + HELD + "' | register_secret }}",
                        "taken": TAKEN,
                        "canned": QUOTED_HELD,
                        "quoted": "{{ canned | register_secret }}",
                    },
                    "tasks": [
                        {"name": "takes it", "aw_takes": {"token": "{{ taken }}"}},
                        _command("becomes", made_machine, "id -u", become=True),
                        {"name": "names {{ held }}", "ansible.builtin.debug": {"msg": "says {{ held }}"}},
                        {"name": "names {{ taken }}", "ansible.builtin.debug": {"msg": "says {{ taken }}"}},
                        {
                            "name": "names {{ ansible_become_password }}",
                            "ansible.builtin.debug": {"msg": "says {{ ansible_become_password }}"},
                        },
                        {
                            "name": "fails with a list",
                            "ansible.builtin.fail": {"msg": ["{{ quoted }}"]},
                            "ignore_errors": True,
                        },
                        {"name": "raises them", "aw_raise": {"say": every}, "ignore_errors": True},
                        {
                            "name": "raises them hidden",
                            "aw_raise": {"say": every},
                            "no_log": True,
                            "ignore_errors": True,
                        },
                    ],
                }
            ]
        )
    )
    return play


def test_a_name_templated_from_what_ansible_holds_secret_reaches_emit_and_the_text_log_masked(
    made, root, tmp_path
) -> None:
    """What Ansible itself knows to be secret is masked by the callback before the pipe, beside the run's own strike
    by value: HELD and TAKEN are in no redaction list here, and BECOME, which the run's strike would put as its own
    mark, is said as Ansible's mask, so masked is what stands between each and the events, the text log and the record.
    A no_log task that fails quotes them in no exception."""
    alpha = _filed(machine(root, "alpha", sudo_password=BECOME))
    log = textlog.start(made, textlog.Logs(tmp_path / "logs"), "deploy", True)
    assert log is not None
    heard = _heard(made, tmp_path / "text.log")
    try:
        ended = _run(made, alpha, _held_play(tmp_path, alpha), verbosity=1, become=Secret(BECOME))
    finally:
        log.close()
    assert ended.status == 0, ended.said
    mask = _callback_module().MASK
    [play] = [event for event in heard if event.data.get("status") == "play"]
    assert play.text == f"plays {mask}"
    named = [event for event in heard if event.data.get("status") == "task" and event.text.startswith("names ")]
    assert [event.text for event in named] == [f"names {mask}"] * 3
    said = [event for event in heard if event.data.get("status") == "ok" and str(event.text).startswith("names ")]
    assert [(event.data["task"], event.data["message"]) for event in said] == [(f"names {mask}", f"says {mask}")] * 3
    [raised] = [event for event in heard if event.data.get("status") == "failed" and event.text == "raises them"]
    assert f"{mask} {mask} {mask}" in raised.data["message"] and f"{mask} {mask} {mask}" in raised.data["exception"]
    [listed] = [event for event in heard if event.data.get("status") == "failed" and event.text == "fails with a list"]
    assert listed.data["message"] == f'["{mask}"]'
    assert listed.data["exception"] == f"Task failed.\nAction failed.\n{mask}"
    [hidden] = [event for event in heard if event.data.get("status") == "failed" and event.text == "raises them hidden"]
    assert hidden.data.get("censored") is True and not {"message", "exception"} & set(hidden.data)
    written = log.path.read_text()
    assert f"names {mask}" in written and f"says {mask}" in written
    dumped = _dumped(heard, tmp_path / "events.json")
    directory = rundir.made(made)
    assert directory is not None
    every = (HELD, TAKEN, BECOME, HALF)
    assert searched_for(every, dumped, log.path, tmp_path / "text.log", made.folder, directory) == []
    assert not [secret for secret in every if secret in ended.said], ended.said


def test_what_ansible_holds_secret_is_masked_on_the_pipe_as_the_child_wrote_it(made, root, tmp_path) -> None:
    """The grep of every event for every canned secret, as F5's is, read raw from the pipe: the masking is the
    callback's, before the run's reader strikes anything."""
    alpha = _filed(machine(root, "alpha", sudo_password=BECOME))
    raw = Raw(made, alpha, _held_play(tmp_path, alpha), tmp_path, become=BECOME)
    assert raw.read() is True
    assert raw.ended() == 0, raw.printed.read_text()
    assert not [secret for secret in (HELD, TAKEN, BECOME, HALF) if secret.encode() in raw.data]
    mask = _callback_module().MASK
    names = [line.get("task") or line.get("name") for line in raw.lines() if line["event"] in ("play", "task")]
    assert names.count(f"names {mask}") == 3 and f"plays {mask}" in names, names
    printed = raw.printed.read_text()
    assert not [secret for secret in (HELD, TAKEN, BECOME) if secret in printed]


# A secret as the property draws one: what ansible-core registers is stripped of these at its ends, and the two marks'
# own characters are left out, so that what is left beside a mark is never read as part of one.
SAID = st.text(st.characters(codec="utf-8", exclude_characters="*$"), min_size=1, max_size=12).filter(
    lambda value: value == value.strip(" \t\r\n")
)
# The words beside a secret, an escape of no secret's in them, and the same words as a reader of escapes takes them.
BESIDE = f"Action failed on {['f47 plain', chr(92), chr(39) + chr(34)]}."
BESIDE_READ = BESIDE.encode().decode("unicode_escape")


def _quoted_forms(secret: str) -> set[str]:
    """Each form a text quotes secret in: itself, JSON's escape of it with and without ASCII's, and repr's of it and of
    its bytes."""
    return {*_forms(secret), repr(secret)[1:-1], repr(secret.encode())[2:-1]}


def _said(text: str, mark: str, secrets: list[str]) -> list[str]:
    """Each form of secrets that text still holds outside its marks."""
    left = text.replace(mark, "\0")
    return [form for secret in secrets for form in _quoted_forms(secret) if form in left]


def test_a_secret_is_never_said_and_the_words_beside_it_stay(made) -> None:
    """mask_secrets() knows a secret as it is and as JSON escapes it alone, and an exception's text quotes a message
    that is a list through repr, bytes too: the callback masks a line that quotes one whole, and the engine strikes each
    form, the longer of two whole, whichever comes first (review 296). Of the text, a secret of several lines in it, no
    line is left to set beside it; else the lines that hold none are as they were."""
    from ansible.module_utils._internal._secrets import SecretMasker

    @given(inner=SAID, around=st.tuples(SAID, st.text(max_size=4)), inner_first=st.booleans())
    @example(inner=QUOTED_HELD, around=("f47-", ""), inner_first=True).via("both quotes")
    @example(inner='f47-"in\\side\\', around=("x", "y"), inner_first=False).via("a last backslash")
    @example(inner='f47-"line\nbreak', around=("x", ""), inner_first=True).via("a line break")
    @example(inner="f47-'\"\x1b\x7f", around=("x", ""), inner_first=True).via("a control character")
    @example(inner='f47-"\u200b\\\U000e0001', around=("x", ""), inner_first=True).via("past the first plane")
    @example(inner="f47-inner", around=("f47-a\"b'", "\\tail99"), inner_first=True).via("review 296")
    @example(inner="f47-one\nf47-two", around=("f47-a\"b'", "\\tail99"), inner_first=False).via("a secret of lines")
    @example(inner="E", around=("says ", ""), inner_first=True).via("a letter of the mask's own")
    @example(inner="f5-nested-value", around=("", "-and-its-tail"), inner_first=False).via("the longer one second")
    def never_said(inner: str, around: tuple[str, str], inner_first: bool) -> None:
        outer = around[0] + inner + around[1]
        secrets = [inner, outer] if inner_first else [outer, inner]
        assume(outer != inner and not any(each in BESIDE or each in BESIDE_READ for each in secrets))
        callback = _callback_module()
        masker = SecretMasker()
        masker.register_secret_texts(secrets)
        callback.mask_secrets = masker.mask_string
        lines = [BESIDE, repr([outer]), str(outer.encode()), f"says {inner} \\\\", json.dumps({"k": inner}), BESIDE]
        said = callback.masked("\n".join(lines))
        assert not _said(said, callback.MASK, secrets) and callback._UNMASKED == [], said
        if not any("\n" in each for each in secrets):
            assert said.startswith(BESIDE + "\n") and said.endswith("\n" + BESIDE), said
        held = [Secret(each) for each in secrets]
        struck = struck_all("\n".join(lines[:2] + lines[3:]), held)
        assert not _said(struck, MARK, secrets), struck
        assert struck.startswith(BESIDE + "\n") and struck.endswith("\n" + BESIDE), struck
        # Of two where one holds the other, the longer is struck whole, whichever comes first.
        assert (callback.masked(outer), struck_all(outer, held)) == (callback.MASK, MARK)
        reader = events.Heard(made, IDENTITY, "alpha", held)
        assert reader.clean(outer) == MARK and not _said(reader.clean(f"says {outer} and {inner}"), MARK, secrets)
        assert not _said(reader.rendered({"k": [outer, inner]}), MARK, secrets)
        if len(inner) > 1 and plain_text(inner) == inner:
            # A secret a terminal's escape splits is struck once the text is plain.
            assert not _said(reader.clean(f"{inner[0]}\x1b[1m{inner[1:]}"), MARK, secrets)

    never_said()
    with pytest.raises(TypeError):
        struck_all("f5-nested-value", ["f5-nested-value"])


def test_the_rows_the_property_is_drawn_from_come_out_whole_as_they_did(made, monkeypatch) -> None:
    """The property's rows, each text as it comes out whole: a line that quotes a secret as repr does is the mask and
    nothing is masked before it is registered; of a secret inside another the longer is masked whole; a secret of
    several lines leaves no line; a letter of the mask's own leaves the words beside it; and of two secrets one inside
    the other the longer is struck whole whichever comes first."""
    from ansible.module_utils import secrets as ansible_secrets

    callback = _callback_module()
    mask = callback.MASK
    for value in (QUOTED_HELD, 'f47-"in\\side\\', 'f47-"line\nbreak', "f47-'\"\x1b\x7f", 'f47-"\u200b\\\U000e0001'):
        said = f"{BESIDE}\n{[value]}\n{value.encode()}\n{BESIDE}"
        assert callback.masked(said) == said, value
        ansible_secrets.register_secret(value)
        assert callback.masked(said) == f"{BESIDE}\n{mask}\n{mask}\n{BESIDE}", value
    inner, outer, lines = "f47-inner", "f47-a\"b'f47-inner\\tail99", "f47-one\nf47-two"
    ansible_secrets.register_secrets([inner, outer, lines])
    assert callback.masked(f"beside\n{[outer]}") == f"beside\n{mask}"
    assert callback.masked(f"{lines}\n{[outer]}") == mask
    assert callback.masked(f"{lines}\nsays {inner} \\\\") == f"{mask}\nsays {mask} \\\\"
    assert callback._UNMASKED == []
    lettered = _callback_module()
    monkeypatch.setattr(
        lettered, "mask_secrets", lambda text, mask_placeholder="-": text.replace("E", mask_placeholder)
    )
    assert lettered.masked("says E \\\\") == f"says {mask} \\\\"
    inner, outer = "f5-nested-value", "f5-nested-value-and-its-tail"
    for order in ((inner, outer), (outer, inner)):
        secrets = [Secret(secret) for secret in order]
        assert struck_all(f"x {outer} y {inner} z", secrets) == f"x {MARK} y {MARK} z"
        reader = events.Heard(made, IDENTITY, "alpha", secrets)
        assert reader.clean(f"says {outer}") == f"says {MARK}"
        assert reader.rendered({"k": [outer, inner]}) == f'{{"k": ["{MARK}", "{MARK}"]}}'


def _callback_module():
    spec = importlib.util.spec_from_file_location("aw_events_under_test", CALLBACK_FILE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_callback_and_the_reader_agree_on_the_variable_and_the_kinds() -> None:
    callback = _callback_module()
    assert callback.VARIABLE == layer1.EVENTS_VARIABLE
    assert callback.KINDS == events.KINDS
    assert callback.MASKING == events.MASKING and callback.MASK in events.NOT_MASKED
    assert CALLBACK_FILE.is_file() and callback.CallbackModule.CALLBACK_NAME == layer1.CALLBACK


def test_the_callback_refuses_to_start_without_its_pipe(made, root, tmp_path) -> None:
    alpha = _alpha(root)
    raw = Raw(made, alpha, _play(tmp_path, {"name": "ping", "ansible.builtin.ping": {}}), tmp_path, events_pipe=False)
    assert raw.read() is True and raw.data == b""
    assert raw.ended() != 0
    assert f"{layer1.EVENTS_VARIABLE} names no descriptor" in raw.printed.read_text()


class _Named:
    def __init__(self, name: str) -> None:
        self.name = name

    def get_name(self) -> str:
        return self.name


def _in_process(monkeypatch):
    """The callback made in this process, writing on a pipe of the test's own: the module, the callback, the read
    end."""
    callback = _callback_module()
    reading, writing = os.pipe()
    monkeypatch.setenv(callback.VARIABLE, str(writing))
    return callback, callback.CallbackModule(), reading, writing


def _drained(reading: int) -> list[dict]:
    os.set_blocking(reading, False)
    data = b""
    try:
        while chunk := os.read(reading, 65536):
            data += chunk
    except BlockingIOError:
        pass
    return [json.loads(line) for line in data.splitlines() if line]


def test_every_string_ansible_hands_the_callback_passes_through_masked_and_its_own_words_do_not(monkeypatch) -> None:
    callback, made_callback, reading, writing = _in_process(monkeypatch)
    try:
        assert callback.masked(VISIBLE) == VISIBLE
        monkeypatch.setattr(callback, "masked", lambda text: text.upper())
        made_callback.v2_playbook_on_play_start(_Named(VISIBLE))
        assert _drained(reading) == [{"event": "play", "name": VISIBLE.upper()}]
    finally:
        os.close(reading)
        os.close(writing)


def test_masked_is_the_locked_ansible_core_s_mask_secrets_over_every_secret_it_registered(monkeypatch) -> None:
    """The pin's own check: the locked ansible-core has mask_secrets(), masked calls it, and a value registered in this
    process is masked wherever it is, inside another word too, as Ansible masks it."""
    from ansible.module_utils import secrets as ansible_secrets

    callback, made_callback, reading, writing = _in_process(monkeypatch)
    try:
        assert callback.mask_secrets is ansible_secrets.mask_secrets
        ansible_secrets.register_secret(IN_PROCESS)
        assert callback.masked(f"x {IN_PROCESS} y{IN_PROCESS}z") == f"x {callback.MASK} y{callback.MASK}z"
        made_callback.v2_playbook_on_play_start(_Named(f"plays {IN_PROCESS}"))
        assert _drained(reading) == [{"event": "play", "name": f"plays {callback.MASK}"}]
    finally:
        os.close(reading)
        os.close(writing)


class _Stats:
    """Ansible's stats of one host, as the recap hook reads them."""

    processed = {IDENTITY: 1}

    def summarize(self, host: str) -> dict:
        return {"ok": 2, "changed": 1, "unreachable": 0, "failures": 1, "skipped": 0, "rescued": 0, "ignored": 0}


def _read_back(made: jobs.Job, lines: list[dict]) -> tuple[list[jobs.Event], events.Heard]:
    heard: list[jobs.Event] = []
    made.listen(heard.append)
    reader = events.Heard(made, IDENTITY, "alpha")
    for line in lines:
        reader.hand(json.dumps(line).encode() + b"\n")
    return heard, reader


def test_a_masking_that_fails_writes_the_mask_is_said_once_and_leaves_the_kinds_and_the_recap_whole(
    made, monkeypatch
) -> None:
    """mask_secrets() raises where its matching fails, never saying the value: each string Ansible handed over is
    written as the mask alone, so that nothing it holds secret is written unmasked; the callback's own words (the kind,
    the recap's count names) stay whole, so the reader still hears the recap and configure, which says NO_RECAP only
    where no recap was heard, does not blame a look-alike callback; and the failure is said once, as itself."""
    callback, made_callback, reading, writing = _in_process(monkeypatch)

    def fails(text, **given):
        raise RuntimeError("secret masking failed")

    try:
        monkeypatch.setattr(callback, "mask_secrets", fails)
        made_callback.v2_playbook_on_play_start(_Named(VISIBLE))
        made_callback.v2_playbook_on_play_start(_Named(VISIBLE))
        made_callback.v2_playbook_on_stats(_Stats())
        lines = _drained(reading)
    finally:
        os.close(reading)
        os.close(writing)
    mask = callback.MASK
    assert lines == [
        {"event": "fault", "hook": callback.MASKING, "error": "RuntimeError"},
        {"event": "play", "name": mask},
        {"event": "play", "name": mask},
        {"event": "stats", "hosts": {mask: _Stats().summarize(IDENTITY)}},
    ]
    heard, reader = _read_back(made, lines)
    assert [(event.text, event.data["status"]) for event in heard[:3]] == [
        (events.NOT_MASKED.format(hook=callback.MASKING, error="RuntimeError"), "fault"),
        (mask, "play"),
        (mask, "play"),
    ]
    assert reader.counts == events.Counts(failed=1, unreachable=0, changed=1, recap=True)


def test_a_short_registered_value_in_the_callback_s_own_words_leaves_the_kinds_and_the_recap_whole(
    made, root, tmp_path
) -> None:
    """ansible-core masks a registered value wherever it is, inside a word too: a value as short as "e" is in every
    kind of event and every count's name, which are the callback's own words and are written whole, so the reader
    hears every event and reads the recap's counts right; a name Ansible handed over is masked."""
    alpha = _alpha(root)
    play = tmp_path / "play.yml"
    play.write_text(
        json.dumps(
            [
                {
                    "name": "plays {{ 'e' | register_secret }}",
                    "hosts": "all",
                    "gather_facts": False,
                    "tasks": [
                        _command("changes", alpha, "true"),
                        {"name": "stops", "ansible.builtin.fail": {"msg": "stopped"}},
                    ],
                }
            ]
        )
    )
    heard = _heard(made, tmp_path / "text.log")
    ended = _run(made, alpha, play)
    assert ended.status != 0
    assert ended.counts == events.Counts(failed=1, unreachable=0, changed=1, recap=True)
    statuses = _statuses(heard)
    assert "unreadable" not in statuses and statuses[0] == "play" and statuses[-1] == "recap", statuses
    assert statuses.count("task") == 2 and statuses.count("failed") == 1, statuses
    mask = _callback_module().MASK
    assert heard[0].text == f"plays {mask}" and heard[-1].data["counts"]["changed"] == 1


def test_a_fault_of_a_hook_is_written_as_an_event_never_raised_into_ansible(monkeypatch) -> None:
    _, made_callback, reading, writing = _in_process(monkeypatch)
    try:
        # A result that is none: the hook's fault, its type alone, never raised into Ansible.
        made_callback.v2_runner_on_ok(object())
        assert _drained(reading) == [{"event": "fault", "hook": "v2_runner_on_ok", "error": "AttributeError"}]
    finally:
        os.close(reading)
        os.close(writing)


class _Recorded:
    """Every SIGINT this process takes, recorded and nothing raised; SIGPIPE ignored, as Python has it."""

    def __enter__(self) -> list[int]:
        self.sent: list[int] = []
        self.previous = signal.signal(signal.SIGINT, lambda signum, frame: self.sent.append(signum))
        self.piped = signal.signal(signal.SIGPIPE, signal.SIG_IGN)
        return self.sent

    def __exit__(self, *raised: object) -> None:
        signal.signal(signal.SIGINT, self.previous)
        signal.signal(signal.SIGPIPE, self.piped)


@pytest.mark.parametrize("failing", ["EPIPE", "EBADF"])
def test_the_first_failed_write_raises_in_the_main_thread_and_so_does_every_later_hook_with_no_signal_sent(
    monkeypatch, failing
) -> None:
    """Before the stop, v2_runner_on_start writes nothing and raises nothing. The first write that fails, its reader
    gone (EPIPE) or another error (EBADF, said once as a warning), raises KeyboardInterrupt in the main thread, and so
    does every hook it calls later, a task's start and the start of its worker among them, with nothing written. No
    SIGINT: Ansible's handler of one ends the worker in flight at once, which can leave the play hung for good."""
    _, made_callback, reading, writing = _in_process(monkeypatch)
    warned: list[str] = []
    monkeypatch.setattr(made_callback._display, "warning", warned.append)
    try:
        made_callback.v2_runner_on_start(None, None)
        made_callback.v2_playbook_on_play_start(_Named("before the stop"))
        assert [event["event"] for event in _drained(reading)] == ["play"]
        if failing == "EPIPE":
            os.close(reading)
            reading = -1
        else:
            os.close(writing)
            writing = -1
        with _Recorded() as sent:
            with pytest.raises(KeyboardInterrupt):
                made_callback.v2_playbook_on_play_start(_Named("the failed write"))
            assert made_callback._fd is None
            later = (
                lambda: made_callback.v2_playbook_on_task_start(_Named("the next task"), False),
                lambda: made_callback.v2_playbook_on_handler_task_start(_Named("a handler")),
                lambda: made_callback.v2_runner_on_start(None, None),
                lambda: made_callback.v2_playbook_on_play_start(_Named("the next play")),
            )
            for hook in later:
                with pytest.raises(KeyboardInterrupt):
                    hook()
            assert sent == []
        assert len(warned) == (failing == "EBADF")
        if reading >= 0:
            assert _drained(reading) == []
    finally:
        for left in (reading, writing):
            if left >= 0:
                os.close(left)


def test_a_failed_write_in_the_results_thread_returns_and_the_main_thread_s_next_hook_raises(monkeypatch) -> None:
    """Ansible hands a loop's items and a retry to the callback from its results thread, where no KeyboardInterrupt
    ends the play: the failed write there returns, and so do the thread's later hooks, with no signal sent; the main
    thread's next hook, the task in flight's result or a later task's start, raises."""
    _, made_callback, reading, writing = _in_process(monkeypatch)
    os.close(reading)
    raised: list[BaseException] = []

    def results_thread() -> None:
        try:
            made_callback.v2_playbook_on_play_start(_Named("an item's result"))
            made_callback.v2_playbook_on_play_start(_Named("and the next"))
        except BaseException as error:
            raised.append(error)

    try:
        with _Recorded() as sent:
            thread = threading.Thread(target=results_thread)
            thread.start()
            thread.join(PLAY_MOST)
            assert raised == [] and made_callback._fd is None
            with pytest.raises(KeyboardInterrupt):
                made_callback.v2_runner_on_start(None, None)
            assert sent == []
    finally:
        os.close(writing)


def test_a_string_past_the_callback_s_bound_keeps_its_end_from_a_line_break_never_a_part_of_a_line() -> None:
    callback = _callback_module()
    most = callback.STRING_MOST
    lines = [f"{index:08d}-{'x' * 50}" for index in range(most // 40)]
    long = "\n".join(lines)
    bounded = callback._bounded(long)
    note, _, kept = bounded.partition("\n")
    assert note == f"({len(long) - len(kept)} characters left out)"
    assert len(kept) <= most and long.endswith(kept) and kept.split("\n")[0] in lines
    assert (
        callback._bounded("y" * (most + 1))
        == f"({most + 1} characters left out: too long, with no line break to cut at)"
    )
    assert callback._bounded("z" * most) == "z" * most


# ---------------------------------------------------------------- the reader, by itself ----


def _line(**event) -> bytes:
    return json.dumps(event).encode() + b"\n"


class _OwnClock:
    """A clock of the test's own, for an event loop and for the modules that read time.monotonic: it stands still while
    anything runs and goes to the loop's next timer once nothing else is left to do, so a pause of this machine is no
    time at all, and no bound is waited for. A scenario still going after a day of it fails."""

    def __init__(self) -> None:
        self.now = 1000.0

    def monotonic(self) -> float:
        return self.now

    def run(self, scenario: Coroutine):
        clock = self

        class Selector(selectors.DefaultSelector):
            def select(self, timeout: float | None = None) -> list:
                if not (ready := super().select(0)):
                    assert timeout is not None, "the loop waits with no timer to end its wait"
                    clock.now += max(timeout, 0)
                return ready

        loop = asyncio.SelectorEventLoop(Selector())
        loop.time = self.monotonic
        with asyncio.Runner(loop_factory=lambda: loop) as runs:
            return runs.run(asyncio.wait_for(scenario, 24 * 3600))


@pytest.fixture
def clock(monkeypatch) -> _OwnClock:
    own = _OwnClock()
    for module in (layer1, events):
        monkeypatch.setattr(module, "time", own)
    return own


def test_layer_1_s_quiet_bound_is_counted_again_from_each_line_its_play_says(made, clock) -> None:
    """Review 275's finding 5: a play that speaks is never ended for silence however long it runs in all; once it falls
    silent, QUIET from its last line ends it (layer1._heeded over Heard.at)."""

    async def heeded() -> tuple[str, float, float]:
        reader = asyncio.StreamReader(limit=events.LINE_MOST)
        heard = events.Heard(made, IDENTITY, "alpha")
        heeding = asyncio.ensure_future(heard.read(reader))
        waiting = asyncio.get_running_loop().create_future()
        said: list[float] = []

        async def speak() -> None:
            for _ in range(8):
                await asyncio.sleep(0.9 * layer1.QUIET)
                reader.feed_data(_line(event="play", name="a play"))
                said.append(clock.now)

        speaking = asyncio.ensure_future(speak())
        why, ended = await layer1._heeded(heard, heeding, waiting), clock.now
        await speaking
        reader.feed_eof()
        await heeding
        return why, ended, said[-1]

    why, ended, last = clock.run(heeded())
    assert why == layer1.QUIET_SAID
    assert ended - last == pytest.approx(layer1.QUIET)


def test_a_task_that_runs_past_the_open_limit_with_a_quiet_log_is_never_ended_for_its_login(
    made, tmp_path, clock
) -> None:
    """Review 290's finding 5: only a login still waiting on the agent is ended at runner.OPEN, never a task whose ssh
    has long been let in and says nothing more."""
    log = tmp_path / "ssh.log"

    async def heeded(last: str) -> str:
        log.write_text(f"debug1: Server accepts key: one\n{last}")
        loop = asyncio.get_running_loop()
        heeding, waiting = loop.create_future(), loop.create_future()
        loop.call_later(5 * runner.OPEN, waiting.set_result, 0)
        return await layer1._heeded(events.Heard(made, IDENTITY, "alpha"), heeding, waiting, layer1._Login(log))

    assert clock.run(heeded("debug1: Sending command: sleep\n")) == ""
    assert clock.run(heeded("")) == runner.NOT_SIGNED


def test_a_line_that_is_no_event_is_said_as_one_that_could_not_be_read(made) -> None:
    heard: list[jobs.Event] = []
    made.listen(heard.append)
    reader = events.Heard(made, IDENTITY, "alpha")
    for line in (b"{not json\n", b"[1, 2]\n", _line(event="exploded"), b"[" * 100000 + b"\n"):
        reader.hand(line)
    unread = {"name": "alpha", "status": "unreadable"}
    assert [(event.machine, event.text, event.data) for event in heard] == [(IDENTITY, events.NOT_READ, unread)] * 4


def test_the_reader_keeps_only_its_fields_each_held_to_its_type(made) -> None:
    heard: list[jobs.Event] = []
    made.listen(heard.append)
    reader = events.Heard(made, IDENTITY, "alpha")
    reader.hand(
        _line(
            event="failed",
            task="t",
            part=7,
            msg=["a", "list", {"of": 2}],
            stdout="out",
            exception=["not", "a", "string"],
            diff={"nor": "this"},
            rc="3",
            attempts=True,
            ignored="yes",
            beside=VISIBLE,
            warnings=["w", 5, ""],
        )
    )
    [event] = heard
    # A message that is a structure is made text, JSON's form of it; an exception and a diff are strings or nothing.
    assert event.data == {
        "name": "alpha",
        "status": "failed",
        "part": None,
        "task": "t",
        "message": '["a", "list", {"of": 2}]',
        "stdout": "out",
        "warnings": ["w"],
    }


def test_a_line_longer_than_the_bound_is_left_out_whole_and_the_read_goes_on(made) -> None:
    heard: list[jobs.Event] = []
    made.listen(heard.append)

    async def scenario(chunks: list[bytes]) -> events.Counts:
        stream = asyncio.StreamReader(limit=events.LINE_MOST)
        reader = events.Heard(made, IDENTITY, "alpha")
        reading = asyncio.ensure_future(reader.read(stream))
        for chunk in chunks:
            stream.feed_data(chunk)
            for _ in range(5):
                await asyncio.sleep(0)
        stream.feed_eof()
        return await reading

    long = b'{"event": "play", "name": "' + b"x" * (events.LINE_MOST + 10)
    # Fed whole, its end in the buffer; and fed in two, its end after the bound was passed.
    for chunks in (
        [long + b'"}\n' + _line(event="play", name="next")],
        [long, b'"}\n' + _line(event="play", name="next")],
    ):
        heard.clear()
        asyncio.run(scenario(chunks))
        assert [(event.text, event.data["status"]) for event in heard] == [
            (events.TOO_LONG.format(most=events.LINE_MOST), "unreadable"),
            ("next", "play"),
        ]
    # A line the child did not finish at the pipe's end is no event.
    heard.clear()
    asyncio.run(scenario([_line(event="play", name="whole"), b'{"event": "play", "na']))
    assert [event.text for event in heard] == ["whole"]


def test_the_counts_are_the_recap_s_where_there_is_one_else_counted_from_the_results(made) -> None:
    reader = events.Heard(made, IDENTITY, "alpha")
    for event in (
        {"event": "failed", "task": "a"},
        {"event": "failed", "task": "b", "ignored": True},
        {"event": "changed", "task": "c"},
        {"event": "changed", "task": "d"},
        {"event": "changed", "task": "e", "item": "one"},
        {"event": "unreachable", "task": "f"},
        {"event": "ok", "task": "g"},
    ):
        reader.hand(_line(**event))
    assert reader.counts == events.Counts(failed=1, unreachable=1, changed=2, recap=False)
    reader.hand(
        _line(event="stats", hosts={"agent-warehouse-x": {"ok": 4, "changed": 3, "failures": 2, "unreachable": 0}})
    )
    assert reader.counts == events.Counts(failed=2, unreachable=0, changed=3, recap=True)


def test_a_secret_is_struck_before_and_after_the_text_is_made_plain_and_before_it_is_cut(made) -> None:
    secret = Secret(REDACTED)
    reader = events.Heard(made, IDENTITY, "alpha", [secret])
    assert reader.clean(f"a {REDACTED} b") == f"a {MARK} b"
    assert reader.clean(f"{REDACTED[:3]}\x1b[1m{REDACTED[3:]}") == MARK
    # Cut after the strike: the secret straddles where the cut falls, and no part of it is left there, its mark whole.
    cut = reader.clean("w" * (events.MESSAGE_MOST - 10) + REDACTED + "w" * 20)
    assert REDACTED[:4] not in cut and MARK in cut and cut.endswith("…") and len(cut) == events.MESSAGE_MOST
    tail = reader.clean("w" * 20 + REDACTED + "w" * (events.OUTPUT_MOST - 10), events.OUTPUT_MOST, end=True)
    assert REDACTED[-4:] not in tail and MARK in tail and tail.startswith("…") and len(tail) == events.OUTPUT_MOST
    # A code point no UTF-8 holds is replaced, never handed on.
    assert reader.clean("a\udcffb") == "a?b"


@pytest.mark.parametrize("redacted", [[REDACTED], "one", [Secret(REDACTED), b"two"], Secret(REDACTED)])
def test_the_redaction_list_holds_secrets_alone(made, redacted) -> None:
    with pytest.raises(TypeError):
        events.Heard(made, IDENTITY, "alpha", redacted)
