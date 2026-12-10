"""GitHub's ten: lib/claude_vm/guest/signin/github.py's count of the fleet's device-flow logins, the count each
device-flow block says, and the question asked before an eleventh (card F27; §16.10).

Every machine is F30's stand-in (tests/unit/aw_machine.py) with F38's gh (tests/unit/aw_signins.py), its login seeded
as tests/molecule/fake_gh.sh's state: a token with gho_, the prefix of a device-flow login, is of kind oauth, one with
ghp_ a token pasted by hand. The count reads gh's kind on every running machine at once through the probe, counts only
the oauth ones, leaves a stopped machine and the machine signing in out, and names one it could not read, a login
gh could not check with GitHub among them, each counted as a login (card F45); each sentence says GitHub's rule
as documented and not observed. Eleven machines: the tenth sign-in started with one sentence more; the eleventh asked
about at a pseudo-terminal of the test's own (harness._at_a_pseudo_terminal), Enter its no, which starts nothing and
leaves NEXT STEPS the two ways on, the token's setting the method to auto under web, and a yes starting it; with no
terminal, never started, github_login_auto_start or not.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import pickle
import sys
import time
from pathlib import Path

import harness
import pytest
import test_aw_signin_github
from aw_machine import target
from harness import REPO
from test_aw_signin_github import SIGNED_IN, _ctx, _gh, _heard, _logins, _reports, _Run, _settings, _waits

from claude_vm.fleet import paths
from claude_vm.guest.layer2 import github, step
from claude_vm.guest.signin import github as signin
from claude_vm.runs import ask
from claude_vm.runs import job as jobs
from claude_vm.ssh import runner
from claude_vm.tui import choose

job = test_aw_signin_github.job
reach = test_aw_signin_github.reach

PAGE = "https://github.com/login/device"
DOCUMENTED = (
    "GitHub documents, and no run here has observed, that it keeps ten such tokens for one user, one application and"
    " one set of scopes, revokes the oldest when an eleventh is made, and makes at most ten in an hour."
)
FIRST = (
    "This is GitHub CLI sign-in 1 of the ten GitHub keeps: this run counted no device-flow login with no other running"
    " machine of the fleet read, every account's and every set of scopes' alike, with stopped machines and your own"
    f" computers left out. {DOCUMENTED}"
)
FOURTH = (
    "This is GitHub CLI sign-in 4 of the ten GitHub keeps: this run counted 3 device-flow logins on the 3 other running"
    " machines of the fleet it could read, every account's and every set of scopes' alike, with the 1 stopped machine"
    f" and your own computers left out. {DOCUMENTED}"
)
TENTH = (
    "This is GitHub CLI sign-in 10 of the ten GitHub keeps: this run counted 9 device-flow logins on the 9 other"
    " running machines of the fleet it could read, every account's and every set of scopes' alike, with stopped"
    f" machines and your own computers left out. {DOCUMENTED} The next sign-in will end one of these logins."
)
ELEVENTH = (
    "This is GitHub CLI sign-in 11 of the ten GitHub keeps: this run counted 10 device-flow logins on the 10 other"
    " running machines of the fleet it could read, every account's and every set of scopes' alike, with stopped"
    f" machines and your own computers left out. {DOCUMENTED} So GitHub will end the oldest of the others, with"
    " nothing said on its machine, whose gh then reads as signed out."
)
ASKED = "Start GitHub CLI sign-in 11 on alpha anyway?"
NOT_STARTED = (
    "alpha: GitHub CLI sign-in 11 was not started, since {why}: GitHub would end one of the 10 device-flow logins this"
    f" run counted on the fleet's other machines. {DOCUMENTED}"
)
NO_TERMINAL = NOT_STARTED.format(why="there was no terminal to ask at")
ANSWERED_NO = (
    "alpha: GitHub CLI sign-in 11 was not started, since you answered no: GitHub may end one of the 9 device-flow"
    " logins this run counted on the fleet's other machines, or a login on the 1 machine it could not read."
    f" {DOCUMENTED}"
)
TWO_WAYS = (
    "aw login alpha --only github at a terminal, which asks first; or one token for every machine, aw vault"
    " github_token, then aw deploy alpha --tags github_projects"
)
WEB_WAYS = (
    "aw login alpha --only github at a terminal, which asks first; or one token for every machine, aw vault"
    " github_token, aw settings github_auth_method --value auto (web never uses a stored token), then aw deploy alpha"
    " --tags github_projects"
)
SHOWN = (
    "alpha: enter the code {code} at https://github.com/login/device and authorise GitHub CLI there. This run waits"
    " for that: the wait ends by itself when the code expires, after fifteen minutes, and Ctrl-C ends the whole run."
    " {count}"
)
GAVE = f"alpha: GitHub's device flow waits for the code this run gave to be entered at {PAGE}. {{count}}"


def _token(prefix: str, number: int) -> str:
    return f"{prefix}_fleet{number:015d}"


def _fleet(reach, logins: int, *, prefix: str = "gho") -> dict[str, object]:
    """logins stand-in machines of the fleet, each signed in to gh by a token of prefix's kind, by name."""
    made = {}
    for number in range(1, logins + 1):
        name = f"m{number:02}"
        made[name] = target(reach(name, **{"fake-token": _token(prefix, number)}))
    return made


def _next(heard: list[jobs.Event]) -> list[tuple[str, str]]:
    return [(event.data["matter"], event.text) for event in heard if event.kind == "next"]


def test_each_sentence_says_github_s_rule_as_documented_and_what_comes_at_the_tenth_and_after():
    """GitHub's rule is documented, not observed (X15a put off, O12a): every count says it, the tenth says the next
    one ends a login, and past the tenth that GitHub ends the oldest, with nothing said where it does."""
    assert signin.counted(signin.Count()) == FIRST
    assert signin.counted(signin.Count(3, 3, (), 1)) == FOURTH
    assert signin.counted(signin.Count(9, 9)) == TENTH
    assert signin.counted(signin.Count(10, 10)) == ELEVENTH
    assert signin.Count(10, 10).number == 11
    for logins in range(0, 12):
        said = signin.counted(signin.Count(logins, logins))
        assert said.count(DOCUMENTED) == 1
        assert ("The next sign-in will end one of these logins." in said) is (logins == 9)
        assert ("So GitHub will end the oldest of the others" in said) is (logins >= 10)
    supposed = [signin.counted(signin.Count(logins, logins, ("gone",))) for logins in (8, 9)]
    assert supposed[0].endswith("The next sign-in may end one of these logins.")
    assert "So GitHub may end the oldest of the others" in supposed[1]


def test_the_count_reads_gh_s_kind_on_every_running_machine_and_counts_the_device_flow_logins(job, reach, tmp_path):
    """Only a login of kind oauth counts: never a token pasted by hand, a signed-out gh or a login GitHub refused. A
    stopped machine is left out; one whose gh could not be read, out of reach, too old to say or holding a login gh
    could not check with GitHub, is named with why and counted as a login (F45, the owner's word of 2026-12-02); no
    token leaves its machine."""
    machines = {
        "oauth1": target(reach("oauth1", **{"fake-token": _token("gho", 1)})),
        "oauth2": target(reach("oauth2", **{"fake-token": _token("gho", 2)})),
        "pasted": target(reach("pasted", **{"fake-token": _token("ghp", 3)})),
        "out": target(reach("out")),
        "refused": target(reach("refused", **{"fake-token": _token("gho", 4), "fake-refused": ""})),
        "old": target(reach("old", **{"fake-token": _token("gho", 5), "fake-old": ""})),
        "gone": target(reach("gone", **{"fake-token": _token("gho", 6)}), known_hosts=tmp_path / "none"),
        "unchecked": target(reach("unchecked", **{"fake-token": _token("gho", 7), "fake-unchecked": ""})),
        "stopped": None,
    }
    heard = _heard(job)
    found = asyncio.run(signin.count(job, machines, env=dict(os.environ)))
    assert found == signin.Count(
        logins=2, read=5, unread=("gone", "old", "unchecked"), stopped=1, unchecked=("unchecked",)
    )
    assert signin.counted(found) == (
        "This is GitHub CLI sign-in 6 of the ten GitHub keeps: this run counted 2 device-flow logins on the 5 other"
        " running machines of the fleet it could read (not gone, old, which it could not read; not unchecked, where gh"
        " holds a login it could not check with GitHub; each counted as a login), every account's and every set"
        f" of scopes' alike, with the 1 stopped machine and your own computers left out. {DOCUMENTED}"
    )
    said = json.dumps([[event.text, dict(event.data)] for event in heard])
    kept = "".join(path.read_text(errors="replace") for path in job.folder.rglob("*") if path.is_file())
    assert [number for number in range(1, 8) if _token("gho", number)[4:] in said + kept] == []


def test_a_fresh_go_on_another_machine_is_a_sign_in_under_way_so_two_windows_never_make_an_eleventh(job, reach):
    """Card K14b, review 404's finding 2: aw code gives delta's window its go under ten, and the flow runs later, in
    the window; echo's count, made next, takes delta's go, under its fifteen minutes by delta's own clock, for the
    login it will make, so the two windows never make an eleventh unasked, and so it takes the flow's mark the go
    becomes. A mark past its time, or none, counts nothing. The count reads every machine's marks, and counts them only
    where its gh is signed out."""
    delta = reach("delta")
    machines = {**_fleet(reach, 9), "delta": target(delta)}
    go = signin.go_file({})
    assert asyncio.run(signin.count(job, machines, env=dict(os.environ), own=("delta",), go=go)).number == 10
    path = delta.home / go
    path.parent.mkdir(parents=True)
    path.write_text("0" * 16 + "\n")
    found = asyncio.run(signin.count(job, machines, env=dict(os.environ), own=("echo",), go=go))
    assert (found.number, found.pending, found.logins) == (11, ("delta",), 9)
    assert "(not delta, where a GitHub sign-in may be under way; each counted as a login)" in signin.counted(found)
    # As the window's flow starts, its terminal takes the go as the flow's own mark, read the same (review 412).
    path = path.rename(path.with_name(signin.FLOWING))
    assert asyncio.run(signin.count(job, machines, env=dict(os.environ), own=("echo",), go=go)).number == 11
    # Read for WAIT's seconds, as attend's mark is, past the go's fifteen minutes (review 412b, finding 3).
    past = time.time() - signin.WAIT + 20
    os.utime(path, (past, past))
    assert asyncio.run(signin.count(job, machines, env=dict(os.environ), own=("echo",), go=go)).number == 11
    past = time.time() - signin.WAIT - 5
    os.utime(path, (past, past))
    assert asyncio.run(signin.count(job, machines, env=dict(os.environ), own=("echo",), go=go)).number == 10


def test_aw_login_s_flow_under_way_on_delta_is_counted_by_echo_s_window_so_no_eleventh_is_made_unasked(
    job, reach, monkeypatch
):
    """Review 410's finding 1: while delta's aw login waits for its code, its mark (FLOW_MARK, written before its own
    count, and again as its flow starts: review 412's finding 3, here its count's mark aged past WAIT) makes echo's
    count, aw code's, read delta as a sign-in under way, so echo's window is held at the eleventh; the mark is gone
    once delta's flow ends, and the fleet then holds the login it made. GitHub approves delta's code only once echo's
    count has returned, so the flow is under way for all of that count on any runner (card K29c)."""
    delta = reach("delta", **{"fake-approve-held": "", "fake-approve-after": "0"})
    others = {**_fleet(reach, 9), "echo": target(reach("echo"))}
    machines = {**others, "delta": target(delta)}
    go, mark, shown, count = signin.go_file({}), delta.home / signin.FLOW_MARK, [], signin.count

    async def counted(*args, **values) -> signin.Count:
        found = await count(*args, **values)
        past = time.time() - signin.WAIT - 60
        os.utime(mark, (past, past))
        return found

    monkeypatch.setattr(signin, "count", counted)

    async def both() -> tuple[signin.Count, signin.Signin | None]:
        attended = signin.attend(_ctx(job, delta), fleet=others, run=_Run(job), show=shown.append)
        attending = asyncio.ensure_future(attended)
        for _ in range(600):
            if shown or attending.done():
                break
            await asyncio.sleep(0.05)
        assert shown and mark.is_file(), shown
        during = await count(job, machines, env=dict(os.environ), own=("echo",), go=go)
        (_gh(delta) / "fake-approve-held").unlink()
        return during, await attending

    during, signed = asyncio.run(both())
    assert (during.number, during.pending, during.logins) == (11, ("delta",), 9)
    assert signed is not None and signed.state == "signed_in" and not mark.exists()
    after = asyncio.run(count(job, machines, env=dict(os.environ), own=("echo",), go=go))
    assert (after.number, after.pending, after.logins) == (11, (), 10)


@pytest.mark.parametrize("read_first", [False, True], ids=["ended-before-the-marks-read", "ended-after-it"])
def test_a_flow_that_ends_mid_count_is_counted_once_as_its_login(job, reach, monkeypatch, read_first):
    """Card K29c, review 430's finding 1: echo's count reads delta while delta's aw login waits for its code, and the
    flow is approved and ends, its mark removed, just before or just after the count reads delta's marks. The count
    reads each machine's marks first and its gh after, never both at once, so the login is counted once, as made: 10
    with nothing pending, the eleventh made unasked, was CI's macOS reading of gh read first."""
    delta = reach("delta", **{"fake-approve-held": "", "fake-approve-after": "0"})
    others = {**_fleet(reach, 9), "echo": target(reach("echo"))}
    machines = {**others, "delta": target(delta)}
    held, mark, going = _gh(delta) / "fake-approve-held", delta.home / signin.FLOW_MARK, signin._going
    shown, read = [], []

    async def both() -> tuple[signin.Count, signin.Signin | None]:
        attending = asyncio.ensure_future(
            signin.attend(_ctx(job, delta), fleet=others, run=_Run(job), show=shown.append)
        )

        async def ends_around(job, each, env, go) -> str | None:
            if each is not machines["delta"]:
                return await going(job, each, env, go)
            if read_first:
                read.append(await going(job, each, env, go))
            held.unlink()
            await asyncio.wait([attending], timeout=30)
            if not read_first:
                read.append(await going(job, each, env, go))
            return read[0]

        for _ in range(600):
            if shown or attending.done():
                break
            await asyncio.sleep(0.05)
        assert shown and mark.is_file(), shown
        monkeypatch.setattr(signin, "_going", ends_around)
        during = await signin.count(job, machines, env=dict(os.environ), own=("echo",), go=signin.go_file({}))
        held.unlink(missing_ok=True)
        return during, await attending

    during, signed = asyncio.run(both())
    assert signed is not None and signed.state == "signed_in" and not mark.exists()
    assert read == [signin.PENDING if read_first else "none"]
    assert (during.number, during.pending, during.logins) == (11, (), 10)


@pytest.mark.parametrize(
    "result", [runner.Unreachable("ssh: connect: Connection timed out"), runner.Silent(""), runner.TimedOut((), "")]
)
def test_a_machine_whose_marks_are_not_reached_is_unread_at_once(job, reach, monkeypatch, result):
    """Review 430's finding 3: where the read of a machine's marks never reached it (ssh's own 255, or no answer in
    time), the count names it unread, counted as a login, and waits on no second read of its gh."""
    documents = []

    async def ran(*args, **values) -> object:
        return result

    async def document(*args, **values) -> dict:
        documents.append(args)
        return {}

    monkeypatch.setattr(signin.runner, "run", ran)
    monkeypatch.setattr(signin.states, "document", document)
    found = asyncio.run(signin.count(job, {"delta": target(reach("delta"))}, env=dict(os.environ), go="h/g"))
    assert (found.number, found.unread, documents) == (2, ("delta",), [])


def test_attend_s_mark_is_removed_where_its_count_fails_and_never_written_through_a_link_or_into_a_folder(
    job, reach, monkeypatch
):
    """Review 412's findings 5 and 4: the mark attend writes before its count is removed where the count fails (its
    finally), and a mark that is a link or a folder is refused before any write, so no count runs and no flow starts."""
    made, written = reach(), []

    async def failing(*args, **values) -> signin.Count:
        written.append((made.home / signin.FLOW_MARK).read_text())
        raise OSError("the pool could not be read")

    monkeypatch.setattr(signin, "count", failing)
    with pytest.raises(OSError):
        asyncio.run(signin.attend(_ctx(job, made), fleet={}, run=_Run(job), show=[].append))
    assert written == [f"{job.id}\n"] and not (made.home / signin.FLOW_MARK).exists()
    mark, elsewhere = made.home / signin.FLOW_MARK, made.home / "elsewhere"
    elsewhere.mkdir()
    for linked in (True, False):
        if linked:
            mark.symlink_to(elsewhere)
        else:
            mark.mkdir()
        with pytest.raises(step.Failed, match="is a link or no file"):
            asyncio.run(signin.attend(_ctx(job, made), fleet={}, run=_Run(job), show=[].append))
        assert list(elsewhere.iterdir()) == [] and list(mark.iterdir()) == []
        assert len(written) == 1 and _logins(made) == []
        if linked:
            mark.unlink()


def test_two_runs_counting_at_once_each_count_the_other_s_mark_so_both_are_held_at_the_tenth(job, reach):
    """Review 410's finding 1: each run marks its machine before it counts (aw code's COUNTING, aw login's
    FLOW_MARK), so of two that count at once at least one counts the other; here both do, and both are held, each
    saying so. aw login's is read for WAIT's seconds by the machine's own clock, past aw code's fifteen minutes."""
    delta, echo = reach("delta"), reach("echo")
    machines = {**_fleet(reach, 9), "delta": target(delta), "echo": target(echo)}
    go = signin.go_file({})
    (delta.home / go).parent.mkdir(parents=True)
    (delta.home / go).with_name(signin.COUNTING + "0" * 16).write_text("0" * 16 + "\n")
    (echo.home / signin.FLOW_MARK).parent.mkdir(parents=True)
    (echo.home / signin.FLOW_MARK).write_text("0" * 16 + "\n")
    for own, other in (("delta", "echo"), ("echo", "delta")):
        found = asyncio.run(signin.count(job, machines, env=dict(os.environ), own=(own,), go=go))
        assert (found.number, found.pending) == (11, (other,)), own
    for age, number in ((signin.WAIT - 20, 11), (signin.WAIT + 5, 10)):
        past = time.time() - age
        os.utime(echo.home / signin.FLOW_MARK, (past, past))
        assert asyncio.run(signin.count(job, machines, env=dict(os.environ), own=("delta",), go=go)).number == number


def test_a_sign_in_under_way_is_said_as_one_github_may_end_and_never_will(job, reach):
    """Review 410's finding 6: a login under way is not yet made, so with nine read the eleventh "may" end one, and
    the report not started names it beside the logins read."""
    found = signin.Count(9, 10, pending=("delta",))
    assert found.number == 11 and not signin.certain(found)
    said = signin.counted(found)
    assert "(not delta, where a GitHub sign-in may be under way; each counted as a login)" in said
    assert "So GitHub may end the oldest of the others" in said and "GitHub will end" not in said
    assert signin.not_started(github.wanted(_ctx(job, reach())), found, "you answered no") == (
        "alpha: GitHub CLI sign-in 11 was not started, since you answered no: GitHub may end one of the 9 device-flow"
        " logins this run counted on the fleet's other machines, or the login of a sign-in under way on delta."
        f" {DOCUMENTED}"
    )


def test_what_github_may_end_is_said_only_where_the_logins_read_do_not_pass_ten(job, reach):
    """Review 239: "will" or "would" where the logins read alone reach ten, "may" only where the unread ones are what
    could take the count past it; where it read no login, the report names only the machines it could not read."""
    ten = tuple(f"m{number:02}" for number in range(1, 11))
    assert "So GitHub will end the oldest of the others" in signin.counted(signin.Count(10, 10, ("gone",)))
    assert "So GitHub may end the oldest of the others" in signin.counted(signin.Count(0, 0, ten))
    want = github.wanted(_ctx(job, reach()))
    assert signin.not_started(want, signin.Count(0, 0, ten), "you answered no") == (
        "alpha: GitHub CLI sign-in 11 was not started, since you answered no: GitHub may end a login on the 10 machines"
        f" it could not read. {DOCUMENTED}"
    )
    assert signin.not_started(want, signin.Count(10, 10, ("gone",)), "you answered no") == (
        "alpha: GitHub CLI sign-in 12 was not started, since you answered no: GitHub would end one of the 10"
        " device-flow logins this run counted on the fleet's other machines, or a login on the 1 machine it could not"
        f" read. {DOCUMENTED}"
    )


def test_the_fleet_counted_is_each_machine_s_name_and_target_or_none(job):
    for fleet in ([("alpha", None)], {"alpha": ""}, {"alpha": "  "}, {"alpha": 1}, {1: None}):
        with pytest.raises(signin.runner.Refused, match="the fleet counted is each machine's name and its Target"):
            asyncio.run(signin.count(job, fleet, env={}))


def _status(state: str, error: str = "") -> dict[str, object]:
    """The probe's github part for an active account in state, gh's check's error with it (no token in either)."""
    account = {"state": state, "error": error, "active": True, "host": "github.com", "login": "molecule"}
    stdout = json.dumps({"hosts": {"github.com": [account]}})
    return {"found": True, "status": {"rc": 0, "stdout": stdout, "stderr": ""}, "kind": "", "marked": False}


GH_SAID = {
    "rate": _status("error", "HTTP 403: API rate limit exceeded for user ID 1. (https://api.github.com/)"),
    "slow": _status("timeout"),
    "revoked": _status("error", "HTTP 401: Bad credentials (https://api.github.com/)"),
    "oauth": {**_status("success"), "kind": "oauth"},
}


def test_only_github_s_401_reads_as_no_login_and_every_other_check_that_failed_is_counted(job, reach, monkeypatch):
    """GitHub's refusal is its 401 alone (layer 2's REFUSED): a 403, which a spent rate limit may give, and gh's timeout
    are logins gh could not check with GitHub, named and counted. A running machine with no Target is named with
    the reason it has none, and counted, a reason several share said once (review 250, 5); None is a stopped one, left
    out (review 236, A, B and Later 1)."""
    fleet = {name: target(reach(name)) for name in GH_SAID}

    async def said(_job, aimed, _asked, **_kwargs):
        return {"user": {"github": GH_SAID[next(name for name, each in fleet.items() if each is aimed)]}}

    monkeypatch.setattr(signin.states, "document", said)
    elsewhere = "nuc is another host of the fleet."
    machines = {**fleet, "waiting": "no address yet.", "stopped": None, "far": elsewhere, "farther": elsewhere}
    found = asyncio.run(signin.count(job, machines, env=dict(os.environ)))
    assert found == signin.Count(
        logins=1,
        read=2,
        unread=("far", "farther", "rate", "slow", "waiting"),
        stopped=1,
        unchecked=("rate", "slow"),
        unreached=(("far", elsewhere), ("farther", elsewhere), ("waiting", "no address yet.")),
    )
    assert found.number == 7
    assert (
        " (not rate, slow, where gh holds a login it could not check with GitHub; not far, farther: nuc is another host"
        " of the fleet; not waiting: no address yet; each counted as a login)"
    ) in signin.counted(found)


def test_attend_takes_the_fleet_and_the_run_each_with_no_default():
    """No caller starts a flow without the count, or turns the question past ten into a refusal by giving no run."""
    held = inspect.signature(signin.attend).parameters
    assert [held[name].default is inspect.Parameter.empty for name in ("fleet", "run")] == [True, True]


def test_every_device_flow_block_says_the_count(job, reach):
    """The machine signing in, in the fleet given by its key or its name, is not one of the others counted."""
    made, heard, shown = reach(), _heard(job), []
    fleet = {**_fleet(reach, 3), "stopped": None, "alpha": target(made), made.identity: target(made)}
    found = asyncio.run(signin.attend(_ctx(job, made), fleet=fleet, run=_Run(job), show=shown.append))
    assert found is not None and found.state == "signed_in" and found.code is not None
    assert [line.replace(found.code.reveal(), "<code>") for line in shown] == [
        SHOWN.format(code="<code>", count=FOURTH)
    ]
    assert _waits(heard) == [(GAVE.format(count=FOURTH), PAGE), ("", None)]
    assert _reports(heard) == [SIGNED_IN]


def test_the_tenth_is_started_with_one_sentence_more_and_no_question(job, reach, monkeypatch):
    fleet = _fleet(reach, 9)
    made, heard, shown = reach(), _heard(job), []

    async def never(*_args, **_kwargs):
        pytest.fail("the tenth sign-in is asked about")

    monkeypatch.setattr(ask, "ask", never)
    # The count is given the go's path, so aw login counts a window's sign-in under way as aw code does (card K14b).
    gone, count = [], signin.count

    async def counting(*args, go="", **kwargs):
        gone.append(go)
        return await count(*args, go=go, **kwargs)

    monkeypatch.setattr(signin, "count", counting)
    ctx = _ctx(job, made)
    found = asyncio.run(signin.attend(ctx, fleet=fleet, run=_Run(job), show=shown.append))
    assert gone == [signin.go_file(ctx.settings)] and gone[0].endswith("/.agent-warehouse/helpers/github-go")
    assert found is not None and found.state == "signed_in" and found.code is not None
    assert [line.replace(found.code.reveal(), "<code>") for line in shown] == [SHOWN.format(code="<code>", count=TENTH)]
    assert _waits(heard) == [(GAVE.format(count=TENTH), PAGE), ("", None)]
    assert len(_logins(made)) == 1


def test_with_no_terminal_the_eleventh_is_never_started_and_next_steps_names_the_two_ways(
    job, reach, monkeypatch, capsys
):
    """With nobody to ask (an agent's job, a script, a detached run), the question's default, no, is the answer: gh is
    never started, and the machine's NEXT STEPS name the way on at a terminal and the token for every machine.
    github_login_auto_start, which skips the question of whether to start at all, never skips this one: it is on."""
    fleet = _fleet(reach, 10)
    made, heard, shown = reach(), _heard(job), []
    monkeypatch.setattr(ask, "terminal", lambda: None)
    ctx = _ctx(job, made, _settings(github_login_auto_start=True))
    assert asyncio.run(signin.attend(ctx, fleet=fleet, run=_Run(job), show=shown.append)) is None
    assert shown == [] and _logins(made) == []
    # Its mark of a flow under way, written before its count, is gone with no flow started (card K14b).
    assert not (made.home / signin.FLOW_MARK).exists() and (made.home / signin.FLOW_MARK).parent.is_dir()
    assert _reports(heard) == [NO_TERMINAL]
    assert _next(heard) == [("github", TWO_WAYS)]
    assert [event.text for event in heard if event.kind == "step"] == [f"{ASKED}: not asked, with no terminal: no"]
    assert f"aw: not asked, with no terminal to ask at: {ASKED} - no" in capsys.readouterr().err


def test_under_the_web_method_the_token_s_way_on_also_sets_the_method_to_auto(job, reach):
    """web never uses a stored token, so the token alone would meet the device flow and this question again."""
    made = reach()
    assert signin.next_steps(github.wanted(_ctx(job, made))) == TWO_WAYS
    assert signin.next_steps(github.wanted(_ctx(job, made, _settings(github_auth_method="web")))) == WEB_WAYS


# A run at a pseudo-terminal, as a verb makes one, that signs alpha in with the fleet given: it writes down every event
# it emits and how attend ended.
QUESTION_RUN = r"""
import asyncio, json, os, pickle, sys
from pathlib import Path

lib, jobs_dir, given, folder = sys.argv[1:]
sys.path.insert(0, lib)
from claude_vm import runs
from claude_vm.guest.layer2 import step
from claude_vm.guest.signin import github

made_target, identity, settings, fleet = pickle.loads(Path(given).read_bytes())
folder = Path(folder)


def heard(event):
    said = {"kind": event.kind, "machine": event.machine, "text": event.text, "data": event.data}
    with (folder / "events.jsonl").open("a") as out:
        out.write(json.dumps(said, default=str) + "\n")


async def body(ctx):
    ctx.job.listen(heard)
    machine = step.Context(ctx.job, made_target, identity, settings, dict(os.environ), ctx.cancelled, become_exe="sudo")
    found = await github.attend(machine, fleet=fleet, run=ctx, show=lambda line: None)
    (folder / "ended").write_text("none" if found is None else found.state)
    return 0


draft = runs.Draft(
    Path(jobs_dir),
    "login",
    "aw login alpha --only github",
    "pve",
    ["alpha"],
    {"kind": "terminal"},
    True,
    values={"names": ["alpha"]},
    lock_machines=[("pve", "alpha")],
)
sys.exit(runs.run(draft, body))
"""


def _asked_at_a_terminal(reach, tmp_path: Path, keys: list[bytes], fleet: dict) -> tuple[str, str, list[dict]]:
    """alpha's sign-in past ten device-flow logins on fleet at a pseudo-terminal of the test's own, keys typed at the
    menu: how attend ended, what the terminal showed, and the run's events."""
    made = reach()
    given = tmp_path / "given.pickle"
    given.write_bytes(pickle.dumps((target(made), made.identity, _settings(), fleet)))
    folder = tmp_path / "run"
    folder.mkdir()
    jobs_dir = paths.jobs_dir(paths.home(REPO))
    argv = [sys.executable, "-I", "-X", "utf8", "-c", QUESTION_RUN, str(REPO / "lib"), str(jobs_dir), str(given)]
    env = {**os.environ, "TERM": "xterm-256color", "PYTHONUTF8": "1"}
    typed: list[bytes] = []

    def act(chunk: bytes, output: bytes, master: int, process) -> None:
        if typed or choose.HINT.encode() not in output or not harness._in_raw_mode(master):
            return
        for key in keys:
            os.write(master, key)
            typed.append(key)

    rc, raw = harness._at_a_pseudo_terminal(
        [*argv, str(folder)], tmp_path, env, size=(100, 30), act=act, timeout=120, poll=0.05
    )
    shown = raw.decode(errors="replace")
    assert rc == 0 and typed == keys, shown
    events = [json.loads(line) for line in (folder / "events.jsonl").read_text().splitlines()]
    return (folder / "ended").read_text(), shown, events


def test_the_eleventh_is_asked_about_at_a_terminal_and_enter_is_no(home, reach, tmp_path):
    """Nine device-flow logins and a machine out of reach, counted as a login: the eleventh is asked about."""
    gone = target(reach("m10", **{"fake-token": _token("gho", 10)}), known_hosts=tmp_path / "none")
    ended, shown, events = _asked_at_a_terminal(reach, tmp_path, [b"\r"], {**_fleet(reach, 9), "m10": gone})
    assert ended == "none", shown
    assert "This is GitHub CLI sign-in 11 of the ten GitHub keeps" in shown and ASKED in shown
    assert f"{ASKED} no" in shown
    texts = [(event["kind"], event["text"]) for event in events if event["kind"] in ("waiting", "step", "report")]
    assert texts == [("waiting", ASKED), ("waiting", ""), ("step", f"{ASKED}: no"), ("report", ANSWERED_NO)]
    assert [(event["data"]["matter"], event["text"]) for event in events if event["kind"] == "next"] == [
        ("github", TWO_WAYS)
    ]


def test_a_yes_at_the_terminal_starts_the_eleventh_and_its_block_says_what_github_will_do(home, reach, tmp_path):
    ended, shown, events = _asked_at_a_terminal(reach, tmp_path, [b"\x1b[A", b"\r"], _fleet(reach, 10))
    assert ended == "signed_in", shown
    assert f"{ASKED} yes" in shown
    waits = [event["text"] for event in events if event["kind"] == "waiting"]
    assert waits == [ASKED, "", GAVE.format(count=ELEVENTH), ""]
    assert [event["text"] for event in events if event["kind"] == "report"] == [SIGNED_IN]
