"""A job's reach of a machine by its identity, lib/claude_vm/control/job/reach.py (card L46c,
docs/architecture/engine/11-control.md §16.11).

A sign-in's or a mint's job reaches its machine at the place the service found it, through its host's hop with the
hop's key alone, held in an ssh-agent of the job's own to the hop's host key, the machine's key checked strictly against
the one the key holder files under its identity, and the fleet key signing at the machine through the relay alone. The
programs are the system's real ssh-agent, ssh-add, sshd and ssh, each in the test's own folders.
"""

from __future__ import annotations

import asyncio
import base64
import dataclasses
import json
import os
import pwd
import shutil
import subprocess
import uuid
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import ModuleType
from typing import Any, cast

import pytest
from test_control_job import GRANT, INVOCATION, JOB, UNIT, Keyholder, _asked, _handed, _opened, _said, _serving
from test_control_relay import (
    ME,
    OPENSSH,
    SSH,
    SYSTEM,
    _alias,
    _call,
    _filed,
    _group,
    _key,
    _log,
    _ok,
    _redeemed,
    _sshd,
    agent,
    short,
)
from test_control_relay import _serving as _relaying

from claude_vm.control import layer, names
from claude_vm.control.job import main, reach
from claude_vm.control.keys import relay, service, store
from claude_vm.control.keys.relay import Agent, Relay
from claude_vm.control.keys.service import Holder, Peer
from claude_vm.control.names import Role
from claude_vm.control.service import api, jobs, signins
from claude_vm.runs import job as base
from claude_vm.secret import Secret
from claude_vm.ssh import runner

__all__ = ["agent", "short"]

NOLOGIN = "/usr/sbin/nologin"
HUNG = -100

PLACE = {
    "host": "lab", "name": "alpha", "address": "127.0.0.1", "vmid": 100,
    "hop_address": "127.0.0.1", "hop_account": "aw-hop", "hop_port": 22,
    "vm_ssh_route": "host", "vm_ssh_options": {"identityagent": "/nowhere", "ServerAliveInterval": "15"},
    "network_proxy": "none", "tls_ca_file": "", "hop_keys": [], "automation": "",
}  # fmt: skip


UNLAYERED = "The service handed the job no fleet's settings."


class Layered:
    """A job's Context as reach.layered reads it: its values from given, the layer the service handed (none: none)."""

    def __init__(self, given: Mapping[str, object] | None) -> None:
        self.given = given

    def values(self, host: str | None = None, machine: str | None = None) -> Mapping[str, Any]:
        if self.given is None:
            raise main.Refused(UNLAYERED)
        return layer.resolved(self.given, host, machine)


class Ctx:
    """A job's Context, stood in: its arguments, home and method, its children started as Context.start starts them,
    each key holder ask kept, and the key holder's answers as grant's peer (holder), or key's alone where none."""

    def __init__(
        self, arguments: Mapping[str, object], home: Path, holder: Holder | None = None, peer: Peer | None = None
    ) -> None:
        self.arguments, self.home, self.method = dict(arguments), str(home), names.START_SIGNIN
        self.holder, self.peer = holder, peer
        self.stopping = asyncio.Event()
        self.asked: list[str] = []
        self.children: list[asyncio.subprocess.Process] = []
        self.runs: list[base.Job] = []

    def values(self, host: str | None = None, machine: str | None = None) -> Mapping[str, Any]:
        raise main.Refused(UNLAYERED)

    async def known(self, host: str) -> str:
        self.asked.append(service.HOST_KEY)
        if self.holder is None or self.peer is None:
            raise api.Refused("host.unfiled")
        reply = await _call(self.holder, self.peer, service.HOST_KEY, host=host)
        if "error" in reply:
            raise api.Refused(str(cast("Any", reply["error"])["data"]["code"]))
        return str(cast("Any", reply["result"])["key"])

    async def secret(self, name: str) -> Secret:
        self.asked.append(name)
        assert self.holder is not None and self.peer is not None
        return Secret(str((await _ok(self.holder, self.peer, "secret.get", name=name))["value"]))

    async def start(
        self, argv: Sequence[str], *, env: Mapping[str, str] | None = None, piped: bool = False
    ) -> asyncio.subprocess.Process:
        pipe = asyncio.subprocess.PIPE
        process = await asyncio.create_subprocess_exec(
            shutil.which(argv[0], path=SYSTEM) or argv[0],
            *argv[1:],
            stdin=pipe if piped else asyncio.subprocess.DEVNULL,
            stdout=pipe if piped else None,
            env=dict(os.environ if env is None else env),
            start_new_session=True,
        )
        self.children.append(process)
        return process

    def control(self, account: str, port: int = 22) -> str:
        folder = Path(self.home) / "cp"
        folder.mkdir(mode=0o700, exist_ok=True)
        return str(folder / f"{account}-{port}")

    def register(self, run: base.Job) -> None:
        self.runs.append(run)

    async def ended(self) -> None:
        for process in self.children:
            if process.returncode is None:
                process.terminate()
                await process.wait()
        for run in self.runs:
            base.drop(run)


def _settings(asked: list[str], hosted: reach.Hosted | None = None) -> reach.Settings:
    async def settings(ctx: main.Context, place: reach.Place) -> reach.Hosted:
        asked.append(f"{place.host}/{place.name}")
        if hosted is None:
            raise main.Refused("no settings in this test")
        return hosted

    return settings


# ------------------------------------------------------------------ refused before anything is started ----


@pytest.mark.anyio
async def test_a_machine_with_no_place_another_name_or_no_key_filed_is_refused_before_anything_is_started(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A job given no place, one with no hop, no list of the hop's key lines or a route that is none, asked for a
    machine by a name the place does not give (the place a renewal hands with the machine taken over the job's own
    argument, either way), or whose machine has no key filed for the fleet key, is refused before its host's settings
    are asked and before any child is started; a job handed no fleet's layer, which the production reach's settings read
    (reach.layered), is refused in its own words."""
    monkeypatch.setenv(reach.RELAY, str(tmp_path / "relay"))
    alias, said, asked = _alias(), list[str](), list[str]()
    machines = reach.Machines(_settings(asked))
    nowhere, placed = Ctx({}, tmp_path), Ctx({signins.PLACE: PLACE}, tmp_path)
    hopless = Ctx({signins.PLACE: {key: value for key, value in PLACE.items() if not key.startswith("hop_")}}, tmp_path)
    astray = Ctx({signins.PLACE: {**PLACE, "vm_ssh_route": "sideways"}}, tmp_path)
    cases = ((nowhere, "alpha", None), (hopless, "alpha", None), (astray, "alpha", None), (placed, "beta", None))
    cases += ((placed, "alpha", {}), (nowhere, "beta", PLACE), (placed, "alpha", None))
    for ctx, name, given in cases:
        with pytest.raises(main.Refused) as refused:
            await machines.machine(cast("main.Context", ctx), alias, name, place=given)
        said.append(str(refused.value))
    unfiled = Ctx({signins.PLACE: {key: value for key, value in PLACE.items() if key != reach.HOP_KEYS}}, tmp_path)
    pathed = Ctx({signins.PLACE: {**PLACE, reach.HOP_KEYS: "/nowhere/known_hosts"}}, tmp_path)
    unaccounted = Ctx({signins.PLACE: {**PLACE, reach.AUTOMATION: "-oProxyCommand=x"}}, tmp_path)
    for ctx in (unfiled, pathed, unaccounted):
        with pytest.raises(main.Refused, match="^The job was given no place for its machine: the service found none.$"):
            await machines.machine(cast("main.Context", ctx), alias, "alpha")
    assert (
        said[0]
        == said[1]
        == said[2]
        == said[4]
        == "The job was given no place for its machine: the service found none."
    )
    assert said[3] == said[5] == f"{alias} is alpha where the service found it, not beta."
    said[4:6] = []
    assert said[4] == "No host key of alpha's is filed for the fleet key (host.unfiled)."
    assert (nowhere.asked, hopless.asked, astray.asked, placed.asked) == ([], [], [], [service.HOST_KEY])
    assert (asked, placed.children) == ([], [])
    filed = Ctx({signins.PLACE: PLACE}, tmp_path)

    async def known(host: str) -> str:
        return "ssh-ed25519 AAAA"

    filed.known = known  # type: ignore[method-assign]
    with pytest.raises(main.Refused) as unlayered:
        await reach.Machines().machine(cast("main.Context", filed), alias, "alpha")
    assert str(unlayered.value) == UNLAYERED


@pytest.mark.anyio
async def test_the_production_reach_takes_its_machine_s_settings_from_the_layer_and_logs_in_as_the_key_s() -> None:
    """reach.layered (card L46d): the machine's settings from the fleet's layer for its host and its name (review 646's
    L2: a machine-scoped row its own), port 22, and the account the fleet key is on, as L19's hand-over puts it
    (machines.fleet_account): vm_user where the machine's record names no automation account, else that account, with
    vm_user the person the steps act as (review 646's H1, its P1: never vm_user where the record names aw-auto, whatever
    vm_automation_user the layer says); a job handed no layer is refused."""
    given = {
        layer.FLEET: {"vm_user": "fleet-dev", "vm_default_name": "beta", "vm_automation_user": "aw-auto"},
        layer.MACHINES: {"lab/alpha": {"tailscale_hostname": "alpha-own"}, "lab/beta": {"tailscale_hostname": "beta"}},
        layer.HOSTS: {"lab": {"proxmox_node": "pve-lab"}, "far": {"proxmox_node": "pve-far"}},
    }
    place = reach.placed(PLACE)
    found = await reach.layered(cast("main.Context", Layered(given)), place)
    assert (found.user, found.vm_port, found.person) == ("fleet-dev", 22, "")
    assert (found.settings["proxmox_node"], found.settings["vm_default_name"]) == ("pve-lab", "beta")
    assert found.settings["tailscale_hostname"] == "alpha-own"
    automated = await reach.layered(
        cast("main.Context", Layered(given)), reach.placed({**PLACE, "automation": "aw-auto"})
    )
    assert (automated.user, automated.person) == ("aw-auto", "fleet-dev")
    with pytest.raises(main.Refused) as unlayered:
        await reach.layered(cast("main.Context", Layered(None)), place)
    assert str(unlayered.value) == UNLAYERED


# Each step module whose run-own settings no controller job's reach hands, a controller running it only within a
# configure, whose settings configure.settings_of makes.
CONFIGURE_ONLY = ("claude_vm.guest.layer2.claude_settings",)


def _steps() -> dict[str, ModuleType]:
    """Each module of layer 2's steps and of the sign-ins, by its name."""
    import importlib
    import pkgutil

    from claude_vm.guest import layer2, signin

    found = [
        each for package in (layer2, signin) for each in pkgutil.iter_modules(package.__path__, f"{package.__name__}.")
    ]
    return {each.name: importlib.import_module(each.name) for each in found}


def _required() -> dict[str, set[str]]:
    """Each step module's run-own settings it requires (RUN_SET's rows of no default), by the module's name."""
    held = {name: getattr(module, "RUN_SET", None) for name, module in _steps().items()}
    return {
        name: {row for row, value in rows.items() if value is None}
        for name, rows in held.items()
        if isinstance(rows, dict)
    }


def _read() -> dict[str, object]:
    """Every setting a step that a controller's job runs reads (its module's ROWS, OPTIONS and RUN_SET), with what it
    goes by where it is handed none."""
    found: dict[str, object] = {}
    for name, module in _steps().items():
        if name not in CONFIGURE_ONLY:
            found |= dict.fromkeys(getattr(module, "ROWS", ()))
            found |= {**getattr(module, "OPTIONS", {}), **getattr(module, "RUN_SET", {})}
    return found


@pytest.mark.anyio
async def test_every_producer_of_a_step_s_settings_yields_every_run_own_setting_its_steps_require() -> None:
    """Card L21l's family, found live at L43's sitting (finding 26): a controller's delivery handed layer 2's
    github-auth step no vm_name, which it requires, as every guest test built its settings by hand. Each producer, built
    from the real one, yields every run-own setting (RUN_SET's rows of no default) of every step it feeds: a computer's
    and a controller's configure (configure.settings_of) every step's; a controller job's reach (reach.step_settings,
    from the fleet's layer) each step its jobs run but those within a configure alone (CONFIGURE_ONLY), Tailscale's
    jobs adding configure.tailscale_of as they do. The three yield alike, in type and value, each setting those
    steps read, so that a sign-in or a delivery at a controller does on a VM what it does at a computer."""
    from types import SimpleNamespace

    from claude_vm.engine import configure, fleet
    from claude_vm.engine.record import Record

    required = _required()
    assert {"claude_vm.guest.layer2.github", "claude_vm.guest.signin.claude"} <= set(required), sorted(required)
    assert set(CONFIGURE_ONLY) <= set(required)
    host = SimpleNamespace(
        name="lab", values={}, own={}, secrets={}, host_flag="", fleet=SimpleNamespace(controller="")
    )
    vm = fleet.Target("vm", "alpha", "id", "lab", "pve-lab", 4013, "fleet-dev")
    computer = configure.settings_of(host, vm)  # type: ignore[arg-type]
    given = {layer.FLEET: {"vm_user": "fleet-dev"}, layer.MACHINES: {}, layer.HOSTS: {"lab": {}}}
    place = reach.placed(PLACE)
    hosted = await reach.layered(cast("main.Context", Layered(given)), place)
    controller = reach.step_settings(hosted, place)
    joining = {**controller, **configure.tailscale_of(vm)}
    for module, needed in required.items():
        assert needed <= set(computer), (module, needed - set(computer))
        if module in CONFIGURE_ONLY:
            continue
        fed = joining if module == "claude_vm.guest.layer2.tailscale" else controller
        assert needed <= set(fed), (module, needed - set(fed))
    assert (controller["vm_name"], controller["host_flag"]) == (place.name, "")
    # And each yields what those steps read alike, name, type and value, for one fleet's settings and one VM's record.
    own = {"vm_user": "fleet-dev", "github_app": True, "vm_projects_dir": "work", "claude_code_login_timeout": 90}
    rows = {
        "nuc/alpha": {"tailscale_hostname": "other"},
        "lab/alpha": {"tailscale_hostname": "dev-alpha"},
        "lab/beta": {"claude_code_remote_control_name": "beta's"},
    }
    given = {layer.FLEET: own, layer.MACHINES: rows, layer.HOSTS: {"lab": {}}}
    host.own = layer.layers(given, "lab").fleet.machines
    host.values, host.fleet.controller = layer.resolved(given, "lab"), "c1"
    held = Record(
        kind="vm", uuid=str(uuid.uuid4()), stage="finished", repositories=("app",), push=True, joined=("tailscale",)
    )
    vm = dataclasses.replace(vm, record=held)
    computer = configure.settings_of(host, vm)  # type: ignore[arg-type]
    found = {name: computer[name] for name in ("network_proxy", "tls_ca_file")}
    place = reach.placed({**PLACE, **found, reach.REPOSITORIES: ["app"], reach.PUSH: True})
    controller = reach.step_settings(await reach.layered(cast("main.Context", Layered(given)), place), place)
    controller |= configure.tailscale_of(vm)
    alike = {name: [made.get(name, default) for made in (computer, controller)] for name, default in _read().items()}
    differs = {name: two for name, two in alike.items() if two[0] != two[1] or type(two[0]) is not type(two[1])}
    assert (alike["vm_repos"], alike["tailscale_hostname"]) == ([("app",)] * 2, ["dev-alpha"] * 2)
    assert not differs, differs
    host.values = layer.resolved(given, "lab", run={"tailscale_hostname": "typed"})
    assert configure.settings_of(host, vm)["tailscale_hostname"] == "typed"  # type: ignore[arg-type]


# ------------------------------------------------------------------ end to end ----


@OPENSSH
@pytest.mark.anyio
async def test_a_job_reaches_its_machine_by_identity_through_the_hop_signed_by_the_relay_and_a_remade_one_is_refused(
    tmp_path: Path, short: Path, agent: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """L46a's Done when: a sign-in's job reaches its machine, a stand-in sshd, through its host's, a stand-in sshd
    that takes the hop's key alone, by its identity: the hop's key from the job's own agent, held to the host's key, so
    it never signs at the machine, which takes it too; the fleet key signing there through the relay, once, for the
    machine's host key, the person's IdentityAgent among the controller's own options put aside. Reached again in
    the same job at the place handed to it (a renewal's), it takes the host's agent already started, none other.
    Under the route direct, no hop is taken and its key never asked. A machine made again at that place under the old
    identity (M2), its new key filed under its new one, is refused at ssh: its key is not the one filed under the
    identity, and nothing is signed for it. The sshds listen on loopback, which the runner takes here alone; ssh and
    the agent are the system's own, and SHELL is nologin, as the job's account's is (review 640's H2)."""
    taken = runner._ipv4
    monkeypatch.setattr(runner, "_ipv4", lambda address: "127.0.0.1" if address == "127.0.0.1" else taken(address))
    # The job's account's login shell, as its unit hands it on: ssh starts the hop's ProxyCommand with $SHELL (H2).
    assert os.access(NOLOGIN, os.X_OK)
    monkeypatch.setenv("SHELL", NOLOGIN)
    monkeypatch.setattr(runner, "SSH_PROGRAM", str(SSH))
    ssh, at, vm, again = (tmp_path / each for each in ("ssh", "host", "vm", "again"))
    for each in (ssh, at, vm, again):
        each.mkdir(mode=0o700)
    fleet_public, hop_public = _key(ssh, "fleet"), _key(ssh, "hop")
    host_key, vm_key, again_key = _key(at, "host"), _key(vm, "host"), _key(again, "host")
    alias, remade, keys = _alias(), _alias(), tmp_path / "keys"
    holder = Holder({ME: Role.JOB}, keys, group=lambda pid: _group("job-1"), agent=Agent(keys / "known_hosts", agent))
    holder.store = store.Store.create(keys, {})
    (keys / "known_hosts").write_text(_filed(alias, vm_key) + _filed(remade, again_key))
    holder.store.put(store.FLEET_KEY, Secret((ssh / "fleet").read_text()))
    holder.store.put(store.HOP_KEY, Secret((ssh / "hop").read_text()))
    assert await holder.started() is True
    grant = await _redeemed(holder, "job-1", names.START_SIGNIN, alias)
    account = pwd.getpwuid(ME).pw_name
    home = short / "home"
    home.mkdir(mode=0o700)
    both = f"{fleet_public}\n{hop_public}"
    ran: list[runner.Result] = []
    try:
        with _sshd(at, account, hop_public) as hop_port, _sshd(vm, account, both) as vm_port:
            hosted = reach.Hosted(account, {}, vm_port)
            hop_keys = [" ".join(host_key.split()[:2])]
            placed = {**PLACE, "hop_account": account, "hop_port": hop_port, "hop_keys": hop_keys}
            ctx = Ctx({signins.PLACE: placed}, home, holder, grant.peer)
            async with _relaying(Relay(holder, agent), short) as relayed:
                monkeypatch.setenv(reach.RELAY, str(relayed))
                on = await reach.Machines(_settings([], hosted)).machine(cast("main.Context", ctx), alias, "alpha")
                # The hop's agent named by its lines alone: every ssh's agent the relay, as a deploy's (L-A).
                assert on.env[reach.RELAY] == str(relayed), on.env[reach.RELAY]
                ran.append(await on.run(["echo", "reached"], limits=runner.Limits()))
                hop_alone = await asyncio.to_thread(
                    _signed_by,
                    Path(reach.hop_file(str(home), reach.HOP_AGENT, PLACE["host"])),
                    vm_port,
                    alias,
                    home,
                    account,
                )
                signed = len([line for line in _log(holder) if line["verb"] == "agent.sign"])
                started = len(ctx.children)
                twice = await reach.Machines(_settings([], hosted)).machine(
                    cast("main.Context", ctx), alias, "alpha", place=placed
                )
                ran.append(await twice.run(["echo", "twice"], limits=runner.Limits()))
                again_started = len(ctx.children) - started
                again_signed = len([line for line in _log(holder) if line["verb"] == "agent.sign"]) - signed
                straight = short / "direct"
                straight.mkdir(mode=0o700)
                direct = Ctx({signins.PLACE: {**placed, "vm_ssh_route": "direct"}}, straight, holder, grant.peer)
                try:
                    there = await reach.Machines(_settings([], hosted)).machine(cast("main.Context", direct), alias)
                    ran.append(await there.run(["echo", "direct"], limits=runner.Limits()))
                    person = dataclasses.replace(hosted, person="fleet-dev")
                    before = len([line for line in _log(holder) if line["verb"] == "agent.sign"])
                    with pytest.raises(main.Refused) as ungranted:
                        await reach.Machines(_settings([], person)).machine(cast("main.Context", direct), alias)
                    probed = len([line for line in _log(holder) if line["verb"] == "agent.sign"]) - before
                finally:
                    await direct.ended()
        host_log, vm_log = (at / "sshd.log").read_text(), (vm / "sshd.log").read_text()
        later = short / "later"
        later.mkdir(mode=0o700)
        with _sshd(at, account, hop_public) as hop_port, _sshd(again, account, both) as again_port:
            moved = reach.Hosted(account, {}, again_port)
            again_ctx = Ctx({signins.PLACE: {**placed, "hop_port": hop_port}}, later, holder, grant.peer)
            async with _relaying(Relay(holder, agent), later) as relayed:
                monkeypatch.setenv(reach.RELAY, str(relayed))
                try:
                    found = await reach.Machines(_settings([], moved)).machine(
                        cast("main.Context", again_ctx), alias, "alpha"
                    )
                    ran.append(await found.run(["echo", "reached"], limits=runner.Limits()))
                finally:
                    await again_ctx.ended()
                after = len([line for line in _log(holder) if line["verb"] == "agent.sign"])
    finally:
        await ctx.ended()
    first, second, straight_on, refused = ran
    assert getattr(second, "lines", None) == ("twice",) and again_started == 0, second
    assert isinstance(first, runner.Done) and (first.status, first.lines) == (0, ("reached",)), first
    assert getattr(straight_on, "lines", None) == ("direct",) and direct.asked == [service.HOST_KEY] * 2, straight_on
    said = str(ungranted.value)
    assert said.startswith(f"{account} on alpha may not become fleet-dev through sudo -n, so no step of fleet-dev's")
    assert "card L20d" in said, said
    assert (on.settings["network_proxy"], on.settings["tls_ca_file"]) == ("none", "")
    assert hop_alone == 255 and signed == 1 and after == signed + again_signed + 1 + probed
    hop_print, fleet_print = (_print(public) for public in (hop_public, fleet_public))
    assert f"Accepted publickey for {account}" in host_log and hop_print in host_log and fleet_print not in host_log
    assert fleet_print in vm_log and hop_print not in vm_log, vm_log
    assert getattr(refused, "status", None) != 0 and "verification failed" in getattr(refused, "said", ""), refused
    lines = [line for line in _log(holder) if line["verb"] == "agent.sign"]
    named = _print(vm_key)
    assert [line.get("host") for line in lines] == [named] * (2 + again_signed + probed), lines
    assert ctx.asked == [service.HOST_KEY, store.HOP_KEY] * 2


def test_each_host_s_hop_files_are_the_job_s_own_and_two_hosts_never_share_one() -> None:
    """A renewal reaching machines on two hosts in one job keeps one hop agent per host (reach.hop_file): each file in
    the job's home, named for its host's digest, never its name, and another host's another file."""
    lab, far = (
        {reach.hop_file("/h", name, host) for name in (reach.HOP_AGENT, reach.HOP_PUBLIC, reach.HOP_HOSTS)}
        for host in ("lab", "far")
    )
    assert len(lab) == len(far) == 3 and not lab & far
    assert all(os.path.dirname(each) == "/h" and "lab" not in os.path.basename(each) for each in lab)


class Child:
    """A child of the job's, stood in: an ssh-agent that runs until killed, or an ssh-add that exits code (HUNG: one
    that never answers)."""

    def __init__(self, code: int | None) -> None:
        self.code, self.killed = code, False
        self.returncode: int | None = None

    async def communicate(self, given: bytes | None = None) -> tuple[bytes, bytes]:
        if self.code == HUNG:
            await asyncio.Event().wait()
        self.returncode = self.code
        return b"", b""

    def kill(self) -> None:
        self.killed, self.returncode = True, -9

    async def wait(self) -> int | None:
        return self.returncode


class Hops:
    """A job's Context as _hopped uses it, stood in: each ssh-agent a socket file made at its -a, each ssh-add's exit
    the next of codes."""

    def __init__(self, home: Path, codes: list[int]) -> None:
        self.home, self.codes = str(home), codes
        self.agents: list[list[str]] = []
        self.added: list[list[str]] = []
        self.children: list[Child] = []

    async def start(self, argv: Sequence[str], *, env: Mapping[str, str] | None = None, piped: bool = False) -> Child:
        child = Child(None if argv[0] == reach.SSH_AGENT else self.codes.pop(0))
        (self.agents if argv[0] == reach.SSH_AGENT else self.added).append(list(argv))
        if argv[0] == reach.SSH_AGENT:
            Path(argv[-1]).touch()
        self.children.append(child)
        return child


def _hops() -> tuple[reach.Place, reach.Place, dict[str, str]]:
    """lab's place and far's, each its own hop with its own host key, its place's line: with the keys."""
    keys = {host: store.public(Secret(service._ed25519())) for host in ("lab", "far")}
    lab = reach.placed({**PLACE, "hop_keys": [keys["lab"]]})
    far = dataclasses.replace(lab, host="far", hop_address="127.0.0.2", hop_keys=(keys["far"],))
    return lab, far, keys


@pytest.mark.anyio
async def test_two_hosts_reached_in_one_job_are_each_handed_their_own_hop_agent_and_files(tmp_path: Path) -> None:
    """Review 640's L1: _hopped hands each host its own agent's socket, public half and hop's host keys in the job's
    home, a second machine on a host taking that host's agent again; never every host the same files (F7). The hop's
    keys are its place's lines alone (review 646's H2), in the job's own file under the hop's name and its label, which
    the hop's ssh checks (known_hosts) and the agent holds the key to; a place that carries none is refused."""
    ctx, hop = Hops(tmp_path, [0, 0]), Secret(service._ed25519())
    lab, far, keys = _hops()
    reached = [await reach._hopped(cast("main.Context", ctx), hop, each, "cp") for each in (lab, far, lab)]
    sockets = [socket for _, socket in reached]
    assert sockets[0] == sockets[2] != sockets[1] and [argv[-1] for argv in ctx.agents] == sockets[:2]
    for each in (lab, far):
        held = Path(reach.hop_file(ctx.home, reach.HOP_HOSTS, each.host)).read_text()
        assert held == f"hop-0 {keys[each.host]}\n{each.hop_address} {keys[each.host]}\n", (each.host, held)
    handed = [reach.hop_file(ctx.home, reach.HOP_HOSTS, each.host) for each in (lab, far)]
    assert all(hosts in argv for argv, hosts in zip(ctx.added, handed, strict=True))
    assert [settings["known_hosts"] for settings, _ in reached] == [handed[0], handed[1], handed[0]]
    # test: a sign-in's hop lines naming no agent, which a deploy's name (review 696's L-A)
    assert [settings.get("agent") for settings, _ in reached] == sockets
    for keyless in (dataclasses.replace(lab, host="none", hop_keys=()), dataclasses.replace(lab, hop_keys=("x y",))):
        with pytest.raises(main.Refused, match="^No host key of none's is kept for its hop|^No host key of lab's"):
            await reach._hopped(cast("main.Context", ctx), hop, keyless, "cp")


@pytest.mark.anyio
async def test_a_hop_agent_that_did_not_take_the_hop_s_key_is_ended_and_never_reused(tmp_path: Path) -> None:
    """Review 640's L2: an agent whose ssh-add failed is killed and its socket removed, so the next machine on that
    host starts another and is refused in the same clear words, never handed the agent that holds no key. Review 695:
    so is one whose ask was cancelled while ssh-add ran (the key holder's bound at a deploy), and the next ask starts
    another, which takes the key."""
    ctx, hop = Hops(tmp_path, [1, 1, HUNG, 0]), Secret(service._ed25519())
    lab, _, _ = _hops()
    for _ in range(2):
        with pytest.raises(main.Refused) as refused:
            await reach._hopped(cast("main.Context", ctx), hop, lab, "cp")
        assert str(refused.value) == "The job's ssh-agent for the hop did not take the hop's key."
    assert len(ctx.agents) == 2 and all(child.killed for child in ctx.children[::2])
    socket = reach.hop_file(ctx.home, reach.HOP_AGENT, lab.host)
    assert not os.path.exists(socket)
    asking = asyncio.create_task(reach._hopped(cast("main.Context", ctx), hop, lab, "cp"))
    for _ in range(100):
        if len(ctx.added) == 3:
            break
        await asyncio.sleep(0.01)
    asking.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asking
    assert ctx.children[-2].killed and ctx.children[-1].killed and not os.path.exists(socket)
    assert (await reach._hopped(cast("main.Context", ctx), hop, lab, "cp"))[1] == socket
    assert len(ctx.agents) == 4 and not ctx.children[-2].killed


def _print(public: str) -> str:
    return relay.fingerprint(base64.b64decode(public.split()[1]))


def _signed_by(socket: Path, port: int, alias: str, home: Path, account: str) -> int:
    """ssh to the machine's sshd at port with the agent at socket alone, its key checked under alias in the job's own
    file: its exit."""
    known = home / reach.KNOWN.format(identity=alias)
    argv = [SSH, "-F", "none", "-p", str(port), "-o", f"HostKeyAlias={alias}", "-o", f"UserKnownHostsFile={known}"]
    for option in ("GlobalKnownHostsFile=/dev/null", "StrictHostKeyChecking=yes", "BatchMode=yes", "ConnectTimeout=10"):
        argv += ["-o", option]
    environ = {"SSH_AUTH_SOCK": str(socket), "PATH": SYSTEM, "HOME": str(home)}
    done = subprocess.run([*argv, f"{account}@127.0.0.1", "true"], env=environ, capture_output=True, timeout=60)
    return done.returncode


# ------------------------------------------------------------------ as its unit runs it ----


@pytest.mark.anyio
async def test_a_sign_in_s_job_run_by_the_job_s_own_table_reaches_through_the_production_reach(
    tmp_path: Path, short: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C1's shape (review 512): a sign-in's job, run as its unit runs it with the job's own table (main.WORK), reads
    its machine's key filed under its identity from the key holder and is refused where the fleet's settings do not
    reach a job yet (card L46e), its end said in those words."""
    monkeypatch.setenv(reach.RELAY, str(short / "relay"))
    alias = _alias()
    state, runtime = tmp_path / "jobs", tmp_path / "run"
    (state / JOB).mkdir(parents=True)
    runtime.mkdir()
    arguments = {
        signins.ATTEMPT: "a" * 32, signins.MACHINE: "alpha", signins.IDENTITY: alias, signins.PLACE: PLACE,
    }  # fmt: skip
    (state / JOB / jobs.INPUTS).write_text(json.dumps({"method": names.START_SIGNIN, "arguments": arguments}))
    order: list[str] = []
    redeem = {"job_id": JOB, "kind": names.START_SIGNIN, "target": alias}
    held = Keyholder(order, grant_redeem=redeem, host_key={"key": "ssh-ed25519 AAAA"})
    service_end, connection = _handed()
    job = main.Job(
        connection, UNIT, invocation=INVOCATION, runtime=runtime, account=os.getuid() + 1,
        keys=short / "keys.sock", control=str(short / "cp"), home=str(short / "home"), environ={},
    )  # fmt: skip
    where = _opened(state / JOB)
    try:
        async with _serving(short / "keys.sock", held.connected):
            running = asyncio.create_task(job.run())
            reader, writer, _, handed = await _asked(service_end, where)
            writer.write(main.framed({"grant": GRANT}))
            assert await _said(reader) == {"redeemed": True}
            assert await asyncio.wait_for(running, 30) == 0
            writer.close()
    finally:
        os.close(where)
        main.close_all(handed)
    record = json.loads((state / JOB / base.RECORD).read_text())
    said = [json.loads(line) for line in (state / JOB / jobs.EVENTS).read_text().splitlines() if line]
    assert order == ["grant.redeem", service.HOST_KEY] and record["outcome"] == "failed", (order, record)
    assert UNLAYERED in json.dumps(said[-1]), said[-1]


@pytest.mark.anyio
async def test_the_grant_s_ask_names_card_l20d_for_sudo_s_refusal_alone_and_a_machine_not_reached_as_not_reached(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review 647's L1: the grant's ask is the reach's first command on the machine; where sudo refused it, it says the
    account may not become vm_user (UNGRANTED, naming card L20d); where ssh ended it (no route, a key refused, a time
    taken), that the machine was not reached, in ssh's words, and never names L20d; where it ran, nothing."""
    hosted = reach.Hosted("aw-auto", {}, 22, person="dev")
    answers: list[runner.Result] = [
        runner.Done(0, (), ""),
        runner.Done(1, (), "sudo: a password is required"),
        runner.Unreachable("ssh: connect to host 192.0.2.5 port 22: No route to host"),
        runner.TimedOut((), "the command took longer than 30 s"),
    ]

    async def answered(*args: object) -> runner.Result:
        return answers.pop(0)

    monkeypatch.setattr(runner, "run", answered)
    target = cast("runner.Target", None)
    await reach._granted(cast("base.Job", None), target, {}, hosted, "alpha")
    said = []
    for _ in range(3):
        with pytest.raises(main.Refused) as refused:
            await reach._granted(cast("base.Job", None), target, {}, hosted, "alpha")
        said.append(str(refused.value))
    sudo, route, slow = said
    assert sudo.startswith("aw-auto on alpha may not become dev through sudo -n") and "card L20d" in sudo, sudo
    assert "a password is required" in sudo
    unrouted = "ssh: connect to host 192.0.2.5 port 22: No route to host"
    assert route == f"alpha was not reached as aw-auto, so no step of dev's runs there ({unrouted}).", route
    assert slow.startswith("alpha was not reached as aw-auto") and "L20d" not in route + slow, slow
