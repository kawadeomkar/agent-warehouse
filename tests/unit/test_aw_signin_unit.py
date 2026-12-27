"""The keeper of Claude Code's sign-in in a transient unit, lib/claude_vm/guest/signin/keeper.py and the helper's
signin-start, signin-end and signin-watch in lib/claude_vm/guest/helper/signin.py (card F26, the add-on's;
docs/architecture/engine/10-guest.md §16.10), in process: systemd-run's words, the port read as claude.py reads it, the
keepers' order, complete's and watch's verdicts from claude's words, the callback held to the attempt's port and state,
a unit's code never asked of the helper, the writer's ours() table, systemd-run's failures told apart and two starts
held apart by one lock. molecule/keeper/ runs the unit itself on systemd 249, 255 and 259.
"""

from __future__ import annotations

import asyncio
import fcntl
import json
import os
import pwd
import re
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from aw_signins import CLAUDE_RELEASE, CLIENT, FOREIGN_PAGE, FULL_PAGE, NOT_WHOLE, REFUSED, SCOPE, SHORT_PAGE
from hypothesis import example, given
from hypothesis import strategies as st

from claude_vm.guest import remote
from claude_vm.guest.helper import signin as helper
from claude_vm.guest.layer2.step import Failed
from claude_vm.guest.signin import claude, keeper
from claude_vm.secret import Secret
from claude_vm.ssh import runner

IDENT, INVOCATION, PORT, STATE = "c" * 32, "d" * 32, 41234, "s" * 43
FULL = FULL_PAGE.format(client=CLIENT, port=PORT, scope=SCOPE, challenge="x" * 43, state=STATE)
SHORT = SHORT_PAGE.format(challenge="x" * 43)
CODE = "the-pasted-code#its-state"
BOUND = claude.Bounds(words=(), answer=7, approval=60)
BEGAN = 1_765_000_000.0
LOGIN = (66306, 1234567, 471, 1_765_000_000_123_456_789)


def test_systemd_run_keeps_claude_on_the_pipe_its_shell_opens_unsandboxed_and_cleaned_after() -> None:
    user = pwd.struct_passwd(("dev", "x", 1000, 1000, "", "/home/dev", "/bin/bash"))
    words = helper.argv(IDENT, user, "dev", "/home/dev/.local/bin/claude", ["--claudeai"], 120)
    folder = helper._folder(IDENT)
    command = words[words.index("--") + 1 :]
    assert command == ["/bin/sh", "-c", helper.SHELL, "sh", f"{folder}/in", "/home/dev/.local/bin/claude"] + [
        "auth",
        "login",
        "--claudeai",
    ]
    assert helper.SHELL.startswith('exec 0<>"$1"')
    for word in ("--service-type=exec", "--collect", "--uid=dev", "--gid=dev", f"--setenv=BROWSER={folder}/browser"):
        assert word in words, word
    properties = [words[at + 1] for at, word in enumerate(words) if word == "-p"]
    assert "RuntimeMaxSec=120" in properties and f"ExecStopPost=+/bin/rm -rf {folder}" in properties
    for never in ("StandardInput=", "PrivateNetwork=", "IPAddressDeny=", "Type=simple"):
        assert not any(never in word for word in words), never


@pytest.mark.parametrize(
    "page",
    [
        FULL,
        FULL.replace(str(PORT), "0"),
        FULL.replace(str(PORT), "65536"),
        FULL.replace("localhost", "evil.example"),
        FULL + "&redirect_uri=http%3A%2F%2Flocalhost%3A1%2Fcallback",
        FOREIGN_PAGE.format(port=PORT, state=STATE),
        SHORT,
    ],
)
def test_the_record_s_port_is_the_one_claude_py_reads_of_the_same_page(page: str) -> None:
    assert helper.PAGE_PATTERN == claude.PAGE_PATTERN
    assert helper.port(page) == (claude._port(page) if re.match(claude.PAGE_PATTERN, page) else None)


def test_the_keeper_and_the_helper_name_the_unit_and_its_statuses_alike() -> None:
    assert (keeper.UNIT, keeper.DONE, keeper.IN_THE_WAY, keeper.NO_UNIT) == (
        helper.UNIT,
        helper.DONE,
        helper.IN_THE_WAY,
        helper.NO_UNIT,
    )


def test_a_unit_s_code_is_never_asked_of_the_helper(capsys) -> None:
    assert helper.main("complete", {"id": IDENT, "unit": helper.UNIT, "invocation": INVOCATION}) == helper.BAD
    assert "never through the helper" in capsys.readouterr().out


def _ctx(
    ran: list[tuple[str, bool, dict[str, object]]], answers: list[object], monkeypatch, *, kept: bool = True
) -> SimpleNamespace:
    """A context whose remote.helper answers answers in turn, each call recorded in ran; claude found and its login
    stored where kept."""

    async def helped(job, target, verb, words, *, asked, as_root, **rest) -> object:
        ran.append((verb, as_root, dict(asked)))
        return answers.pop(0)

    async def found(ctx) -> tuple[str, str]:
        return "/home/dev/.local/bin/claude", ""

    async def stored(ctx, python: str = "") -> bool:
        return kept

    monkeypatch.setattr(remote, "helper", helped)
    monkeypatch.setattr(claude, "find", found)
    monkeypatch.setattr(claude, "stored", stored)
    monkeypatch.setattr(claude, "bounds", lambda settings: BOUND)
    job, target = SimpleNamespace(redact=lambda code: None), SimpleNamespace(identity="alpha", account="dev")
    return SimpleNamespace(
        job=job, target=target, account="dev", machine="alpha", settings={}, password=None, become_exe="", env={}
    )


WAITING = remote.Answer(
    helper.DONE,
    (
        {
            "unit": helper._unit(IDENT),
            "invocation": INVOCATION,
            "began": BEGAN,
            "login": list(LOGIN),
            "lines": [SHORT, FULL],
            "ended": False,
        },
    ),
    "",
)
PIPED = remote.Answer(helper.DONE, ({"lines": [SHORT, FULL], "ended": None},), "")


# As remote.helper gives it: sudo -n refused for want of a password, so asked (F55).
SUDO = remote.NotRun("sudo: a password is required", sudo=True, asked=True)


@pytest.mark.parametrize(
    ("first", "refused", "piped", "said"),
    [
        (WAITING, False, False, ""),
        (SUDO, False, True, ""),
        (SUDO, True, True, "did not take dev's password"),
        (remote.Answer(helper.NO_UNIT, ({"error": "no unit of systemd's is kept here"},), ""), False, True, ""),
        (remote.Answer(helper.FAILED, ({"error": "systemd-run \x1b[31mexited 1"},), ""), False, None, "exited 1"),
        (remote.NotRun("python3: not found", sudo=False), False, None, "python3: not found"),
    ],
    ids=["unit", "no-root", "refused-password", "no-systemd", "failed", "no-python"],
)
def test_the_unit_is_tried_first_as_root_and_the_pipe_kept_where_sudo_or_systemd_is_not(
    first: object, refused: bool, piped: bool | None, said: str, monkeypatch
) -> None:
    ran: list[tuple[str, bool, dict[str, object]]] = []
    ctx = _ctx(ran, [first, PIPED], monkeypatch)
    ctx.password = SimpleNamespace(refused=True) if refused else None
    signin = asyncio.run(keeper.start(ctx, record={"host": "here"}))
    assert said in signin.said and "\x1b" not in signin.said, signin
    assert ("waits on the pipe" in signin.said) == refused, signin
    assert [(verb, as_root) for verb, as_root, _ in ran] == [("signin-start", True)] + bool(piped) * [
        ("signin-start", False)
    ]
    if piped is None:
        assert signin.state == "failed", signin
        return
    assert signin.state == "waiting" and signin.port == PORT, signin
    assert ran[0][2]["unit"] == helper.UNIT and ran[0][2]["account"] == "dev"
    if piped:
        assert "unit" not in ran[1][2] and "account" not in ran[1][2] and ran[1][2]["files"] == keeper.FILES
    assert isinstance(signin, keeper.Held) and (signin.unit, signin.invocation, signin.began, signin.login) == (
        ("", "", 0.0, None) if piped else (helper._unit(IDENT), INVOCATION, BEGAN, LOGIN)
    )


@pytest.mark.parametrize(
    ("second", "said"),
    [(SUDO, "sudo on the machine asks dev for a password"), (remote.Answer(helper.NO_UNIT, ({},), ""), "no unit")],
    ids=["sudo", "no-unit"],
)
def test_a_second_start_as_root_after_an_earlier_attempt_was_ended_fails_where_sudo_or_systemd_did_not_run_it(
    second: object, said: str, monkeypatch
) -> None:
    ran: list[tuple[str, bool, dict[str, object]]] = []
    other = {"id": "e" * 32, "invocation": "f" * 32, "pid": 7, "run": '{"host": "gone"}', "port": PORT}
    stopped = remote.Answer(helper.DONE, ({"ended": True},), "")
    answers = [remote.Answer(helper.IN_THE_WAY, ({"other": other},), ""), stopped, second, stopped, PIPED]
    ctx = _ctx(ran, answers, monkeypatch)
    monkeypatch.setattr(keeper.desktop, "controller_run_state", lambda run: {"state": "gone"})
    signin = asyncio.run(keeper.start(ctx, record={"host": "here"}))
    assert signin.state == "failed" and "could not be kept on the machine" in signin.said and said in signin.said
    ident = signin.id
    assert [(verb, as_root, asked.get("id")) for verb, as_root, asked in ran] == [
        ("signin-start", True, ident),
        ("signin-end", True, "e" * 32),
        ("signin-start", True, ident),
    ]


def _held(again: bool = False) -> keeper.Held:
    pages = {"page": SHORT, "full_page": FULL, "port": PORT}
    unit = {"unit": "u", "invocation": INVOCATION, "began": BEGAN, "login": LOGIN}
    return keeper.Held(IDENT, "alpha", "alpha", "waiting", **pages, again=again, **unit)


ACCEPTED = (keeper.WRITTEN, ("Login successful.", '{"ended": true}'))
REFUSE = (keeper.WRITTEN, (REFUSED[CLAUDE_RELEASE], '{"ended": true}'))
SILENT = (keeper.WRITTEN, ('{"ended": true}',))
PARTIAL = (keeper.WRITTEN, (NOT_WHOLE[CLAUDE_RELEASE], '{"ended": false}'))


@pytest.mark.parametrize(
    ("written", "again", "state", "ended"),
    [
        (ACCEPTED, False, "signed_in", False),
        (REFUSE, False, "failed", False),
        (SILENT, False, "failed", False),
        (PARTIAL, False, "waiting", False),
        (PARTIAL, True, "failed", True),
        ((keeper.WRITTEN, ('{"ended": false}',)), False, "failed", True),
        ((keeper.NOT_THIS, ()), False, "failed", False),
        ((keeper.ENDED, ()), False, "failed", False),
        ((keeper.NO_LINE, ()), False, "cancelled", True),
        ((keeper.NOT_A_PIPE, ()), False, "failed", True),
        ((keeper.WRITTEN, ("not a document",)), False, "failed", True),
        (None, False, "failed", False),
    ],
)
def test_a_unit_s_code_is_judged_by_claude_s_words_alone_and_never_said(
    written: tuple[int, tuple[str, ...]] | None, again: bool, state: str, ended: bool, monkeypatch
) -> None:
    ran: list[tuple[str, bool, dict[str, object]]] = []
    ctx = _ctx(ran, [remote.Answer(helper.DONE, ({"ended": True},), "")], monkeypatch)
    given: list[tuple[list[str], bool, object]] = []

    async def run(command, *, as_root: bool = False, limits, stdin=b"") -> runner.Result:
        given.append((list(command), as_root, stdin))
        if written is None:
            raise Failed(f"ssh said {CODE}")
        return runner.Done(written[0], written[1], "")

    ctx.run = run
    signin = asyncio.run(keeper.complete(ctx, _held(again), Secret(CODE)))
    assert signin.state == state, signin
    assert CODE not in repr(signin) and CODE not in " ".join(given[0][0])
    assert given[0][1] is True and isinstance(given[0][2], Secret)
    assert given[0][0][-4:] == [IDENT, INVOCATION, str(BOUND.answer), str(claude.ASKED_SECONDS)]
    assert [(verb, asked.get("invocation")) for verb, _, asked in ran] == ended * [("signin-end", INVOCATION)]
    if written == REFUSE:
        assert REFUSED[CLAUDE_RELEASE] in signin.said
    if written == PARTIAL and not again:
        assert signin.again


def _watched(ended: bool, watched: bool, *lines: str, login: str = "unknown") -> remote.Answer:
    return remote.Answer(helper.DONE, ({"ended": ended, "watched": watched, "lines": list(lines), "login": login},), "")


@pytest.mark.parametrize(
    ("answer", "state", "said", "ended"),
    [
        (_watched(True, True, "Login successful."), "signed_in", "", False),
        (_watched(True, True), "failed", keeper.NO_ANSWER, False),
        (_watched(False, True), "waiting", "", False),
        (_watched(True, False, login="new"), "signed_in", "", False),
        (_watched(True, False, login="old"), "failed", keeper.LEFT, False),
        (_watched(True, False, login="none"), "failed", claude.GONE, False),
        (remote.Answer(helper.IN_THE_WAY, ({"other": True},), ""), "failed", keeper.OTHER_NOW, True),
        (SUDO, "failed", "sudo on the machine asks dev for a password", True),
        (remote.Answer(helper.NO_UNIT, ({"error": "no unit here"},), ""), "failed", "no unit here", True),
    ],
    ids=["words", "silent", "waits", "new-login", "old-login", "no-login", "other", "sudo", "no-unit"],
)
def test_the_browser_s_return_is_judged_by_claude_s_words_or_a_login_this_attempt_made(
    answer: object, state: str, said: str, ended: bool, monkeypatch
) -> None:
    ran: list[tuple[str, bool, dict[str, object]]] = []
    ctx = _ctx(ran, [answer, remote.Answer(helper.DONE, ({"ended": True},), "")], monkeypatch)
    signin = asyncio.run(keeper.watch(ctx, _held()))
    assert (signin.state, said in signin.said) == (state, True), signin
    assert ran[0][:2] == ("signin-watch", True)
    assert {name: ran[0][2][name] for name in ("invocation", "account", "login")} == {
        "invocation": INVOCATION,
        "account": "dev",
        "login": list(LOGIN),
    }
    assert [verb for verb, _, _ in ran[1:]] == ended * ["signin-end"]


def _ended(**document: object) -> remote.Answer:
    return remote.Answer(helper.DONE, (document,), "")


@pytest.mark.parametrize(
    ("answer", "state", "said"),
    [
        (_ended(ended=True), "cancelled", ""),
        (remote.Answer(helper.IN_THE_WAY, ({"other": True},), ""), "cancelled", ""),
        (_ended(ended=False, login="new"), "signed_in", ""),
        (_ended(ended=False, login="old"), "failed", keeper.LEFT),
        (_ended(ended=False, login="none"), "failed", claude.GONE),
        (_ended(ended=False, login="unknown"), "failed", claude.GONE),
        (SUDO, "failed", "sudo on the machine asks dev for a password"),
    ],
    ids=["stopped", "another", "new-login", "old-login", "no-login", "unknown", "sudo"],
)
def test_end_cancels_a_unit_it_stopped_and_judges_one_ended_by_itself_as_watch_does(
    answer: object, state: str, said: str, monkeypatch
) -> None:
    ran: list[tuple[str, bool, dict[str, object]]] = []
    signin = asyncio.run(keeper.end(_ctx(ran, [answer], monkeypatch), _held()))
    assert (signin.state, said in signin.said) == (state, True), signin
    assert [(verb, as_root, asked.get("invocation")) for verb, as_root, asked in ran] == [
        ("signin-end", True, INVOCATION)
    ]
    assert (ran[0][2]["account"], ran[0][2]["login"]) == ("dev", list(LOGIN))


LOCKED = remote.NotRun("sudo: account validation failure, is your account locked?", sudo=True)


@pytest.mark.parametrize(
    ("password", "found", "said", "vault"),
    [
        (lambda: Secret("the-vm-password"), LOCKED, f"it did not run as root on the machine: {LOCKED.said}", False),
        (lambda: None, LOCKED, f"it did not run as root on the machine: {LOCKED.said}", False),
        (lambda: Secret("the-vm-password"), SUDO, f"it did not run as root on the machine: {SUDO.said}", False),
        (lambda: None, SUDO, "the fleet's vault holds no vm_password", True),
    ],
    ids=["held", "none", "asked-held", "asked-none"],
)
def test_sudo_s_refusal_is_said_in_its_words_and_names_the_vault_only_where_sudo_asked_and_none_is_held(
    password: object, found: remote.NotRun, said: str, vault: bool, monkeypatch
) -> None:
    """The keeper says step.not_run's sentence (F55): sudo's own refusal in its words, held password or none; the
    vault named only where sudo asked for a password and the vault holds none."""
    ran: list[tuple[str, bool, dict[str, object]]] = []
    ctx = _ctx(ran, [found, _ended(ended=True)], monkeypatch)
    ctx.password = remote.Password(password)
    signin = asyncio.run(keeper.watch(ctx, _held()))
    assert signin.state == "failed" and said in signin.said, signin
    assert ("vm_password" in signin.said) == vault and "the-vm-password" not in signin.said, signin


CALLBACK = f"http://localhost:{PORT}/callback?code=abc&state={STATE}"


_CODE = st.from_regex(r"[A-Za-z0-9_-]{1,12}", fullmatch=True)


# Each part of the attempt's own callback, and what it may be changed to.
CHANGES = {
    "scheme": ["https", "ftp"],
    "host": ["127.0.0.1", "[localhost", "localhost.", "[::1]", "LOCALHOST"],
    "port": [str(PORT + 1), "99999", ""],
    "path": ["/", "/callback/", "/Callback", "/callback/x"],
    "code": [""],
    "state": ["t" * 43, STATE[:-1], ""],
    "more": [[("more", "1")], [("code", "x")], [("state", STATE)]],
    "after": ["#frag", " ", "\n"],
}


@st.composite
def _returned(draw) -> tuple[str, str, bool]:
    """Where a browser may come back to: the attempt's own callback, its parameters in either order, with one part
    changed or none - its address, its code, and whether it is the attempt's own."""
    parts: dict = {"scheme": "http", "host": "localhost", "port": str(PORT), "path": "/callback", "code": draw(_CODE)}
    parts |= {"state": STATE, "more": [], "after": ""}
    changed = draw(st.one_of(st.none(), st.sampled_from(sorted(CHANGES))))
    if changed is not None:
        parts[changed] = draw(st.sampled_from(CHANGES[changed]))
    pairs = draw(st.permutations([("code", parts["code"]), ("state", parts["state"]), *parts["more"]]))
    port = f":{parts['port']}" if parts["port"] else ""
    query = "&".join(f"{key}={value}" for key, value in pairs)
    address = f"{parts['scheme']}://{parts['host']}{port}{parts['path']}?{query}{parts['after']}"
    return address, parts["code"], changed is None


@given(returned=_returned())
@example(returned=(CALLBACK, "abc", True))
@example(returned=(CALLBACK.replace(str(PORT), str(PORT + 1)), "abc", False))
@example(returned=(CALLBACK.replace("localhost", "127.0.0.1"), "abc", False))
@example(returned=(CALLBACK.replace("/callback", "/"), "abc", False))
@example(returned=(CALLBACK.replace(STATE, "t" * 43), "abc", False))
@example(returned=(CALLBACK.replace("code=abc", "code="), "", False))
@example(returned=(CALLBACK + "&more=1", "abc", False))
@example(returned=(CALLBACK + "#frag", "abc", False))
@example(returned=(CALLBACK.replace("http:", "https:"), "abc", False))
@example(returned=(CALLBACK + " ", "abc", False))
@example(returned=(CALLBACK.replace("localhost", "[localhost"), "abc", False))
@example(returned=(CALLBACK.replace(str(PORT), "99999"), "abc", False))
def test_only_the_attempt_s_own_callback_is_sent_to_its_port_and_its_code_never_said(returned) -> None:
    """Only the attempt's exact callback is kept - localhost at its port, /callback, its code and its full page's
    state, nothing else - and the code is in no repr: not the address kept, not the sign-in's."""
    address, code, own = returned
    given = Secret(address)
    kept = keeper.callback(_held(), given)
    assert kept is (given if own else None), address
    assert keeper.callback(_held(), address) is None
    assert not code or f"code={code}" not in repr(kept) + repr(_held())


def _writer(shown: dict[str, str], kept: object) -> dict[str, object]:
    """UNIT_WRITER's functions, its systemctl and its record read replaced by shown and kept."""
    found: dict[str, object] = {"__name__": "aw_signin_unit_writer"}
    exec(keeper.UNIT_WRITER, found)
    found["show"], found["record"] = (lambda name: shown), (lambda path: kept)
    return found


OTHER = "e" * 32
RECORD = {"id": IDENT, "invocation": INVOCATION}


@pytest.mark.parametrize(
    ("shown", "kept", "status"),
    [
        ({"ActiveState": "active", "InvocationID": INVOCATION}, RECORD, 0),
        ({"ActiveState": "active", "InvocationID": INVOCATION}, None, 4),
        ({"ActiveState": "active", "InvocationID": INVOCATION}, {**RECORD, "id": OTHER}, 4),
        ({"ActiveState": "active", "InvocationID": INVOCATION}, {**RECORD, "invocation": OTHER}, 3),
        ({"ActiveState": "active", "InvocationID": OTHER}, RECORD, 3),
        ({"ActiveState": "inactive", "InvocationID": ""}, RECORD, 4),
        ({"ActiveState": "deactivating", "InvocationID": INVOCATION}, RECORD, 4),
    ],
)
def test_the_writer_writes_only_to_the_attempt_s_own_unit_still_active(
    shown: dict[str, str], kept: object, status: int
) -> None:
    ours = _writer(shown, kept)["ours"]
    assert callable(ours)
    assert ours(helper._folder(IDENT), helper._unit(IDENT), IDENT, INVOCATION) == (status, shown)


@pytest.mark.parametrize(("load", "taken"), [("loaded", True), ("not-found", False)])
def test_a_name_is_taken_only_where_systemd_has_it_loaded_after_and_else_its_words_are_said(
    load: str, taken: bool, monkeypatch
) -> None:
    monkeypatch.setattr(helper, "_show", lambda name: {"LoadState": load})
    told = helper.not_started(helper._unit(IDENT), 1, "Unknown assignment: NoSuchProperty=1\n")
    assert told["taken"] is taken
    assert ("its name is taken" in str(told["error"])) is taken
    assert ("systemd-run exited 1: Unknown assignment: NoSuchProperty=1" in str(told["error"])) is not taken


def test_a_start_while_another_is_being_started_is_refused(tmp_path: Path, monkeypatch, capsys) -> None:
    lock = tmp_path / "aw-signin.lock"
    monkeypatch.setattr(helper, "LOCK", str(lock))
    monkeypatch.setattr(helper, "_here", lambda: True)
    monkeypatch.setattr(helper, "_units", lambda: pytest.fail("a start went past the lock"))
    asked = {"id": IDENT, "unit": helper.UNIT, "account": "dev", "claude": "/bin/claude", "words": [], "record": {}}
    held = os.open(lock, os.O_RDWR | os.O_CREAT)
    try:
        fcntl.flock(held, fcntl.LOCK_EX)
        status = helper.main("start", {**asked, "lasts": 30, "page": 1.0, "full": 1.0})
    finally:
        os.close(held)
    assert status == helper.FAILED and "another sign-in is being started" in capsys.readouterr().out


def test_a_start_stops_only_a_unit_named_for_an_attempt(tmp_path: Path, monkeypatch, capsys) -> None:
    ran: list[list[str]] = []
    stale, foreign = helper._unit(OTHER), f"{helper.PREFIX}someone-else.service"
    monkeypatch.setattr(helper, "LOCK", str(tmp_path / "aw-signin.lock"))
    monkeypatch.setattr(helper, "UNITS", str(tmp_path / "units"))
    monkeypatch.setattr(helper, "_here", lambda: True)
    monkeypatch.setattr(helper, "_units", lambda: [stale, foreign])
    monkeypatch.setattr(helper, "_show", lambda name: {"LoadState": "loaded", "ActiveState": "active"})
    monkeypatch.setattr(helper, "_run", lambda argv, seconds=0: ran.append(argv) or (0, "", ""))
    account = pwd.getpwuid(os.getuid()).pw_name
    asked = {"id": IDENT, "unit": helper.UNIT, "account": account, "claude": "/bin/claude", "words": [], "record": {}}
    status = helper.main("start", {**asked, "lasts": 30, "page": 1.0, "full": 1.0})
    assert status == helper.FAILED and "already has a unit" in capsys.readouterr().out
    assert ran == [[helper.SYSTEMCTL, "stop", stale], [helper.SYSTEMCTL, "reset-failed", stale]]


@pytest.mark.parametrize(
    ("change", "login"),
    [
        ("none", "none"),
        ("made", "new"),
        ("kept", "old"),
        ("rewritten", "new"),
        ("replaced", "new"),
        ("removed", "none"),
        ("unknown", "unknown"),
    ],
)
def test_a_login_counts_as_this_attempt_s_only_where_the_file_changed_since_it_started_whatever_its_date(
    change: str, login: str, tmp_path: Path, monkeypatch
) -> None:
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    monkeypatch.setattr(helper.pwd, "getpwnam", lambda name: SimpleNamespace(pw_dir=str(home)))
    credentials, ahead = home / ".claude" / ".credentials.json", (time.time_ns() + 3600 * 10**9,) * 2
    if change not in ("none", "made"):
        credentials.write_text("{}")
        os.utime(credentials, ns=ahead)
    before = helper._identity("dev")
    assert before == ([] if change in ("none", "made") else [*before[:3], ahead[0]])
    if change == "made":
        credentials.write_text("{}")
    elif change == "rewritten":
        credentials.write_text('{"a": 1}')
        os.utime(credentials, ns=ahead)
    elif change == "replaced":
        replacing = home / ".claude" / "next"
        replacing.write_text("{}")
        os.utime(replacing, ns=ahead)
        replacing.replace(credentials)
    elif change == "removed":
        credentials.unlink()
    assert helper._login("dev", None if change == "unknown" else before) == login
    if credentials.exists():
        credentials.unlink()
        credentials.symlink_to(tmp_path)
        assert helper._login("dev", before) == "none"


def test_a_sign_in_asked_again_over_a_waiting_unit_whose_job_has_ended_ends_that_unit_first(monkeypatch) -> None:
    """Card L92 (X5's 5b): a start meets an earlier attempt's unit still waiting on the machine, its record naming a
    run of this machine whose process has ended (its pid now another's, as a controller job's PID 1 under PrivatePIDs
    is): that unit is ended, as root by its invocation, before the new one starts, which waits."""
    from claude_vm import desktop

    ran: list[tuple[str, bool, dict[str, object]]] = []
    gone = json.dumps({**desktop.controller_run(), "start": "1"})
    other = {"id": OTHER, "invocation": "f" * 32, "pid": 7, "run": gone, "port": PORT}
    stopped = remote.Answer(helper.DONE, ({"ended": True},), "")
    ctx = _ctx(ran, [remote.Answer(helper.IN_THE_WAY, ({"other": other},), ""), stopped, WAITING], monkeypatch)
    signin = asyncio.run(keeper.start(ctx))
    assert signin.state == "waiting", signin
    assert [(verb, as_root, asked.get("id"), asked.get("invocation")) for verb, as_root, asked in ran] == [
        ("signin-start", True, signin.id, None),
        ("signin-end", True, OTHER, "f" * 32),
        ("signin-start", True, signin.id, None),
    ]


@pytest.mark.parametrize("case", ["answered", "its-asker-gone", "its-record-unwritten"])
def test_a_start_whose_answer_cannot_be_given_stops_the_unit_it_started(
    tmp_path: Path, monkeypatch, capsys, case: str
) -> None:
    """Card L92 (X5's 5b): a start whose job has gone while claude came up (the pipe of its answer closed) stops the
    unit it has just started, which nothing else would end before its RuntimeMaxSec, and fails; one answered leaves the
    unit waiting. Review 736's L5: so does any failure after the unit's start, its record's write among them, the
    failure raised."""
    answered = case != "its-asker-gone"
    ran: list[list[str]] = []
    monkeypatch.setattr(helper, "UNITS", str(tmp_path))
    folder = Path(helper._folder(IDENT))
    folder.mkdir()
    (folder / "out").write_text(f"{SHORT}\n")
    (folder / "page").write_text(f"{FULL}\n")
    seen = {"LoadState": "loaded", "ActiveState": "active", "InvocationID": INVOCATION, "MainPID": "7"}
    monkeypatch.setattr(helper, "_show", lambda name: seen)
    monkeypatch.setattr(helper, "_run", lambda argv, seconds=0: ran.append(argv) or (0, "", ""))
    monkeypatch.setattr(helper, "_made", lambda path, gid, mode, text: Path(path).write_text(text or ""))
    if case == "its-record-unwritten":
        monkeypatch.setattr(helper, "_made", lambda path, gid, mode, text: Path(tmp_path / "gone" / "x").write_text(""))
    reader, writer = os.pipe()
    answer = os.fdopen(writer, "w")
    if not answered:
        os.close(reader)
        monkeypatch.setattr(helper.sys, "stdout", answer)
    kept = {"run": {}, "account": "dev", "started": BEGAN, "deadline": BEGAN + 60}
    status: object = None
    try:
        status = helper._unit_shown(IDENT, 1.0, 1.0, kept, [])
    except FileNotFoundError:
        status = "raised"
    finally:
        answer.close()
        if answered:
            os.close(reader)
    unit = helper._unit(IDENT)
    if case == "its-record-unwritten":
        assert status == "raised" and capsys.readouterr().out == ""
        assert ran == [[helper.SYSTEMCTL, "stop", unit], [helper.SYSTEMCTL, "reset-failed", unit]]
        return
    if answered:
        assert (status, ran) == (helper.DONE, []) and '"ended": false' in capsys.readouterr().out
        return
    assert status == helper.FAILED
    assert ran == [[helper.SYSTEMCTL, "stop", unit], [helper.SYSTEMCTL, "reset-failed", unit]]
