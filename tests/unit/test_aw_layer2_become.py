"""Layer 2's root steps on a machine whose sudo asks a password (lib/claude_vm/guest/layer2/step.py's Context.run,
lib/claude_vm/guest/remote.py's as_root; card F24a; docs/architecture/engine.md §16.10).

On a stand-in machine whose sudo asks (tests/unit/aw_machine.py), a root step's command runs once sudo -n is refused for
want of a password: a second session with sudo -S -p '' is sent the run's password, the vault's vm_password, as its
first line alone, and the step's own input, a Secret among it, only once the shell says sudo ran the command; that line
is not the step's. The password is in no word or variable of any child, no file of the run, no event, no text log and
no record, in any form the run strikes. Without a password the step fails, said, and sudo is sent nothing; a wrong one
costs one of sudo's attempts, never the step's input read as a second, and is sent no more in the run; a machine whose
sudo asks none is reached by sudo -n alone and the password is never asked for.
"""

from __future__ import annotations

import asyncio
import json
import os
import threading
from pathlib import Path
from typing import Any

import pytest
from aw_kit import searched_for
from aw_machine import Machine, filed, machine, ssh_stand_in, target
from harness import REPO

from claude_vm.fleet import paths
from claude_vm.guest import remote
from claude_vm.guest.layer2 import step
from claude_vm.runs import children, rundir, textlog
from claude_vm.runs import job as jobs
from claude_vm.secret import Secret
from claude_vm.ssh import runner

# A made-up password, with what a shell, JSON or a template would read as its own: a space, a quote, a brace.
PASSWORD = 'f24a made-up "sudo" {{ password }}'
WRONG = "f24a made-up, not the machine's"
# A made-up secret of the step's own, sent on its command's standard input after the password.
TOKEN = "f24a-made-up-step-token"
# Each form of the password the run strikes: as given, as JSON writes it, and as repr does.
FORMS = list(
    dict.fromkeys(
        [
            PASSWORD,
            json.dumps(PASSWORD)[1:-1],
            json.dumps(PASSWORD, ensure_ascii=False)[1:-1],
            repr(PASSWORD)[1:-1],
        ]
    )
)
QUICK = runner.Limits(seconds=30.0)
# A call that waits for sudo to run the command a few seconds alone, where a wrong password keeps it from running.
BRIEF = runner.Limits(seconds=12.0, silent=3.0)
# A command as root that says who it runs as, and keeps what its standard input gave it in root's home.
WHO = ["/bin/sh", "-c", 'echo "$USER $SUDO_USER"; cat > "$HOME/given"']


@pytest.fixture
def made(home: Path):
    """A job of this process's own with its run's directory, as configure's run has; both gone after."""
    job = jobs.create(
        paths.jobs_dir(paths.home(REPO)), "deploy", "deploy alpha", "pve", ["alpha"], {"kind": "terminal"}, True
    )
    rundir.make(job)
    yield job
    textlog.finish(job)
    rundir.remove(job)
    jobs.drop(job)


@pytest.fixture
def started(monkeypatch) -> list[tuple[list[str], dict[str, str]]]:
    """The words and the environment of every child the runner starts, as children.start is given them."""
    seen: list[tuple[list[str], dict[str, str]]] = []
    real = children.start

    async def start(job, argv, own, env, *rest, **more):
        seen.append((list(argv), dict(env)))
        return await real(job, argv, own, env, *rest, **more)

    monkeypatch.setattr(children, "start", start)
    return seen


def _machine(tmp_path: Path, engine_guard, password: str | None) -> Machine:
    root = tmp_path / "machines"
    made_machine = machine(root, "alpha", sudo_password=password)
    filed(made_machine)
    engine_guard.first_on_path(ssh_stand_in(root, [made_machine]))
    return made_machine


def _ctx(job: jobs.Job, made_machine: Machine, password: Any) -> step.Context:
    env = dict(os.environ)
    cancelled = threading.Event()
    return step.Context(
        job, target(made_machine), made_machine.identity, {}, env, cancelled, become_exe="sudo", password=password
    )


def _root(ctx: step.Context, stdin: runner.Input = b"", limits: runner.Limits = QUICK) -> runner.Result:
    return asyncio.run(ctx.run(WHO, as_root=True, limits=limits, stdin=stdin))


class _AsRoot:
    """A step whose apply runs WHO as root."""

    name = "as-root"
    part = "claude_code"

    async def probe(self, ctx: step.Context) -> None:
        return None

    async def apply(self, ctx: step.Context, state: object) -> bool:
        await ctx.run(WHO, as_root=True, limits=QUICK)
        return True

    def difference(self, state: object) -> None:
        return None


def test_a_root_step_where_sudo_asks_runs_with_the_password_on_standard_input_alone_and_finds_it_nowhere_else(
    made, tmp_path, engine_guard, started
) -> None:
    alpha = _machine(tmp_path, engine_guard, PASSWORD)
    heard: list[jobs.Event] = []
    made.listen(heard.append)
    log = textlog.start(made, textlog.Logs(tmp_path / "logs"), "deploy", True)
    assert log is not None
    made.redact(Secret(PASSWORD))
    ctx = _ctx(made, alpha, remote.Password(lambda: Secret(PASSWORD)))
    result = _root(ctx, [Secret(TOKEN), "\n"])
    # Root, by sudo -S, after sudo -n was refused for want of it; the shell's line is not the step's.
    assert isinstance(result, runner.Done) and result.status == 0, result
    assert result.lines == (f"root {alpha.account}",)
    calls = alpha.sudo_calls()
    assert [(call["n"], call["S"], call["read"], call["outcome"]) for call in calls] == [
        (True, False, 0, "refused: a password is required"),
        (False, True, 1, "ran"),
    ]
    # The step's own input, a Secret, reached its command, after the password and never read by sudo.
    assert (alpha.root_home / "given").read_text() == f"{TOKEN}\n"
    # The second session's words: sudo -S with an empty prompt, the command after the shell by its path.
    words = [argv for argv, _ in started]
    assert len(words) == 2 and "-n" in " ".join(words[0]) and "-S -p '' -H -- /bin/sh -c" in " ".join(words[1])
    # In no word or variable of any child, no file of the run (it writes none), event, text log or record, in any
    # form the run strikes.
    assert not [form for form in FORMS for argv, env in started if form in " ".join(argv) + json.dumps(env)]
    textlog.finish(made)
    dumped = tmp_path / "events.json"
    dumped.write_text(json.dumps([[event.kind, event.text, dict(event.data)] for event in heard]))
    directory = rundir.made(made)
    assert directory is not None and list(directory.iterdir()) == []
    assert searched_for(FORMS, dumped, made.folder, log.path, alpha.directory) == []
    assert not [form for form in FORMS if form in result.said]


def test_a_root_step_where_sudo_asks_and_no_password_is_held_fails_said_and_sudo_is_sent_none(
    made, tmp_path, engine_guard
) -> None:
    alpha = _machine(tmp_path, engine_guard, PASSWORD)
    for password in (None, remote.Password(lambda: None)):
        ran = asyncio.run(step.run_steps(_ctx(made, alpha, password), [_AsRoot()]))
        assert ran.outcome == "failed", ran
        assert ran.why == (
            f"sudo on the machine asks {alpha.account} for a password, and the fleet's vault holds no vm_password to"
            " give it: set vm_password there"
        )
    assert [(call["n"], call["S"]) for call in alpha.sudo_calls()] == [(True, False)] * 2
    assert not (alpha.root_home / "given").exists()


def test_a_wrong_password_costs_one_attempt_never_reads_the_step_s_input_and_is_sent_no_more(
    made, tmp_path, engine_guard
) -> None:
    alpha = _machine(tmp_path, engine_guard, PASSWORD)
    asked: list[int] = []
    password = remote.Password(lambda: asked.append(1) or Secret(WRONG))
    ctx = _ctx(made, alpha, password)
    for _ in range(2):
        with pytest.raises(step.Failed, match=f"^sudo on the machine did not take {alpha.account}'s password"):
            _root(ctx, b"a line of the step's own\nand another\n", BRIEF)
    # One -S session, one line read of it: the step's own lines were never sent to sudo as more attempts; the second
    # call is refused by sudo -n alone.
    calls = alpha.sudo_calls()
    seen = [(call["n"], call["S"], call["read"]) for call in calls]
    assert seen == [(True, False, 0), (False, True, 1), (True, False, 0)], calls
    assert password.refused and asked == [1]
    assert not (alpha.root_home / "given").exists()


def test_a_root_step_where_sudo_asks_none_stays_sudo_n_and_never_asks_for_the_password(
    made, tmp_path, engine_guard
) -> None:
    alpha = _machine(tmp_path, engine_guard, None)
    asked: list[int] = []
    result = _root(_ctx(made, alpha, remote.Password(lambda: asked.append(1) or Secret(PASSWORD))), b"its own\n")
    assert isinstance(result, runner.Done) and result.status == 0 and result.lines == (f"root {alpha.account}",)
    assert [(call["n"], call["S"]) for call in alpha.sudo_calls()] == [(True, False)] and asked == []
    assert (alpha.root_home / "given").read_text() == "its own\n"


def test_a_step_s_password_is_the_run_s_password_or_none(made, tmp_path, engine_guard) -> None:
    alpha = _machine(tmp_path, engine_guard, None)
    with pytest.raises(runner.Refused, match="^a step's sudo password is the run's Password"):
        _ctx(made, alpha, Secret(PASSWORD))
