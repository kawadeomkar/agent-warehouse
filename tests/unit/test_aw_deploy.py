"""deploy as one command, the chain of links a bare deploy walks: lib/claude_vm/engine/deploy.py (card G10;
docs/architecture/engine.md §16.4).

In this process, each link a stand-in that records it: each `--only` form runs its link and nothing after it, and a
bare deploy every link in order (LINKS); two names open no window and record each VM's code line; a sign-in is asked
only where deploy_sign_in is on and a person can answer, at the terminal or attended; a VM whose provision or
configure failed goes no further, the run exits 2, and so does the work after a sign-in that failed, raised at the
finish; a refusal before anything is made exits 1. What a deploy says before its minutes of configuring carries
tests/unit/test_deploy_report.py's cases (opening); its template's sentence is engine/template.py's, which
tests/unit/test_aw_engine_template.py holds, a template with no record of this engine's refused and never rebuilt
among them.

Through tools/aw against the fake and F30's stand-ins, one run for each way it ends, carrying
tests/unit/test_deploy_live.py's case of a deploy as a person sees it: at a terminal, `aw deploy delta` walks the
template, the provision, the configure (its system play swapped for one task, aw_kit.Layer1), the sign-in, which Enter
skips, and the editor's stand-in, its stages drawn in today's order and its NEXT STEPS line the sign-in's (exit 0); a
configure that fails exits 2, nothing asked and no window; a template to build with no terminal and no way to build it
refuses before anything is made, naming `aw deploy --only template` (exit 1).
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import threading
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
from aw_kit import Layer1, aw_at_a_terminal, run_aw
from aw_machine import SSH_FOLDER, layer1_host
from fleet_fixture import Template, refusing_ssh
from pki import proxmox_pki
from test_aw_code import OFF as CODE_OFF
from test_aw_code import Editors, no_editor_but_the_test_s  # noqa: F401
from test_aw_create import FIRST, Made, _making, _ok
from test_aw_destroy import CSI
from test_aw_login import OFF as LOGIN_OFF
from test_aw_login import _native

from claude_vm.engine import aliases, code, configure, create, deploy, fleet, login, routes, template
from claude_vm.schema.words import EXITS

SIZE = (200, 50)
OFF = (*CODE_OFF, *LOGIN_OFF)
SETTINGS = {
    "deploy_sign_in": True,
    "deploy_code": True,
    "editor": "vscode",
    "github_auth": True,
    "github_auth_method": "auto",
    "tailscale_auth_method": "auto",
    "vpn": "tailscale",
}
WAITS = "opens a page in your browser, and the run waits for you there."


# ---------------------------------------------------------------- in this process: the links ----


class Run:
    """The run's context as the links see it: every event emitted, and the stop."""

    def __init__(self) -> None:
        self.events: list[tuple[str, str | None, str, dict]] = []
        self.cancelled = threading.Event()

    def emit(self, kind: str, machine: str | None, text: str, **data: object) -> None:
        self.events.append((kind, machine, text, data))

    def next_steps(self) -> list[str]:
        return [text for kind, _, text, _ in self.events if kind == "next" and text]


def _host(**settings: object) -> SimpleNamespace:
    values = {name: SimpleNamespace(value=value) for name, value in {**SETTINGS, **settings}.items()}
    return SimpleNamespace(name="pve", host_flag="", values=values, secrets={})


def _ended(name: str, outcome: str = "succeeded", late: str = "") -> configure.Configured:
    return configure.Configured(name, f"id-{name}", outcome, "finished", "/home/dev", "/home/dev/projects", late)


class Links:
    """Each link a stand-in that records its name: provision ending as provisions says, configure as configures says,
    the queue's work after a sign-in failing as raised says."""

    def __init__(self, monkeypatch, provisions=None, configures=None, raised=None) -> None:
        self.ran: list[str] = []
        self.windows: list[str] = []
        provisions, configures, raised = provisions or {}, configures or {}, raised or {}

        async def ensure(ctx, host, settings, *, terminal):
            self.ran.append(template.STAGE)

        async def provisioned(ctx, host, names, plan, *, route=None):
            self.ran.append(create.STAGE)
            return {name: provisions.get(name, create.PROVISIONED) for name in names}

        async def provision(ctx, host, names, plan):
            self.ran.append(create.STAGE)
            return True

        async def configured(ctx, host, names, plan, *, route=None):
            self.ran.append(configure.STAGE)
            return tuple(configures.get(name, _ended(name)) for name in names)

        async def refresh(ctx, host, names):
            self.ran.append(aliases.STAGE)
            return True

        async def settle(ctx, host):
            return SimpleNamespace(through=False)

        def requested(host, names, change):
            return SimpleNamespace(targets=[SimpleNamespace(name=name, identity=f"id-{name}") for name in names])

        async def queue(run, host, route, found, only, *, answers, attended, in_deploy):
            assert in_deploy and answers and only is None
            self.ran.append(login.STAGE)
            return SimpleNamespace(raised=lambda: raised)

        async def window(ctx, host, asked, *, in_deploy, route):
            assert in_deploy
            self.ran.append(code.STAGE)
            self.windows.append(asked.name)
            return True

        for module, name, value in (
            (template, "ensure", ensure),
            (create, "provisioned", provisioned),
            (create, "provision", provision),
            (configure, "configure", configured),
            (aliases, "refresh", refresh),
            (routes, "settle", settle),
            (fleet, "requested", requested),
            (login, "queue", queue),
            (code, "window", window),
        ):
            monkeypatch.setattr(module, name, value)


def _walk(stage, names, *, terminal=True, attended=False, host=None, run=None) -> tuple[int, Run]:
    run = run or Run()
    asked = deploy.Asked(stage, tuple(names), create.Plan(), configure.Plan(), terminal=terminal, attended=attended)
    return asyncio.run(deploy.walk(run, host or _host(), asked)), run


@pytest.mark.parametrize("stage", list(deploy.LINKS))
def test_each_form_runs_its_links_in_order_and_nothing_after(monkeypatch, stage) -> None:
    links = Links(monkeypatch)
    status, _ = _walk(stage, ("delta",))
    assert status == EXITS["done"]
    assert links.ran == [link for link in deploy.LINKS[stage] if link != deploy.FINISH], links.ran


def test_with_names_given_the_form_is_read_from_only_and_tags_beside_names_is_configure() -> None:
    assert deploy.stage_of({"names": ["delta"]}) is None and deploy.stage_of({}) is None
    assert deploy.stage_of({"names": ["delta"], "tags": "common"}) == configure.STAGE
    assert deploy.stage_of({"tags": "common"}) is None and deploy.stage_of({"only": "template"}) == "template"
    assert deploy.not_yet({"names": ["delta"]}) is None and deploy.not_yet({"names": ["delta"], "start": True}) is None


def test_two_names_open_no_window_and_record_each_vm_s_code_line(monkeypatch) -> None:
    links = Links(monkeypatch)
    status, run = _walk(None, ("delta", "echo"))
    assert status == EXITS["done"] and links.windows == [], links.ran
    assert run.next_steps() == ["aw code delta", "aw code echo"]
    said = [text for kind, _, text, _ in run.events if kind == "report"]
    assert "VS Code opens one VM at a time, so this deploy for 2 VMs opened none." in said
    assert "delta: aw code delta opens it in VS Code." in said and "echo: aw code echo opens it in VS Code." in said


@pytest.mark.parametrize(
    ("deploy_sign_in", "terminal", "attended", "signs_in"),
    [
        (True, True, False, True),
        (True, False, True, True),
        (True, False, False, False),
        (False, True, False, False),
    ],
)
def test_a_sign_in_is_asked_only_where_deploy_sign_in_is_on_and_a_person_can_answer(
    monkeypatch, deploy_sign_in, terminal, attended, signs_in
) -> None:
    links = Links(monkeypatch)
    status, _ = _walk(None, ("delta",), terminal=terminal, attended=attended, host=_host(deploy_sign_in=deploy_sign_in))
    assert status == EXITS["done"] and (login.STAGE in links.ran) is signs_in, links.ran
    assert links.windows == ["delta"]


def test_a_vm_whose_provision_or_configure_failed_goes_no_further_and_the_run_exits_2(monkeypatch) -> None:
    links = Links(monkeypatch, provisions={"delta": create.FAILED}, configures={"echo": _ended("echo", "failed")})
    status, run = _walk(None, ("delta", "echo", "golf"))
    assert status == EXITS["failed"] and links.windows == []
    # Only golf came through configure: the queue and the code lines are its alone.
    assert links.ran.count(login.STAGE) == 1 and run.next_steps() == ["aw code golf"], links.ran


def test_a_vm_left_stopped_is_not_configured_and_its_window_says_the_line_that_starts_it(monkeypatch) -> None:
    links = Links(monkeypatch, provisions={"delta": "left stopped"})
    status, _ = _walk(None, ("delta",))
    assert status == EXITS["done"] and configure.STAGE not in links.ran and login.STAGE not in links.ran
    assert links.windows == ["delta"]


def test_the_work_after_a_sign_in_that_failed_and_tailscale_s_are_raised_at_the_finish(monkeypatch) -> None:
    late = _ended("echo", late="echo: Tailscale failed.")
    Links(monkeypatch, configures={"echo": late}, raised={"id-delta": ["delta: Remote Control failed."]})
    status, run = _walk(None, ("delta", "echo"))
    ends = {machine: (text, data["outcome"]) for kind, machine, text, data in run.events if kind == "end"}
    assert status == EXITS["failed"]
    assert ends == {
        "id-delta": ("delta: Remote Control failed.", "failed"),
        "id-echo": ("echo: Tailscale failed.", "failed"),
    }
    stages = [(machine, text) for kind, machine, text, _ in run.events if kind == "stage"]
    assert ("id-delta", deploy.FINISH) in stages and ("id-echo", deploy.FINISH) in stages


def test_a_refusal_before_anything_is_made_exits_1_and_runs_nothing_after(monkeypatch, capsys) -> None:
    links = Links(monkeypatch)

    async def refused(ctx, host, names, plan, *, route=None):
        raise fleet.Refused("delta is no VM this fleet may change")

    monkeypatch.setattr(create, "provisioned", refused)
    status, _ = _walk(None, ("delta",))
    assert status == EXITS["refused"] and links.ran == [template.STAGE]
    assert "error: delta is no VM this fleet may change" in capsys.readouterr().err


def test_a_stop_ends_the_chain_before_its_next_link(monkeypatch) -> None:
    links = Links(monkeypatch)
    run = Run()

    async def stopped(ctx, host, names, plan, *, route=None):
        links.ran.append(create.STAGE)
        run.cancelled.set()
        return dict.fromkeys(names, create.PROVISIONED)

    monkeypatch.setattr(create, "provisioned", stopped)
    status, _ = _walk(None, ("delta",), run=run)
    assert status == EXITS["cancelled"] and links.ran == [template.STAGE, create.STAGE]


@pytest.mark.parametrize(
    ("found", "drive", "why"),
    [
        (("same", 9000, "pve"), True, None),
        (("missing", 9000, "pve"), True, "The base template"),
        (("same", 9001, "pve"), True, "The base template"),
        (("same", 9000, "pve"), False, "no cloud-init drive"),
        (OSError("no answer"), True, "no answer"),
    ],
)
def test_a_clone_s_source_is_judged_again_under_the_shared_section(monkeypatch, found, drive, why) -> None:
    from claude_vm.pve import template as judging
    from claude_vm.pve.client import ProxmoxError

    judged = judging.Compared("same", "aw-template", 9000, "pve", "aw")

    def compare(client, values, *, pool, host_flag):
        if isinstance(found, OSError):
            raise ProxmoxError(str(found))
        return judging.Compared(found[0], "aw-template", found[1], found[2], pool)

    monkeypatch.setattr(template, "compare", compare)
    monkeypatch.setattr(create, "_has_cloud_init", lambda host, source: drive)
    host = SimpleNamespace(values={}, client=None, pool="aw", host_flag="")
    said = create.judged_again(host, judged)
    assert said is None if why is None else why in said


# ---------------------------------------------------------------- what it says before it starts ----

KEY = "tskey-auth-kDeploy0CNTRL-TestOnly000000000000000"


@pytest.mark.parametrize(
    ("settings", "secrets", "sign_ins"),
    [
        pytest.param({}, {}, "Claude, GitHub and Tailscale", id="none-given"),
        pytest.param({}, {"tailscale_auth_key": KEY}, "Claude and GitHub", id="tailscale-key"),
        pytest.param({"vpn": "none"}, {}, "Claude and GitHub", id="tailscale-off"),
        pytest.param(
            {"tailscale_auth_method": "web"},
            {"tailscale_auth_key": KEY},
            "Claude, GitHub and Tailscale",
            id="tailscale-web",
        ),
        pytest.param({"tailscale_auth_method": "key"}, {}, "Claude and GitHub", id="tailscale-key-method"),
        pytest.param({}, {"anthropic_api_key": "k"}, "GitHub and Tailscale", id="api-key"),
        pytest.param({}, {"github_token": "t"}, "Claude and Tailscale", id="github-token"),
        pytest.param({"github_auth": False}, {}, "Claude and Tailscale", id="github-off"),
        pytest.param(
            {"github_auth_method": "web"}, {"github_token": "t"}, "Claude, GitHub and Tailscale", id="github-web"
        ),
        pytest.param({"github_auth_method": "token"}, {}, "Claude and Tailscale", id="github-token-method"),
        pytest.param({"github_auth": False}, {"anthropic_api_key": "k"}, "Tailscale", id="one"),
    ],
)
def test_only_the_sign_ins_that_open_a_page_are_said(settings, secrets, sign_ins) -> None:
    said = deploy.opening(["alpha"], {**SETTINGS, **settings}, secrets, True)
    assert f"several minutes, then signing in to {sign_ins}, and opening alpha in VS Code." in said, said
    each = "Each sign-in" if "," in sign_ins or " and " in sign_ins else "The sign-in"
    assert said.endswith(f" {each} {WAITS}"), said


def test_the_stop_for_the_sign_ins_is_said_up_front_the_editor_named_and_several_vms_listed() -> None:
    assert WAITS in deploy.opening(["alpha"], SETTINGS, {}, True)
    assert WAITS not in deploy.opening(["alpha"], SETTINGS, {}, False)
    secrets = {"anthropic_api_key": "k", "github_token": "t", "tailscale_auth_key": KEY}
    for editor, name in (("vscode", "VS Code"), ("zed", "Zed")):
        said = deploy.opening(["alpha"], {**SETTINGS, "editor": editor}, secrets, True)
        opened = f"which takes several minutes, and opening alpha in {name}."
        assert said == f"Then provisioning and configuring alpha, {opened}", said
    for names, listed in ((["alpha", "beta"], "alpha and beta"), (["alpha", "beta", "gamma"], "alpha, beta and gamma")):
        said = deploy.opening(names, {**SETTINGS, "vpn": "none"}, {}, True)
        assert said == (
            f"Then provisioning and configuring {listed}, which takes several minutes, then signing in to Claude and"
            f" GitHub. Each sign-in {WAITS}"
        ), said
    assert "opening" not in deploy.opening(["alpha"], {**SETTINGS, "deploy_code": False}, secrets, True)


# ---------------------------------------------------------------- through tools/aw, against the fake ----


@pytest.fixture
def pki(tmp_path):
    return proxmox_pki(tmp_path / "pki", key_usage=True)


EACH_WORKER = {"worker_fleet"}


@pytest.fixture(scope="module")
def worker_fleet(tmp_path_factory) -> Template:
    """The fleet whole_fleet copies for this module's tests on this worker: a folder of its own, empty until the first
    test that asks makes the fleet there (fleet_fixture.Template)."""
    return Template(tmp_path_factory.mktemp("worker-fleet"))


@pytest.fixture
def made(home, tmp_path, pki, worker_fleet) -> Iterator[Made]:
    yield from _making(home, tmp_path, pki, True, worker_fleet)


def _play(tmp_path: Path, task: dict) -> Path:
    play = tmp_path / "play" / "system.yml"
    play.parent.mkdir()
    play.write_text(json.dumps([{"hosts": "all", "gather_facts": False, "tasks": [{**task, "tags": ["common"]}]}]))
    return play


def _deployed(made: Made, tmp_path: Path, task: dict) -> tuple[int, str, Editors, dict]:
    """aw deploy delta at a terminal, delta a stand-in machine with Claude Code signed out and a projects folder, its
    system play the one task given: the status, what it showed, the editors' stand-ins and how many prompts Enter
    skipped."""
    machine = made.stand_in("m0", FIRST)
    _native(machine)
    (machine.home / "projects").mkdir()
    editors = Editors(tmp_path / "e", extension=True)
    skipped = {"count": 0, "at": 0}

    def act(chunk: bytes, output: bytes, master: int, process) -> None:
        if b"Code:" in output[skipped["at"] :]:
            skipped["count"], skipped["at"] = skipped["count"] + 1, len(output)
            os.write(master, b"\r")

    rc, output = aw_at_a_terminal(
        "deploy",
        "delta",
        *OFF,
        home=made.home,
        first_on_path=(made.root / SSH_FOLDER, editors.folder),
        layer1=Layer1(_play(tmp_path, task), {machine.identity: layer1_host(machine)}),
        act=act,
        size=SIZE,
        timeout=240,
    )
    return rc, CSI.sub("", output.decode(errors="replace")).replace("\r", ""), editors, skipped


def test_a_whole_deploy_at_a_terminal_walks_every_link_to_the_editor_s_stand_in(made, tmp_path) -> None:
    """Today's `just deploy alpha` ends at the window with every sign-in skipped by Enter: so does this, exit 0, the
    sign-in's line left in NEXT STEPS, its five stages drawn in today's order."""
    touch = {"name": "Converge common", "ansible.builtin.file": {"path": "/dev/null", "state": "file"}}
    rc, shown, editors, skipped = _deployed(made, tmp_path, touch)
    joined = " ".join(shown.split())
    assert rc == EXITS["done"] and skipped["count"] == 1, shown
    assert [started[0] for started in editors.started()][-1:] == ["code"], editors.started()
    assert "then signing in to Claude and GitHub, and opening delta in VS Code." in joined, joined
    next_steps = shown[shown.index("NEXT STEPS") :]
    assert re.search(r"aw login delta\b", next_steps), next_steps
    summary = shown[shown.rindex("STAGES") :]
    places = [summary.find(label) for label in ("template", "provision", "configure", "sign in", "editor")]
    assert -1 not in places and places == sorted(places), summary
    assert made.record(FIRST).stage == "finished"


def test_a_configure_that_fails_exits_2_with_nothing_asked_and_no_window(made, tmp_path) -> None:
    fails = {"name": "Fail common", "ansible.builtin.fail": {"msg": "g10-configure-failed"}}
    rc, shown, editors, skipped = _deployed(made, tmp_path, fails)
    assert rc == EXITS["failed"] and skipped["count"] == 0 and editors.started() == [], shown
    assert "g10-configure-failed" in " ".join(shown.split()), shown


def test_a_template_to_build_with_no_way_to_build_it_and_no_terminal_refuses_before_anything_is_made(made) -> None:
    sent = len(made.sent())
    ran = run_aw(
        "deploy", "delta", "--set", "proxmox_template_vmid=9400", home=made.home,
        first_on_path=(refusing_ssh(made.home),), timeout=180,
    )  # fmt: skip
    _ok(ran, EXITS["refused"])
    assert "aw deploy --only template" in " ".join(ran.stderr.split()), ran.stderr
    assert made.writes(sent) == [] and re.search(r"not run\s+provision · configure · sign in · editor", ran.stdout)
