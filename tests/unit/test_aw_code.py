"""`aw code`, one VM opened in the editor: lib/claude_vm/engine/code.py (card G17; §16.4).

Without the fake: the commands code runs, each by name - on the VM, a read of a fixed list or a write in its own
directory, and here, the editor's own command lines - a new one failing by name, and the module's one call of each
runner; the helpers, today's lists (those of the code play and its vars, which K24 deleted) and playbooks/files/'; the
folders a checkout is looked for in, the time zone, the editor's command found on PATH, the home and the folder's
refusals, said with what the projects directory holds; the editor and the managed file refused before anything is read;
VS Code's plan following github_auth, github_auth_method, github_login_scopes and Remote Control's unit as set;
the Claude terminal given GitHub's device flow only under GitHub's ten as aw login counts it, the VM left out, and
held back with aw login's line at ten or with no count, never counted where it is given none (card K14b);
and inside deploy, a window that failed said with the line that opens it later, or the deploy that starts the VM, and
the stage skipped, never failed.

On a whole fleet folder against the fake Proxmox, the VM made by G3's `aw deploy --only provision` and reached at F30's
stand-in machine (tests/unit/aw_machine.py), with stand-ins of the editors' commands first on PATH that record how they
were started, and never the developer's editor. Through `aw code` as a person runs it: Zed's window opened with the
alias and the folder (`aw code delta --editor zed`), its task file, its helper, the session notes and code's directory
written on the VM, and every command the VM was sent one of the module's; a machine machines.yml lists (card J12) opened
in Zed by its alias, on its port, Proxmox asked nothing, its notes saying machine; VS Code's, the Remote - SSH extension
installed where it lacks it and never again, the person's settings read and never written; and each refusal before
anything is written - a stopped VM with the line that starts it, code's directory inside a checkout, a folder that is
not there with the projects there, the managed file off, more than one name and a --project that is not one folder -
with no write on the VM, no alias and no editor started. Every run here has claude_sessions_sync and the carry's
switches off (OFF): the handoff is test_aw_handoff.py's, the carry test_aw_carry.py's. At a terminal
(test_code_live.py's cases): the window drawn by its steps with its VM,
and opened; and a VM that is not there, said under the step it failed in.
"""

from __future__ import annotations

import ast
import asyncio
import dataclasses
import json
import os
import shlex
import stat
import subprocess
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
from aw_kit import aw_at_a_terminal, run_aw
from aw_machine import SSH_FOLDER, Machine, machine, ssh_stand_in, unbounded
from fleet_fixture import Template
from harness import REPO, _lines, _pve
from pki import proxmox_pki
from test_aw_create import FIRST, Made, _making, _ok

from claude_vm import refs
from claude_vm.editors import common, registry
from claude_vm.editors.vscode import HELPERS as FAMILY_HELPERS
from claude_vm.engine import aliases, carry, code, fleet, routes, signin_github
from claude_vm.fleet import hosts, overrides, paths
from claude_vm.guest import bundle
from claude_vm.guest.signin import github as signin_device
from claude_vm.hosts.model import Request
from claude_vm.pve.answers import ProxmoxError
from claude_vm.runs import job as jobs
from claude_vm.ssh import runner
from claude_vm.vendors.transport import TransportError

CODE_PY = REPO / "lib" / "claude_vm" / "engine" / "code.py"
WINDOW = (200, 40)
OFF = tuple(word for name in ("claude_sessions_sync", *carry.SWITCHES.values()) for word in ("--set", f"{name}=false"))
# Zed's version line, as the real one says it.
ZED_SAYS = "Zed 1.26.2 - /Applications/Zed.app"
# An editor's command: each call one line of the log, its name and its words split by tabs, then what it answers.
STAND_IN = """#!/bin/sh
{{ printf '%s' "${{0##*/}}"; for word; do printf '\\t%s' "$word"; done; printf '\\n'; }} >> "{log}"
case "$1" in
  --version) echo "{version}" ;;
  --list-extensions) {extensions} ;;
esac
exit 0
"""


# ---------------------------------------------------------------- without the fake ----


def test_every_command_code_runs_is_one_of_its_named_reads_or_writes_and_a_new_one_fails_by_name() -> None:
    # On the VM: the home's read, the folder's, the checkouts', a file's first line and the session notes there; the
    # writes, a directory, a file and a removal (GitHub's go's), each given its path as an argument. Here: the editor's
    # version, VS Code's extensions and the install.
    assert set(code.READS) == {"home", "folder", "resolved", "checkouts", "first-line", "notes"}
    assert set(code.WRITES) == {"directory", "file", "remove"}
    assert code.READS["home"] == ("getent", "passwd")
    assert code.HERE == {
        "version": ("--version",),
        "extensions": ("--list-extensions",),
        "install": ("--install-extension", "ms-vscode-remote.remote-ssh"),
    }
    # Each script takes its values as arguments: none names a value of its own.
    for name, script in {**code.READS, **code.WRITES}.items():
        if isinstance(script, str):
            assert "{" not in script.replace("${f##*/}", ""), name


def _calls(tree: ast.AST, owner: str, name: str) -> list[str]:
    """The functions of tree that call owner.name, by name, one for each call."""
    found = []
    for function in ast.walk(tree):
        if isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
            for node in ast.walk(function):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == name
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == owner
                ):
                    found.append(function.name)
    return found


def test_the_module_runs_a_command_on_the_vm_and_here_through_one_function_each() -> None:
    tree = ast.parse(CODE_PY.read_text())
    # Nested functions are walked by their outer one too: each call is counted once, under the innermost.
    assert set(_calls(tree, "runner", "run")) == {"on_machine"}
    assert set(_calls(tree, "children", "start")) == {"here"}
    assert set(_calls(tree, "children", "outlive")) == {"window"}
    for banned in ("subprocess", "pty"):
        assert banned not in {
            alias.name.split(".")[0]
            for node in ast.walk(tree)
            if isinstance(node, ast.Import | ast.ImportFrom)
            for alias in node.names
        }


def test_the_steps_are_deploy_s_editor_stage_s_in_its_order_and_each_one_code_begins_is_declared() -> None:
    declared = [step.key for step in code.DECLARED.stages[0].steps]
    deploys = [step.key for step in code.DEPLOY.stage("editor").steps]
    assert declared == [key for key in deploys if key in code.BUILT] and set(declared) == set(code.BUILT)
    assert declared == deploys
    tree = ast.parse(CODE_PY.read_text())
    begun = {
        node.args[0].value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "step"
        and node.args
        and isinstance(node.args[0], ast.Constant)
    }
    assert begun == set(declared), begun


def test_the_helpers_are_today_s_lists_and_files() -> None:
    # code.yml's code_shared_helpers and vars/vscode.yml's code_helpers, as they stood when K24 deleted both.
    assert list(code.SHARED_HELPERS) == ["claude-start.sh"]
    assert list(code.HELPER_NAMES) == ["claude-start.sh", *FAMILY_HELPERS]
    assert FAMILY_HELPERS == ("claude-terminal.sh", "session-notes.sh", "session_notes.py")
    assert all((code.FILES / name).is_file() for name in code.HELPER_NAMES)


def test_the_folders_a_checkout_is_looked_for_in_are_those_below_the_projects_down_to_code_s_own() -> None:
    assert code.below("/home/dev/projects/.agent-warehouse", "/home/dev/projects") == [".agent-warehouse"]
    assert code.below("/home/dev/projects/a/b/", "/home/dev/projects/") == ["a", "b"]
    assert code.below("/srv/aw", "/home/dev/projects") == []
    assert code.below("/home/dev/projects-x/aw", "/home/dev/projects") == []


def test_the_time_zone_is_tz_then_localtime_s_zone_then_timezone_else_utc(tmp_path) -> None:
    zoneinfo = tmp_path / "usr" / "share" / "zoneinfo" / "Europe"
    zoneinfo.mkdir(parents=True)
    (zoneinfo / "Paris").write_text("")
    localtime, named = tmp_path / "localtime", tmp_path / "timezone"
    localtime.symlink_to(zoneinfo / "Paris")
    named.write_text("Asia/Tokyo\n")
    assert code.zone({"TZ": ":America/New_York"}, str(localtime), str(named)) == "America/New_York"
    assert code.zone({}, str(localtime), str(named)) == "Europe/Paris"
    assert code.zone({}, str(tmp_path / "none"), str(named)) == "Asia/Tokyo"
    assert code.zone({"TZ": "x;y"}, str(tmp_path / "none"), str(tmp_path / "none")) == "UTC"


def test_the_editor_s_command_is_found_on_path_as_which_finds_it(tmp_path) -> None:
    first, second = tmp_path / "a", tmp_path / "b"
    for folder in (first, second):
        folder.mkdir()
        for name in ("zed", "zeditor"):
            (folder / name).write_text("#!/bin/sh\n")
            (folder / name).chmod(0o755)
    (second / "code").write_text("")  # not executable: no command
    path = {"PATH": f"{first}{os.pathsep}{second}"}
    assert code.which(["zeditor", "zed"], path, True) == [
        f"{first}/zeditor",
        f"{second}/zeditor",
        f"{first}/zed",
        f"{second}/zed",
    ]
    assert code.which(["zeditor", "zed"], path, False) == [f"{first}/zeditor", f"{first}/zed"]
    assert code.which(["code"], path, False) == []


def test_an_editor_not_on_path_is_refused_by_its_plan_and_the_alias_said_in_place() -> None:
    inputs = {"vm": {"name": "delta", "vmid": 9001}, "target": "/p", "root": "/p", "files_dir": "/p/.aw",
              "terminal": True, "notes": False, "probe": {"which": []}}  # fmt: skip
    for key in ("vscode", "zed"):
        [refusal] = registry.editor_open_plan(key, code.EDITORS, inputs)["refusals"]
        assert "The alias is in place either way: ssh delta." in refusal


def _settings(**given: object) -> dict[str, object]:
    return {"editor": "vscode", "claude_ssh_config": True, **given}


def test_an_editor_code_cannot_open_and_the_managed_file_off_are_refused_before_anything_is_read() -> None:
    assert code.before(code.Asked("delta", editor="zed"), _settings()) == "zed"
    assert code.before(code.Asked("delta"), _settings()) == "vscode"
    with pytest.raises(code.Failed) as failed:
        code.before(code.Asked("delta"), _settings(editor="emacs"))
    assert 'The editor setting is "emacs"' in failed.value.sentence and "vscode or zed" in failed.value.sentence
    with pytest.raises(code.Failed) as failed:
        code.before(code.Asked("delta"), _settings(claude_ssh_config=False))
    assert failed.value.sentence.startswith("claude_ssh_config is false") and failed.value.refused


def test_a_home_that_is_no_plain_absolute_path_is_refused() -> None:
    assert code.home_checked(["dev:x:1000:1000:dev:/home/dev:/bin/bash"], "dev", "delta") == "/home/dev"
    for line in ("dev:x:1000:1000:dev:/home/d\x1bv:/bin/bash", "dev:x:1:1::home:/bin/sh", "root:x:0:0::/root:/bin/sh"):
        with pytest.raises(code.Failed):
            code.home_checked([line], "dev", "delta")


class _Ctx:
    """A run's context as code's steps take it: each event kept."""

    def __init__(self) -> None:
        self.events: list[tuple[str, str | None, str, dict]] = []
        self.job = SimpleNamespace(id="0" * 16)
        self.cancelled = asyncio.Event()

    def emit(self, kind: str, machine: str | None, text: str, **data: object) -> None:
        self.events.append((kind, machine, text, data))


# The controller the fleet's record names, on which the GitHub App's opt-in waits; "none" for a fleet with none.
CONTROLLER = "0b0e3a8c-5d2f-4e61-9a7b-3c4d5e6f7a8b"


def _host(fleet_controller: str = CONTROLLER, **values: object) -> SimpleNamespace:
    settings = _settings(**values)
    return SimpleNamespace(
        name="pve",
        host_flag="",
        environ={},
        values={name: SimpleNamespace(value=value) for name, value in settings.items()},
        fleet=SimpleNamespace(controller=fleet_controller),
    )


def _opening(asked: code.Asked, answers: dict[str, list[str]], *, key: str = "zed", **values: object) -> code.Opening:
    """An Opening whose reads on the VM answer from answers, by name, and record what they were given."""
    opening = code.Opening(_Ctx(), _host(**values), asked, key)  # type: ignore[arg-type]
    opening.asked_reads = []  # type: ignore[attr-defined]

    async def read(name: str, words, reach: str) -> runner.Done:
        opening.asked_reads.append((name, list(words)))  # type: ignore[attr-defined]
        return runner.Done(0, tuple(answers.get(name, ())), "")

    opening.read = read  # type: ignore[method-assign]
    return opening


def _folder(opening: code.Opening, home: str = "/home/dev") -> dict:
    return asyncio.run(opening.folder(home, "203.0.113.10"))


TARGET = fleet.Target("vm", "delta", "", "pve", "pve", 100, "dev")
SIGNED_IN = "Signed in to GitHub."


def _plan(**values: object) -> tuple[str, dict]:
    """VS Code's plan of delta's window under the settings values, as text, and the session notes' values beside it."""
    opening = _opening(code.Asked("delta"), {"folder": ["dir"]}, key="vscode", **values)
    settled = _folder(opening)
    probe = {"which": ["/usr/bin/code"], "settings_file": "", "settings_exists": False, "settings_text": ""}
    plan = opening.plan(TARGET, settled, "203.0.113.10", probe)
    assert not plan["refusals"], plan["refusals"]
    return json.dumps(plan), opening.notes_values(TARGET, settled, plan, False, "")


def test_code_s_plan_says_the_github_sign_in_and_the_remote_control_unit_the_settings_set() -> None:
    """Each by the settings table's name (card G40): github_auth, github_auth_method and github_login_scopes, which the
    role's github_projects_auth and its siblings are set through, and claude_code_remote_control_service, the role's
    option passed through, whose default is layer 2's (remote_control.unit)."""
    plan, notes = _plan()
    assert SIGNED_IN in plan and "/etc/systemd/system/claude-remote-control.path" in plan
    assert "deploy delta --tags github_projects" in plan
    plan = _plan(github_username="")[0]
    assert SIGNED_IN in plan and "--tags github_projects" not in plan and "private repositories" not in plan
    assert (notes["github_auth"], notes["code_remote_control_unit"]) == (True, "claude-remote-control")
    plan, notes = _plan(github_auth=False)
    assert SIGNED_IN not in plan and notes["github_auth"] is False
    assert SIGNED_IN not in _plan(github_auth_method="token")[0]
    assert SIGNED_IN in _plan(github_auth_method="web")[0]
    assert "workflow,admin:org" in _plan(github_login_scopes=["workflow", "admin:org"])[0]
    assert "workflow,admin:org" not in _plan(github_login_scopes=[])[0]
    plan, notes = _plan(claude_code_remote_control_service="rc-alpha")
    assert "/etc/systemd/system/rc-alpha.path" in plan and "claude-remote-control" not in plan
    assert notes["code_remote_control_unit"] == "rc-alpha"


# Nine of the fleet's other machines, each running with no Target, so counted as a login: a sign-in now is the tenth.
NINE = {f"m{number}": "it runs with no address yet" for number in range(9)}
HELD_PAST_TEN = "Not signed in to GitHub. A sign-in here would be GitHub CLI sign-in 11 of the ten"


def _gh(entry: dict | None, rc: int = 0) -> dict[str, object]:
    """The probe's document of delta's gh (guest/helper/status_probe.py's github): its status as JSON with entry, the
    active github.com account (None: none), rc its exit, 1 for a gh too old for --json, which writes no JSON."""
    said = json.dumps({"hosts": {"github.com": [{"active": True, **entry}] if entry else []}}) if rc == 0 else ""
    status = {"rc": rc, "stdout": said, "stderr": "" if rc == 0 else "unknown flag: --json"}
    return {"user": {"github": {"found": True, "status": status, "kind": "", "marked": False}}}


SIGNED_IN_ENTRY = {"state": "success", "login": "octocat", "host": "github.com", "gitProtocol": "https"}


def _github(
    monkeypatch,
    pool: object,
    *,
    signed_in: bool = False,
    gh: dict | None = None,
    rc: int = 0,
    host_flag: str = "",
    **values: object,
):
    """delta's VS Code window planned by editor_here with GitHub's count over pool (an exception: raised; a
    RuntimeError or a cancel, out of editor_here too), delta's gh signed in, or its active entry gh and status rc, read
    by the real read over the probe's document: the Opening, the Claude task's GitHub arguments ($5 to $7), the hosts
    whose pool was asked for, the go paths the count was given, the plan's report, and the events in their order."""
    asked: list[str] = []
    gone: list[str] = []
    events: list[tuple] = []
    count = signin_device.count

    async def counted(provider: signin_github.GitHub) -> object:
        asked.append(provider.host.name)
        if isinstance(pool, BaseException):
            raise pool
        return pool

    async def counting(job, fleet, *, env, own=(), go=""):
        gone.append(go)
        events.append(("count",))
        return await count(job, fleet, env=env, own=own, go=go)

    async def write(name: str, words, stdin: bytes | None = None) -> None:
        events.append((name, list(words), stdin) if stdin else (name, list(words)))

    async def no_links(paths, where: str) -> None:
        events.append(("look", list(paths)))

    async def on_machine(name: str, words, stdin: bytes | None = None) -> runner.Done:
        events.append((name, list(words)))
        return runner.Done(0, ("removed",), "")

    async def document(job, target, asked, *, env, limits) -> dict[str, object]:
        assert target.account == "dev" and asked["user"] == "dev"
        return _gh(SIGNED_IN_ENTRY if signed_in else gh, rc)

    async def probe(settled: object, where: str) -> dict[str, object]:
        return {"which": ["/usr/bin/code"], "settings_file": "", "settings_exists": False, "settings_text": ""}

    async def here(name: str, program: str, seconds: float) -> tuple[int, str, str]:
        return 0, "ms-vscode-remote.remote-ssh\n", ""

    monkeypatch.setattr(signin_github.GitHub, "counted", counted)
    monkeypatch.setattr(signin_device, "count", counting)
    monkeypatch.setattr(signin_device.states, "document", document)
    opening = _opening(code.Asked("delta"), {"folder": ["dir"]}, key="vscode", **values)
    opening.host.host_flag = host_flag
    opening.reached = SimpleNamespace(account="dev")  # type: ignore[assignment]
    opening.probe, opening.here = probe, here  # type: ignore[method-assign]
    opening.write, opening.no_links, opening.on_machine = write, no_links, on_machine  # type: ignore[method-assign]
    settled = _folder(opening)
    try:
        plan = asyncio.run(opening.editor_here(TARGET, settled, "203.0.113.10", None))  # type: ignore[arg-type]
    except (RuntimeError, asyncio.CancelledError):
        return SimpleNamespace(opening=opening, args=[], asked=asked, go=gone, report="", events=events)
    written = [write for write in plan["vm_writes"] if write["kind"] == "file"]
    tasks = json.loads(written[0]["content"])["tasks"]["tasks"] if written else []
    claude = [task["args"][6:9] for task in tasks if task["label"] == "Claude"]
    return SimpleNamespace(
        opening=opening,
        args=claude[0] if claude else [],
        asked=asked,
        go=gone,
        report=" ".join(plan["report"]),
        events=events,
    )


def test_the_claude_terminal_starts_github_s_device_flow_only_under_github_s_ten_as_aw_login_counts_it(
    monkeypatch,
) -> None:
    """Card K14b: the terminal's device flow had no count, and an eleventh makes GitHub revoke the account's oldest
    token, which may be the person's own computer's. The count is aw login's, the VM opened left out of it, each
    other machine's go looked for; under ten a go is written; at ten counted, or with no count, the protocol goes
    empty, the terminal says aw login's line in place of the flow, the report says it too, and the go is removed."""
    ran = _github(monkeypatch, {**NINE, "delta": "itself"})
    assert ran.args[0].startswith(SIGNED_IN) and ran.args[1:] == ["https", ""] and ran.asked == ["pve"]
    assert ran.go == ["./projects/.agent-warehouse/helpers/github-go"] and ran.opening.github_go is True
    assert "signing in to Claude and to GitHub first" in ran.report
    ran = _github(monkeypatch, {**NINE, "m9": "no address"}, host_flag="nuc", github_login_scopes=["workflow"])
    assert ran.args[0].startswith(HELD_PAST_TEN) and ran.args[1:] == ["", ""] and ran.opening.github_go is False
    assert "From your machine, aw login delta --only github --host nuc counts them again" in ran.args[0]
    assert "signing in to Claude first" in ran.report and ran.args[0] in ran.report
    ran = _github(monkeypatch, routes.Unusable("The hop's login failed."))
    assert ran.args[0] == (
        "Not signed in to GitHub. The fleet's GitHub CLI sign-ins could not be counted against the ten GitHub keeps"
        " (The hop's login failed), so none is started here. From your machine, aw login delta --only github counts"
        " them and asks first."
    )
    assert ran.args[1:] == ["", ""] and ran.opening.github_go is False
    # Every failure the count can end in holds the step (review 404, finding 5), each by its own sentence or words.
    for error in (
        fleet.Refused("The pool could not be read."),
        ProxmoxError("Proxmox refused the pool's read"),
        TransportError("the host did not answer"),
        OSError("no such file"),
        runner.Refused("not a target the runner takes"),
    ):
        ran = _github(monkeypatch, error)
        assert ran.args[0].startswith("Not signed in to GitHub. The fleet's GitHub CLI sign-ins could not be counted")
        assert str(error).rstrip(".") in ran.args[0], error
    # No count where the terminal is given no device flow: GitHub off, the token's method, no Claude terminal; and none
    # where the VM's own gh is signed in, which costs one read of it.
    for off in ({"github_auth": False}, {"github_auth_method": "token"}, {"editor_claude_terminal": False}):
        ran = _github(monkeypatch, routes.Unusable("not asked"), **off)
        assert ran.asked == [] and "Not signed in" not in json.dumps(ran.args) and ran.opening.github_go is None, off
    ran = _github(monkeypatch, routes.Unusable("not asked"), signed_in=True)
    assert ran.asked == [] and ran.args[1] == "https" and ran.opening.github_go is None


# The terminal's GitHub line under the GitHub App opt-in, by gh's active entry as GitHub checked it (card L29e).
MINT = (
    "Not signed in to GitHub. Under the GitHub App opt-in no GitHub sign-in starts here: the controller's mint"
    " signs gh in with the App's token, a mint now (credentials.mint)"
)
OWN = (
    "GitHub left as it is: gh holds a login that is not the GitHub App's, which GitHub refused or did not answer for."
    " Under the GitHub App opt-in no GitHub sign-in starts here and no mint signs in over it: to sign gh in with a"
    " token instead, set github_token and github_auth_method: token, then run aw deploy delta --tags github_projects"
)
TOO_OLD = (
    "GitHub left as it is: gh on the machine could not report its login state. `gh auth status --json` needs gh"
    " 2.81.0 or newer. Install gh from GitHub's apt repository (dev_tools_install_gh: true), or set github_auth: false"
    " to leave gh alone."
)
REFUSED = {"state": "error", "error": "HTTP 401: Bad credentials (https://api.github.com/)", "host": "github.com"}
HELD_BACK = (
    ({"gh": None}, MINT),
    ({"gh": {**REFUSED, "login": "aw-app[bot]"}}, MINT),
    ({"gh": {**REFUSED, "login": "octocat"}}, OWN),
    ({"gh": {"state": "timeout", "error": "context deadline exceeded", "login": "octocat"}}, OWN),
    ({"rc": 1}, TOO_OLD),
    ({"rc": 1, "github_app": False}, TOO_OLD),
)


def test_under_the_github_app_s_opt_in_the_claude_terminal_counts_nothing_and_says_the_mint_s_line(
    monkeypatch,
) -> None:
    """Review 525's M2 and 531's M1, L1 and L3 (card L29e): under the opt-in nothing is counted and no go written; the
    protocol empty, the terminal is handed the mint's line where gh holds no login or the App's refused, and a login
    not the App's, refused or unanswered, is left as it is, told of no mint; signed in, no line. A gh too old for
    --json is never signed out, opt-in or not. With no controller named, the opt-in waits: as with it off."""
    for given, line in HELD_BACK:
        ran = _github(monkeypatch, routes.Unusable("not asked"), **{"github_app": True, **given})
        assert ran.args == [line, "", ""] and ran.asked == [] and ran.go == [] and ran.events == [], given
        assert ran.opening.github_go is False and line in ran.report and "and to GitHub" not in ran.report, given
    ran = _github(monkeypatch, routes.Unusable("not asked"), signed_in=True, github_app=True)
    assert ran.args == ["", "https", ""] and ran.asked == [] and ran.events == [] and ran.opening.github_go is None
    assert "signing in to Claude first" in ran.report
    ran = _github(monkeypatch, {**NINE, "delta": "itself"}, github_app=True, fleet_controller="none")
    assert ran.args[0].startswith(SIGNED_IN) and ran.args[1:] == ["https", ""] and ran.opening.github_go is True
    # The notes are marked under the opt-in, so their helper says the mint (test_aw_session_notes.py), and not where
    # it waits on a controller.
    assert _plan(github_app=True)[1]["github_app"] is True and _plan()[1]["github_app"] is False
    assert _plan(github_app=True, fleet_controller="none")[1]["github_app"] is False


def test_the_count_s_mark_is_written_before_it_the_go_only_after_it_passed_and_the_mark_removed_on_every_way_out(
    monkeypatch,
) -> None:
    """Card K14b, reviews 410 to 412b: before the count reads the fleet this run's own mark of it (github-counting-<ID>,
    read by the count as under way, never by the terminal) is written, so that of two runs counting at once at least
    one counts the other; the go only once the count passed; the mark, the run's own by its name and ID, removed on
    every way out, a held count, no count, a fault and a cancellation in the count among them, nothing else removed."""
    helpers = "/home/dev/projects/.agent-warehouse/helpers"
    run = "0000000000000000"
    go, counting = f"{helpers}/github-go", f"{helpers}/github-counting-{run}"
    marked = [
        ("look", [helpers, counting, go]),
        ("directory", ["/home/dev/projects/.agent-warehouse", "0755"]),
        ("directory", [helpers, "0755"]),
        ("file", [counting, "0600"], f"{run}\n".encode()),
        ("count",),
    ]
    unmarked = ("remove", [counting, run])
    passed = [*marked, ("file", [go, "0600"], f"{run}\n".encode()), unmarked]
    assert _github(monkeypatch, {**NINE, "delta": "itself"}).events == passed
    assert _github(monkeypatch, {**NINE, "m9": "no address"}).events == [*marked, unmarked]
    for stop in (routes.Unusable("The hop's login failed."), RuntimeError("a fault"), asyncio.CancelledError()):
        assert _github(monkeypatch, stop).events == [*marked[:-1], unmarked], stop
    assert _github(monkeypatch, routes.Unusable("not asked"), signed_in=True).events == []
    opening = _opening(code.Asked("delta"), {"folder": ["dir"]}, key="vscode")
    settled = _folder(opening)
    assert go == opening.helper(settled, signin_device.GO) == signin_device.go_file(opening.settings, "/home/dev")
    assert counting == opening.helper(settled, signin_device.COUNTING + run)


def test_the_count_s_mark_is_written_only_as_a_file_and_removed_only_where_it_is_this_run_s(tmp_path) -> None:
    # Card K14b, review 412's findings 2 and 4: a mark or the go that is a folder is never written into, and a run
    # removes only its own mark, by its ID, never another's (or the terminal's flow mark, which it never names).
    folder, mark = tmp_path / "github-counting", tmp_path / "github-flow"
    folder.mkdir()
    file = subprocess.run(["sh", "-c", code.FILE, "sh", str(folder), "0600"], input=b"a\n", capture_output=True)
    assert (file.returncode, file.stdout, list(folder.iterdir())) == (0, b"other\n", [])
    mark.write_text("another run\n")
    remove = f'sh -c {shlex.quote(code.REMOVE)} sh "$1" "another" && sh -c {shlex.quote(code.REMOVE)} sh "$1" "$2"'
    kept = subprocess.run(["sh", "-c", f'{remove} && cat -- "$1"', "sh", str(mark), "this run"], capture_output=True)
    assert (kept.returncode, kept.stdout) == (0, b"removed\nremoved\nanother run\n")
    subprocess.run(["sh", "-c", code.REMOVE, "sh", str(mark), "another run"], check=True, capture_output=True)
    assert not mark.exists()


def test_the_folder_settled_and_code_s_directory_looked_for_in_a_checkout() -> None:
    opening = _opening(code.Asked("delta", "app"), {"folder": ["dir"]})
    settled = _folder(opening)
    assert (settled["root"], settled["target"], settled["files_dir"]) == (
        "/home/dev/projects",
        "/home/dev/projects/app",
        "/home/dev/projects/.agent-warehouse",
    )
    assert settled["task_written"] and settled["writes"]
    assert opening.asked_reads == [  # type: ignore[attr-defined]
        ("folder", ["/home/dev/projects/app", "/home/dev/projects"]),
        ("resolved", ["/home/dev/projects", *["/home/dev/projects/.agent-warehouse"] * 2]),
        ("checkouts", ["/home/dev/projects/.agent-warehouse"]),
    ]
    found = _opening(code.Asked("delta"), {"folder": ["dir"], "checkouts": ["/home/dev/projects/.agent-warehouse"]})
    with pytest.raises(code.Failed) as failed:
        _folder(found)
    assert "is inside the checkout /home/dev/projects/.agent-warehouse" in failed.value.sentence
    # The Claude terminal and the notes off and nothing else going into the directory: nothing is looked for.
    off = _opening(code.Asked("delta"), {"folder": ["dir"]}, editor_claude_terminal=False, editor_session_notes=False)
    assert not _folder(off)["writes"]
    assert [name for name, _ in off.asked_reads] == ["folder"]  # type: ignore[attr-defined]


def test_code_s_directory_that_is_a_link_or_resolves_outside_the_projects_is_refused() -> None:
    link = _opening(code.Asked("delta"), {"folder": ["dir"], "resolved": ["link\t/home/dev/projects/.agent-warehouse"]})
    with pytest.raises(code.Failed) as failed:
        _folder(link)
    assert "/home/dev/projects/.agent-warehouse on delta is a link" in failed.value.sentence
    assert [name for name, _ in link.asked_reads] == ["folder", "resolved"]  # type: ignore[attr-defined]
    answers = ["root\t/home/dev/projects", "real\t/srv/elsewhere"]
    outside = _opening(code.Asked("delta"), {"folder": ["dir"], "resolved": answers})
    with pytest.raises(code.Failed) as failed:
        _folder(outside)
    assert "resolves to /srv/elsewhere, outside the projects directory" in failed.value.sentence
    inside = ["root\t/data/projects", "real\t/data/projects/.agent-warehouse"]
    assert _folder(_opening(code.Asked("delta"), {"folder": ["dir"], "resolved": inside}))["writes"]


@pytest.mark.parametrize(
    ("answer", "head"),
    [(["absent"], None), (["there", "// mine"], "// mine"), (["there"], ""), (["unreadable"], "")],
)
def test_a_task_file_that_is_there_is_never_taken_for_absent_even_unreadable(answer, head) -> None:
    opening = _opening(code.Asked("delta"), {"first-line": answer})
    settled = {"files_dir": "/home/dev/projects/.agent-warehouse"}
    assert asyncio.run(opening.tasks_head(settled, "203.0.113.10")) == head


@pytest.mark.parametrize(
    ("values", "said"),
    [
        ({"vm_projects_dir": "projects"}, "vm_projects_dir is a path on the VM, and must be one plain absolute one"),
        ({"vm_projects_dir": "/srv/p\x1b"}, "vm_projects_dir is a path on the VM"),
        ({"editor_files_dir": "aw"}, "editor_files_dir is a path on the VM, and must be one plain absolute one"),
        ({"editor_files_dir": "/"}, "editor_files_dir is /, the whole of the VM"),
        ({"editor_files_dir": "/home/dev/projects/"}, "editor_files_dir is the projects directory"),
        ({"editor_files_dir": "/home/dev/projects/app"}, "is where code keeps its own files, not a project"),
    ],
)
def test_a_projects_or_code_s_directory_that_is_not_one_plain_absolute_path_of_its_own_is_refused(values, said):
    opening = _opening(code.Asked("delta", "app"), {"folder": ["dir"]}, **values)
    with pytest.raises(code.Failed) as failed:
        _folder(opening)
    assert said in failed.value.sentence and failed.value.refused
    assert opening.asked_reads == []  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    ("project", "answer", "said"),
    [
        (
            "app",
            ["absent", "listed", "App", "web"],
            "There is no project named app in /home/dev/projects on delta. Did"
            " you mean App? Folder names are case-sensitive.",
        ),
        ("api", ["absent", "listed", "App", "web"], "The projects there are: App, web."),
        ("app", ["file"], "/home/dev/projects/app on delta is a file, not a project folder."),
        ("app", ["absent", "listed"], "holds no projects yet. aw deploy delta --only configure clones"),
        ("", ["absent"], "/home/dev/projects does not exist on delta yet"),
    ],
)
def test_a_folder_that_is_not_there_is_said_with_what_the_projects_directory_holds(project, answer, said) -> None:
    with pytest.raises(code.Failed) as failed:
        _folder(_opening(code.Asked("delta", project), {"folder": answer}))
    assert said in failed.value.sentence, failed.value.sentence


def test_both_lines_that_open_the_window_later_keep_its_project(monkeypatch) -> None:
    # Without it, the run again would open another folder; the deploy that starts the VM opens it only where
    # deploy_code is on, and is its line alone where it is off.
    def failing(matter: str):
        async def run(self) -> None:
            raise code.Failed("It failed.", matter=matter)

        return run

    asked = code.Asked("delta", "demo", editor="zed")
    for matter, line in (
        (code.MATTER, "to open it later: aw code delta --project demo --editor zed"),
        (code.STOPPED_MATTER, "To start it and finish the deploy: aw deploy delta --start --project demo"),
    ):
        monkeypatch.setattr(code.Opening, "run", failing(matter))
        ctx = _Ctx()
        assert asyncio.run(code.window(ctx, _host(deploy_code=True), asked, in_deploy=True)) is False
        [said] = [text for kind, _, text, _ in ctx.events if kind == "report"]
        assert line in said, said
    start = code.Opening(_Ctx(), _host(deploy_code=False), asked, "zed").start()  # type: ignore[arg-type]
    assert start.values == {"names": ["delta"], "start": True}


def test_inside_deploy_a_window_that_failed_is_said_with_the_code_line_and_stops_nothing(monkeypatch) -> None:
    def failing(sentence: str, matter: str = code.MATTER):
        async def run(self) -> None:
            self.machine = "agent-warehouse-x"
            self.step("folder")
            raise code.Failed(sentence, matter=matter)

        return run

    for sentence, matter, line in (
        ("The folder is not there.", code.MATTER, "to open it later: aw code delta --editor zed"),
        (
            "delta is stopped.",
            code.STOPPED_MATTER,
            "To start it and finish the deploy: aw deploy delta --start",
        ),
    ):
        monkeypatch.setattr(code.Opening, "run", failing(sentence, matter))
        ctx = _Ctx()
        assert asyncio.run(code.window(ctx, _host(), code.Asked("delta", editor="zed"), in_deploy=True)) is False
        [said] = [text for kind, _, text, _ in ctx.events if kind == "report"]
        assert line in said, said
        stages = [data.get("outcome") for kind, _, _, data in ctx.events if kind == "stage"]
        assert stages == ["skipped"] and not [each for each in ctx.events if each[0] == "end"]
        steps = [(text, data.get("outcome")) for kind, _, text, data in ctx.events if kind == "step"]
        assert steps == [("folder", None), ("folder", "skipped")]
        # Outside deploy the same failure fails the stage and the VM, and is raised.
        ctx = _Ctx()
        with pytest.raises(code.Failed):
            asyncio.run(code.window(ctx, _host(), code.Asked("delta", editor="zed")))
        assert [data.get("outcome") for kind, _, _, data in ctx.events if kind in ("stage", "end")] == ["failed"] * 2
    # A refusal before the run, inside deploy: said, and False.
    ctx = _Ctx()
    assert asyncio.run(code.window(ctx, _host(claude_ssh_config=False), code.Asked("delta"), in_deploy=True)) is False
    assert [kind for kind, *_ in ctx.events] == ["report", "next"]


# ---------------------------------------------------------------- against the fake ----


@pytest.fixture
def pki(tmp_path):
    return proxmox_pki(tmp_path / "pki", key_usage=True)


# Made again on each worker that needs it, joining no group: the folder of the fleet whole_fleet copies.
EACH_WORKER = {"worker_fleet"}


@pytest.fixture(scope="module")
def worker_fleet(tmp_path_factory) -> Template:
    """The fleet whole_fleet copies for this module's tests on this worker: a folder of its own, empty until the first
    test that asks makes the fleet there (fleet_fixture.Template)."""
    return Template(tmp_path_factory.mktemp("worker-fleet"))


@pytest.fixture
def made(home, tmp_path, pki, worker_fleet) -> Iterator[Made]:
    yield from _making(home, tmp_path, pki, True, worker_fleet)


# An editor's command no test may start: each name the editors list gives one, first on the PATH a run inherits, after
# the test's own and the kit's stand-ins, so that one the computer has is never reached; each records that it was
# started, and refuses.
TRAPPED = ("zeditor", "zed", "code")
TRAP = """#!/bin/sh
{{ printf '%s' "${{0##*/}}"; for word; do printf '\\t%s' "$word"; done; printf '\\n'; }} >> "{log}"
exit 1
"""


@pytest.fixture(autouse=True)
def no_editor_but_the_test_s(tmp_path_factory, monkeypatch) -> Iterator[None]:
    """Guard: no run of this file reaches an editor's command that is not the test's own stand-in (Editors)."""
    trap = tmp_path_factory.mktemp("trap")
    log = trap / "reached.log"
    for name in TRAPPED:
        (trap / name).write_text(TRAP.format(log=log))
        (trap / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{trap}{os.pathsep}{os.environ.get('PATH', os.defpath)}")
    yield
    assert not log.exists(), f"an editor not the test's own was started: {log.read_text()}"


class Editors:
    """Stand-ins of the editors' commands in a folder of the test's own: every name the editors list gives one - code,
    and zeditor and zed, which say they are Zed - so that the first of each name on PATH is the test's."""

    def __init__(self, folder: Path, *, extension: bool) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        self.folder, self.log = folder, folder / "started.log"
        listed = "echo ms-vscode-remote.remote-ssh" if extension else ":"
        for name, version in (("code", "1.99.0"), ("zeditor", ZED_SAYS), ("zed", ZED_SAYS)):
            path = folder / name
            path.write_text(STAND_IN.format(log=self.log, version=version, extensions=listed))
            path.chmod(0o755)

    def started(self) -> list[list[str]]:
        """How each was started, in order: its name, then its words."""
        lines = _lines(self.log)
        return [line.split("\t") for line in lines]


def _ready(made: Made, *, projects: bool = True) -> Machine:
    """delta made by G3's provision at a stand-in machine, its projects directory there."""
    machine = made.stand_in("m0", FIRST)
    _ok(made.deploy("delta"))
    if projects:
        (machine.home / "projects").mkdir()
    return machine


def _code(made: Made, editors: Editors, *words: str):
    path = (made.root / SSH_FOLDER, editors.folder)
    return run_aw("code", *words, *OFF, home=made.home, first_on_path=path, timeout=180)


def _sent(machine: Machine, since: int = 0) -> list[tuple[str, list[str]]]:
    """Each command the VM ran, by the module's name for it, and its arguments: a command none names fails here. The
    one beside them, GitHub's step's read of the VM's own gh by the count's probe (card K14b), is gh-read."""
    scripts = {script: name for name, script in {**code.READS, **code.WRITES}.items() if isinstance(script, str)}
    found = []
    for call in machine.calls()[since:]:
        if call["outcome"] != "ran":
            continue
        words = shlex.split(unbounded(call["argv"][-1]))
        if words[:2] == list(code.READS["home"]):
            found.append(("home", words[2:]))
        elif words[:2] == ["sh", "-c"] and words[2] in scripts and words[3] == "sh":
            found.append((scripts[words[2]], words[4:]))
        elif words == bundle.command(bundle.PYTHON):
            found.append(("gh-read", []))
        else:
            pytest.fail(f"the VM was sent a command code names no read or write for: {words}")
    return found


def _config(made: Made) -> str:
    managed = aliases.Files.of({"HOME": str(made.home)}, paths.state(paths.home(REPO))).config
    return managed.read_text() if managed.exists() else ""


def _said(ran) -> str:
    return " ".join((ran.stdout + ran.stderr).split())


def test_code_finds_what_a_deploy_switched_off_for_its_vm_and_applies_it_but_what_its_own_set_gives(made) -> None:
    """What a deploy's --set switched off the VM's record keeps (configure.vm_settings): code's find reads it with the
    VM, so the session copy, the carry and the sync do no more than that deploy asked; the run's own --set outranks
    it, and a VM that keeps nothing off is opened with the settings as they are."""
    made.stand_in("m0", FIRST)
    kept = ("--set", "claude_sessions_sync=false", "--set", "repo_sync=false", "--set", "repo_sync_ignored=false")
    _ok(made.deploy("delta", *kept))
    assert made.record(FIRST).switched_off == ("claude_sessions_sync", "repo_sync", "repo_sync_ignored")
    where = paths.home(REPO)

    ctx = _Ctx()
    made_job = jobs.create(paths.jobs_dir(where), "code", "code delta", "pve", [], {"kind": "terminal"}, True)
    ctx.job = made_job  # type: ignore[assignment]

    async def found(given: dict[str, object]) -> code.Opening:
        with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as opened:
            run = {name: overrides.Value(name, value, overrides.RUN) for name, value in given.items()}
            host = dataclasses.replace(opened, values={**opened.values, **run})
            opening = code.Opening(ctx, host, code.Asked("delta", "demo"), "zed")  # type: ignore[arg-type]
            assert opening.handoff.sync is True and opening.settings["repo_sync_ignored"] is True
            await opening.find()
            return opening

    try:
        opening = asyncio.run(found({"repo_sync": True}))
    finally:
        jobs.drop(made_job)
    assert opening.handoff.sync is False and opening.settings["claude_sessions_sync"] is False
    assert opening.settings["repo_sync"] is True and opening.settings["repo_sync_ignored"] is False


def test_zed_s_window_opens_with_the_alias_and_the_folder_and_writes_only_in_code_s_directory(made, tmp_path) -> None:
    machine = _ready(made)
    editors = Editors(tmp_path / "editors", extension=True)
    since = len(machine.calls())
    ran = _code(made, editors, "delta", "--editor", "zed")
    _ok(ran)
    root = machine.home / "projects"
    ours = root / ".agent-warehouse"
    # The window, by the alias and the folder; the first of Zed's commands asked its version first, and no other.
    assert editors.started() == [["zeditor", "--version"], ["zeditor", f"ssh://delta{root}"]]
    assert "\nHost delta\n" in _config(made) and f"HostName {machine.address}" in _config(made)
    # On the VM: code's directory, 0755; its helpers' and Zed's directories; the helper, as playbooks/files/ has it,
    # 0644; and the task file, with the marker.
    assert stat.S_IMODE(ours.stat().st_mode) == 0o755
    helper = ours / common.HELPERS / "claude-start.sh"
    assert helper.read_bytes() == (code.FILES / "claude-start.sh").read_bytes()
    assert stat.S_IMODE(helper.stat().st_mode) == 0o644
    tasks = ours / ".zed" / "tasks.json"
    assert tasks.read_text().startswith(common.MARKER + "\n") and str(helper) in tasks.read_text()
    assert sorted(path.name for path in root.iterdir()) == [".agent-warehouse"]
    sent = _sent(machine, since)
    reads = ["home", "folder", "resolved", "checkouts", "first-line"]
    # code's directory, then every path the notes and the plan write looked at for a link before the first is written,
    # then the notes read and written, then the plan's writes.
    writes = ["directory", "resolved", "notes", "directory", "file"] + ["directory"] * 2 + ["file"] * 2
    assert [name for name, _ in sent] == reads + writes
    for name, words in sent:
        if name in code.WRITES:
            assert words[0].startswith(f"{ours}/") or words[0] == str(ours), (name, words)
    assert f"Zed is opening {root} on delta" in _said(ran)
    # Again: nothing changed, every file said unchanged, the window opened again.
    stamp = tasks.stat().st_mtime_ns
    _ok(_code(made, editors, "delta", "--editor", "zed"))
    assert tasks.stat().st_mtime_ns == stamp and editors.started()[-1] == ["zeditor", f"ssh://delta{root}"]


def test_a_listed_machine_opens_by_its_alias_on_its_port_with_proxmox_asked_nothing(made, tmp_path) -> None:
    # Card J12: the name found among the machines first, with no listing and no agent asked; the notes say machine.
    pi = machine(made.root, "pi")
    made.machines.append(pi)
    ssh_stand_in(made.root, made.machines)
    listed = f"pi:\n  address: {pi.address}\n  user: {pi.account}\n  port: 2222\n"
    (paths.fleet_dir(paths.home(REPO)) / "machines.yml").write_text(listed)
    known = made.home / ".ssh" / "agent-warehouse.known_hosts"
    known.parent.mkdir(parents=True, exist_ok=True)
    known.write_text(f"{runner.listed_identity('pi')} {pi.key}\n")
    root = pi.home / "projects"
    root.mkdir()
    editors = Editors(tmp_path / "editors", extension=True)
    before = len(made.sent())
    _ok(_code(made, editors, "pi", "--editor", "zed"))
    assert made.sent()[before:] == []
    # Its run was the listed machines', under their lock, no Proxmox host opened for it.
    records = [json.loads(each.record.read_text()) for each in jobs.listed(paths.jobs_dir(paths.home(REPO)))]
    assert [record["host"] for record in records if record["verb"] == "code"] == [fleet.LISTED]
    assert editors.started() == [["zeditor", "--version"], ["zeditor", f"ssh://pi{root}"]]
    assert "# origin: machines\n# fleet: " in _config(made) and "    Port 2222\n" in _config(made)
    ran = [call["argv"] for call in pi.calls() if call["outcome"] == "ran"]
    assert ran and all(argv[argv.index("-p") + 1] == "2222" for argv in ran), ran
    notes = (root / ".agent-warehouse" / "session" / "pi-session.md").read_text()
    assert "A machine machines.yml lists" in notes and "VM 100" not in notes and "Proxmox's console" not in notes


def test_vs_code_s_window_installs_its_extension_once_and_reads_the_settings_never_writing_them(made, tmp_path) -> None:
    machine = _ready(made)
    settings = made.home / ".config" / "Code" / "User" / "settings.json"
    settings.parent.mkdir(parents=True)
    settings.write_text('{"task.allowAutomaticTasks": "on"}\n')
    stamp = settings.stat().st_mtime_ns
    lacking = Editors(tmp_path / "lacking", extension=False)
    since = len(machine.calls())
    _ok(_code(made, lacking, "delta"))
    # The one command beside READS and WRITES, read once before the count's mark is written (review 410, finding 2).
    sent = [name for name, _ in _sent(machine, since)]
    assert sent.count("gh-read") == 1 and sent.index("gh-read") < sent.index("directory"), sent
    [listed, install, opened] = lacking.started()
    assert listed == ["code", "--list-extensions"]
    assert install == ["code", "--install-extension", "ms-vscode-remote.remote-ssh"]
    ours = machine.home / "projects" / ".agent-warehouse"
    assert opened[:3] == ["code", "--remote", "ssh-remote+delta"] and opened[3].startswith(f"{ours}/"), opened
    assert opened[3].endswith(".code-workspace") and Path(opened[3]).is_file()
    # GitHub's count made in the run, as aw login makes it, on a fleet of delta alone: the device flow given on.
    claude = json.loads(Path(opened[3]).read_text())["tasks"]["tasks"][-1]
    assert claude["args"][6].startswith("Signed in to GitHub.") and claude["args"][7] == "https", claude["args"]
    go = ours / common.HELPERS / "github-go"
    assert stat.S_IMODE(go.stat().st_mode) == 0o600 and claude["args"][-2:] == ["", ""]
    # VS Code's own helpers, which its workspace's tasks run; the shared one is the task file's of an editor that lists.
    # And GitHub's go beside them, where the count passed, its mark of the count removed (card K14b).
    assert sorted(path.name for path in (ours / common.HELPERS).iterdir()) == sorted([*FAMILY_HELPERS, "github-go"])
    assert settings.stat().st_mtime_ns == stamp and settings.read_text() == '{"task.allowAutomaticTasks": "on"}\n'
    holding = Editors(tmp_path / "holding", extension=True)
    _ok(_code(made, holding, "delta"))
    assert [each[1] for each in holding.started()][:1] == ["--list-extensions"]
    assert "--install-extension" not in [word for each in holding.started() for word in each]


def _refused_before_any_write(made: Made, machine: Machine, editors: Editors, *words: str) -> str:
    config, since = _config(made), len(machine.calls())
    ran = _code(made, editors, *words)
    _ok(ran, 1)
    assert [name for name, _ in _sent(machine, since) if name in code.WRITES] == []
    assert _config(made) == config and editors.started() == []
    return _said(ran)


@pytest.mark.parametrize("mode", [0o644, 0o000], ids=["readable", "unreadable"])
def test_a_task_file_of_someone_else_s_is_left_as_it_is_and_said(made, tmp_path, mode) -> None:
    machine = _ready(made)
    tasks = machine.home / "projects" / ".agent-warehouse" / ".zed" / "tasks.json"
    tasks.parent.mkdir(parents=True)
    tasks.write_text('[{"label": "mine"}]\n')
    tasks.chmod(mode)
    try:
        ran = _code(made, Editors(tmp_path / "e", extension=True), "delta", "--editor", "zed")
        _ok(ran)
        assert stat.S_IMODE(tasks.stat().st_mode) == mode
        tasks.chmod(0o644)
        assert tasks.read_text() == '[{"label": "mine"}]\n'
        left = f"{tasks.parent.parent}/.zed/tasks.json is not {code.printer.PROGRAM} code's, so it was left as it is"
        assert left in _said(ran)
    finally:
        tasks.chmod(0o644)


@pytest.mark.parametrize("where", ["checkout", "outside"])
def test_a_link_at_code_s_directory_is_refused_before_any_write(made, tmp_path, where) -> None:
    machine = _ready(made)
    root = machine.home / "projects"
    if where == "checkout":
        (root / "repo" / ".git").mkdir(parents=True)
        led = root / "repo" / "sub"
    else:
        led = tmp_path / "elsewhere"
    led.mkdir()
    (root / ".agent-warehouse").symlink_to(led)
    said = _refused_before_any_write(made, machine, Editors(tmp_path / "e", extension=True), "delta", "--editor", "zed")
    assert f"{root}/.agent-warehouse on delta is a link" in said
    assert list(led.iterdir()) == []


def _script(script: str, *words: str, stdin: str = "") -> str:
    """One of the module's scripts run here by sh, as the VM runs it: what it printed."""
    ran = subprocess.run(["sh", "-c", script, "sh", *words], input=stdin, capture_output=True, text=True, check=True)
    return ran.stdout


def test_the_directory_s_and_the_file_s_writes_refuse_a_link_and_write_nothing_through_it(tmp_path) -> None:
    tmp_path = tmp_path / "scripts"
    tmp_path.mkdir()
    led = tmp_path / "led"
    led.mkdir()
    (tmp_path / "dir").symlink_to(led)
    assert _script(code.WRITES["directory"], str(tmp_path / "dir"), "0755") == "link\n"
    assert list(led.iterdir()) == []
    theirs = tmp_path / "theirs.json"
    theirs.write_text("theirs\n")
    (tmp_path / "tasks.json").symlink_to(theirs)
    assert _script(code.WRITES["file"], str(tmp_path / "tasks.json"), "0644", stdin="ours\n") == "link\n"
    assert theirs.read_text() == "theirs\n" and (tmp_path / "tasks.json").is_symlink()
    assert sorted(path.name for path in tmp_path.iterdir()) == ["dir", "led", "tasks.json", "theirs.json"]
    assert _script(code.WRITES["file"], str(tmp_path / "ours.json"), "0644", stdin="ours\n") == "written\n"


@pytest.mark.parametrize("inner", ["helpers", ".zed", "session"])
def test_a_link_inside_code_s_directory_stops_every_write_of_the_window(made, tmp_path, inner) -> None:
    machine = _ready(made)
    root = machine.home / "projects"
    ours = root / ".agent-warehouse"
    ours.mkdir()
    if inner == "helpers":
        (root / "repo" / ".git").mkdir(parents=True)
        led = root / "repo" / "sub"
    else:
        led = tmp_path / "elsewhere"
    led.mkdir()
    (ours / inner).symlink_to(led)
    editors = Editors(tmp_path / "e", extension=True)
    since = len(machine.calls())
    ran = _code(made, editors, "delta", "--editor", "zed")
    _ok(ran, 2)
    assert f"{ours}/{inner} on delta is a link inside code's own directory" in _said(ran)
    assert list(led.iterdir()) == [] and sorted(path.name for path in ours.iterdir()) == [inner]
    # Looked at before the notes are read, so nothing is read through the link either.
    assert [name for name, _ in _sent(machine, since) if name in ("file", "notes")] == []
    assert [each for each in editors.started() if each[1] != "--version"] == []


def test_a_go_that_is_a_link_stops_the_window_before_anything_is_written(made, tmp_path) -> None:
    # Card K14b, review 410's finding 6: GitHub's go is looked at with its folder before any write of the window.
    machine = _ready(made)
    helpers = machine.home / "projects" / ".agent-warehouse" / "helpers"
    helpers.mkdir(parents=True)
    led = tmp_path / "elsewhere"
    led.write_text("")
    (helpers / "github-go").symlink_to(led)
    editors = Editors(tmp_path / "e", extension=True)
    since = len(machine.calls())
    ran = _code(made, editors, "delta")
    _ok(ran, 2)
    assert f"{helpers}/github-go on delta is a link inside code's own directory" in _said(ran)
    assert led.read_text() == "" and [path.name for path in helpers.iterdir()] == ["github-go"]
    assert [name for name, _ in _sent(machine, since) if name in code.WRITES or name == "notes"] == []
    assert [each for each in editors.started() if each[1] not in ("--version", "--list-extensions")] == []


def test_a_vm_whose_state_was_not_read_is_refused_with_why_never_as_stopped(monkeypatch) -> None:
    """A target whose state was not read (fleet.Target.runs_unread) is refused with that why before the stopped check,
    in process: the refusal's road through aw code is the stopped one's, below (card G12d, review 250, 6)."""
    why = "whether delta runs could not be read (Proxmox answered 500: refused)"
    target = SimpleNamespace(kind="vm", name="delta", identity="id-delta", record=None, runs_unread=why, running=False)
    found = SimpleNamespace(said=(), targets=(target,))
    monkeypatch.setattr(code.fleet, "requested", lambda host, names, *, change: found)
    monkeypatch.setattr(code.fleet, "refusal", lambda target: "")
    opening = _opening(code.Asked("delta", editor="zed"), {})

    async def stood_back(target: object) -> None:
        return None

    opening._stand_back = stood_back  # type: ignore[method-assign]
    with pytest.raises(code.Failed) as failed:
        asyncio.run(opening.find())
    assert failed.value.sentence == f"Not opening delta: {why}; aw code delta --editor zed tries it again."


PI = fleet.Target(fleet.MACHINE, "pi", runner.listed_identity("pi"), fleet.LISTED, "", 0, "pi", "192.0.2.60")


def test_a_listed_machine_is_found_with_the_vault_s_key_taken_first_and_its_route_settled_for_machines(
    monkeypatch,
) -> None:
    """Card J12, in process (review 505's medium 2, and medium 4's F1 and F8): a machine machines.yml lists is found
    with no fleet.refusal, the key the fleet's vault keeps filed before the check (fleet_keys.taken, why not said),
    refused with the deploy that adopts it where none is filed; its route settled with vms=False (J3's review 326)."""
    vault: dict[str, str] = {}
    here: list[str] = []

    def taken(host: object, identities: list[str]) -> str:
        here.extend(vault[each] for each in identities if each in vault)
        return "" if vault else "The fleet's SSH host keys were not taken from its vault: shut."

    monkeypatch.setattr(code.fleet, "requested", lambda host, names, *, change: SimpleNamespace(said=(), targets=(PI,)))
    monkeypatch.setattr(code.fleet, "refusal", lambda target: pytest.fail("a listed machine is judged by no refusal"))
    monkeypatch.setattr(code.fleet_keys, "taken", taken)
    monkeypatch.setattr(code.hostkeys, "kept", lambda path, identity: list(here))
    opening = _opening(code.Asked("pi", editor="zed"), {})
    with pytest.raises(code.Failed) as failed:
        asyncio.run(opening.find())
    assert failed.value.sentence == (
        "Not opening pi: no host key of agent-warehouse-machine-pi is filed here, so its alias would refuse it: aw"
        " deploy pi adopts it and files its key."
    )
    assert "The fleet's SSH host keys were not taken from its vault: shut." in [each[2] for each in opening.ctx.events]
    vault[PI.identity] = "ssh-ed25519 AAAA"
    assert asyncio.run(opening.find()) is PI
    settled: list[bool] = []

    async def settle(run: object, host: object, *, vms: bool = True) -> None:
        settled.append(vms)
        raise routes.Refused("stopped here")

    monkeypatch.setattr(code.routes, "settle", settle)
    with pytest.raises(code.Failed):
        asyncio.run(opening.reach(PI))
    assert settled == [False]


def test_a_listed_machine_s_vm_id_is_the_plan_s_alone_and_reaches_only_vm_ref_s_validation() -> None:
    # Review 505's low 7: the editors' plan holds its VM to refs.VmRef; nothing of editors/ reads the ID, nor the notes.
    assert code.vm_of(PI) == {"name": "pi", "vmid": code.PLAN_VMID}
    refs.VmRef(name="pi", vmid=code.PLAN_VMID)
    with pytest.raises(ValueError, match="not a VM"):
        refs.VmRef(name="pi", vmid=code.PLAN_VMID - 1)
    editors = REPO / "lib" / "claude_vm" / "editors"
    assert [path.name for path in editors.glob("*.py") if "vmid" in path.read_text()] == []
    opening = _opening(code.Asked("pi", editor="zed"), {})
    settled = {"root": "/home/pi/projects", "target": "/home/pi/projects", "notes_dir": "/home/pi/n"}
    [vm] = opening.notes_values(PI, settled, {}, False, "")["claude_vm_addressed"]
    assert "vmid" not in vm and vm["machine"] is True


def test_a_stopped_vm_is_refused_with_the_line_that_starts_it_and_never_reached(made, tmp_path) -> None:
    machine = _ready(made)
    _pve(made.base, "POST", f"nodes/pve/qemu/{FIRST}/status/stop")
    since = len(machine.calls())
    said = _refused_before_any_write(made, machine, Editors(tmp_path / "e", extension=True), "delta", "--editor", "zed")
    assert "delta is stopped, so there is nothing to connect to: aw deploy delta --start" in said
    assert "run this again, aw code delta --editor zed." in said and len(machine.calls()) == since


def test_code_s_directory_inside_a_checkout_is_refused_before_the_alias_and_any_write(made, tmp_path) -> None:
    machine = _ready(made)
    ours = machine.home / "projects" / ".agent-warehouse"
    (ours / ".git").mkdir(parents=True)
    said = _refused_before_any_write(made, machine, Editors(tmp_path / "e", extension=True), "delta", "--editor", "zed")
    assert f"is inside the checkout {ours}" in said
    assert sorted(path.name for path in ours.iterdir()) == [".git"]


def test_a_folder_that_is_not_there_is_refused_with_the_projects_there(made, tmp_path) -> None:
    machine = _ready(made)
    (machine.home / "projects" / "App").mkdir()
    if (machine.home / "projects" / "app").exists():
        pytest.skip("this file system folds case (macOS's default), so the stand-in's app is its App, a folder there")
    editors = Editors(tmp_path / "e", extension=True)
    said = _refused_before_any_write(made, machine, editors, "delta", "--project", "app", "--editor", "zed")
    assert "There is no project named app in" in said and "Did you mean App?" in said


def test_the_managed_file_off_many_names_and_a_project_not_one_folder_are_refused(made, tmp_path) -> None:
    machine = _ready(made)
    editors = Editors(tmp_path / "e", extension=True)
    since = len(machine.calls())
    said = _refused_before_any_write(made, machine, editors, "delta", "--set", "claude_ssh_config=false")
    assert "claude_ssh_config is false, so this project keeps no SSH alias for the VM" in said
    assert "code opens one VM at a time" in _refused_before_any_write(made, machine, editors, "delta", "echo")
    assert "--project names one project folder" in _refused_before_any_write(
        made, machine, editors, "delta", "--project=.."
    )
    assert len(machine.calls()) == since


def test_at_a_terminal_the_window_is_drawn_by_its_steps_with_its_vm_and_opens(made, tmp_path) -> None:
    machine = _ready(made)
    editors = Editors(tmp_path / "e", extension=True)
    path = (made.root / SSH_FOLDER, editors.folder)
    rc, output = aw_at_a_terminal("code", "delta", "--editor", "zed", *OFF, home=made.home, first_on_path=path,
                                  size=WINDOW, timeout=180)  # fmt: skip
    text = output.decode(errors="replace")
    assert rc == 0 and "the live view left out an event" not in text, text
    for label in ("find the VM", "reach it", "the folder", "alias", "the editor here", "the directory", "window"):
        assert label in text, label
    assert "delta" in text and editors.started()[-1] == ["zeditor", f"ssh://delta{machine.home / 'projects'}"]
    # A VM that is not there: said under the step it failed in, and nothing started.
    rc, output = aw_at_a_terminal("code", "gamma", "--editor", "zed", *OFF, home=made.home, first_on_path=path,
                                  size=WINDOW, timeout=180)  # fmt: skip
    text = output.decode(errors="replace")
    assert rc == 1 and "find the VM" in text and "gamma" in text, text
    assert "the live view left out an event" not in text, text
    assert len(editors.started()) == 2
