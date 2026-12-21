"""Layer 2's root steps on a machine whose sudo asks a password (lib/claude_vm/guest/layer2/step.py's Context.run,
lib/claude_vm/guest/remote.py's as_root; card F24a; docs/architecture/engine/10-guest.md §16.10).

On a stand-in machine whose sudo asks (tests/unit/aw_machine.py), a root step's command runs once sudo -n is refused for
want of a password: a second session with sudo -S -p '' is sent the run's password, the vault's vm_password, as its
first line alone, and the call's word, then the step's own input, a Secret among it, only once the shell says sudo ran
it; the shell's lines are not the step's. The password is in no word or variable of any child, no file of the run, no
event, no text log and no record, in any form the run strikes, and each form a command says back is struck. Without a
password the step fails, said, and sudo is sent nothing; a wrong one costs one of sudo's attempts, never the step's
input read as a second, and is sent no more; a machine whose sudo asks none is reached by sudo -n alone and the password
is never asked for. Where sudo asks at -n and none at -S, or the shell's RAN comes after the wait, nothing runs: the
command never reads the password, the step's input or an end of input in place of its own.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import os
import re
import sys
import threading
import time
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

# A made-up password, with what a shell, JSON or a template would read as its own: a space, both quotes, a brace, a
# backslash, and letters outside ASCII, so that each of its forms is its own.
PASSWORD = 'f24a made-up "sudo" {{ password }}, it\'s a\\back, \u00e9t\u00e9'
WRONG = "f24a made-up, not the machine's"
# A made-up secret of the step's own, sent on its command's standard input after the password.
TOKEN = "f24a-made-up-step-token"
# Forms of the password the run strikes where a machine says them back: as given, as JSON writes it in ASCII and not,
# and as a shell's printf %q does; then, searched for alone, as repr does.
SAID_BACK = [
    PASSWORD,
    json.dumps(PASSWORD)[1:-1],
    json.dumps(PASSWORD, ensure_ascii=False)[1:-1],
    "".join(f"\\{each}" if each in remote.SHELL_QUOTED else each for each in PASSWORD),
]
FORMS = list(dict.fromkeys([*SAID_BACK, repr(PASSWORD)[1:-1]]))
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


def _slow_sudo(made_machine: Machine, seconds: float) -> None:
    """made_machine's sudo, made to sleep seconds before it reads anything on a -S call."""
    real = Path(os.path.realpath(made_machine.bin / "sudo")).parent / "sudo.py"
    (made_machine.bin / "sudo").unlink()
    (made_machine.bin / "sudo").write_text(
        "#!/bin/sh\n"
        f'case " $* " in *" -S "*) sleep {seconds:g};; esac\n'
        f'exec "{sys.executable}" -I "{real}" "{made_machine.directory}" "$@"\n'
    )
    (made_machine.bin / "sudo").chmod(0o755)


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
    password = remote.Password(lambda: Secret(PASSWORD))
    result = _root(_ctx(made, alpha, password), [Secret(TOKEN), "\n"])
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
    # Taken once the shell said GO: calls side by side send it without waiting.
    assert password.taken and not password.refused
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
            " give it: aw vault vm_password puts it"
        )
    assert [(call["n"], call["S"]) for call in alpha.sudo_calls()] == [(True, False)] * 2
    assert not (alpha.root_home / "given").exists()


def test_not_run_names_the_vault_only_where_sudo_asked_and_none_is_held_else_sudo_s_words_one_bounded_line() -> None:
    """step.not_run's sentence by case (reviews 483 and 489): none held where sudo asked (remote's NotRun.asked), the
    vault's; a password sudo did not take, so; one held where sudo asked, and sudo's own refusal, held or not, not run
    as root, in the machine's words, blaming neither sudo nor the vault, its source never asked; sudo false, the step
    ended before it began. The machine's words are one plain line of 400 at most in every branch."""
    locked = "sudo: account validation failure, is your account locked?"
    asked = remote.NotRun("sudo: a password is required", sudo=True, asked=True)
    not_taken, taken = remote.NotRun(remote.NOT_TAKEN, sudo=True), remote.NOT_TAKEN
    own = "it did not run as root on the machine:"
    refused = remote.Password(lambda: Secret(WRONG))
    refused.secret()
    refused._settled(False)
    calls: list[int] = []
    counted = remote.Password(lambda: calls.append(1) or Secret(PASSWORD))
    none = (
        "sudo on the machine asks dev for a password, and the fleet's vault holds no vm_password to give it:"
        " aw vault vm_password puts it"
    )
    long = remote.NotRun(f"\x1b[31m{locked}\x1b[0m\nsecond\tline {'x' * 1000}", sudo=True)
    rows = [
        (None, asked, none),
        (remote.Password(lambda: None), asked, none),
        (refused, not_taken, f"sudo on the machine did not take dev's password, the vault's vm_password: {taken}"),
        (remote.Password(lambda: Secret(PASSWORD)), asked, f"{own} sudo: a password is required"),
        (None, remote.NotRun(locked, sudo=True), f"{own} {locked}"),
        (remote.Password(lambda: None), remote.NotRun(locked, sudo=True), f"{own} {locked}"),
        (counted, remote.NotRun(locked, sudo=True), f"{own} {locked}"),
        (None, long, f"{own} {locked} second line {'x' * (399 - len(locked) - 13)}\u2026"),
        (None, remote.NotRun("Killed", sudo=False), "the step ended before it began on the machine: Killed"),
    ]
    for password, found, sentence in rows:
        assert step.not_run(found, "dev", password) == sentence, (password, found)
    assert calls == []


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
    # One -S session, one line read of it, ended at sudo's asking again (card J22): one failure, the step's own lines
    # never sent to sudo as more attempts; the second call is refused by sudo -n alone.
    calls = alpha.sudo_calls()
    seen = [(call["n"], call["S"], call["read"]) for call in calls]
    assert seen == [(True, False, 0), (True, False, 0)] and alpha.failures() == ["wrong"], (calls, alpha.failures())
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


class _SaysBack:
    """A step whose apply runs, as root, a command that says the file it is given back on both its streams, and fails
    with what came back."""

    name = "says-back"
    part = "claude_code"

    def __init__(self, said: Path) -> None:
        self.said = said
        self.result: runner.Result | None = None

    async def probe(self, ctx: step.Context) -> None:
        return None

    async def apply(self, ctx: step.Context, state: object) -> bool:
        words = ["/bin/sh", "-c", 'cat "$1"; cat "$1" >&2; exit 3', "sh", str(self.said)]
        self.result = await ctx.run(words, as_root=True, limits=QUICK)
        raise step.Failed(f"it said back {' | '.join(map(str, self.result.lines))}; and {self.result.said}")

    def difference(self, state: object) -> None:
        return None


def test_the_made_up_password_s_forms_are_five_and_distinct() -> None:
    assert len(FORMS) == 5 and len(set(SAID_BACK)) == 4


def test_each_form_of_the_password_a_root_command_says_back_by_sudo_s_is_struck(made, tmp_path, engine_guard) -> None:
    alpha = _machine(tmp_path, engine_guard, PASSWORD)
    said = tmp_path / "said-back"
    said.write_text("".join(f"{form}\n" for form in SAID_BACK))
    heard: list[jobs.Event] = []
    made.listen(heard.append)
    says = _SaysBack(said)
    ran = asyncio.run(step.run_steps(_ctx(made, alpha, remote.Password(lambda: Secret(PASSWORD))), [says]))
    # It ran by sudo -S, the job told nothing to redact: the strike is the call's own.
    assert [(call["n"], call["S"], call["outcome"]) for call in alpha.sudo_calls()][1:] == [(False, True, "ran")]
    result = says.result
    assert isinstance(result, runner.Done) and result.status == 3 and len(result.lines) == len(SAID_BACK), result
    assert ran.outcome == "failed" and ran.why.startswith("it said back "), ran
    dumped = tmp_path / "events.json"
    dumped.write_text(json.dumps([[event.kind, event.text, dict(event.data)] for event in heard]))
    for form in SAID_BACK:
        assert not [line for line in result.lines if form in line], form
        assert form not in result.said and form not in ran.why, form
    assert searched_for(FORMS, dumped) == []


def test_where_sudo_asks_at_n_and_none_at_s_the_shell_reads_the_password_in_place_of_its_word_and_runs_nothing(
    made, tmp_path, engine_guard, started
) -> None:
    alpha = _machine(tmp_path, engine_guard, PASSWORD)
    record = alpha.directory / "machine.json"

    def source() -> Secret:
        # Asked between the two sessions: from here on the machine's sudo asks none, as a timestamp made meanwhile,
        # or a rule that differs for /bin/sh, would have it.
        held = json.loads(record.read_text())
        held["sudo"] = None
        record.write_text(json.dumps(held))
        return Secret(PASSWORD)

    password = remote.Password(source)
    with pytest.raises(step.Failed) as failed:
        _root(_ctx(made, alpha, password), [Secret(TOKEN), "\n"])
    assert str(failed.value) == f"the step ended before it began on the machine: {remote.ASKED_NONE}"
    calls = alpha.sudo_calls()
    assert [(call["n"], call["S"], call["read"], call["outcome"]) for call in calls] == [
        (True, False, 0, "refused: a password is required"),
        (False, True, 0, "ran"),
    ]
    # The command never ran: neither the password, which the shell read in place of its word, nor the step's input
    # reached it; and the password is neither taken nor refused.
    assert not (alpha.root_home / "given").exists()
    assert not password.taken and not password.refused
    assert searched_for([*FORMS, TOKEN], alpha.directory) == []
    assert not [form for form in FORMS for argv, env in started if form in " ".join(argv) + json.dumps(env)]


def test_where_ran_comes_after_the_wait_the_shell_reads_its_input_s_end_and_runs_nothing(
    made, tmp_path, engine_guard, monkeypatch
) -> None:
    alpha = _machine(tmp_path, engine_guard, PASSWORD)
    # sudo takes the password only after the wait for RAN, the call's time less the grace, is over: about 7.5 s in,
    # and RAN comes about 12.5 s in, with some 3.5 s of the call left.
    monkeypatch.setattr(remote, "REFUSAL_GRACE", 8.0)
    _slow_sudo(alpha, 12.0)
    password = remote.Password(lambda: Secret(PASSWORD))
    began = time.monotonic()
    with pytest.raises(step.Failed) as failed:
        _root(_ctx(made, alpha, password), [Secret(TOKEN), "\n"], runner.Limits(seconds=16.0, silent=None))
    assert time.monotonic() - began < 16.0
    said = str(failed.value)
    began = "the step ended before it began on the machine"
    assert re.fullmatch(rf"{began}: sudo took longer than [0-9]+ s to run .*", said), said
    assert said.endswith(" s to run the shell with the password, so it read its input's end, not its word"), said
    calls = alpha.sudo_calls()
    assert [(call["n"], call["S"], call["read"], call["outcome"]) for call in calls] == [
        (True, False, 0, "refused: a password is required"),
        (False, True, 1, "ran"),
    ]
    # sudo ran the shell with the password, and the command never ran: no empty file of root's. No GO came, so the
    # password is neither taken nor refused.
    assert not (alpha.root_home / "given").exists()
    assert not password.taken and not password.refused


def test_a_password_inside_the_shell_s_own_lines_hides_none_of_them(made, tmp_path, engine_guard) -> None:
    # RAN, GO and HELD are found in what the machine said before the strike: a password inside each, as "shell" is,
    # takes none of them away, and the step's lines are its command's alone.
    inside = "shell"
    assert all(inside in line for line in (remote.RAN, remote.GO, remote.HELD))
    alpha = _machine(tmp_path, engine_guard, inside)
    password = remote.Password(lambda: Secret(inside))
    result = _root(_ctx(made, alpha, password), [Secret(TOKEN), "\n"])
    assert isinstance(result, runner.Done) and result.status == 0, result
    assert result.lines == (f"root {alpha.account}",)
    assert (alpha.root_home / "given").read_text() == f"{TOKEN}\n"
    assert [(call["n"], call["S"], call["read"]) for call in alpha.sudo_calls()] == [(True, False, 0), (False, True, 1)]
    assert password.taken and not password.refused


def test_a_step_of_another_account_s_runs_as_it_through_sudo_n_and_a_root_step_as_root_as_before() -> None:
    """Review 646's H1: a controller's reach logs in as a VM's automation account and its steps are vm_user's (the
    context's person): each command not as root goes through the machine's sudo -n as that account, with its home; a
    root step is root's through sudo as before; a person who is the account logged in as, or none, changes nothing,
    and one that is no account's name is refused."""
    identity = "agent-warehouse-0123abcd-0123-4567-89ab-0123456789ab"
    made = runner.machine(identity, "192.0.2.5", "aw-auto", Path("/nowhere/cp"), known_hosts=Path("/nowhere/known"))
    stopping = threading.Event()
    person = step.Context(None, made, identity, {}, {}, stopping, person="dev")  # type: ignore[arg-type]
    alone = step.Context(None, made, identity, {}, {}, stopping)  # type: ignore[arg-type]
    same = step.Context(None, made, identity, {}, {}, stopping, person="aw-auto")  # type: ignore[arg-type]
    assert person.command(["id", "-un"]) == [remote.SUDO, "-n", "-u", "dev", "-H", "--", "id", "-un"]
    assert person.command(["id"], as_root=True) == alone.command(["id"], as_root=True) == remote.root_command(["id"])
    assert alone.command(["id"]) == same.command(["id"]) == ["id"]
    assert (person.account, alone.account, same.account) == ("dev", "aw-auto", "aw-auto")
    with pytest.raises(runner.Refused, match="^a step's person is vm_user's account name"):
        step.Context(None, made, identity, {}, {}, stopping, person="-oProxyCommand=x")  # type: ignore[arg-type]


@pytest.mark.anyio
async def test_a_step_s_run_with_a_person_is_root_s_sudo_alone_as_root_and_the_person_s_sudo_alone_else(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review 647's H1-R: the words Context.run hands the SSH runner, as its probe P1 recorded them: a root step with a
    person given is root's sudo of the command as given, never root's sudo of the person's (which ran it as vm_user);
    one not as root the person's sudo; with no person, root's alone and the command alone. With a root Target too
    (card L20d), as_root goes through it alone, the command as given, and the rest as before through target."""
    identity = "agent-warehouse-0123abcd-0123-4567-89ab-0123456789ab"
    made = runner.machine(identity, "192.0.2.5", "aw-auto", Path("/nowhere/cp"), known_hosts=Path("/nowhere/known"))
    owner = dataclasses.replace(made, account="owner")
    ran: list[list[str]] = []
    accounts: list[str] = []

    async def recorded(job: object, target: runner.Target, command: list[str], *args: object) -> runner.Result:
        ran.append(list(command))
        accounts.append(target.account)
        return runner.Done(0, (), "")

    monkeypatch.setattr(runner, "run", recorded)
    for person, root_at in (("dev", None), ("", None), ("dev", owner)):
        given = {"person": person, "root": root_at}
        ctx = step.Context(None, made, identity, {}, {}, threading.Event(), **given)  # type: ignore[arg-type]
        await ctx.run(["id", "-un"], as_root=True, limits=QUICK)
        await ctx.run(["id", "-un"], limits=QUICK)
    root = remote.root_command(["id", "-un"])
    dev = [remote.SUDO, "-n", "-u", "dev", "-H", "--", "id", "-un"]
    assert ran == [root, dev, root, ["id", "-un"], root, dev]
    assert accounts == ["aw-auto"] * 4 + ["owner", "aw-auto"]
    assert root[root.index("--") :] == ["--", "id", "-un"]
    # Review 647's M1: a step names the account it acts as (Context.account), never the one logged in as.
    layer2 = REPO / "lib" / "claude_vm" / "guest" / "layer2"
    named = [
        path.name
        for path in sorted(layer2.glob("*.py"))
        if path.name != "step.py" and "target.account" in path.read_text()
    ]
    assert named == []


@pytest.mark.anyio
async def test_a_sign_in_s_helper_and_its_login_s_read_are_vm_user_s_as_root_alone_from_the_automation_account(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review 646's H1: where the run logs in as the automation account and its steps are vm_user's, a sign-in's helper
    verb as the account logged in as is refused in its own words, nothing started (its unit, as root, runs it as
    vm_user), and the read of the login stored is vm_user's, as root."""
    from claude_vm.guest import states
    from claude_vm.guest.signin import claude, keeper

    identity = "agent-warehouse-0123abcd-0123-4567-89ab-0123456789ab"
    made = runner.machine(identity, "192.0.2.5", "aw-auto", Path("/nowhere/cp"), known_hosts=Path("/nowhere/known"))
    ctx = step.Context(None, made, identity, {}, {}, threading.Event(), person="dev")  # type: ignore[arg-type]
    asked: dict[str, Any] = {}

    async def unrun(*args: object, **kwargs: object) -> None:
        raise AssertionError("the helper was started as the account logged in as")

    async def document(job: object, target: runner.Target, ask: dict[str, Any], **given: object) -> dict[str, object]:
        asked.update(given, ask=ask, account=target.account)
        return {"user": {"claude": {"login": True}}}

    monkeypatch.setattr(remote, "helper", unrun)
    monkeypatch.setattr(states, "document", document)
    said = await keeper._verb(ctx, "start", {}, 5.0, "python3")
    assert said == (None, {}, keeper.AS_ROOT_ALONE.format(verb="signin-start", person="dev", account="aw-auto"))
    assert await claude.stored(ctx) is True
    assert (asked["ask"]["user"], asked["root"], asked["account"]) == ("dev", True, "aw-auto"), asked
