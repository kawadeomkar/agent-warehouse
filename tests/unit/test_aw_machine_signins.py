"""A listed machine signed in as a VM is, less the fleet's Tailscale key, each login the product made marked (card J10;
lib/claude_vm/engine/login.py's `deciding`, guest/layer2/tailscale.py, guest/layer2/claude_settings.py and
engine/signin_claude.py's `mark`; docs/architecture/engine.md §16.4 and §16.10). Against F30's stand-in machines; the
whole login in this process against the fake Proxmox, the sign-ins' stand-ins the harness's claude, gh and tailscale.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import os
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from types import MappingProxyType, SimpleNamespace

import harness
import pytest
from aw_machine import SSH_FOLDER, Machine, filed, machine, ssh_stand_in
from harness import REPO
from pki import proxmox_pki
from test_aw_adopt import OWNER, _fleet_id, _listed, _marker, _three
from test_aw_claude_settings import _ctx as settings_ctx
from test_aw_claude_settings import _settings as claude_rows
from test_aw_create import Made, _making, _open
from test_aw_login import _native
from test_aw_login_github import QUICK
from test_aw_signin_claude import LINUX, _writer
from test_aw_signin_tailscale import LATE, _calls, _joined
from test_aw_tailscale import KEYS, ON_STDIN, _ctx, _leaks, _said, _settings, _ts_calls

from claude_vm.engine import deploy, fleet, login, signin_claude, signin_github
from claude_vm.fleet import hosts, overrides, paths
from claude_vm.guest import marker, states
from claude_vm.guest.layer2 import claude_settings, step, tailscale
from claude_vm.guest.layer2.claude_settings import ClaudeSettings
from claude_vm.guest.layer2.tailscale import VpnJoin
from claude_vm.guest.signin import claude, forward
from claude_vm.hosts.model import Request
from claude_vm.runs import job as jobs
from claude_vm.schema.words import EXITS
from claude_vm.secret import Secret
from claude_vm.ssh import runner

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
    assert _leaks(job, heard, pi) == []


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


def test_a_deploy_counts_tailscale_s_page_for_a_listed_machine_whatever_key_is_filed() -> None:
    settings = {"vpn": "tailscale", "tailscale_auth_method": "auto", "github_auth_method": "auto"}
    secrets = {"tailscale_auth_key": "filed", "github_token": "filed", "anthropic_api_key": "filed"}
    assert deploy.pages(settings, secrets) == ()
    assert deploy.pages(settings, secrets, machines=True) == ("Tailscale",)
    said = deploy.opening((), settings, secrets, True, machines=("pi",))
    assert said.startswith("Then configuring pi, which takes several minutes, then signing in to Tailscale."), said
    assert said.endswith(f" The sign-in {deploy.WAITS}"), said


@pytest.fixture
def made(home, tmp_path) -> Iterator[Made]:
    yield from _making(home, tmp_path, proxmox_pki(tmp_path / "pki", key_usage=True), True, None)


@LINUX
def test_aw_login_walks_a_listed_machine_through_the_three_sign_ins_marking_each_and_refuses_one_of_no_fleet_s(
    made, job, engine_guard, monkeypatch
) -> None:
    """The card's done line, `aw login pi nas` in this process: pi, this fleet's, signed in by the forward, the device
    flow and the web login, the three markers written and the store's Tailscale key never sent; nas, unmarked, refused
    before anything of its sign-ins is read, the run's exit machine_refused."""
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
    assert (pi.home / ".config" / "agent-warehouse" / "claude-login").read_text() == "dev@example.com\n", shown
    assert (pi.home / ".config" / "agent-warehouse" / "gh-device-login").exists(), shown
    assert _joined(pi) not in (None, "pending\n"), shown
    assert not [call for call in _calls(pi) if "auth-key" in call], _calls(pi)
    assert CANARY not in json.dumps([pi.calls(), pi.sudo_calls(), [[e.text, dict(e.data)] for e in heard]])
    assert after == ["pi", "pi"], after
    opened_pages = (desk / "desktop.log").read_text().splitlines()
    assert opened_pages[0].startswith("https://claude.com/cai/oauth/authorize"), opened_pages
    assert [text for text in shown if "it carries no marker" in text and "run aw deploy nas at a terminal" in text]
    assert not (nas.home / ".claude" / "fake" / "calls.log").exists()
    assert not (nas.home / ".config" / "gh" / "calls.log").exists()
    ended = {event.machine: event.data.get("outcome") for event in heard if event.kind == "end"}
    assert ended == {runner.listed_identity("pi"): "succeeded", runner.listed_identity("nas"): "failed"}, ended
