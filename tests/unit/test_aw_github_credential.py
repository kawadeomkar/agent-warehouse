"""gh's sign-in, layer 2's step github-auth (lib/claude_vm/guest/layer2/github.py; §16.10).

Every machine is F30's stand-in (tests/unit/aw_machine.py), reached through B3's runner and the stand-in ssh, its gh
tests/molecule/fake_gh.sh, the login a file in the machine's home; the token a canned one of TOKENS, never a real
one.

- Its cases of the sign-in, carried against the step: a token signs gh in once, again only when it changes, and marks
  the login with its digest at 0600; a login made by hand (a device flow's, a token pasted into gh) is not put over
  but under github_auth_method: token, and the token only lists there, said; a cleared token signs out only the marked
  login, by account, and its marker goes, while a pasted token, a device flow's, one from the environment and one that
  replaced the product's login stay; a token GitHub refuses fails under both methods, but one short of a scope under
  auto, which keeps listing, leaves gh signed out and names the scopes; a gh too old for --json is a named failure,
  quoted without control characters; gh is made git's helper once, only signed in; github_auth off touches nothing; a
  sign-in that follows in this run is said and leaves nothing to do; a second run changes nothing.
- Both directions converge: a machine is signed in and then signed out, with nothing of the token in the run's folder.
  Every event, file of the run and call of the stand-in ssh and gh is searched for every canned token, and the token
  joins the run's redaction list before the machine is read.
- The invariant with a test of its own: no sign-out is decided from a token's prefix.
- A method other than auto, web and token is refused before the machine is read, a GitHub App's token named; the
  check says what would change and changes nothing; the settings read are the rows and what the run sets.
"""

from __future__ import annotations

import ast
import asyncio
import dataclasses
import hashlib
import json
import os
import re
import subprocess
import threading
from pathlib import Path

import pytest
from aw_machine import Machine, filed, machine, ssh_stand_in, target
from harness import GH_CALLS, REPO, _lines, repo_texts

from claude_vm.fleet import passthrough, paths, registry, secrets
from claude_vm.guest.layer2 import github, step
from claude_vm.guest.layer2.github import GitHubAuth
from claude_vm.runs import job as jobs
from claude_vm.secret import Secret

# The canned tokens gh is handed or holds, never a real one: the vault's, an older one, a device flow's, one from the
# environment, and a classic token with repo alone, as earlier versions asked for.
USERNAME = "molecule"
TOKENS = {
    "vault": "ghp_vault00000000",
    "old": "ghp_old0000000000",
    "oauth": "gho_user000000000",
    "env": "ghp_env0000000000",
    "repo_only": "ghp_repoonly00000",
}
# What the stand-in gh stores at a device-flow login, and a fine-grained token a login report meets.
DEVICE_TOKEN = "gho_device0000000000"
FINE_GRAINED = "github_pat_000000000000"
# Every token any test hands a step or gh holds: none may reach a report.
CANNED = (*TOKENS.values(), "bad-token", DEVICE_TOKEN, FINE_GRAINED)
NOREPLY = f"4242+{USERNAME}@users.noreply.github.com"
# Control characters a machine's user could put in what gh prints: a title, a clipboard write (OSC 52) and a colour.
ESCAPES = "\x1b]0;owned\x07\x1b]52;c;b3duZWQ=\x07\x1b[31m"
# A page a machine's gh could name instead of GitHub's, made to look like it.
FOREIGN_PAGE = "https://github.com.login-device.example/device"
CONTROL = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f]")

SOURCE = REPO / "lib" / "claude_vm" / "guest" / "layer2" / "github.py"
LOGIN = "auth login --hostname github.com --git-protocol https --with-token --insecure-storage"
LOGOUT = f"auth logout --hostname github.com --user {USERNAME}"
SETUP = "auth setup-git --hostname github.com"
STEP = "github-auth"


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@pytest.fixture
def job(home: Path):
    """A job of this process's own, as a run that starts the runner's children has; dropped after the test."""
    made = jobs.create(
        paths.jobs_dir(paths.home(REPO)), "deploy", "deploy alpha", None, ["alpha"], {"kind": "terminal"}, True
    )
    yield made
    jobs.drop(made)


@pytest.fixture
def reach(tmp_path, engine_guard):
    """A maker of stand-in machines, each reached through the stand-in ssh, first on this test's PATH: gh holding
    stored (its source and its account's login where given), the product's marker of marked, a gh too old for --json
    where old (its words, "" for gh's own), gh made git's helper by hand where helper, two accounts where two, and its
    login's check failing where check names how (fake_gh.sh's unchecked, GitHub out of reach; or refused, a 401)."""
    root = tmp_path / "machines"
    made: list[Machine] = []
    engine_guard.first_on_path(ssh_stand_in(root, made))

    def make(
        name: str = "alpha",
        *,
        stored: str | None = None,
        source: str | None = None,
        login: str | None = None,
        marked: str | None = None,
        old: str | None = None,
        helper: bool = False,
        two: bool = False,
        check: str | None = None,
    ) -> Machine:
        gh = {}
        if stored is not None:
            gh["fake-token"] = stored + "\n"
        if source is not None:
            gh["fake-source"] = source
        if login is not None:
            gh["fake-login"] = login
        if old is not None:
            gh["fake-old"] = old
        if two:
            gh["fake-two-accounts"] = ""
        if check is not None:
            gh[f"fake-{check}"] = ""
        one = machine(root, name, gh=gh)
        filed(one)
        if marked is not None:
            _marker(one).parent.mkdir(parents=True)
            _marker(one).write_text(_digest(marked) + "\n")
        if helper:
            for value in ("", f"!{one.bin / 'gh'} auth git-credential"):
                _git(one, "--add", "credential.https://github.com.helper", value)
        made.append(one)
        ssh_stand_in(root, made)
        return one

    return make


def _git(made: Machine, *words: str) -> list[str]:
    result = subprocess.run(
        ["git", "config", "--file", str(made.home / ".gitconfig"), *words], capture_output=True, text=True, check=False
    )
    return result.stdout.splitlines()


def _marker(made: Machine) -> Path:
    return made.home / github.MARKER


def _stored(made: Machine) -> str | None:
    path = made.home / ".config" / "gh" / "fake-token"
    return path.read_text().strip() if path.exists() else None


def _gh_calls(made: Machine) -> list[str]:
    return _lines(made.home.joinpath(*GH_CALLS))


def _signed_out(made: Machine) -> int:
    """The calls of gh that signed out the product's login by its account, whatever else the logout was told."""
    return sum(call == LOGOUT or call.startswith(f"{LOGOUT} ") for call in _gh_calls(made))


def _helpers(made: Machine) -> list[str]:
    return _git(made, "--get-all", "credential.https://github.com.helper")


def _gh_helper(made: Machine) -> bool:
    """Whether git's helpers for github.com are gh's two entries, as gh setup-git writes them: an empty one, then
    gh by its path."""
    found = _helpers(made)
    return len(found) == 2 and found[0] == "" and bool(github.GH_HELPER.match(found[1]))


def _settings(token: str | None = None, **over: object) -> dict[str, object]:
    return {
        "github_auth": True,
        "github_auth_method": "auto",
        "github_login_scopes": (),
        "vm_name": "alpha",
        **({} if token is None else {"github_token": Secret(token)}),
        **over,
    }


def _ctx(job: jobs.Job, made: Machine, settings) -> step.Context:
    return step.Context(
        job, target(made), made.identity, settings, dict(os.environ), threading.Event(), become_exe="sudo"
    )


def _run(job: jobs.Job, made: Machine, token: str | None = None, **over: object) -> step.Ran:
    return asyncio.run(step.run_steps(_ctx(job, made, _settings(token, **over)), [GitHubAuth()]))


def _heard(job: jobs.Job) -> list[jobs.Event]:
    heard: list[jobs.Event] = []
    job.listen(heard.append)
    return heard


def _said(heard: list[jobs.Event]) -> tuple[list[str], dict[str, str]]:
    """The reports said, and each NEXT STEPS matter's last line."""
    reports = [event.text for event in heard if event.kind == "report"]
    nexts = {event.data["matter"]: event.text for event in heard if event.kind == "next"}
    return reports, nexts


def _leaks(job: jobs.Job, heard: list[jobs.Event], *machines: Machine) -> list[str]:
    """Every canned token found in an event, a file of the run's folder, or a call of the stand-in ssh or gh."""
    places = {"events": json.dumps([[event.text, dict(event.data)] for event in heard])}
    for path in sorted(job.folder.rglob("*")):
        if path.is_file():
            places[str(path)] = path.read_bytes().decode("utf-8", "replace")
    for made in machines:
        places[f"{made.name} ssh"] = json.dumps(made.calls())
        places[f"{made.name} gh"] = "\n".join(_gh_calls(made))
        places[f"{made.name} sudo"] = json.dumps(made.sudo_calls())
    return [f"{token} in {where}" for where, said in places.items() for token in CANNED if token in said]


# ------------------------------------------------------------------ signing in ----


def test_a_token_signs_gh_in_once_marks_it_and_a_second_run_changes_nothing(job, reach):
    made = reach()
    heard = _heard(job)
    assert _run(job, made, TOKENS["vault"]) == step.Ran("succeeded", ((STEP, True),))
    assert _stored(made) == TOKENS["vault"]
    assert _marker(made).read_text() == _digest(TOKENS["vault"]) + "\n"
    assert oct(_marker(made).stat().st_mode & 0o777) == "0o600"
    assert oct(_marker(made).parent.stat().st_mode & 0o777) == "0o700"
    assert TOKENS["vault"] not in _marker(made).read_text()
    assert _gh_helper(made)
    reports, nexts = _said(heard)
    assert reports == [
        f"alpha: signed in to GitHub as {USERNAME} with the personal access token this project put there."
    ]
    assert nexts == {"github": ""}
    assert _run(job, made, TOKENS["vault"]) == step.Ran("succeeded", ((STEP, False),))
    calls = _gh_calls(made)
    assert calls.count(LOGIN) == 1 and calls.count(SETUP) == 1, calls
    assert _said(heard)[0][-1] == (
        f"alpha: already signed in to GitHub as {USERNAME} with the personal access token this project put there."
    )


def test_a_changed_token_signs_gh_in_again_and_marks_the_new_one(job, reach):
    made = reach(stored=TOKENS["old"], marked=TOKENS["old"])
    assert _run(job, made, TOKENS["vault"]).outcome == "succeeded"
    assert _stored(made) == TOKENS["vault"]
    assert _marker(made).read_text().strip() == _digest(TOKENS["vault"])
    assert _gh_calls(made).count(LOGIN) == 1


def test_a_marker_gone_missing_comes_back_without_a_second_sign_in(job, reach):
    made = reach()
    assert _run(job, made, TOKENS["vault"]).outcome == "succeeded"
    _marker(made).unlink()
    assert _run(job, made, TOKENS["vault"]) == step.Ran("succeeded", ((STEP, True),))
    assert _marker(made).read_text().strip() == _digest(TOKENS["vault"])
    assert _gh_calls(made).count(LOGIN) == 1


@pytest.mark.parametrize("hand", ["oauth", "old"], ids=["device-flow", "pasted-pat"])
def test_a_token_is_not_put_over_a_login_made_by_hand_and_only_lists_there(job, reach, hand):
    made = reach(stored=TOKENS[hand])
    heard = _heard(job)
    assert _run(job, made, TOKENS["vault"]).outcome == "succeeded"
    assert _stored(made) == TOKENS[hand] and not _marker(made).exists()
    assert LOGIN not in _gh_calls(made)
    reports, nexts = _said(heard)
    assert reports == [
        f"alpha: gh is signed in to GitHub as {USERNAME} by a login of your own, which this run leaves as it is, so"
        " github_token only lists the repositories there. To sign gh in with the token instead, set"
        " github_auth_method: token and run aw deploy alpha --tags github_projects"
    ]
    assert nexts == {"github": ""}


def test_the_token_method_signs_in_over_a_login_made_by_hand(job, reach):
    made = reach(stored=TOKENS["oauth"])
    assert _run(job, made, TOKENS["vault"], github_auth_method="token").outcome == "succeeded"
    assert _stored(made) == TOKENS["vault"]
    assert _marker(made).read_text().strip() == _digest(TOKENS["vault"])


# ------------------------------------------------------------------ signing out ----


def test_a_cleared_token_signs_out_only_the_marked_login_by_account_and_its_marker_goes(job, reach):
    # Two accounts on github.com: a logout without --user fails, as gh's does with no terminal to ask which.
    made = reach(stored=TOKENS["old"], marked=TOKENS["old"], two=True)
    heard = _heard(job)
    assert _run(job, made) == step.Ran("succeeded", ((STEP, True),))
    assert _signed_out(made) == 1
    assert _stored(made) is None and not _marker(made).exists()
    reports, nexts = _said(heard)
    line = (
        "alpha: not signed in to GitHub, so only public repositories are cloned and git push fails there. Run aw login"
        " alpha --only github to sign in by the device flow; that run clones the private repositories too."
    )
    assert reports == [line] and nexts == {"github": line}
    assert _run(job, made) == step.Ran("succeeded", ((STEP, False),))


def _credential_fill(made: Machine) -> subprocess.CompletedProcess[str]:
    """What git itself hands a push to github.com through the machine's written config, with prompts off as the
    clones run it: the helper chain, run by git."""
    return subprocess.run(
        ["git", "credential", "fill"],
        input="protocol=https\nhost=github.com\n\n",
        env={
            "PATH": f"{made.bin}:{os.environ['PATH']}",
            "HOME": str(made.home),
            "GIT_CONFIG_GLOBAL": str(made.home / ".gitconfig"),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
        },
        capture_output=True,
        text=True,
        check=False,
    )


def test_git_itself_takes_the_token_from_gh_and_signed_out_fails_at_once(job, reach):
    made = reach()
    assert _run(job, made, TOKENS["vault"]).outcome == "succeeded"
    filled = _credential_fill(made)
    assert filled.returncode == 0, filled.stderr
    assert {"username=x-access-token", f"password={TOKENS['vault']}"} <= set(filled.stdout.splitlines())
    assert _run(job, made).outcome == "succeeded" and _stored(made) is None
    refused = _credential_fill(made)
    assert refused.returncode != 0 and "terminal prompts disabled" in refused.stderr, refused.stderr


@pytest.mark.parametrize(
    ("stored", "source", "marked"),
    [
        (TOKENS["old"], None, None),
        (TOKENS["oauth"], None, None),
        (TOKENS["env"], "GH_TOKEN", None),
        (TOKENS["oauth"], None, TOKENS["old"]),
    ],
    ids=["pasted-pat", "device-flow", "environment", "stale-marker"],
)
def test_a_cleared_token_leaves_every_login_the_product_did_not_make(job, reach, stored, source, marked):
    made = reach(stored=stored, source=source, marked=marked)
    assert _run(job, made).outcome == "succeeded"
    assert not any(call.startswith("auth logout") for call in _gh_calls(made))
    assert _stored(made) == stored
    # A marker that no longer matches the login is left where it was.
    assert (_marker(made).read_text().strip() if marked else None) == (_digest(marked) if marked else None)


def test_the_web_method_signs_out_the_product_s_login_though_a_token_is_set(job, reach):
    made = reach(stored=TOKENS["vault"], marked=TOKENS["vault"])
    assert _run(job, made, TOKENS["vault"], github_auth_method="web").outcome == "succeeded"
    assert _signed_out(made) == 1 and not _marker(made).exists()


def test_a_machine_converges_to_signed_in_and_back_with_nothing_of_the_token_in_the_run_s_folder(job, reach):
    made = reach()
    heard = _heard(job)
    assert _run(job, made, TOKENS["vault"]).outcome == "succeeded"
    assert _stored(made) == TOKENS["vault"]
    assert _run(job, made).outcome == "succeeded"
    assert _stored(made) is None and not _marker(made).exists()
    assert _gh_calls(made).count(LOGIN) == 1 and _signed_out(made) == 1
    assert _leaks(job, heard, made) == []


# ------------------------------------------------------------------ a login gh could not check ----


CHECKS = pytest.mark.parametrize("check", ["unchecked", "refused"])


@CHECKS
def test_a_cleared_token_signs_out_the_product_s_login_whose_check_failed(job, reach, check):
    # Review 97's 1: taken for signed out, the marker went and the product's login stayed for good.
    made = reach(stored=TOKENS["old"], marked=TOKENS["old"], check=check)
    assert _run(job, made) == step.Ran("succeeded", ((STEP, True),))
    assert _signed_out(made) == 1
    assert _stored(made) is None and not _marker(made).exists()


@CHECKS
def test_a_login_made_by_hand_whose_check_failed_is_left_with_its_marker_and_said_as_it_is(job, reach, check):
    # A stale marker, of the product's login the person's own replaced: gh holds a login, so it stays.
    made = reach(stored=TOKENS["oauth"], marked=TOKENS["old"], check=check)
    heard = _heard(job)
    # gh is made git's helper, as for any login gh holds: nothing else changes.
    assert _run(job, made).outcome == "succeeded" and _gh_helper(made)
    assert not any(call.startswith("auth logout") for call in _gh_calls(made))
    assert _stored(made) == TOKENS["oauth"] and _marker(made).read_text().strip() == _digest(TOKENS["old"])
    reports, nexts = _said(heard)
    assert len(reports) == 1 and "not signed in" not in reports[0], reports
    assert reports[0].startswith(f"alpha: gh holds a login to GitHub as {USERNAME} by a login of your own")
    if check == "unchecked":
        assert "which it could not check with GitHub (Get" in reports[0] and nexts == {"github": ""}
    else:
        assert "whose token GitHub refused (HTTP 401: Bad credentials" in reports[0]
        assert reports[0].endswith("Sign gh in again with aw login alpha --only github")
        assert nexts == {"github": reports[0]}


@CHECKS
def test_a_token_is_not_put_over_a_login_made_by_hand_whose_check_failed(job, reach, check):
    made = reach(stored=TOKENS["oauth"], check=check)
    heard = _heard(job)
    assert _run(job, made, TOKENS["vault"]).outcome == "succeeded"
    assert LOGIN not in _gh_calls(made) and _stored(made) == TOKENS["oauth"] and not _marker(made).exists()
    assert "not signed in" not in _said(heard)[0][0]


def test_the_report_names_the_token_as_aw_s_vault_keeps_it() -> None:
    want = github.Wanted(True, "token", None, "", (), False, "alpha", "dev", "aw login alpha", "aw deploy alpha")
    said, _ = github.reported(github.Found(True), want, "")
    assert "so set github_token, then run aw deploy alpha" in said, said


@CHECKS
def test_the_product_s_login_whose_check_failed_keeps_its_marker_and_is_not_signed_in_again(job, reach, check):
    made = reach(stored=TOKENS["vault"], marked=TOKENS["vault"], check=check)
    assert _run(job, made, TOKENS["vault"]).outcome == "succeeded"
    assert LOGIN not in _gh_calls(made) and _marker(made).read_text().strip() == _digest(TOKENS["vault"])
    want = github.Wanted(True, "auto", None, "", (), False, "alpha", "dev", "aw login alpha", "aw deploy alpha")
    found = github.Found(True, account=USERNAME, state="error", error="HTTP 401", stored="a" * 64, marker="a" * 64)
    assert github.decide(found, want).logout == USERNAME and not github.decide(found, want).forget


# ------------------------------------------------------------------ the invariant ----


def test_no_sign_out_is_decided_from_a_token_s_prefix(job, reach):
    # A token the person pasted that looks like the product's (ghp_, the vault's own length) is left; a marked login
    # whose token looks like a device flow's is signed out: the marker's digest decides, never the prefix.
    pasted = reach("pasted", stored=TOKENS["vault"].replace("vault", "hand0"))
    marked = reach("marked", stored=TOKENS["oauth"], marked=TOKENS["oauth"])
    for made in (pasted, marked):
        assert _run(job, made, vm_name=made.name).outcome == "succeeded"
    assert _stored(pasted) is not None and _stored(marked) is None
    # And decide reads no kind: every kind the prefix could tell gives the same acts.
    want = github.Wanted(True, "auto", None, "", (), False, "alpha", "dev", "aw login alpha", "aw deploy alpha")
    for found in (
        github.Found(True, account=USERNAME, state="success", stored="a" * 64, marker="a" * 64),
        github.Found(True, account=USERNAME, state="success", stored="a" * 64, marker="b" * 64),
        github.Found(True, account=USERNAME, state="success", stored="a" * 64),
    ):
        acts = {github.decide(dataclasses.replace(found, kind=kind), want) for kind in ("pat", "oauth", "other")}
        assert len(acts) == 1, acts


# ------------------------------------------------------------------ failures ----


@pytest.mark.parametrize("method", ["auto", "token"])
def test_a_token_github_refuses_fails_under_both_methods_and_says_why(job, reach, method):
    made = reach()
    ran = _run(job, made, "bad-token", github_auth_method=method)
    assert ran.outcome == "failed"
    assert "GitHub refused the token" in ran.why and "Bad credentials" in ran.why
    assert "aw login alpha --only github" in ran.why
    assert '(docs/guides/github.md, "Private repositories, and pushing from the VM")' in ran.why
    assert "bad-token" not in ran.why and not _marker(made).exists()


def test_a_token_short_of_a_scope_lists_under_auto_names_the_scopes_and_is_tried_again(job, reach):
    made = reach()
    heard = _heard(job)
    assert _run(job, made, TOKENS["repo_only"]) == step.Ran("succeeded", ((STEP, False),))
    assert _stored(made) is None and not _marker(made).exists()
    reports, nexts = _said(heard)
    assert len(reports) == 1 and nexts == {"github": reports[0]}
    assert "missing required scope 'read:org'" in reports[0] and "Add read:org" in reports[0]
    assert "aw deploy alpha --tags github_projects" in reports[0]
    assert reports[0].endswith("aw login alpha --only github")
    assert _run(job, made, TOKENS["repo_only"]).outcome == "succeeded"
    assert _gh_calls(made).count(LOGIN) == 2
    # Under token it fails: the method asked for the token's sign-in.
    ran = _run(job, made, TOKENS["repo_only"], github_auth_method="token")
    assert ran.outcome == "failed" and "missing required scope" in ran.why


@pytest.mark.parametrize("words", ["", ESCAPES + "unknown flag: --json\x1b[0m"], ids=["plain", "escapes"])
def test_a_gh_too_old_for_json_is_a_named_failure_quoted_without_control_characters(job, reach, words):
    made = reach(old=words)
    ran = _run(job, made)
    assert ran.outcome == "failed"
    assert "needs gh 2.81.0 or newer" in ran.why and "unknown flag: --json" in ran.why
    assert "dev_tools_install_gh" in ran.why
    assert not CONTROL.search(ran.why), repr(ran.why)
    assert "owned" not in ran.why and "b3duZWQ" not in ran.why and "[31m" not in ran.why


def test_the_token_method_with_no_token_fails_by_name(job, reach):
    ran = _run(job, reach(), github_auth_method="token")
    assert ran.outcome == "failed" and "github_auth_method is token, but no github_token is set" in ran.why


def test_a_token_withheld_from_an_agent_s_run_leaves_gh_as_it_is_and_nothing_to_do(job, reach):
    """Card L13: on a VM an agent made, an agent's run is told the store's token is withheld: gh signed out stays so and
    is said not given, with the run that gives it and no next step, under either method; a login a person's run put
    there from that token stays, its marker too, where a token taken out of the vault signs it out."""
    out, held = reach(), reach("beta", stored=TOKENS["old"], marked=TOKENS["old"])
    for method in ("auto", "token"):
        heard = _heard(job)
        assert _run(job, out, github_auth_method=method, github_token_withheld=True).outcome == "succeeded"
        [line], nexts = _said(heard)
        assert line.startswith("alpha: not given (an agent's VM)") and "aw deploy alpha" in line, line
        assert nexts == {"github": ""} and _stored(out) is None
        ran = _run(job, held, github_auth_method=method, github_token_withheld=True)
        assert ran == step.Ran("succeeded", ((STEP, False),)) and _stored(held) == TOKENS["old"]
        assert _marker(held).exists() and not {LOGIN, LOGOUT} & set(_gh_calls(held))


def test_a_method_for_a_github_app_is_refused_before_the_machine_is_read(job, reach):
    made = reach()
    ran = _run(job, made, TOKENS["vault"], github_auth_method="app")
    assert ran.outcome == "failed"
    assert "A GitHub App's hourly token is not taken without a control VM" in ran.why
    assert "fine-grained token" in ran.why
    assert made.calls() == []


# ------------------------------------------------------------------ the rest ----


def test_gh_becomes_git_s_helper_only_when_signed_in_and_a_helper_made_by_hand_stays(job, reach):
    signed_out = reach("out")
    by_hand = reach("hand", stored=TOKENS["oauth"], helper=True)
    for made in (signed_out, by_hand):
        assert _run(job, made, vm_name=made.name).outcome == "succeeded"
        assert SETUP not in _gh_calls(made)
    assert _helpers(signed_out) == []
    assert _helpers(by_hand) == ["", f"!{by_hand.bin / 'gh'} auth git-credential"]
    assert _gh_helper(by_hand)


def test_github_auth_off_touches_nothing(job, reach):
    made = reach()
    heard = _heard(job)
    assert _run(job, made, TOKENS["vault"], github_auth=False) == step.Ran("succeeded", ((STEP, False),))
    assert not any(call.startswith(("auth login", "auth logout", "auth setup-git")) for call in _gh_calls(made))
    assert not _marker(made).exists() and _helpers(made) == []
    assert _said(heard) == (
        ["alpha: not signed in to GitHub, and this project leaves gh alone there (github_auth: false)."],
        {"github": ""},
    )


def test_a_sign_in_that_follows_in_this_run_is_said_and_leaves_nothing_to_do(job, reach):
    heard = _heard(job)
    assert _run(job, reach(), github_projects_sign_in_follows=True).outcome == "succeeded"
    reports, nexts = _said(heard)
    assert reports == [
        "alpha: gh is not signed in to GitHub, so only public repositories are listed and cloned, and git push on the"
        " machine will fail. The deploy signs it in next, in this run, and the private repositories follow."
    ]
    assert nexts == {"github": ""}


def test_the_check_says_what_would_change_and_changes_nothing(job, reach):
    made = reach(stored=TOKENS["old"], marked=TOKENS["old"])
    ctx = _ctx(job, made, _settings(TOKENS["vault"]))
    (checked,) = asyncio.run(step.check_steps(ctx, [GitHubAuth()]))
    assert checked.verdict == "would change"
    assert checked.difference == step.Difference(
        "gh's login",
        f"signed in as {USERNAME} by this product's token",
        "gh signed in with github_token, and this product's marker of the login written; gh made git's credential"
        " helper where it is not",
    )
    assert _stored(made) == TOKENS["old"] and LOGIN not in _gh_calls(made)
    assert not any(token in repr(checked) for token in CANNED)


def test_the_token_joins_the_run_s_redaction_list_before_anything_is_read(job, reach, monkeypatch):
    held, read = [], github.read
    token = Secret(TOKENS["vault"])

    async def reading(ctx):
        held.append(any(each is token for each in ctx.job.redacted))
        return await read(ctx)

    monkeypatch.setattr(github, "read", reading)
    settings = {**_settings(), "github_token": token}
    assert asyncio.run(step.run_steps(_ctx(job, reach(), settings), [GitHubAuth()])).outcome == "succeeded"
    assert held and all(held), held


def test_no_token_reaches_an_event_an_argument_or_the_run_s_folder(job, reach):
    # Every case of this file's that hands gh a token, run once more: the token on gh's standard input alone.
    machines = [
        (reach("signin"), TOKENS["vault"], {}),
        (reach("changed", stored=TOKENS["old"], marked=TOKENS["old"]), TOKENS["vault"], {}),
        (reach("beside", stored=TOKENS["oauth"]), TOKENS["vault"], {}),
        (reach("short"), TOKENS["repo_only"], {}),
        (reach("refused"), "bad-token", {}),
        (reach("ours", stored=TOKENS["env"], marked=TOKENS["env"]), None, {}),
        (reach("env", stored=TOKENS["env"], source="GH_TOKEN"), TOKENS["vault"], {"github_auth_method": "token"}),
    ]
    heard = _heard(job)
    for made, token, over in machines:
        _run(job, made, token, vm_name=made.name, **over)
    assert _stored(machines[0][0]) == TOKENS["vault"]
    assert _leaks(job, heard, *(made for made, _, _ in machines)) == []


def test_the_settings_read_are_the_rows_the_secret_and_what_the_run_sets():
    every = {row.name for row in registry.rows()} | {
        option.name
        for option in passthrough.options()
        if option.through is None and option.refused != passthrough.ANY_VALUE
    }
    assert all(registry.row(name).name == name for name in github.ROWS)
    named = {
        node.value
        for node in ast.walk(ast.parse(SOURCE.read_text()))
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in every
    }
    # The step's part is a row's name too, github_projects (the repositories cloned), and the tag its lines name.
    run_set = {name for name in github.RUN_SET if name in every}
    assert named - {GitHubAuth.part} == {*github.ROWS, *github.OPTIONS, *run_set}
    assert all(registry.row(name).default == default for name, default in github.OPTIONS.items())
    # What the run sets is no setting: no row, and no option of a role's.
    assert "github_projects_sign_in_follows" not in every
    assert secrets.row(github.SECRET) is not None
    assert registry.row("github_auth_method").choices == github.METHODS


# ------------------------------------------------------------------ a GitHub App's login ----

# The App's bot, as gh records an installation token's login (experiment X78), and two of the App's tokens: a mint and
# the next one, each a ghs_ token whose JWT holds an _ and a -.
APP_BOT = "agent-warehouse-fake[bot]"
FIRST, NEXT = "ghs_424242_eyJh.eyJ_first-0.sig", "ghs_424242_eyJh.eyJ_next-00.sig"
REFUSED_SAID = "HTTP 401: Bad credentials (https://api.github.com/)"
# A person's own logins, no marker of this product's: a token they pasted, and a device-flow login.
OWN_PASTED = {"account": USERNAME, "marked": False, "kind": "pat", "stored": _digest(TOKENS["old"])}
OWN_DEVICE = {"account": USERNAME, "marked": False, "kind": "oauth", "stored": _digest(DEVICE_TOKEN)}
# What gh asks for itself, never this product's advice: a web login, and a sign-out.
GH_S_OWN = ("gh auth login", "gh auth logout", "aw login")
# gh's status as an argument list, made so that this file holds none of its own.
STATUS_WORDS = ("gh", "auth") + ("status",)


def _app_login(*, marked: bool = True, **over: object) -> github.Found:
    """gh signed in with FIRST as the App's bot, the product's marker of it where marked, gh git's helper."""
    marker = _digest(FIRST) if marked else ""
    fields: dict = {
        "account": APP_BOT,
        "state": "success",
        "source": "/home/dev/.config/gh/hosts.yml",
        "stored": _digest(FIRST),
        "marker": marker,
        "marker_file": f"{marker}\n" if marked else None,
        "marker_mode_held": marked,
        "helpers": ("", "!/usr/bin/gh auth git-credential"),
    }
    return github.Found(True, **{**fields, **over})


def _wanted(token: str | None = None, **over: object) -> github.Wanted:
    """The settings of alpha under the GitHub App opt-in, a run that is no mint's, its device flow asking workflow."""
    held = None if token is None else Secret(token)
    fields: dict = {
        "auth": True,
        "method": "auto",
        "token": held,
        "digest": "" if token is None else _digest(token),
        "scopes": ("repo", "read:org", "workflow"),
        "follows": False,
        "name": "alpha",
        "user": "dev",
        "login_command": "aw login alpha --only github",
        "configure_command": "aw deploy alpha --tags github_projects",
        "app": True,
        "minted": False,
    }
    return github.Wanted(**{**fields, **over})


APP_DECIDED = (
    # Under the opt-in, a run that is no mint's leaves the App's login: no token of the store's signs in over it, and
    # nothing signs it out, live or past its hour.
    ({}, {}, (False, None, "")),
    ({}, {"token": TOKENS["vault"]}, (False, None, "")),
    ({}, {"method": "web"}, (False, None, "")),
    ({"state": "error", "error": REFUSED_SAID}, {}, (False, None, "")),
    # The mint's delivery signs in over the live login, one past its hour, and one whose marker went missing.
    ({}, {"token": NEXT, "minted": True}, (True, None, "")),
    ({"state": "error", "error": REFUSED_SAID}, {"token": NEXT, "minted": True}, (True, None, "")),
    ({"marked": False}, {"token": NEXT, "minted": True}, (True, None, "")),
    # The opt-in off: the store's token signs in over it as over any login of the product's, and nothing signs the
    # App's login out.
    ({}, {"app": False, "token": TOKENS["vault"]}, (True, None, "")),
    ({}, {"app": False}, (False, None, "")),
    # gh's word, never the token's prefix: an installation's token under a person's account is no App's login.
    ({"account": USERNAME}, {}, (False, USERNAME, "")),
    # A mint never signs in over a person's own login, pasted or by the device flow: the token stays beside it.
    (OWN_PASTED, {"token": NEXT, "minted": True}, (False, None, "beside")),
    (OWN_DEVICE, {"token": NEXT, "minted": True}, (False, None, "beside")),
    # Under the opt-in gh signed out takes the store's token where one is held: only the App's login waits for a mint.
    ({"account": "", "state": "", "stored": "", "marked": False}, {"token": TOKENS["vault"]}, (True, None, "")),
)


@pytest.mark.parametrize(("found", "want", "expected"), APP_DECIDED)
def test_an_app_s_login_by_gh_s_word_is_the_mint_s_to_sign_in_over_and_never_signed_out(found, want, expected):
    acts = github.decide(_app_login(**found), _wanted(**want))
    assert (acts.sign_in, acts.logout, acts.case) == expected, acts
    assert not acts.forget


def test_the_app_s_login_is_said_as_its_bot_with_no_scope_lacking_and_a_mint_is_its_next_step():
    """The bot's account is read as the App's, with no scopes key read as none lacking; past its hour, or signed out
    under the opt-in, the next step is a mint, never gh's own advice."""
    said, left = github.reported(_app_login(scopes=""), _wanted(), "")
    bot = f"alpha: already signed in to GitHub as {APP_BOT}"
    assert (said, left) == (f"{bot} with the GitHub App's hourly token, which the controller mints.", "")
    lines = [said]
    for found in (_app_login(state="error", error=REFUSED_SAID), github.Found(True)):
        said, left = github.reported(found, _wanted(), "")
        assert said == left and f"a mint now ({github.MINT})" in said, said
        lines.append(said)
    assert "whose token GitHub refused" in lines[1] and "is not signed in" in lines[2]
    assert [line for line in lines for own in GH_S_OWN if own in line] == []
    unchecked = github.reported(_app_login(state="error", error="dial tcp: no such host"), _wanted(), "")
    assert unchecked[1] == "" and f"as {APP_BOT} by this product's token" in unchecked[0]
    # A person's own login GitHub refused, under the opt-in: no mint signs in over it, so none is promised (L29e).
    own = github.reported(_app_login(**{**OWN_DEVICE, "state": "error", "error": REFUSED_SAID}), _wanted(), "")
    assert own[0] == own[1] and "a login of your own, whose token GitHub refused" in own[0], own
    assert "no mint signs in over it" in own[0] and github.MINT not in own[0], own
    assert [line for line in own for gh_s in GH_S_OWN if gh_s in line] == [], own


def _refusal(found: github.Found, want: github.Wanted) -> str:
    with pytest.raises(github.Failed) as failed:
        github.decide(found, want)
    return str(failed.value)


def test_under_the_github_app_s_opt_in_no_line_advises_the_device_flow_and_off_each_does_as_before():
    """Review 525's M2 (card L29e): every line that names gh's device flow as a way on with the opt-in off names none
    under it: a person's own login GitHub refused, a token short of a scope, a token gh refused, the method token with
    no token, the product's login under a name no account has, a device-flow login short of workflow (review 531's
    L5: gh auth refresh is the device flow too); the own refused one keeps the token's way on (531's L2)."""
    own_refused = _app_login(**{**OWN_DEVICE, "state": "error", "error": REFUSED_SAID})
    shortcode = _app_login(account="octo_shortcode")
    short_of_workflow = _app_login(**{**OWN_DEVICE, "scopes": "repo, read:org"})
    lines = {
        "refused": lambda want: github.reported(own_refused, want, "")[0],
        "workflow": lambda want: github.reported(short_of_workflow, want, "")[0],
        "short": lambda want: github.reported(github.Found(True), want, "", short="missing required scope")[0],
        "gh refused": lambda want: github.login_failed(want, "HTTP 401: Bad credentials"),
        "no token": lambda want: _refusal(github.Found(True), dataclasses.replace(want, method="token")),
        "shortcode": lambda want: _refusal(shortcode, dataclasses.replace(want, method="web")),
    }
    for name, line in lines.items():
        off, under = line(_wanted(app=False)), line(_wanted())
        assert [way for way in ("device flow", "aw login alpha", "gh auth refresh") if way in off], (name, off)
        assert "device flow" not in under.replace("no device flow", ""), (name, under)
        advice = under.removeprefix("gh auth login on alpha with github_token failed")
        assert [gh_s for gh_s in (*GH_S_OWN, "gh auth refresh") if gh_s in advice] == [], (name, under)
    under = lines["refused"](_wanted())
    assert "left as it is" in under and "set github_token and github_auth_method: token, then run aw deploy" in under
    ours = github.reported(_app_login(account=USERNAME, state="error", error=REFUSED_SAID), _wanted(), "")[0]
    assert "the controller's mint signs gh in over it" in ours and "left as it is" not in ours, ours


def test_a_login_of_the_product_s_under_a_name_no_account_has_is_left_with_a_way_on_never_gh_s_sign_out():
    """An Enterprise Managed User's name_shortcode login, the product's, the method taking no token: the run leaves it
    and says how to keep it or replace it, never gh's own sign-out, which revokes the token it holds."""
    with pytest.raises(github.Failed) as failed:
        github.decide(_app_login(account="octo_shortcode"), _wanted(app=False, method="web"))
    said = str(failed.value)
    assert "aw deploy alpha --tags github_projects" in said and "aw login alpha --only github" in said, said
    assert "gh auth logout" not in said and "leaves it signed in" in said, said


def test_no_step_report_or_test_of_gh_s_sign_in_runs_or_quotes_gh_s_status_but_as_json():
    """gh 2.81.0's status in text prints most of an installation's token (experiment X78): every string and argument
    list of the engine, every file it ships (layer 1's play and roles, scripts and templates among them), the wiki and
    the tests of gh's sign-in, the window's and the notes' names gh's status with --json alone (card L29e, 531's L4)."""
    needle = re.compile(r"(?<![\w-])gh\s+auth\s+status\b")
    tests = ("tests/unit/test_*github*.py", "tests/unit/test_aw_clones.py", "tests/unit/test_aw_session_notes.py")
    files = repo_texts("lib/claude_vm", "playbooks", "roles", "docs", "CLAUDE.md", *tests, untracked=True)
    files += repo_texts(".claude/rules", "tests/unit/test_aw_code.py", "tests/unit/test_aw_status_inputs.py")
    plain = []
    for path, said in files:
        strings = [said] if path.suffix != ".py" else []
        if path.suffix == ".py":
            for node in ast.walk(ast.parse(said)):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    strings.append(node.value)
                elif isinstance(node, (ast.Tuple, ast.List)):
                    words = [one.value for one in node.elts if isinstance(one, ast.Constant)]
                    if tuple(words[:3]) == STATUS_WORDS and "--json" not in words:
                        plain.append(f"{path.name}: {words}")
        for one in strings:
            plain += [f"{path.name}: {one[m.start() : m.end() + 60]!r}" for m in needle.finditer(one)]
            plain = [line for line in plain if "--json" not in line]
    assert plain == []
    assert len(files) > 300 and {path.suffix for path, _ in files} >= {".py", ".md", ".sh", ".j2", ".yml"}
    assert {"system.yml", "test_aw_session_notes.py", "test_aw_code.py"} <= {path.name for path, _ in files}
