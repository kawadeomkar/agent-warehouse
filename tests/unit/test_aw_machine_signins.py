"""A listed machine signed in as a VM is, less the fleet's Tailscale key, each login the product made marked (card J10;
lib/claude_vm/engine/login.py's `deciding`, guest/layer2/tailscale.py, guest/layer2/claude_settings.py and
engine/signin_claude.py's `mark`; docs/architecture/engine/4-engine.md §16.4 and §16.10). Against F30's stand-in
machines; the whole login in this process against the fake Proxmox, the sign-ins' stand-ins the harness's claude, gh and
tailscale.
"""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import json
import os
import stat
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from types import MappingProxyType, SimpleNamespace

import harness
import pytest
import test_aw_signin_github
from aw_machine import CONTROL, SSH_FOLDER, Machine, filed, machine, ssh_stand_in
from harness import REPO
from pki import proxmox_pki
from test_aw_adopt import OWNER, _fleet_id, _listed, _marker, _three
from test_aw_claude_settings import _ctx as settings_ctx
from test_aw_claude_settings import _settings as claude_rows
from test_aw_create import Made, _making, _open
from test_aw_deploy import Links, Run, _ended, _host
from test_aw_login import _native
from test_aw_login_github import QUICK
from test_aw_machine_targets import EVERY
from test_aw_report import _tailscale as tailscale_facts
from test_aw_run_lock import stood_lock
from test_aw_signin_claude import LINUX, _writer
from test_aw_signin_github import _ctx as gh_ctx
from test_aw_signin_github import _Run as GhRun
from test_aw_signin_github_count import _fleet as gh_fleet
from test_aw_signin_tailscale import LATE, _calls, _joined
from test_aw_tailscale import KEYS, ON_STDIN, _ctx, _leaks, _said, _settings, _ts_calls

from claude_vm.cli import status_inputs
from claude_vm.engine import (
    adoption,
    configure,
    create,
    deploy,
    fleet,
    login,
    routes,
    signin_claude,
    signin_github,
    signin_tailscale,
)
from claude_vm.fleet import hosts, overrides, paths
from claude_vm.guest import marker, states
from claude_vm.guest.layer2 import claude_settings, step, tailscale
from claude_vm.guest.layer2.claude_settings import ClaudeSettings
from claude_vm.guest.layer2.tailscale import VpnJoin
from claude_vm.guest.signin import claude, forward
from claude_vm.hosts.model import Request
from claude_vm.runs import ask
from claude_vm.runs import job as jobs
from claude_vm.schema.words import EXITS
from claude_vm.secret import Secret
from claude_vm.ssh import runner
from claude_vm.status import found, lines

reach = test_aw_signin_github.reach
CANARY = "tskey-auth-j10-canary"
OWNERS_KEY = "sk-ant-api03-owners-own-0000"
OLD_KEY = "sk-ant-api03-written-before-0000"
VAULT_KEY = "sk-ant-api03-the-vaults-0000"
BROWSER = f"""#!{sys.executable} -I
import http.client, os, sys, time, urllib.parse
from pathlib import Path

url = sys.argv[-1]
with open(Path(sys.argv[0]).parent / "desktop.log", "a") as log:
    log.write(url.split("?")[0] + "\\n")
query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
if "redirect_uri" in query and os.fork() == 0:
    back = urllib.parse.urlsplit(query["redirect_uri"][0])
    for _ in range(100):
        try:
            held = http.client.HTTPConnection("127.0.0.1", back.port, timeout=5)
            held.request("GET", f"{{back.path}}?code=browser-code&state={{query['state'][0]}}")
            held.getresponse()
            break
        except OSError:
            time.sleep(0.2)
    os._exit(0)
"""


@pytest.fixture
def job(home: Path) -> Iterator[jobs.Job]:
    made = jobs.create(paths.jobs_dir(paths.home(REPO)), "login", "login pi", None, ["pi"], {"kind": "terminal"}, True)
    yield made
    jobs.drop(made)


def _heard(job: jobs.Job) -> list[jobs.Event]:
    heard: list[jobs.Event] = []
    job.listen(heard.append)
    return heard


def _reveals(monkeypatch) -> list[str]:
    """Every value a Secret gave up from now on, in this process."""
    given: list[str] = []
    real = Secret.reveal

    def reveal(self) -> str:
        value = real(self)
        given.append(value)
        return value

    monkeypatch.setattr(Secret, "reveal", reveal)
    return given


def _stand_in(tmp_path: Path, engine_guard, monkeypatch) -> Machine:
    root = tmp_path / "machines"
    pi = machine(root, "pi")
    filed(pi)
    (pi.home / ".tailscale-fake").mkdir(exist_ok=True)
    (pi.root_home / ".tailscale-fake").symlink_to(pi.home / ".tailscale-fake")
    monkeypatch.setattr(tailscale, "FOREIGN", (str(tmp_path / "foreign" / "tailscaled"),))
    engine_guard.first_on_path(ssh_stand_in(root, [pi]))
    return pi


def test_the_fleet_s_key_is_never_sent_to_a_listed_machine_and_the_method_key_fails_naming_the_web_login(
    job, tmp_path, engine_guard, monkeypatch
) -> None:
    pi = _stand_in(tmp_path, engine_guard, monkeypatch)
    (pi.home / "markers").mkdir(exist_ok=True)
    heard = _heard(job)
    revealed = _reveals(monkeypatch)
    for method in ("key", "auto"):
        settings = _settings(pi, KEYS["good"], tailscale_key_allowed=False, tailscale_auth_method=method)
        ran = asyncio.run(step.run_steps(_ctx(job, pi, settings), [VpnJoin()]))
        if method == "key":
            assert ran.outcome == "failed", ran
            assert "pi is a listed machine, and tailscale_auth_key is never sent to one" in ran.why, ran
            assert ran.why.endswith("aw login pi --only tailscale signs it in by the web login."), ran
        else:
            assert ran.outcome == "succeeded", ran
    reports, nexts = _said(heard)
    assert reports[-1].startswith("pi: Tailscale is installed but not signed in."), reports
    assert "aw login pi --only tailscale" in nexts["tailscale"] and "not sent again" not in reports[-1], nexts
    assert not [call for call in _ts_calls(pi) if call.startswith("up")] and ON_STDIN not in _ts_calls(pi)
    assert _leaks(job, heard, pi) == [] and KEYS["good"] not in revealed


def test_on_a_listed_machine_an_owner_s_api_key_is_left_and_said_and_only_the_product_s_marked_key_goes(
    job, tmp_path, engine_guard
) -> None:
    root = tmp_path / "machines"
    pi = machine(root, "pi")
    filed(pi)
    engine_guard.first_on_path(ssh_stand_in(root, [pi]))
    settings_file = pi.home / ".claude" / "settings.json"
    key_marker = pi.home / states.CLAUDE_KEY_MARKER.removeprefix("~/")
    heard = _heard(job)

    def run(found: str | None, mark: str | None, vault: str | None) -> step.Ran:
        settings_file.write_text(json.dumps({"env": {"ANTHROPIC_API_KEY": found}} if found else {}))
        settings_file.chmod(0o600)
        if mark is not None:
            key_marker.parent.mkdir(parents=True, exist_ok=True)
            key_marker.write_text(f"{claude_settings.digest(mark)}\n")
            key_marker.chmod(0o600)
        rows = claude_rows(vm_name="pi", claude_code_key_marked=True)
        if vault is not None:
            rows[claude_settings.SECRET] = Secret(vault)
        return asyncio.run(step.run_steps(settings_ctx(job, pi, rows), [ClaudeSettings()]))

    assert run(OWNERS_KEY, None, VAULT_KEY).outcome == "succeeded"
    assert json.loads(settings_file.read_text())["env"] == {"ANTHROPIC_API_KEY": OWNERS_KEY}
    assert not key_marker.exists()
    owners = claude_settings.OWNERS.format(name="pi")
    assert owners in _said(heard)[0] and "Remote Control is held back by it" in owners
    assert run(OLD_KEY, OLD_KEY, None).outcome == "succeeded"
    assert "ANTHROPIC_API_KEY" not in settings_file.read_text() and not key_marker.exists()
    assert run(None, None, VAULT_KEY).outcome == "succeeded"
    assert json.loads(settings_file.read_text())["env"]["ANTHROPIC_API_KEY"] == VAULT_KEY
    assert key_marker.read_text() == f"{claude_settings.digest(VAULT_KEY)}\n"
    assert key_marker.stat().st_mode & 0o777 == 0o600
    events = json.dumps([[event.text, dict(event.data)] for event in heard])
    assert not [key for key in (OWNERS_KEY, OLD_KEY, VAULT_KEY) if key in events]


def test_a_machine_is_handed_no_tailscale_key_its_lines_name_no_host_and_its_flags_are_required(
    job, monkeypatch
) -> None:
    pi = EVERY[0]
    vm = dataclasses.replace(pi, kind="vm", host="pve")
    host = SimpleNamespace(secrets={tailscale.SECRET: Secret(CANARY), "github_token": Secret("t")}, host_flag="pve")
    revealed = _reveals(monkeypatch)
    mine, its = configure.settings_of(host, pi, {}), configure.settings_of(host, vm, {})
    assert tailscale.SECRET not in mine and "github_token" in mine and tailscale.SECRET in its
    assert (mine[tailscale.ALLOWED], mine[claude_settings.MARKED], mine["host_flag"]) == (False, True, "")
    assert (its[tailscale.ALLOWED], its[claude_settings.MARKED], its["host_flag"]) == (True, False, "pve")
    given = {**mine, tailscale.SECRET: Secret(CANARY)}
    at = runner.machine(pi.identity, pi.address, pi.user, CONTROL)
    ctx = step.Context(job, at, pi.identity, given, {}, threading.Event())
    told = signin_tailscale.Tailscale().context(login.Target("pi", pi.identity, ctx, None, "", pi)).settings
    assert (told[tailscale.FILED], told[tailscale.FILED_CLIENT], tailscale.SECRET in told) == (False, False, False)
    unknown = {name: value for name, value in given.items() if name != tailscale.ALLOWED}
    bare = step.Context(job, at, pi.identity, unknown, {}, threading.Event())
    told = signin_tailscale.Tailscale().context(login.Target("pi", pi.identity, bare, None, "", pi)).settings
    assert (told[tailscale.FILED], told[tailscale.FILED_CLIENT]) == (False, False)
    assert CANARY not in revealed
    flag = configure.Configuring.host_flag.fget  # type: ignore[attr-defined]
    assert flag(SimpleNamespace(host=host, target=pi)) == ""
    heard = _heard(job)
    late = SimpleNamespace(late="pi: late.", name="pi", target=pi, host_flag="", ctx=job, key=pi.identity)
    configure.Configuring._say_late(late)  # type: ignore[arg-type]
    assert [event.text for event in heard if event.kind == "next"] == ["aw login pi --only tailscale"]
    rows = claude_rows(vm_name="pi")
    del rows[claude_settings.MARKED]
    unmarked = step.Context(job, at, pi.identity, rows, {}, threading.Event())
    with pytest.raises(step.Failed, match="the run's settings hold no claude_code_key_marked"):
        asyncio.run(ClaudeSettings().probe(unmarked))
    refused = fleet.listed_refusal("login", {"names": ["pi"], "only": "tailscale", "host": "pve"}, EVERY)
    assert refused is not None and refused.endswith("run aw login pi --only tailscale"), refused
    facts = tailscale_facts(auth_method="key", key_wanted=False, key_not_allowed=True)
    facts.update(vault_command="VAULT", key_name="tailscale_auth_key")
    line = str(lines.tailscale_report(facts, "aw")["line"])
    assert "is never sent to a machine machines.yml lists" in line and "LOGIN signs it in" in line, line
    assert "VAULT" not in line and "CONFIGURE" not in line, line


def test_github_s_count_takes_in_every_listed_machine_whose_gh_may_hold_a_device_login(monkeypatch) -> None:
    host = SimpleNamespace(home="home", proxmox=True)
    reads: list[tuple[tuple[str, ...], bool]] = []

    def requested(host, names, *, change):
        reads.append((tuple(names), change))
        return SimpleNamespace(targets=EVERY if names else (), left=())

    monkeypatch.setattr(fleet, "requested", requested)
    monkeypatch.setattr(fleet, "elsewhere", lambda host: SimpleNamespace(running=(), unread=()))
    monkeypatch.setattr(fleet, "listed_names", lambda home, names: tuple(each.name for each in EVERY))

    async def targets(found):
        if found[0].name == "nas":
            raise routes.Refused("nas: no key filed")
        return [f"T-{found[0].name}"]

    pool = asyncio.run(signin_github.GitHub(host, SimpleNamespace(targets=targets)).counted())
    assert pool == {"pi (machines.yml)": "T-pi", "nas (machines.yml)": "nas: no key filed"}, pool
    assert reads == [((), False), (("pi", "nas"), False)], reads
    vm = SimpleNamespace(name="pi", said="pi", running=False, runs_unread="", unread="")

    def beside(host, names, *, change):
        return SimpleNamespace(targets=EVERY if names else (vm,), left=())

    monkeypatch.setattr(fleet, "requested", beside)
    mixed = asyncio.run(signin_github.GitHub(host, SimpleNamespace(targets=targets)).counted())
    pi = login.Target("pi", EVERY[0].identity, None, None, "", EVERY[0])  # type: ignore[arg-type]
    assert signin_github._apart(mixed, pi) == {"pi (VM)": None, "nas (machines.yml)": "nas: no key filed"}
    reads.clear()
    monkeypatch.setattr(fleet, "requested", requested)
    alone = SimpleNamespace(home="home", proxmox=False)
    assert asyncio.run(signin_github.GitHub(alone, SimpleNamespace(targets=targets)).counted()) == pool
    assert reads == [(("pi", "nas"), False)], reads


@pytest.mark.parametrize("unlisted", [False, True], ids=["P7: three machines' read refused", "machines.yml unread"])
def test_a_flow_is_asked_whenever_github_s_count_cannot_read_the_listed_machines_whole(
    job, reach, monkeypatch, unlisted
) -> None:
    """Review 387's P7: eight VM logins and three listed machines whose read is refused make sign-in 12, never 10; a
    machines.yml that cannot be read at all leaves the number unknown, and the flow is asked before, whatever it is."""
    vms = gh_fleet(reach, 8)
    made, heard, shown = reach(), _heard(job), []
    pool = [SimpleNamespace(name=name, said=name, running=True, address="x", runs_unread="", unread="") for name in vms]

    def requested(host, names, *, change):
        if names:
            raise fleet.Refused("pi carries the name a VM's alias records")
        return SimpleNamespace(targets=tuple(pool), left=())

    def listed_names(home, names):
        if unlisted:
            raise fleet.Refused("machines.yml is no list of machines")
        return ("pi", "nas", "nuc")

    async def targets(found):
        return [vms[found[0].name]]

    monkeypatch.setattr(fleet, "requested", requested)
    monkeypatch.setattr(fleet, "elsewhere", lambda host: SimpleNamespace(running=(), unread=()))
    monkeypatch.setattr(fleet, "listed_names", listed_names)
    monkeypatch.setattr(ask, "terminal", lambda: None)
    host = SimpleNamespace(home=None, host_flag="", proxmox=True)
    provider = signin_github.GitHub(host, SimpleNamespace(targets=targets), show=shown.append)  # type: ignore[arg-type]
    alpha = login.Target("alpha", made.identity, gh_ctx(job, made), GhRun(job), "", SimpleNamespace(kind="vm"))
    assert asyncio.run(provider.attend(alpha)) == login.Ended(login.SKIPPED)
    number = 10 if unlisted else 12
    reports = [event.text for event in heard if event.kind == "report"]
    started = f"alpha: GitHub CLI sign-in {number} was not started, since there was no terminal to ask at"
    assert shown == [] and any(text.startswith(started) for text in reports), reports


def test_deploy_signs_in_the_adopted_machines_that_configured_after_the_vms_counting_their_own_pages(
    monkeypatch,
) -> None:
    links = Links(monkeypatch, configures={"echo": _ended("echo", "failed"), "nas": _ended("nas", "failed")})
    machines = ("pi", "nas")

    def requested(host, names, **reading):
        kinds = {name: fleet.MACHINE if name in machines else "vm" for name in names}
        made = [SimpleNamespace(name=name, identity=f"id-{name}", kind=kinds[name], record=None) for name in names]
        return SimpleNamespace(targets=made)

    queued: list[str] = []

    async def queue(run, host, route, found, only, *, answers, attended, in_deploy, agent):
        queued.extend(target.name for target in found)
        return SimpleNamespace(raised=lambda: {})

    own = {"vpn": "tailscale", "tailscale_auth_method": "auto", "github_auth": False}
    monkeypatch.setattr(fleet, "requested", requested)
    monkeypatch.setattr(adoption, "kept", lambda decided, targets: tuple(targets))
    monkeypatch.setattr(login, "queue", queue)
    values = {name: SimpleNamespace(value=value) for name, value in own.items()}
    monkeypatch.setattr(configure, "listed_settings", lambda host, target: values)
    run = Run()
    host = _host(vpn="none", github_auth=False, deploy_code=False)
    host.secrets = {"anthropic_api_key": Secret("k"), tailscale.SECRET: Secret(CANARY)}
    chosen = ("delta", "echo", *machines)
    asked = deploy.Asked(None, chosen, create.Plan(), configure.Plan(), terminal=True, machines=machines)
    assert asyncio.run(deploy.chain(run, host, asked)) == EXITS["failed"], run.events
    assert queued == ["delta", "pi"] and configure.STAGE in links.ran, (queued, links.ran)
    [opening] = [text for kind, _, text, _ in run.events if kind == "report" and text.startswith("Then ")]
    assert "then signing in to Tailscale. Each sign-in" in opening, opening


def test_a_refused_sign_in_read_in_deploy_names_no_host_for_a_listed_machine(monkeypatch) -> None:
    def refused(host, names, *, change):
        raise fleet.Refused("the pool could not be read")

    monkeypatch.setattr(fleet, "requested", refused)
    run = Run()
    ready = [configure.Configured("delta", "id-delta", "succeeded"), configure.Configured("pi", "id-pi", "succeeded")]
    asked = deploy.Asked(None, ("delta", "pi"), create.Plan(), configure.Plan(), machines=("pi",))
    host = _host(host_flag="pve")
    assert asyncio.run(deploy._signed_in(run, host, None, ready, asked)) == {}  # type: ignore[arg-type]
    nexts = [(machine, text) for kind, machine, text, _ in run.events if kind == "next"]
    assert nexts == [(None, "aw login delta --host pve"), ("id-pi", "aw login pi")], nexts


def test_aw_status_of_a_listed_machine_under_method_key_says_no_key_joins_it(home) -> None:
    where = paths.home(REPO)
    paths.fleet_dir(where).mkdir(parents=True, exist_ok=True)
    (paths.fleet_dir(where) / "machines.yml").write_text("pi:\n  address: 192.0.2.50\n  user: pi\n")
    given = status_inputs.Opts(set=("vpn=tailscale", "tailscale_auth_method=key"))
    run = status_inputs._run_values(given, (), os.environ)
    [row] = status_inputs.listed(where, run, ["pi"], environ=os.environ)["machines"]
    signed_out = json.dumps({"BackendState": "NeedsLogin", "Self": {}})
    part = {"package": "installed", "marker": "x", "status": {"rc": 0, "stdout": signed_out}}
    line = str(found.tailscale_found(part, row["vm"]["tailscale"], "pi", False)["line"])
    assert "is never sent to a machine machines.yml lists" in line and "signs it in from your browser" in line, line
    assert "--tags tailscale" not in line and "aw vault" not in line, line


@pytest.fixture
def made(home, tmp_path) -> Iterator[Made]:
    yield from _making(home, tmp_path, proxmox_pki(tmp_path / "pki", key_usage=True), True, None)


@LINUX
def test_aw_login_walks_a_listed_machine_through_the_three_sign_ins_marking_each_and_refuses_one_of_no_fleet_s(
    made, job, engine_guard, monkeypatch
) -> None:
    """The card's done line, `aw login pi nas` in this process: pi, this fleet's, signed in by the forward, the device
    flow and the web login, the three markers written and the store's Tailscale key never revealed; nas, unmarked,
    refused, nothing of its sign-ins started (GitHub's count reads its gh), the run's exit machine_refused."""
    machines = _listed(made, "pi", "nas")
    pi, nas = machines["pi"], machines["nas"]
    _native(pi)
    _marker(pi).parent.mkdir(mode=0o755)
    _marker(pi).write_bytes(_three("pi", _fleet_id()))
    _marker(pi).chmod(0o644)
    for name, value in QUICK.items():
        (pi.home / ".config" / "gh").mkdir(parents=True, exist_ok=True)
        (pi.home / ".config" / "gh" / name).write_text(value)
    (pi.home / ".tailscale-fake").mkdir(exist_ok=True)
    for name, value in LATE.items():
        (pi.home / ".tailscale-fake" / name).write_text(value)
    (pi.root_home / ".tailscale-fake").symlink_to(pi.home / ".tailscale-fake")
    (pi.home / "markers").mkdir(exist_ok=True)
    desk = made.root / "desk"
    desk.mkdir()
    harness._executable(desk / "browser", BROWSER)
    harness._executable(desk / "pbcopy", "#!/bin/sh\ncat >/dev/null\n")
    engine_guard.first_on_path(made.root / SSH_FOLDER)
    engine_guard.first_on_path(desk)
    roots = {runner.listed_identity(name): (str(one.directory / "slash"), *OWNER) for name, one in machines.items()}
    real_read = marker.read

    async def read(job, target, *args, **more):
        return await real_read(job, target, *args, **{**more, "stand_in": roots[target.identity], "python": "python3"})

    monkeypatch.setattr(marker, "read", read)
    stood_lock(monkeypatch, roots)
    monkeypatch.setattr(login, "SUDO", "sudo")
    monkeypatch.setattr(claude, "PAGE_WRITER_PATH", str(_writer(pi)))
    monkeypatch.setattr(claude, "FULL_SECONDS", 1.0)
    monkeypatch.setattr(forward, "SETTLE", 1.0)
    after: list[str] = []

    async def recorded(self, targets) -> dict[str, str]:
        after.extend(target.name for target in targets)
        return {}

    monkeypatch.setattr(signin_claude.Claude, "after", recorded)
    monkeypatch.setattr(signin_github.GitHub, "after", recorded)
    given = {
        "vpn": "tailscale",
        "tailscale_auth_method": "auto",
        "tailscale_marker_dir": str(pi.home / "markers"),
        "tailscale_login_timeout": 30,
        "tailscale_login_auto_start": True,
        "github_login_auto_start": True,
        "login_desktop": True,
    }
    environ = {name: value for name, value in os.environ.items() if name != "SSH_CONNECTION"}
    environ["BROWSER"] = str(desk / "browser")
    heard = _heard(job)
    revealed = _reveals(monkeypatch)
    where = paths.home(REPO)

    async def body() -> int:
        run = SimpleNamespace(job=job, cancelled=threading.Event(), stopping=threading.Event(), emit=job.emit)
        run.shield = _open
        with fleet.connect(where, hosts.reach(hosts.Layout(where), Request())) as opened:
            values = {name: overrides.Value(name, value, overrides.RUN) for name, value in given.items()}
            secrets = MappingProxyType({**opened.secrets, tailscale.SECRET: Secret(CANARY)})
            host = dataclasses.replace(
                opened, values={**opened.values, **values}, secrets=secrets, environ=MappingProxyType(environ)
            )
            asked = login.Asked(("pi", "nas"), None, False, (), True, True, ("pi", "nas"))
            return await login.signed_in(run, host, asked)

    assert asyncio.run(body()) == EXITS["machine_refused"]
    shown = [event.text for event in heard if event.kind == "report"]
    claude_login = pi.home / ".config" / "agent-warehouse" / "claude-login"
    made = hashlib.sha256(b"dev@example.com\n").hexdigest()
    assert claude_login.read_text() == f"{made}\n" and stat.S_IMODE(claude_login.stat().st_mode) == 0o600
    assert CANARY not in revealed
    assert (pi.home / ".config" / "agent-warehouse" / "gh-device-login").exists(), shown
    assert _joined(pi) not in (None, "pending\n"), shown
    assert not [call for call in _calls(pi) if "auth-key" in call], _calls(pi)
    assert CANARY not in json.dumps([pi.calls(), pi.sudo_calls(), [[e.text, dict(e.data)] for e in heard]])
    assert after == ["pi", "pi"], after
    opened_pages = (desk / "desktop.log").read_text().splitlines()
    assert opened_pages[0].startswith("https://claude.com/cai/oauth/authorize"), opened_pages
    assert [text for text in shown if "it carries no marker" in text and "run aw deploy nas at a terminal" in text]
    assert not (nas.home / ".claude" / "fake" / "calls.log").exists()
    gh_on_nas = nas.home / ".config" / "gh" / "calls.log"
    assert "auth login" not in (gh_on_nas.read_text() if gh_on_nas.exists() else ""), gh_on_nas.read_text()
    ended = {event.machine: event.data.get("outcome") for event in heard if event.kind == "end"}
    assert ended == {runner.listed_identity("pi"): "succeeded", runner.listed_identity("nas"): "failed"}, ended
