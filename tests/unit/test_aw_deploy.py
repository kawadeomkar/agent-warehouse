"""deploy as one command, the chain of links a bare deploy walks: lib/claude_vm/engine/deploy.py (card G10;
docs/architecture/engine/4-engine.md §16.4).

In this process, each link a stand-in that records it: each `--only` form runs its link and nothing after it, and a
bare deploy every link in order (LINKS); two names open no window and record each VM's code line; a sign-in is asked
only where deploy_sign_in is on and a person can answer, at the terminal or attended; a VM whose provision or
configure failed goes no further, the run exits 2, and so does the work after a sign-in that failed, raised at the
finish; the names are read and the route settled before the template, and a refusal there exits 1 with no link
run. What a deploy says before its minutes of configuring carries
2.x's test_deploy_report.py's cases (opening); its template's sentence is engine/template.py's, which
tests/unit/test_aw_engine_template.py holds, a template with no record of this engine's refused and never rebuilt
among them.

Through tools/aw against the fake and F30's stand-ins, carrying tests/unit/test_deploy_live.py's case of a deploy as a
person sees it: a deploy that stands back under machine_claims: refuse (exit 2) offers its own line, which, run as
printed at a terminal, takes the VM over and walks the template, the provision, the configure (its system play swapped
for one task, aw_kit.Layer1), the sign-in, which Enter skips, and the editor's stand-in, its stages drawn in today's
order and its NEXT STEPS line the sign-in's (exit 0); a configure that fails after its clone exits 2, nothing asked
and no window; a template to build with no terminal and no way to build it refuses before anything is made, naming
`aw deploy --only template` (exit 1); and a deploy killed in each stage past the clone, run again after each kill, ends
as a clean one does. A whole deploy's Ctrl-C and its run with no terminal are the runner's tests'.
"""

from __future__ import annotations

import ast
import asyncio
import contextlib
import dataclasses
import json
import os
import re
import signal
import threading
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
from aw_kit import Layer1, aw_at_a_terminal, run_aw
from aw_machine import SSH_FOLDER, Machine, layer1_host, left
from fleet_fixture import Template, refusing_ssh
from harness import ENGINE_POOL, REPO, _pve
from pki import proxmox_pki
from test_aw_claims import _named, _printed, _said, _theirs
from test_aw_code import OFF as CODE_OFF
from test_aw_code import Editors, no_editor_but_the_test_s  # noqa: F401
from test_aw_create import FIRST, TEMPLATE, Made, _clones, _ends, _making, _ok
from test_aw_destroy import CSI
from test_aw_login import OFF as LOGIN_OFF
from test_aw_login import _native

from claude_vm.engine import (
    aliases,
    claims,
    code,
    configure,
    create,
    deploy,
    destroy,
    fleet,
    golden,
    login,
    routes,
    template,
)
from claude_vm.engine.record import Record
from claude_vm.fleet import hosts, overrides, paths
from claude_vm.hosts.model import Request
from claude_vm.pve import record as block
from claude_vm.pve.client import DigestMismatch, ProxmoxError
from claude_vm.runs import job as jobs
from claude_vm.schema import printer
from claude_vm.schema.words import EXITS, Line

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
# A repository sync's source as cli/started.py hands it: the folder and its word.
SOURCE = ("/src/app", "elsewhere")


# ---------------------------------------------------------------- in this process: the links ----


class Run:
    """The run's context as the links see it: every event emitted, and the stop."""

    def __init__(self) -> None:
        self.events: list[tuple[str, str | None, str, dict]] = []
        self.cancelled = threading.Event()
        self.job = self
        self.listeners: list = []

    def listen(self, listener) -> None:
        self.listeners.append(listener)

    def unended(self) -> list[str]:
        """runs/job.py's: each machine whose last stage begun has no end since."""
        begun: dict[str, bool] = {}
        for kind, machine, _, data in self.events:
            if machine is not None and kind == "stage" and "outcome" not in data:
                begun[machine] = True
            elif machine is not None and kind == "end":
                begun[machine] = False
        return [machine for machine, open_ in begun.items() if open_]

    def emit(self, kind: str, machine: str | None, text: str, **data: object) -> None:
        self.events.append((kind, machine, text, data))
        for listener in self.listeners:
            listener(SimpleNamespace(kind=kind, machine=machine, text=text, data=data))

    def done(self, status: int) -> None:
        self.status = status

    def next_steps(self) -> list[str]:
        return [text for kind, _, text, _ in self.events if kind == "next" and text]


def _host(host_flag: str = "", controller: str | None = None, **settings: object) -> SimpleNamespace:
    values = {name: SimpleNamespace(value=value, layer="") for name, value in {**SETTINGS, **settings}.items()}
    home = SimpleNamespace(handed=None if controller is None else SimpleNamespace(controller=controller))
    return SimpleNamespace(name="pve", host_flag=host_flag, values=values, own={}, secrets={}, keys=(), home=home)


def _ended(name: str, outcome: str = "succeeded", late: str = "") -> configure.Configured:
    return configure.Configured(name, f"id-{name}", outcome, "finished", "/home/dev", "/home/dev/projects", late)


class Links:
    """Each link a stand-in that records its name: provision ending as provisions says, configure as configures says,
    the queue's work after a sign-in failing as raised says, each VM read with the record records gives it (none)."""

    def __init__(self, monkeypatch, provisions=None, configures=None, raised=None, records=None) -> None:
        self.ran: list[str] = []
        self.windows: list[str] = []
        self.follows: list[bool] = []
        self.agents: list[bool] = []
        self.signing: list[bool] = []
        provisions, configures, raised = provisions or {}, configures or {}, raised or {}

        async def ensure(ctx, host, settings, *, terminal):
            self.ran.append(template.STAGE)

        async def provisioned(ctx, host, names, plan, *, route=None, choices=None):
            self.ran.append(create.STAGE)
            return {name: provisions.get(name, create.PROVISIONED) for name in names}

        async def provision(ctx, host, names, plan):
            self.ran.append(create.STAGE)
            return True

        async def configured(ctx, host, names, plan, *, route=None):
            self.ran.append(configure.STAGE)
            self.follows.append(plan.follows)
            self.agents.append(plan.agent)
            return tuple(configures.get(name, _ended(name)) for name in names)

        async def refresh(ctx, host, names):
            self.ran.append(aliases.STAGE)
            return True

        async def settle(ctx, host, *, vms=True):
            return SimpleNamespace(through=False, stopped="", shares=lambda account: True)

        def requested(host, names, **reading):
            targets = [
                SimpleNamespace(name=name, identity=f"id-{name}", kind="vm", record=(records or {}).get(name))
                for name in names
            ]
            return SimpleNamespace(targets=targets)

        async def queue(run, host, route, found, only, *, answers, attended, in_deploy, agent):
            assert in_deploy and answers and only is None
            self.signing.append(agent)
            self.ran.append(login.STAGE)
            return SimpleNamespace(raised=lambda: raised)

        async def window(ctx, host, asked, *, in_deploy, route):
            assert in_deploy
            self.ran.append(code.STAGE)
            self.windows.append(asked.name)
            return True

        async def images(ctx, host, route, choices):
            self.ran.append(deploy.GOLDEN)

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
            (deploy, "_golden", images),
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
    assert deploy.stage_of({"check": True}) == configure.STAGE == deploy.stage_of({"check": True, "tags": "common"})
    assert deploy.stage_of({"check": True, "names": ["delta"]}) is None


@pytest.mark.parametrize("follows", [True, False])
def test_configure_tells_layer_2_whether_the_sign_ins_follow(monkeypatch, follows) -> None:
    monkeypatch.setattr(configure, "settings_of", lambda host, target, values, agent: {"vm_name": "delta"})
    plan = dataclasses.replace(configure.Plan(), follows=follows)
    configuring = SimpleNamespace(host=None, target=None, plan=plan, _settings=dict)
    found = configure.Configuring.settings.fget(configuring)  # type: ignore[attr-defined]
    assert found == {"vm_name": "delta", **dict.fromkeys(configure.FOLLOWS, follows)}


def test_two_names_open_no_window_and_record_each_vm_s_code_line(monkeypatch) -> None:
    links = Links(monkeypatch)
    status, run = _walk(None, ("delta", "echo"))
    assert status == EXITS["done"] and links.windows == [], links.ran
    assert run.next_steps() == ["aw code delta", "aw code echo"]
    said = [text for kind, _, text, _ in run.events if kind == "report"]
    assert "VS Code opens one VM at a time, so this deploy for 2 VMs opened none." in said
    assert "delta: aw code delta opens it in VS Code." in said and "echo: aw code echo opens it in VS Code." in said
    ends = [(machine, data["outcome"]) for kind, machine, _, data in run.events if kind == "end"]
    assert ends == [("id-delta", "succeeded"), ("id-echo", "succeeded")], ends


@pytest.mark.parametrize("host_flag", ["", "lab"])
def test_a_controller_s_deploy_declares_no_editor_stage_opens_no_window_and_names_the_computer_s_code_line(
    monkeypatch, host_flag
) -> None:
    """Card L21a, found live at L43's sitting: a whole deploy as the controller's job reached the editor's stage, whose
    SSH as vm_user from the controller, which holds the fleet key alone, failed and said the editor could not connect,
    false for the person, whose computer reaches vm_user. A controller's job declares no editor's stage, opens no
    window (so no SSH as vm_user) and names `aw code <vm>`, with the host flag's rule, for the person's computer."""
    links = Links(monkeypatch)
    status, run = _walk(None, ("delta",), host=_host(host_flag=host_flag, controller="c1"))
    assert status == EXITS["done"] and links.windows == [], links.ran
    shown = f"aw code delta{' --host lab' if host_flag else ''}"
    assert run.next_steps() == [shown], run.next_steps()
    said = [text for kind, _, text, _ in run.events if kind == "report"]
    assert f"delta: {shown} at your computer opens it in VS Code; the controller opens no editor." in said, said
    stages = [stage.key for stage in deploy.declared(None, True, configure.Plan(), controller=True).stages]
    assert code.STAGE not in stages and code.STAGE in [each.key for each in deploy.CHAIN.stages], stages
    first = deploy.opening(["delta"], SETTINGS, {}, False, controller=True)
    assert first.endswith(", and naming the line that opens delta in VS Code at your computer."), first


def test_the_code_lines_name_the_host_and_count_every_vm_named(monkeypatch) -> None:
    Links(monkeypatch, configures={"golf": _ended("golf", "failed")})
    status, run = _walk(None, ("delta", "echo", "golf"), host=_host(host_flag="lab"))
    assert status == EXITS["failed"]
    assert run.next_steps() == ["aw code delta --host lab", "aw code echo --host lab"], run.next_steps()
    said = [text for kind, _, text, _ in run.events if kind == "report"]
    assert "VS Code opens one VM at a time, so this deploy for 3 VMs opened none." in said, said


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
    assert links.windows == ["delta"] and links.follows == [signs_in]


def test_a_vm_s_record_keeps_its_sign_in_and_window_switched_off_unless_the_run_gives_them_itself(monkeypatch) -> None:
    # What an agent's run switched off stays off for the VM's later deploys (engine/configure.py's vm_settings):
    # delta's record keeps deploy_sign_in and deploy_code off, so no sign-in and no window for it, echo's none; a run's
    # own --set outranks the record.
    uuid = "0b0e8a54-3c1a-4f0e-9d2b-6a7c1e2f3a4b"
    kept = Record(kind="vm", uuid=uuid, stage="finished", switched_off=("deploy_sign_in", "deploy_code"))
    for given, signs_in, windows in (("fleet", False, []), (overrides.RUN, True, ["delta"])):
        links = Links(monkeypatch, records={"delta": kept})
        host = _host()
        host.values = {name: overrides.Value(name, one.value, "fleet") for name, one in host.values.items()}
        host.values |= {name: overrides.Value(name, True, given) for name in ("deploy_sign_in", "deploy_code")}
        status, _ = _walk(None, ("delta",), host=host)
        assert status == EXITS["done"] and (login.STAGE in links.ran) is signs_in and links.windows == windows
    Links(monkeypatch, records={"delta": kept})
    signed: list[list[str]] = []

    async def signed_in(ctx, host, route, ready, asked) -> dict:
        signed.append([each.name for each in ready])
        return {}

    monkeypatch.setattr(deploy, "_signed_in", signed_in)
    host = _host()
    host.values = {name: overrides.Value(name, one.value, "fleet") for name, one in host.values.items()}
    _walk(None, ("delta", "echo"), host=host)
    assert signed == [["echo"]], signed


@pytest.mark.parametrize("controller", [None, "c1"])
@pytest.mark.parametrize(
    ("provisions", "step"),
    [({}, "aw code delta --project demo"), ({"delta": "left stopped"}, "aw deploy delta --start")],
)
def test_a_project_for_a_vm_that_keeps_its_window_off_is_said_with_the_line_that_opens_it(
    monkeypatch, provisions, step, controller
) -> None:
    # Review L6-1's M1: --project on a VM whose record keeps deploy_code off opened no window and carried nothing, and
    # the run said nothing of it; now the report says why, and its next step is code's line with the project. Review
    # L6-2's L1: at a controller too, and a VM left stopped, which code refuses, is given the line that starts it.
    uuid = "0b0e8a54-3c1a-4f0e-9d2b-6a7c1e2f3a4b"
    kept = Record(kind="vm", uuid=uuid, stage="finished", switched_off=("deploy_code",))
    links = Links(monkeypatch, provisions=provisions, records={"delta": kept})
    host = _host(controller=controller)
    host.values = {name: overrides.Value(name, one.value, "fleet") for name, one in host.values.items()}
    run = Run()
    asked = deploy.Asked(None, ("delta",), create.Plan(), configure.Plan(), terminal=True, project="demo")
    status = asyncio.run(deploy.walk(run, host, asked))
    assert status == EXITS["done"] and links.windows == [], links.ran
    assert run.next_steps() == [step], run.next_steps()
    said = " ".join(text for kind, _, text, _ in run.events if kind == "report")
    assert "keeps deploy_code switched off" in said and "carried nothing for the project" in said, said
    assert "aw code delta --project demo opens it there" in said and ("delta is stopped" in said) == bool(provisions)


@pytest.mark.parametrize("agent", [False, True])
def test_a_deploy_s_sign_ins_are_told_whether_an_agent_s_run_asked_them(monkeypatch, agent) -> None:
    # Review L6-2's M1: the Claude sign-in runs Remote Control's step again, so it holds to an agent's rule too.
    links = Links(monkeypatch)
    asked = deploy.Asked(None, ("delta",), create.Plan(), configure.Plan(), terminal=False, attended=True, agent=agent)
    assert asyncio.run(deploy.walk(Run(), _host(), asked)) == EXITS["done"] and links.signing == [agent], links.ran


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


def test_the_finish_ends_a_vm_again_with_what_its_taken_back_end_said(monkeypatch) -> None:
    """Review 251's finding 4: a VM left stopped ends provision so; the window's stage takes that end back, and the
    finish ends it with what that end said, never an empty why."""
    Links(monkeypatch, provisions={"delta": "left stopped"})

    async def provisioned(ctx, host, names, plan, *, route=None, choices=None):
        ctx.emit("stage", "id-delta", create.STAGE, name="delta")
        ctx.emit("end", "id-delta", "left stopped", outcome="succeeded")
        return {"delta": "left stopped"}

    async def window(ctx, host, asked, *, in_deploy, route):
        ctx.emit("stage", "id-delta", code.STAGE)
        return True

    monkeypatch.setattr(create, "provisioned", provisioned)
    monkeypatch.setattr(code, "window", window)
    status, run = _walk(None, ("delta",))
    ends = [(machine, text, data) for kind, machine, text, data in run.events if kind == "end"]
    assert status == EXITS["done"] and ends[-1] == ("id-delta", "left stopped", {"outcome": "succeeded"}), ends


def test_the_finish_says_a_vm_s_last_end_where_two_links_ended_it_before_a_later_one_began_it(monkeypatch) -> None:
    """Review 259's finding 4: provision ends a VM, configure ends it again, the window takes that end back, and the
    finish says the last end, never the first."""
    Links(monkeypatch)

    async def provisioned(ctx, host, names, plan, *, route=None, choices=None):
        ctx.emit("stage", "id-delta", create.STAGE, name="delta")
        ctx.emit("end", "id-delta", create.PROVISIONED, outcome="succeeded")
        return {"delta": create.PROVISIONED}

    async def configured(ctx, host, names, plan, *, route=None):
        ctx.emit("stage", "id-delta", configure.STAGE)
        ctx.emit("end", "id-delta", "configured, finished", outcome="succeeded")
        return (_ended("delta"),)

    async def window(ctx, host, asked, *, in_deploy, route):
        ctx.emit("stage", "id-delta", code.STAGE)
        return True

    monkeypatch.setattr(create, "provisioned", provisioned)
    monkeypatch.setattr(configure, "configure", configured)
    monkeypatch.setattr(code, "window", window)
    status, run = _walk(None, ("delta",))
    ends = [(machine, text) for kind, machine, text, _ in run.events if kind == "end"]
    assert status == EXITS["done"] and ends[-1] == ("id-delta", "configured, finished"), ends


def test_a_vm_whose_configure_failed_after_tailscale_s_late_failure_keeps_its_own_end(monkeypatch) -> None:
    """Review 251's finding 8: Tailscale's late sentence is raised at the finish only for a VM whose configure went
    well; one that failed after it keeps the end that says why."""
    Links(monkeypatch, configures={"echo": _ended("echo", "failed", late="echo: Tailscale failed.")})
    status, run = _walk(None, ("delta", "echo"))
    assert status == EXITS["failed"]
    assert not [text for kind, machine, text, _ in run.events if machine == "id-echo" and kind in ("stage", "end")]


@pytest.mark.parametrize(
    ("asked", "provisions", "configures"),
    [
        ({}, "aw deploy delta --only provision", "aw deploy delta --only configure"),
        ({"names": ["delta", "echo"], "take_over": True}, "aw deploy delta", "aw deploy delta"),
        (
            {"names": ["delta"], "only": "provision", "cores": "8", "set": ["vm_cores=4"]},
            "aw deploy delta --only provision --cores 8",
            "aw deploy delta --only provision --cores 8",
        ),
        ({"names": ["delta"], "tags": "common"}, "aw deploy delta --tags common", "aw deploy delta --tags common"),
    ],
    ids=["unknown", "bare", "provision", "tags"],
)
def test_a_line_that_says_to_run_again_is_the_run_s_own(asked, provisions, configures) -> None:
    """Review 251's finding 6: NO_UUID's, CHANGED's, NO_RECAP's and CLOUD_INIT's line is the run's own, with no
    --take-over: a bare deploy's inside the chain, never one stage's, and an --only provision's with its options."""
    plan = create.Plan(asked=asked)
    making = create.Making(Run(), _host(), None, plan, None, "delta", "delta")  # type: ignore[arg-type]
    target = SimpleNamespace(name="delta", identity="id-delta", kind="vm")
    of, failures = configure.Plan(asked=asked), configure.Failures()
    configuring = configure.Configuring(Run(), _host(), None, of, target, failures)  # type: ignore[arg-type]
    for found, want in ((making.line(), provisions), (configuring.line(), configures)):
        assert printer.line(found.verb, found.values, refused=False, host_flag=found.host_flag) == want
    assert configuring.provisions is (provisions == "aw deploy delta")
    # Review 259's finding 8: the --set values the line leaves out are named after it.
    sentence = configuring.again(configure.NO_RECAP, {"name": "delta", "line": configuring.line()})
    assert sentence.endswith("give them again (vm_cores).") is ("set" in asked), sentence


# A key's fingerprint as --remove-key takes it.
FINGERPRINT = "SHA256:" + "A" * 43


def test_once_a_configure_took_its_key_off_its_line_to_run_again_names_no_remove_key(monkeypatch) -> None:
    """Review 259's finding 1: before step 4 the line keeps --remove-key; once that key is off, a line that names it
    again is refused at step 4, so the no-recap and cloud-init sentences name the line without it. Review 262's 4 and
    7: what _failed returns names the --set values the line leaves out, and a VM left stopped is given the run's own
    line as its next step, the key still to take off."""
    asked = {"names": ["delta"], "only": "configure", "remove_key": FINGERPRINT, "set": ["vm_cores=4"]}
    host = _host()
    host.environ, host.tokens, host.password = {}, {}, None
    record = SimpleNamespace(provisioned=True, stage="finished", switched_off=())
    target = SimpleNamespace(
        name="delta", identity="id-delta", record=record, runs_unread="", running=False, vmid=9001, kind="vm"
    )
    plan = configure.Plan(remove_key=FINGERPRINT, asked=asked)
    run = Run()
    run.redact = lambda *_: None  # type: ignore[attr-defined]
    configuring = configure.Configuring(run, host, None, plan, target, configure.Failures())  # type: ignore[arg-type]
    before = configuring.line()
    words = printer.argv(before.verb, before.values, refused=False, host_flag="")
    assert words[-4:] == ["--only", "configure", "--remove-key", FINGERPRINT], words
    asyncio.run(configuring._configure())
    [report] = [text for kind, _, text, _ in run.events if kind == "report"]
    assert "its key not taken off" in report and report.endswith("give them again (vm_cores)."), report
    assert run.next_steps() == [printer.line(before.verb, before.values, refused=False, host_flag="")]

    word = ".ssh/authorized_keys"

    async def remove(*_, **__):
        return configure.keylines.Removed((configure.keylines.File(word, "removed", count=1),), "sshd")

    monkeypatch.setattr(configure.keylines, "remove", remove)
    line = configure.keylines.KeyLine(word, 1, FINGERPRINT, False, None, None, False)
    listed = configure.keylines.Listed((configure.keylines.File(word, "read"),), (line,), "sshd", ())
    holds = configure.keylines.Holding(FINGERPRINT, listed)
    asyncio.run(configuring._remove_key(SimpleNamespace(account="dev"), holds))  # type: ignore[arg-type]
    counts = SimpleNamespace(unreachable=0, failed=0, recap=0)
    ended = SimpleNamespace(counts=counts, status=0, said="", quiet=False)
    said = configuring._failed(ended)  # type: ignore[arg-type]
    assert "run aw deploy delta --only configure again." in said and "--remove-key" not in said, said
    assert said.endswith("give them again (vm_cores)."), said


def test_a_write_refused_at_every_try_says_the_run_s_own_line_to_run_again() -> None:
    """X50's fault 4: the refusal was Proxmox's alone, with no line."""
    asked = {"names": ["delta"], "only": "provision", "set": ["vm_cores=4"]}
    target = SimpleNamespace(name="delta", identity="id-delta", record=None, kind="vm")
    open_route = SimpleNamespace(stopped="")
    making = create.Making(Run(), _host(), open_route, create.Plan(asked=asked), None, "delta", "delta")  # type: ignore[arg-type]
    making.target = target  # type: ignore[assignment]
    plan = configure.Plan(asked=asked)
    configuring = configure.Configuring(Run(), _host(), None, plan, target, configure.Failures())  # type: ignore[arg-type]

    async def refused(*_):
        raise DigestMismatch(9001, "PUT its configuration", 3)

    making._converge = configuring._configure = refused  # type: ignore[method-assign]
    for work, failed in ((making._made, create.Failed), (configuring._run, configure.Failed)):
        with pytest.raises(failed, match="changing the VM. aw deploy delta --only provision runs it again.*vm_cores"):
            asyncio.run(work())


def test_a_configure_beside_another_computer_s_line_writes_its_own_once_that_one_is_gone(monkeypatch) -> None:
    """X50's fault 6: once the first run ended, nothing said the second still changed the VM. A run that ends before
    then clears nothing; a look that fails is left to the next; a stopped run looks no more."""
    theirs = claims.Claim("0123456789abcdef", "twin", "0a1b2c3d4e5f6071", 1, "2026-12-04T10:00:00Z")
    monkeypatch.setattr(claims, "AGAIN", 0.01)
    monkeypatch.setattr(configure.layer1, "key_filed", lambda *_, **__: None)
    host = _host(machine_claims=claims.INFORM)
    host.environ, host.tokens, host.password, host.client = {}, {}, None, None
    record = SimpleNamespace(provisioned=True, stage="finished", keyed=True, switched_off=())
    target = SimpleNamespace(
        name="delta", identity="id-delta", record=record, runs_unread="", running=True, owned=1, kind="vm"
    )
    to_the_end = ["take", "take", "take", "give back"]
    for second, goes, stops, want in (
        (theirs, True, False, to_the_end),
        (theirs, False, False, ["take"]),
        (ProxmoxError("no answer"), True, False, to_the_end),
        (theirs, True, True, ["take"]),
    ):
        met, did, given = [theirs, second, None], [], []

        def take(*words, met=met, did=did, given=given):
            did.append("take")
            given.append(words[5:])
            found = met.pop(0)
            if isinstance(found, Exception):
                raise found
            return found

        monkeypatch.setattr(claims, "take", take)
        monkeypatch.setattr(claims, "give_back", lambda *_, did=did: did.append("give back"))
        run = Run()
        run.stopping = threading.Event()  # type: ignore[attr-defined]
        run.redact = lambda *_: None  # type: ignore[attr-defined]
        configuring = configure.Configuring(run, host, None, configure.Plan(), target, configure.Failures())  # type: ignore[arg-type]
        configuring.mine = dataclasses.replace(theirs, computer_id="f" * 16)

        async def change(_, configuring=configuring, goes=goes, stops=stops, run=run):
            if stops:
                run.cancelled.set()
            for _ in range(20 if stops else 500 * goes):
                if configuring.claimed:
                    break
                await asyncio.sleep(0.01)

        configuring._change = change  # type: ignore[method-assign]
        asyncio.run(configuring._configure())
        assert did == want, did
        assert all(one == (run.stopping,) for one in given[1:]), given  # type: ignore[attr-defined]


def test_inside_the_chain_a_cloud_init_failure_says_to_destroy_then_deploy_again() -> None:
    # No record: a VM with no converge recorded, whose failure is a first boot's (card G49).
    target = SimpleNamespace(name="delta", identity="id-delta", record=None, kind="vm")
    failures = configure.Failures()
    failures.found["id-delta"] = (configure.CLOUD_INIT_TASK, "")
    plan = configure.Plan(asked={"names": ["delta"]})
    configuring = configure.Configuring(Run(), _host(), None, plan, target, failures)  # type: ignore[arg-type]
    counts = SimpleNamespace(unreachable=0, failed=1, recap=1)
    ended = SimpleNamespace(counts=counts, status=2, said="", quiet=False)
    said = configuring._failed(ended)  # type: ignore[arg-type]
    # Review 259's finding 7: the setting in a sentence of its own, after the printer's line whole.
    repair = "Or repair it by hand, then run aw deploy delta. Give that run --set configure_wait_for_cloud_init=false,"
    assert f"aw destroy delta, then aw deploy delta. {repair}" in said, said


def test_the_names_are_read_before_the_template_and_a_refusal_exits_1_with_no_link_run(monkeypatch, capsys) -> None:
    links = Links(monkeypatch)

    def refused(host, names, **reading):
        # Review 251's finding 9: the refusals need no address, which provision asks each guest agent for again.
        assert reading == {"create": True, "change": True, "addresses": False}
        raise fleet.Refused("delta is no VM this fleet may change")

    monkeypatch.setattr(fleet, "requested", refused)
    status, _ = _walk(None, ("delta",))
    assert status == EXITS["refused"] and links.ran == []
    assert "error: delta is no VM this fleet may change" in capsys.readouterr().err


def test_a_template_link_that_failed_stops_the_chain(monkeypatch, capsys) -> None:
    links = Links(monkeypatch)

    async def failed(ctx, host, settings, *, terminal):
        links.ran.append(template.STAGE)
        raise template.Failed("the image could not be downloaded")

    monkeypatch.setattr(template, "ensure", failed)
    status, _ = _walk(None, ("delta",))
    assert status == EXITS["failed"] and links.ran == [template.STAGE]
    assert "error: the image could not be downloaded" in capsys.readouterr().err


def test_a_fleet_that_refuses_the_sign_ins_read_skips_them_and_the_deploy_goes_on(monkeypatch) -> None:
    links = Links(monkeypatch)
    reads: list[tuple] = []

    def requested(host, names, **reading):
        reads.append(names)
        if len(reads) > 1:
            raise fleet.Refused("delta is no longer this fleet's")
        return SimpleNamespace(targets=[])

    monkeypatch.setattr(fleet, "requested", requested)
    status, run = _walk(None, ("delta",))
    assert status == EXITS["done"] and login.STAGE not in links.ran and links.windows == ["delta"]
    said = [text for kind, _, text, _ in run.events if kind == "report"]
    skipped = "The sign-ins were skipped, since delta is no longer this fleet's; to sign in later: aw login delta"
    assert skipped in said and "aw login delta" in run.next_steps(), said


def test_a_stop_ends_the_chain_before_its_next_link(monkeypatch) -> None:
    links = Links(monkeypatch)
    run = Run()

    async def stopped(ctx, host, names, plan, *, route=None, choices=None):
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
        (OSError("no answer"), True, "the node did not answer"),
    ],
)
def test_a_clone_s_source_is_judged_again_under_the_shared_section(monkeypatch, found, drive, why) -> None:
    from claude_vm.pve import template as judging

    judged = judging.Compared("same", "aw-template", 9000, "pve", "aw")

    def compare(client, values, *, pool, host_flag):
        if isinstance(found, OSError):
            raise ProxmoxError("the node did not answer")
        return judging.Compared(found[0], "aw-template", found[1], found[2], pool)

    monkeypatch.setattr(template, "compare", compare)
    monkeypatch.setattr(create, "_has_cloud_init", lambda host, source: drive)
    host = SimpleNamespace(name="pve", values={}, client=None, pool="aw", host_flag="")
    if isinstance(found, OSError):
        with pytest.raises(fleet.Refused) as refused:
            create.judged_again(host, judged)
        assert refused.value.sentence == f"{create.UNREAD_AGAIN.format(host='pve', why='')}{why}"
        return
    said = create.judged_again(host, judged)
    assert said is None if why is None else why in said


def test_a_source_judged_changed_fails_the_vm_with_nothing_cloned(monkeypatch) -> None:
    from claude_vm.runs import locks

    @contextlib.asynccontextmanager
    async def section(*_: object, **__: object) -> AsyncIterator[None]:
        yield

    def sent(*_: object, **__: object) -> None:
        raise AssertionError("a VMID was asked for, or a clone sent, from a source judged changed")

    monkeypatch.setattr(locks, "section", section)
    monkeypatch.setattr(create, "judged_again", lambda host, source: "it has no cloud-init drive")
    client = SimpleNamespace(next_id=sent, clone=sent)
    values = {"proxmox_storage": SimpleNamespace(value="")}
    host = SimpleNamespace(client=client, name="pve", pool="aw", host_flag="", values=values)
    run = Run()
    source = SimpleNamespace(template_id=9000, node="pve")
    mine = block.Claim("3f9a0c1e7b2d4a58")
    making = create.Making(
        run,  # type: ignore[arg-type]
        host,
        None,
        create.Plan(asked={"names": ["delta"]}),
        source,
        "delta",
        "delta",
        mine=mine,
    )
    with pytest.raises(create.Failed) as failed:
        asyncio.run(making._clone())
    assert failed.value.sentence == (
        "delta: the base template is not the one this run judged before it waited to clone from it (it has no"
        " cloud-init drive), so nothing was cloned: run aw deploy delta again."
    )


def test_a_template_no_vm_may_be_cloned_from_is_refused_with_the_line_that_builds_it(monkeypatch) -> None:
    from claude_vm.pve import template as judging

    def requested(host, names, **reading):
        return SimpleNamespace(lost=(), said=(), new=list(names), targets=[])

    def compare(client, values, *, pool, host_flag):
        return judging.Compared("different", "aw-template", 9000, "pve", pool, differences=("cores 2, not 4",))

    monkeypatch.setattr(fleet, "requested", requested)
    monkeypatch.setattr(template, "compare", compare)
    host = _host(vm_ssh_public_keys=["ssh-ed25519 AAAA"])
    host.pool, host.client, host.password, route = "aw", None, None, SimpleNamespace()
    with pytest.raises(fleet.Refused) as refused:
        asyncio.run(create.provisioned(Run(), host, ["delta"], create.Plan(), route=route))  # type: ignore[arg-type]
    assert refused.value.sentence == (
        'The base template "aw-template" (9000) differs from its settings: cores 2, not 4. No VM is cloned from it:'
        " aw deploy --only template builds it where it is this engine's to build, or says why not."
    )


@pytest.mark.parametrize(
    ("error", "why", "outside"),
    [
        (ProxmoxError("the node did not answer"), "pve could not be read: the node did not answer", code.Failed),
        (FileNotFoundError("no such file: .ssh/config"), "delta: no such file: .ssh/config", FileNotFoundError),
    ],
    ids=["read", "OSError"],
)
def test_inside_deploy_a_read_or_a_write_that_failed_in_the_window_skips_it_and_fails_nothing(
    monkeypatch, error, why, outside
) -> None:
    class Opening:
        machine, editor_name, step_open = "id-delta", "VS Code", ""

        def __init__(self, *_: object) -> None:
            self.why = ""

        async def run(self) -> None:
            raise error

        def again(self) -> Line:
            return Line("code", {"name": "delta"}, host_flag="")

        def failed(self, why: str) -> None:
            self.why = why

    monkeypatch.setattr(code, "Opening", Opening)
    monkeypatch.setattr(code, "before", lambda asked, values: "vscode")
    run = Run()
    opened = asyncio.run(code.window(run, _host(), code.Asked(name="delta"), in_deploy=True))  # type: ignore[arg-type]
    said = [text for kind, _, text, _ in run.events if kind == "report"]
    assert opened is False and said == [f"{why} VS Code was not opened; to open it later: aw code delta"]
    assert ("stage", "id-delta", code.STAGE, {"outcome": "skipped"}) in run.events
    assert not [kind for kind, *_ in run.events if kind == "end"]
    with pytest.raises(outside):
        asyncio.run(code.window(Run(), _host(), code.Asked(name="delta")))  # type: ignore[arg-type]


def test_a_stopped_vm_is_said_stopped_before_any_line_on_it_is_stood_back_from(monkeypatch) -> None:
    """Probe PB's case: a stopped VM another computer's line is on, under refuse, takes the stopped skip with the
    deploy that starts it, never `aw code <name> --take-over`, which cannot open it (review 251, finding 2)."""

    async def stood_back(target: object) -> None:
        raise code.Failed("delta: a run from another computer is recorded on it, so this run stands back.")

    stopped = SimpleNamespace(
        kind="vm", identity="id-delta", name="delta", running=False, address="", record=None, runs_unread=None
    )
    found = SimpleNamespace(said=(), targets=[stopped])
    monkeypatch.setattr(fleet, "requested", lambda host, names, **reading: found)
    monkeypatch.setattr(fleet, "refusal", lambda target: "")
    asked, host = code.Asked(name="delta"), _host()
    opening = SimpleNamespace(asked=asked, host=host, settings={}, ctx=Run(), _stand_back=stood_back)
    opening.step = lambda *_: None
    opening._kept = lambda target: None
    opening.start = lambda: code.Opening.start(opening)  # type: ignore[arg-type]
    opening.again = lambda: code.Opening.again(opening)  # type: ignore[arg-type]
    with pytest.raises(code.Failed) as failed:
        asyncio.run(code.Opening.find(opening))  # type: ignore[arg-type]
    stopped_said = "delta is stopped, so there is nothing to connect to: aw deploy delta --start starts it"
    assert failed.value.matter == code.STOPPED_MATTER and failed.value.sentence.startswith(stopped_said)


def test_a_bare_deploy_s_take_over_line_at_provision_is_a_bare_deploy() -> None:
    """create's half of review 249's high: the line a provision link's refusal offers inside the chain is the run's
    own, a bare deploy with --take-over, never --only provision (review 251, finding 1)."""
    asked = {"names": ["delta"], "start": True, "set": ["machine_claims=refuse"]}
    plan = create.Plan(start=True, asked=asked)
    making = create.Making(Run(), _host(), None, plan, None, "delta", "delta")  # type: ignore[arg-type]
    over = making.takes_over()
    shown = printer.line(over.verb, over.values, refused=False, host_flag=over.host_flag)
    assert shown == "aw deploy delta --start --take-over"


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


def test_a_deploy_given_a_project_says_it_and_hands_its_window_the_project_and_the_folder_it_carries_from(
    monkeypatch,
) -> None:
    secrets = {"anthropic_api_key": "k", "github_token": "t", "tailscale_auth_key": KEY}
    said = deploy.opening(["alpha"], SETTINGS, secrets, True, "demo")
    assert said.endswith(", which takes several minutes, and opening demo on alpha in VS Code."), said
    Links(monkeypatch)
    windows: list[code.Asked] = []

    async def window(ctx, host, asked, *, in_deploy, route):
        windows.append(asked)
        return True

    monkeypatch.setattr(code, "window", window)
    asked = deploy.Asked(
        None, ("delta",), create.Plan(), configure.Plan(), terminal=True, project="demo", source=SOURCE
    )
    assert asyncio.run(deploy.walk(Run(), _host(), asked)) == EXITS["done"]
    assert [(each.name, each.project, each.source) for each in windows] == [("delta", "demo", SOURCE)]


def test_a_project_where_deploy_code_is_off_is_refused_before_the_run_and_kept_where_it_is_on(
    monkeypatch, capsys, tmp_path
) -> None:
    kept: list[deploy.Asked] = []

    class Kept(deploy.Asked):
        def __init__(self, *given: object, **named: object) -> None:
            super().__init__(*given, **named)  # type: ignore[arg-type]
            kept.append(self)
            raise LookupError("kept")

    many = {"lab": False}
    # A home of the test's own whose machines.yml is not there (fleet.listed: no machine is listed), and the one host.
    home = paths.Home(tmp_path, tmp_path / "state", tmp_path / "key", "variable")
    monkeypatch.setattr(paths, "home", lambda root, environ: home)
    layout = SimpleNamespace(many=lambda: many["lab"], folders=lambda: ["lab"])
    monkeypatch.setattr(hosts, "Layout", lambda home, environ: layout)
    reached = SimpleNamespace(host=SimpleNamespace(name="lab"), notes=())
    monkeypatch.setattr(hosts, "reach", lambda layout, request: reached)
    monkeypatch.setattr(deploy.overrides, "run_values", lambda words, **given: {})
    on = {"deploy_code": SimpleNamespace(value=False)}
    monkeypatch.setattr(deploy.overrides, "resolve", lambda *given, **more: on)
    monkeypatch.setattr(deploy, "Asked", Kept)
    run = SimpleNamespace(set=(), source=SOURCE)
    assert deploy.deploy(run, names=["alpha"], project="demo") == EXITS["refused"]
    many["lab"] = True
    assert deploy.deploy(run, names=["alpha"], project="demo") == EXITS["refused"]
    assert capsys.readouterr().err.splitlines() == [
        "error: --project is the folder the editor's window opens at the end of the deploy, and deploy_code is false,"
        f" so this deploy opens none. Leave --project out, or open the folder afterwards with {line}."
        for line in ("aw code alpha --project demo", "aw code alpha --project demo --host lab")
    ]
    on["deploy_code"] = SimpleNamespace(value=True)
    with pytest.raises(LookupError, match="kept"):
        deploy.deploy(run, names=["alpha"], project="demo")
    assert [(each.chosen, each.project, each.source) for each in kept] == [(("alpha",), "demo", SOURCE)]


def test_a_list_to_clone_with_no_github_user_is_refused_before_the_run_and_kept_where_one_is_named(
    monkeypatch, capsys, tmp_path
) -> None:
    kept: list[deploy.Asked] = []

    class Kept(deploy.Asked):
        def __init__(self, *given: object, **named: object) -> None:
            super().__init__(*given, **named)  # type: ignore[arg-type]
            kept.append(self)
            raise LookupError("kept")

    # A home of the test's own whose machines.yml is not there (fleet.listed: no machine is listed), and the one host.
    home = paths.Home(tmp_path, tmp_path / "state", tmp_path / "key", "variable")
    monkeypatch.setattr(paths, "home", lambda root, environ: home)
    layout = SimpleNamespace(many=lambda: False, folders=lambda: ["lab"])
    monkeypatch.setattr(hosts, "Layout", lambda home, environ: layout)
    reached = SimpleNamespace(host=SimpleNamespace(name="lab"), notes=())
    monkeypatch.setattr(hosts, "reach", lambda layout, request: reached)
    monkeypatch.setattr(deploy.overrides, "run_values", lambda words, **given: {})
    held = {"github_username": "", "github_projects": []}
    monkeypatch.setattr(
        deploy.overrides, "resolve", lambda *given, **more: {k: SimpleNamespace(value=v) for k, v in held.items()}
    )
    monkeypatch.setattr(deploy, "Asked", Kept)
    run = SimpleNamespace(set=(), source=SOURCE)
    assert deploy.deploy(run, names=["alpha"], repos="pub-one") == EXITS["refused"]
    held["github_projects"] = ["pub-one"]
    assert deploy.deploy(run, names=["alpha"]) == EXITS["refused"]
    assert deploy.deploy(run, names=["alpha"], only="configure") == EXITS["refused"]
    assert capsys.readouterr().err.splitlines() == [
        f"error: {listed} names repositories to clone, but github_username names no GitHub account to compare them"
        " with, so none is cloned: set github_username to the account that owns them."
        for listed in ("--repos", "github_projects", "github_projects")
    ]
    for given in ({"tags": "claude_code"}, {"only": "provision"}):
        with pytest.raises(LookupError, match="kept"):
            deploy.deploy(run, names=["alpha"], **given)
    held["github_username"] = "octocat"
    with pytest.raises(LookupError, match="kept"):
        deploy.deploy(run, names=["alpha"], repos="pub-one")
    assert len(kept) == 3


def _calls(node: ast.AST, owner: str, attr: str) -> list[ast.Call]:
    """The calls in node of owner.attr, or of asyncio.to_thread with owner.attr, its arguments then the function's."""
    found = []
    for call in ast.walk(node):
        if not isinstance(call, ast.Call):
            continue
        func, args = call.func, call.args
        if isinstance(func, ast.Attribute) and func.attr == "to_thread" and args:
            func, args = args[0], args[1:]
        if isinstance(func, ast.Attribute) and func.attr == attr and ast.unparse(func.value) == owner:
            found.append(ast.Call(func, list(args), call.keywords))
    return found


@pytest.mark.parametrize("many", [False, True], ids=["one host", "two hosts"])
def test_a_run_resolves_its_host_once_hands_it_on_and_says_it_beside_the_title_only_with_two_hosts(
    tmp_path, monkeypatch, many: bool
) -> None:
    # 2.x's test_hosts.py held both of a recipe (K14 removed it); here, aw's. A second resolution inside a run could
    # land on another host once the current one changed, and the header names the host beside the title only where the
    # fleet has more than one (runs/view.py).
    from claude_vm import runs
    from claude_vm.runs import detached, live, locks, model, textlog
    from claude_vm.runs.view import View

    reached = SimpleNamespace(host=SimpleNamespace(name="lab"), notes=())
    asked, opened, views = [], [], []
    # A home of the test's own whose machines.yml is not there (fleet.listed: no machine is listed), and its hosts.
    home = paths.Home(tmp_path, tmp_path, tmp_path / "key", "variable")
    monkeypatch.setattr(paths, "home", lambda root, environ: home)
    layout = SimpleNamespace(many=lambda: many, folders=lambda: ["lab", "other"] if many else ["lab"])
    monkeypatch.setattr(hosts, "Layout", lambda home, environ: layout)
    monkeypatch.setattr(hosts, "reach", lambda layout, request: asked.append(request) or reached)
    monkeypatch.setattr(deploy.overrides, "run_values", lambda words, **given: {})
    settings = {"vm_default_name": SimpleNamespace(value="alpha")}
    monkeypatch.setattr(deploy.overrides, "resolve", lambda *given, **more: settings)
    settings[golden.SETTING] = settings["run_lock"] = settings["run_detached_limit"] = SimpleNamespace(value=False)
    monkeypatch.setattr(locks, "policy_of", lambda value: None)
    monkeypatch.setattr(detached, "limit_of", lambda value: None)
    monkeypatch.setattr(textlog, "logs", lambda *given, **more: None)
    monkeypatch.setattr(fleet, "key_ready", lambda *given: None)
    monkeypatch.setattr(runs, "Draft", lambda *given, **more: None)
    monkeypatch.setattr(runs, "run", lambda draft, body: asyncio.run(body(SimpleNamespace(job=None, cancelled=None))))

    class Seen:
        def __init__(self, job: object, declared: object, **given: object) -> None:
            views.append((declared, given))
            self.aside = None

    def opening(home: object, given: object, *rest: object, **more: object) -> None:
        opened.append(given)
        raise fleet.Refused("opened")

    monkeypatch.setattr(live, "Live", Seen)
    monkeypatch.setattr(fleet, "open_for_run", opening)
    assert deploy.deploy(SimpleNamespace(set=()), names=["alpha"]) == EXITS["refused"]
    assert len(asked) == 1 and opened == [reached], (asked, opened)
    ((declared, given),) = views
    header = View(model.Run(declared, 0.0, ("alpha",)), started_at=0.0, title=given["title"], host=given["host"])
    first = header.frame(0.0, 120, 20, "|", color=False)[0]
    said = rf"agent-warehouse  {re.escape(given['title'])}{' · lab' if many else ''} · started \d\d:\d\d"
    assert re.match(said, first), first
    # Every verb that runs on one host does as deploy does: one resolution, handed to the host it opens, and the host
    # said beside the title only with more than one.
    for module in (deploy, login, code, destroy):
        tree = ast.parse(Path(module.__file__).read_text())  # type: ignore[arg-type]
        (handler,) = [each for each in tree.body if _calls(each, "hosts", "reach")]
        assert len(_calls(handler, "hosts", "reach")) == 1, module.__name__
        assert [ast.unparse(each.args[1]) for each in _calls(handler, "fleet", "open_for_run")] == ["reached"]
        (view,) = _calls(handler, "live", "Live")
        assert [ast.unparse(each.value) for each in view.keywords if each.arg == "host"] == [
            "host_name if many else ''"
        ], module.__name__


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


def _delta(made: Made) -> Machine:
    """delta's stand-in machine, which the next clone makes, with Claude Code signed out and a projects folder."""
    machine = made.stand_in("m0", FIRST)
    _native(machine)
    (machine.home / "projects").mkdir()
    return machine


def _deployed(
    made: Made, tmp_path: Path, task: dict, machine: Machine | None = None, words: tuple[str, ...] = ("deploy", "delta")
) -> tuple[int, str, Editors, dict]:
    """aw deploy delta (words) at a terminal, delta a stand-in machine (_delta, made here where none is given), its
    system play the one task given: the status, what it showed, the editors' stand-ins and how many prompts Enter
    skipped."""
    machine = machine or _delta(made)
    editors = Editors(tmp_path / "e", extension=True)
    skipped = {"count": 0, "at": 0}

    def act(chunk: bytes, output: bytes, master: int, process) -> None:
        if b"Code:" in output[skipped["at"] :]:
            skipped["count"], skipped["at"] = skipped["count"] + 1, len(output)
            os.write(master, b"\r")

    rc, output = aw_at_a_terminal(
        *words,
        *OFF,
        home=made.home,
        first_on_path=(made.root / SSH_FOLDER, editors.folder),
        layer1=Layer1(_play(tmp_path, task), {machine.identity: layer1_host(machine)}),
        act=act,
        size=SIZE,
        timeout=240,
    )
    return rc, CSI.sub("", output.decode(errors="replace")).replace("\r", ""), editors, skipped


def test_a_deploy_that_stood_back_offers_its_own_line_which_walks_every_link_to_the_editor(made, tmp_path) -> None:
    """Under machine_claims: refuse, a bare deploy stands back from another computer's line on delta (exit 2, nothing
    asked, no window) and offers its own line, a bare deploy with --take-over. Run as printed at a terminal, it takes
    the line over and, as a bare `aw deploy alpha` does, ends at the window with every sign-in skipped by Enter: exit 0,
    the sign-in's line left in NEXT STEPS, its five stages drawn in their order (review 249, finding 1)."""
    machine = _delta(made)
    _ok(made.deploy("delta"))
    theirs = _theirs(made, tmp_path)
    editors = Editors(tmp_path / "refused", extension=True)
    ran = run_aw(
        "deploy", "delta", *OFF, "--set", "machine_claims=refuse", home=made.home,
        first_on_path=(made.root / SSH_FOLDER, editors.folder), timeout=180,
    )  # fmt: skip
    said = _said(ran)
    assert ran.returncode == EXITS["failed"] and editors.started() == [], said
    assert f"delta: {theirs.said()} is recorded on it, and machine_claims is refuse, so this run stands back" in said
    words = _printed(said, "deploy")
    given = {word.partition("=")[0] for word in OFF[1::2]}
    assert words == ["deploy", "delta", "--take-over"], words
    assert set(_named(said)) == given, said
    touch = {"name": "Converge common", "ansible.builtin.file": {"path": "/dev/null", "state": "file"}}
    rc, shown, editors, skipped = _deployed(made, tmp_path, touch, machine, tuple(words))
    joined = " ".join(shown.split())
    assert rc == EXITS["done"] and skipped["count"] == 1, shown
    assert f"{theirs.said()} was recorded on it, and --take-over put this run's line in its place" in joined, joined
    assert made.record(FIRST).job == ""
    assert [started[0] for started in editors.started()][-1:] == ["code"], editors.started()
    assert "then signing in to Claude and GitHub, and opening delta in VS Code." in joined, joined
    next_steps = shown[shown.index("NEXT STEPS") :]
    assert re.search(r"aw login delta\b", next_steps), next_steps
    summary = shown[shown.rindex("STAGES") :]
    places = [summary.find(label) for label in ("template", "provision", "configure", "sign in", "editor")]
    assert -1 not in places and places == sorted(places), summary
    assert made.record(FIRST).stage == "finished"


def test_a_create_clones_the_golden_of_its_key_and_sets_the_vm_up_in_full(made) -> None:
    words = (f"{golden.SETTING}=true",)
    home = paths.home(REPO)
    reached = hosts.reach(hosts.Layout(home), Request())
    with fleet.open_for_run(home, reached, words, dict(os.environ), aside=contextlib.nullcontext) as host:
        values = {name: found.value for name, found in host.values.items()}
        source = template.compare(host.client, values, pool=host.pool, host_flag=host.host_flag)
        choice = golden.select(host, "delta", "32G", source, key_digest=golden.digest(host))
    assert choice.wanted and choice.golden is None, choice
    _pve(made.base, "POST", "nodes/pve/qemu/9000/clone", newid=9300, name=f"agent-warehouse-golden-{choice.key[:12]}")
    uuid = made.config(9300)["smbios1"].removeprefix("uuid=")
    image = {"kind": "golden", "uuid": uuid, "key": choice.key, "built": golden.now(), "build": "1", "disk": "12G"}
    notes = block.render("", {**image, "job": "2026112811590002"})
    _pve(made.base, "PUT", "nodes/pve/qemu/9300/config", description=notes)
    _pve(made.base, "PUT", "pools", poolid=ENGINE_POOL, vms="9300")
    _pve(made.base, "POST", "nodes/pve/qemu/9300/template")
    made.stand_in("m0", FIRST)
    _ok(made.deploy("delta", "--set", *words))
    cloned = [each["path"].split("/")[-2] for each in made.writes() if each["path"].endswith("/clone")]
    assert cloned == ["9300"], cloned
    assert made.record(FIRST).kind == "vm" and made.record(FIRST).provisioned and made.config(FIRST)["ciuser"]


def test_a_window_closed_while_the_last_link_tends_the_golden_images_leaves_the_deploy_done(made, tmp_path) -> None:
    """Review 271, 1, as ruled: every VM is done by then and the editor is open, so the record says so; the process
    still dies of the hangup. It comes while the stop of a build VM a run cut short left is unanswered."""
    _pve(made.base, "POST", "nodes/pve/qemu/9000/clone", newid=9300, name="agent-warehouse-build-000000000000")
    uuid = made.config(9300)["smbios1"].removeprefix("uuid=")
    left = {"kind": "build", "uuid": uuid, "key": "0" * 64, "built": "2026-11-01T00:00:00Z", "job": "2026110100000001"}
    notes = block.render("", left)
    _pve(made.base, "PUT", "nodes/pve/qemu/9300/config", description=notes, tags="agent-warehouse-build")
    _pve(made.base, "PUT", "pools", poolid=ENGINE_POOL, vms="9300")
    _pve(made.base, "POST", "nodes/pve/qemu/9300/status/start")
    _pve(made.base, "PUT", "fake/hold", suffix="qemu/9300/status/stop", methods="POST")
    machine, state, closed = _delta(made), made.directory / "pve", []

    def act(chunk: bytes, output: bytes, master: int, process) -> None:
        if not closed and (state / "held").exists():
            closed.append(process.pid)
            process.send_signal(signal.SIGHUP)

    touch = {"name": "Converge common", "ansible.builtin.file": {"path": "/dev/null", "state": "file"}}
    try:
        rc, output = aw_at_a_terminal(
            "deploy", "delta", *OFF, "--set", "deploy_sign_in=false", "--set", "deploy_code=false",
            home=made.home,
            first_on_path=(made.root / SSH_FOLDER,),
            layer1=Layer1(_play(tmp_path, touch), {machine.identity: layer1_host(machine)}),
            act=act,
            size=SIZE,
            timeout=240,
        )  # fmt: skip
    finally:
        (state / "release").touch()
    assert closed and rc == -signal.SIGHUP, output.decode(errors="replace")
    records = [each.read() for each in jobs.listed(paths.jobs_dir(paths.home(REPO)))]
    [record] = [each for each in records if each["verb"] == "deploy"]
    assert (record["outcome"], record["exit"]) == ("succeeded", EXITS["done"]), record


def test_a_configure_that_fails_after_its_clone_exits_2_with_nothing_asked_and_no_window(made, tmp_path) -> None:
    fails = {"name": "Fail common", "ansible.builtin.fail": {"msg": "g10-configure-failed"}}
    rc, shown, editors, skipped = _deployed(made, tmp_path, fails)
    assert rc == EXITS["failed"] and skipped["count"] == 0 and editors.started() == [], shown
    assert "g10-configure-failed" in " ".join(shown.split()), shown
    assert _ends() == [("failed", "configure")], _ends()


def test_a_deploy_killed_in_each_stage_past_the_clone_and_run_again_ends_as_a_clean_one_does(made, tmp_path) -> None:
    """The audit of 2026-12-24: one VM's whole deploy killed (SIGKILL) in its system play, then between the SSH alias's
    file and the Include that reads it, then at the Claude sign-in's prompt, and the same command typed again after
    each. The last walks to its end: the one clone ever sent, its record finished with no run's line on it, one alias
    and one Include, Claude signed in, nothing of any run still on the VM; and once more changes nothing and asks
    nothing. The stages before have their own: a build cut short (test_aw_engine_template.py), the clone, the steps
    between it and the play (test_aw_create.py). All while Proxmox's listing still gives the new VM stopped and with no
    name, as it does for a while after a create: each stage, the sign-in among them, reads the VM itself."""
    machine, ssh, gate = _delta(made), made.home / ".ssh", tmp_path / "gate"
    gate.mkdir()
    _pve(made.base, "PUT", "fake/listing-lag", listings=10**6)
    _pve(made.base, "PUT", "fake/unnamed", vmid=FIRST)
    # A line of the person's own, so that ssh is asked, slowly here, whether their config reads the alias's file yet.
    (ssh / "config").write_text("Host other\n")
    slow = made.root / SSH_FOLDER / "slow-G"
    alias, login = ssh / "agent-warehouse.conf", machine.home / ".claude" / ".credentials.json"
    held = f"cd '{gate}' && [ ! -e reached ] || exit 0; touch reached; while [ ! -e go ]; do sleep 0.1; done"
    task = {"name": "Converge common", "ansible.builtin.shell": held, "changed_when": False}
    soon = {"claude_vm.guest.signin.claude": {"FULL_SECONDS": 0.2}}
    layer1 = Layer1(_play(tmp_path, task), {machine.identity: layer1_host(machine)}, patched=soon)

    def deployed(cut=lambda shown: False, code: bytes = b"") -> tuple[int, str]:
        typed = []

        def act(chunk: bytes, output: bytes, master: int, process) -> None:
            if cut(output):
                process.kill()
            elif code and not typed and b"Code:" in output:
                typed.append(os.write(master, code))

        rc, output = aw_at_a_terminal(
            "deploy", "delta", *OFF, "--set", "deploy_code=false", home=made.home,
            first_on_path=(made.root / SSH_FOLDER,), layer1=layer1, act=act, size=SIZE, timeout=240, poll=0.05,
        )  # fmt: skip
        return rc, CSI.sub("", output.decode(errors="replace"))

    def standing() -> tuple[object, ...]:
        return made.config(FIRST), made.status(FIRST), (ssh / "config").read_text(), alias.read_text()

    cuts = {
        "configure": lambda shown: (gate / "reached").exists(),
        "ssh-config": lambda shown: alias.exists(),
        "sign in": lambda shown: b"Code:" in shown,
    }
    for stage, cut in cuts.items():
        if stage == "ssh-config":
            slow.write_text("1")
        rc, shown = deployed(cut)
        assert rc == -signal.SIGKILL and not login.exists(), f"{stage}: {shown}"
        assert stage != "ssh-config" or "Include" not in (ssh / "config").read_text(), shown
        slow.unlink(missing_ok=True)
        (gate / "go").touch()
    rc, shown = deployed(code=b"l16-code#state\n")
    assert rc == EXITS["done"] and login.exists(), shown
    record = made.record(FIRST)
    assert (record.uuid, record.stage, record.job) == (machine.uuid, "finished", ""), record
    assert made.members() == {TEMPLATE, FIRST} and len(_clones(made)) == 1, made.listed()
    assert made.listed()[FIRST]["status"] == "stopped" and "name" not in made.listed()[FIRST], made.listed()
    assert (ssh / "config").read_text().count("Include ") == 1 and alias.read_text().count("Host delta\n") == 1
    assert left(machine) == [], left(machine)
    before = standing()
    rc, shown = deployed()
    assert rc == EXITS["done"] and "Code:" not in shown and standing() == before, shown


def test_a_template_to_build_with_no_way_to_build_it_and_no_terminal_refuses_before_anything_is_made(made) -> None:
    sent = len(made.sent())
    ran = run_aw(
        "deploy", "delta", "--set", "proxmox_template_vmid=9400", home=made.home,
        first_on_path=(refusing_ssh(made.home),), timeout=180,
    )  # fmt: skip
    _ok(ran, EXITS["refused"])
    assert "aw deploy --only template" in " ".join(ran.stderr.split()), ran.stderr
    assert made.writes(sent) == [] and re.search(r"not run\s+provision · configure · sign in · editor", ran.stdout)
