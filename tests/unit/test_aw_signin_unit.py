"""The keeper of Claude Code's sign-in in a transient unit, lib/claude_vm/guest/signin/keeper.py and the helper's
signin-start, signin-end and signin-watch in lib/claude_vm/guest/helper/signin.py (card F26, the add-on's;
docs/architecture/engine/10-guest.md §16.10), in process: systemd-run's words, the port read as claude.py reads it, the
keepers' order, complete's and watch's verdicts from claude's words, the callback held to the attempt's port and state,
and a unit's code never asked of the helper. molecule/keeper/ runs the unit itself on systemd 249, 255 and 259.
"""

from __future__ import annotations

import asyncio
import pwd
from types import SimpleNamespace

import pytest
from aw_signins import CLAUDE_RELEASE, CLIENT, FULL_PAGE, NOT_WHOLE, REFUSED, SCOPE, SHORT_PAGE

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
    assert helper.TAKEN == 1


@pytest.mark.parametrize(
    "page",
    [
        FULL,
        FULL.replace(str(PORT), "0"),
        FULL.replace(str(PORT), "65536"),
        FULL.replace("localhost", "evil.example"),
        FULL + "&redirect_uri=http%3A%2F%2Flocalhost%3A1%2Fcallback",
        SHORT,
    ],
)
def test_the_record_s_port_is_the_one_claude_py_reads_of_the_same_page(page: str) -> None:
    assert helper.port(page) == claude._port(page)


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


def _ctx(ran: list[tuple[str, bool, dict[str, object]]], answers: list[object], monkeypatch) -> SimpleNamespace:
    """A context whose remote.helper answers answers in turn, each call recorded in ran; claude found and its login
    stored."""

    async def helped(job, target, verb, words, *, asked, as_root, **rest) -> object:
        ran.append((verb, as_root, dict(asked)))
        return answers.pop(0)

    async def found(ctx) -> tuple[str, str]:
        return "/home/dev/.local/bin/claude", ""

    async def stored(ctx, python: str = "") -> bool:
        return True

    monkeypatch.setattr(remote, "helper", helped)
    monkeypatch.setattr(claude, "find", found)
    monkeypatch.setattr(claude, "stored", stored)
    monkeypatch.setattr(claude, "bounds", lambda settings: BOUND)
    job, target = SimpleNamespace(redact=lambda code: None), SimpleNamespace(identity="alpha", account="dev")
    return SimpleNamespace(job=job, target=target, machine="alpha", settings={}, password=None, become_exe="", env={})


WAITING = remote.Answer(
    helper.DONE,
    ({"unit": helper._unit(IDENT), "invocation": INVOCATION, "lines": [SHORT, FULL], "ended": False},),
    "",
)
PIPED = remote.Answer(helper.DONE, ({"lines": [SHORT, FULL], "ended": None},), "")


@pytest.mark.parametrize(
    ("first", "piped"),
    [
        (WAITING, False),
        (remote.NotRun("sudo: a password is required", sudo=True), True),
        (remote.Answer(helper.NO_UNIT, ({"error": "no unit of systemd's is kept here"},), ""), True),
    ],
    ids=["unit", "no-root", "no-systemd"],
)
def test_the_unit_is_tried_first_as_root_and_the_pipe_kept_where_sudo_or_systemd_is_not(
    first: object, piped: bool, monkeypatch
) -> None:
    ran: list[tuple[str, bool, dict[str, object]]] = []
    ctx = _ctx(ran, [first, PIPED], monkeypatch)
    signin = asyncio.run(keeper.start(ctx, record={"host": "here"}))
    assert signin.state == "waiting" and signin.port == PORT, signin
    assert [(verb, as_root) for verb, as_root, _ in ran] == [("signin-start", True)] + piped * [("signin-start", False)]
    assert ran[0][2]["unit"] == helper.UNIT and ran[0][2]["account"] == "dev"
    if piped:
        assert "unit" not in ran[1][2] and "account" not in ran[1][2] and ran[1][2]["files"] == keeper.FILES
    assert isinstance(signin, keeper.Held) and (signin.unit, signin.invocation) == (
        ("", "") if piped else (helper._unit(IDENT), INVOCATION)
    )


def _held(again: bool = False) -> keeper.Held:
    pages = {"page": SHORT, "full_page": FULL, "port": PORT}
    return keeper.Held(IDENT, "alpha", "alpha", "waiting", **pages, again=again, unit="u", invocation=INVOCATION)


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


def _watched(ended: bool, watched: bool, *lines: str) -> remote.Answer:
    return remote.Answer(helper.DONE, ({"ended": ended, "watched": watched, "lines": list(lines)},), "")


@pytest.mark.parametrize(
    ("answer", "state", "ended"),
    [
        (_watched(True, True, "Login successful."), "signed_in", False),
        (_watched(True, True), "failed", False),
        (_watched(False, True), "waiting", False),
        (_watched(True, False), "failed", False),
        (remote.Answer(helper.IN_THE_WAY, ({"other": True},), ""), "failed", True),
    ],
)
def test_the_browser_s_return_is_judged_by_claude_s_words_read_through_its_output(
    answer: remote.Answer, state: str, ended: bool, monkeypatch
) -> None:
    ran: list[tuple[str, bool, dict[str, object]]] = []
    ctx = _ctx(ran, [answer, remote.Answer(helper.DONE, ({"ended": True},), "")], monkeypatch)
    signin = asyncio.run(keeper.watch(ctx, _held()))
    assert signin.state == state, signin
    assert ran[0][:2] == ("signin-watch", True) and ran[0][2]["invocation"] == INVOCATION
    assert [verb for verb, _, _ in ran[1:]] == ended * ["signin-end"]


CALLBACK = f"http://localhost:{PORT}/callback?code=abc&state={STATE}"


@pytest.mark.parametrize(
    ("address", "kept"),
    [
        (CALLBACK, True),
        (CALLBACK.replace(str(PORT), str(PORT + 1)), False),
        (CALLBACK.replace("localhost", "127.0.0.1"), False),
        (CALLBACK.replace("/callback", "/"), False),
        (CALLBACK.replace(STATE, "t" * 43), False),
        (CALLBACK.replace("code=abc", "code="), False),
        (CALLBACK + "&more=1", False),
        (CALLBACK + "#frag", False),
        (CALLBACK.replace("http:", "https:"), False),
        (CALLBACK + " ", False),
    ],
)
def test_only_the_attempt_s_own_callback_is_sent_to_its_port(address: str, kept: bool) -> None:
    assert keeper.callback(_held(), address) == (address if kept else "")
