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
from collections.abc import Mapping, Sequence
from pathlib import Path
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

PLACE = {
    "host": "lab", "name": "alpha", "address": "127.0.0.1", "vmid": 100,
    "hop_address": "127.0.0.1", "hop_account": "aw-hop", "hop_port": 22,
    "vm_ssh_route": "host", "vm_ssh_options": {"identityagent": "/nowhere", "ServerAliveInterval": "15"},
    "network_proxy": "none", "tls_ca_file": "", "hop_known_hosts": "/nowhere/known_hosts",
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
    """A job given no place, one with no hop, no file of the hops' host keys or a route that is none, asked for a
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
    unfiled = Ctx({signins.PLACE: {key: value for key, value in PLACE.items() if key != reach.HOP_KNOWN}}, tmp_path)
    with pytest.raises(main.Refused, match="^The job was given no place for its machine: the service found none.$"):
        await machines.machine(cast("main.Context", unfiled), alias, "alpha")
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
async def test_the_production_reach_takes_its_host_s_settings_from_the_layer_and_the_hops_file_from_its_place() -> None:
    """reach.layered (card L46d): the machine's account, its settings and the ssh program from the fleet's layer for its
    host and name, port 22, and the hops' known-hosts file its place names; a job handed no layer is refused."""
    given = {
        layer.FLEET: {"vm_user": "fleet-dev", "vm_default_name": "beta"},
        layer.MACHINES: {},
        layer.HOSTS: {"lab": {"proxmox_node": "pve-lab"}, "far": {"proxmox_node": "pve-far"}},
    }
    place = reach.placed(PLACE)
    found = await reach.layered(cast("main.Context", Layered(given)), place)
    assert (found.known_hosts, found.user, found.vm_port, found.ssh) == ("/nowhere/known_hosts", "fleet-dev", 22, "ssh")
    assert (found.settings["proxmox_node"], found.settings["vm_default_name"]) == ("pve-lab", "beta")
    with pytest.raises(main.Refused) as unlayered:
        await reach.layered(cast("main.Context", Layered(None)), place)
    assert str(unlayered.value) == UNLAYERED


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
            hosts = tmp_path / "hosts"
            hosts.write_text(_filed(f"[127.0.0.1]:{hop_port}", host_key))
            hosted = reach.Hosted(str(hosts), account, {}, vm_port, str(SSH))
            placed = {**PLACE, "hop_account": account, "hop_port": hop_port}
            ctx = Ctx({signins.PLACE: placed}, home, holder, grant.peer)
            async with _relaying(Relay(holder, agent), short) as relayed:
                monkeypatch.setenv(reach.RELAY, str(relayed))
                on = await reach.Machines(_settings([], hosted)).machine(cast("main.Context", ctx), alias, "alpha")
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
                finally:
                    await direct.ended()
        host_log, vm_log = (at / "sshd.log").read_text(), (vm / "sshd.log").read_text()
        later = short / "later"
        later.mkdir(mode=0o700)
        with _sshd(at, account, hop_public) as hop_port, _sshd(again, account, both) as again_port:
            hosts.write_text(_filed(f"[127.0.0.1]:{hop_port}", host_key))
            moved = reach.Hosted(str(hosts), account, {}, again_port, str(SSH))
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
    assert getattr(straight_on, "lines", None) == ("direct",) and direct.asked == [service.HOST_KEY], straight_on
    assert (on.settings["network_proxy"], on.settings["tls_ca_file"]) == ("none", "")
    assert hop_alone == 255 and signed == 1 and after == signed + again_signed + 1
    hop_print, fleet_print = (_print(public) for public in (hop_public, fleet_public))
    assert f"Accepted publickey for {account}" in host_log and hop_print in host_log and fleet_print not in host_log
    assert fleet_print in vm_log and hop_print not in vm_log, vm_log
    assert getattr(refused, "status", None) != 0 and "verification failed" in getattr(refused, "said", ""), refused
    lines = [line for line in _log(holder) if line["verb"] == "agent.sign"]
    named = _print(vm_key)
    assert [line.get("host") for line in lines] == [named] * (2 + again_signed), lines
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
    """A child of the job's, stood in: an ssh-agent that runs until killed, or an ssh-add that exits code."""

    def __init__(self, code: int | None) -> None:
        self.code, self.killed = code, False
        self.returncode: int | None = None

    async def communicate(self, given: bytes | None = None) -> tuple[bytes, bytes]:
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


def _hops(tmp_path: Path) -> tuple[reach.Place, reach.Place, reach.Hosted, dict[str, str]]:
    """lab's place and far's, each its own hop with its own host key, filed in one known-hosts file: with the keys."""
    lab = reach.placed(PLACE)
    far = dataclasses.replace(lab, host="far", hop_address="127.0.0.2")
    keys = {where.host: store.public(Secret(service._ed25519())) for where in (lab, far)}
    known = tmp_path / "known_hosts"
    known.write_text("".join(f"{where.hop_address} {keys[where.host]}\n" for where in (lab, far)))
    return lab, far, reach.Hosted(str(known), "aw", {}, 22, "ssh"), keys


@pytest.mark.anyio
async def test_two_hosts_reached_in_one_job_are_each_handed_their_own_hop_agent_and_files(tmp_path: Path) -> None:
    """Review 640's L1: _hopped hands each host its own agent's socket, public half and hop's host keys in the job's
    home, a second machine on a host taking that host's agent again; never every host the same files (F7)."""
    ctx, hop = Hops(tmp_path, [0, 0]), Secret(service._ed25519())
    lab, far, hosted, keys = _hops(tmp_path)
    reached = [await reach._hopped(cast("main.Context", ctx), hop, hosted, each, "cp") for each in (lab, far, lab)]
    sockets = [socket for _, socket in reached]
    assert sockets[0] == sockets[2] != sockets[1] and [argv[-1] for argv in ctx.agents] == sockets[:2]
    for each in (lab, far):
        held = Path(reach.hop_file(ctx.home, reach.HOP_HOSTS, each.host)).read_text()
        assert keys[each.host].split()[1] in held and len(held.splitlines()) == 1, (each.host, held)
    handed = [reach.hop_file(ctx.home, reach.HOP_HOSTS, each.host) for each in (lab, far)]
    assert all(hosts in argv for argv, hosts in zip(ctx.added, handed, strict=True))


@pytest.mark.anyio
async def test_a_hop_agent_that_did_not_take_the_hop_s_key_is_ended_and_never_reused(tmp_path: Path) -> None:
    """Review 640's L2: an agent whose ssh-add failed is killed and its socket removed, so the next machine on that
    host starts another and is refused in the same clear words, never handed the agent that holds no key."""
    ctx, hop = Hops(tmp_path, [1, 1]), Secret(service._ed25519())
    lab, _, hosted, _ = _hops(tmp_path)
    for _ in range(2):
        with pytest.raises(main.Refused) as refused:
            await reach._hopped(cast("main.Context", ctx), hop, hosted, lab, "cp")
        assert str(refused.value) == "The job's ssh-agent for the hop did not take the hop's key."
    assert len(ctx.agents) == 2 and all(child.killed for child in ctx.children[::2])
    assert not os.path.exists(reach.hop_file(ctx.home, reach.HOP_AGENT, lab.host))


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
