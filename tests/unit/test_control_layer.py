"""The fleet's layer (docs/architecture/engine/11-control.md §16.11, card L46e): the settings the controller keeps,
read over the fleet's settings.yml as its layer through the list's rule, each host's settings.yml beside them, handed to
every job, which works its settings out from it; the service's own settings read through it; a kept row a kind's last
job read otherwise said stale; and the mint's push from a machine's own settings over the layer."""

from __future__ import annotations

import contextlib
import functools
import json
import os
import socket
import sqlite3
import tempfile
from collections.abc import AsyncIterator, Iterator, Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from claude_vm.control import layer, names
from claude_vm.control.job import apikey, github, github_app, github_manifest, status_read
from claude_vm.control.job import main as job_main
from claude_vm.control.service import api, audit, jobs, main, opened, settings, store
from claude_vm.engine import configure, fleet
from claude_vm.engine import record as engine_record
from claude_vm.fleet import machines, overrides, paths, record, taken
from claude_vm.secret import Secret

ENV = {"HOME": "/nonexistent"}
TOKEN = "ghp_" + "a1" * 18
TAKEN = "agent-warehouse-0b6c1d2e-3f40-4a5b-8c6d-7e8f90a1b2c3"
PROXY = "http://proxy.example:3128"
JOB = "0123456789abcdef"
UUID = "5b0c1d2e-3f40-4a5b-8c6d-7e8f90a1b2c3"
KEPT = {
    "vm_cores": 4,
    "claude_code_version": "2.0.1",
    "agents_vm_cap": "many",
    "git_user_name": TOKEN,
    "ssh_executable": "/tmp/ssh",
    "proxmox_node": "pve9",
    "no_such_setting": 1,
    "github_projects": ["a"],
}


def _home(root: Path) -> paths.Home:
    where = opened.home(root)
    hosts = paths.fleet_dir(where) / paths.HOSTS
    for host in ("lab", "Upper", "bad"):
        (hosts / host).mkdir(parents=True)
    record.write(where, record.first(record.new_id()))
    fleet_file = (
        "vm_cores: 2\nagents_vm_cap: 3\nclaude_code_version: 1.0.0\ngithub_app: true\ngithub_username: o\n"
        f"git_user_name: {TOKEN}\nclaude_code_settings:\n  env:\n    A: b\n"
        f"machines:\n  lab/alpha:\n    tailscale_hostname: alpha-box\n    claude_code_remote_control_name: {TOKEN}\n"
    )
    (paths.fleet_dir(where) / "settings.yml").write_text(fleet_file)
    (hosts / "lab" / "settings.yml").write_text(f"proxmox_template_route: api\nproxmox_template_custom: {TOKEN}\n")
    (root / "ca.crt").write_text("")
    own = f"network_proxy: {PROXY}\ntls_ca_file: {root / 'ca.crt'}\nssh_executable: /usr/bin/ssh\n"
    paths.client_file(where).write_text(own)
    (hosts / "lab" / "host.yml").write_text("address: 192.0.2.20\ntoken_user: aw@pve\ntoken_id: aw\n")
    (hosts / "bad" / "settings.yml").write_text("proxmox_template_route: [\n")
    return where


def _keep(rows: Mapping[str, object], connection: sqlite3.Connection) -> None:
    for name, value in rows.items():
        query = "INSERT OR REPLACE INTO settings (name, value, changed_at) VALUES (?, ?, 0)"
        connection.execute(query, (name, json.dumps(value)))


@pytest.mark.anyio
async def test_a_kept_row_outranks_the_fleet_s_file_and_one_the_list_s_rule_or_its_row_refuses_is_never_read(
    tmp_path: Path,
) -> None:
    """A row the controller keeps is read over the fleet's settings.yml; a host's own row stays its settings.yml's; a
    row settings.set would refuse now (a program on the job's machine, each host's, no setting), a value its row does
    not take and one with a secret's shape are never read; a host whose settings.yml cannot be read refuses its own
    runs alone; the layer a job is handed resolves as the service's does, and one past MOST is refused. The service's
    own settings (the agents' cap) are read through it. No row that may hold a secret (claude_code_settings) and no
    token's shape, in the fleet's file, its machines or a host's file, is in the layer; nor is a reach key or a row of
    this computer's, whose network_proxy and tls_ca_file the controller's own rows give apart (review 630). Beside them
    each job is handed the fleet's record and each host's host.yml and anchor, a host opened from (card L46k), no secret
    among them, a host whose files cannot be read None."""
    root = tmp_path / "fleet"
    where = _home(root)
    async with await store.Store.open(tmp_path / "s.sqlite") as kept:
        await kept.write(functools.partial(_keep, KEPT))
        held = await kept.read(settings.kept)
        made = await opened.at(kept, status_read.Documents(tmp_path / "jobs"), root, environ=ENV)
        inputs = await main.handed(made, kept)
        cap = await made.agents_cap()
        await kept.write(functools.partial(_keep, {"agents_vm_cap": 5}))
        capped = await made.agents_cap()
        controller = await made.own()
        route = await made._setting("proxmox_template_route", "lab")
    assert set(held) == {"vm_cores", "claude_code_version", "agents_vm_cap", "git_user_name", "github_projects"}
    given = layer.of(where, held, ENV)
    assert given[layer.FLEET]["vm_cores"] == 4 and "git_user_name" not in given[layer.FLEET]
    text = layer.text(given)
    for gone in (TOKEN, "claude_code_settings", "network_proxy", "tls_ca_file", "ssh_executable", "192.0.2", "token_"):
        assert gone not in text, gone
    assert given[layer.MACHINES] == {"lab/alpha": {"tailscale_hostname": "alpha-box"}}
    lab = {"proxmox_template_route": "api"}
    assert given[layer.HOSTS]["lab"] == lab
    assert set(given) == {layer.FLEET, layer.MACHINES, layer.HOSTS}
    own = layer.own(where, ENV)
    assert own == {"network_proxy": PROXY, "tls_ca_file": str(root / "ca.crt")} == controller and route == "api"
    files = layer.files(where, ENV)
    assert inputs == {layer.INPUT: given, layer.OWN: own, layer.FILES: files}
    assert record.handed(files[layer.RECORD]) == record.read(where) and TOKEN not in layer.text(files)
    fields = {"address": "192.0.2.20", "token_user": "aw@pve", "token_id": "aw"}
    lab_files = {layer.FIELDS: fields, layer.ANCHOR: None, layer.HOP_KEYS: []}
    assert files[layer.HOSTS]["lab"] == lab_files and files[layer.HOSTS]["bad"] is None
    assert (files[layer.LISTED], files[layer.UNLISTED], files[layer.ALIASES], files[layer.TAKEN]) == ("", "", "", [])
    nothing = {layer.RECORD: None, layer.HOSTS: {}, layer.LISTED: "", layer.UNLISTED: "", layer.ALIASES: ""}
    unhomed = {**nothing, layer.TAKEN: [], layer.SELF: "", layer.VMS: {}}
    assert layer.files(None, ENV) == unhomed and files[layer.SELF] == ""
    # Cards L46q and L58: machines.yml's text (its reader's sentence where it cannot be read), the managed SSH config's
    # text, which the job reads in place of the files (paths.Handed), and the VMs taken.
    listed = "pi:\n  address: 192.0.2.40\n  user: me\n"
    (paths.fleet_dir(where) / machines.FILE).write_text(listed)
    aliases = tmp_path / "person" / ".ssh" / "agent-warehouse.conf"
    aliases.parent.mkdir(parents=True)
    aliases.write_text("Host delta\n  HostName 192.0.2.50\n")
    taken.keep(where, TAKEN)
    files = layer.files(where, {**ENV, "HOME": str(tmp_path / "person")})
    assert (files[layer.LISTED], files[layer.UNLISTED], files[layer.TAKEN]) == (listed, "", [TAKEN])
    assert files[layer.ALIASES] == aliases.read_text()
    (paths.fleet_dir(where) / machines.FILE).write_bytes(b"pi: \xff\n")
    files = layer.files(where, ENV)
    assert files[layer.LISTED] == "" and machines.FILE in files[layer.UNLISTED]
    # Review 676's L3 and L4: a malformed machines.yml is refused here, naming the controller's file; a machines.yml or
    # an alias file past EACH_MOST is handed unread, which a deploy alone refuses, never the whole layer.
    (paths.fleet_dir(where) / machines.FILE).write_text("pi: [\n")
    files = layer.files(where, ENV)
    assert files[layer.LISTED] == "" and str(paths.fleet_dir(where) / machines.FILE) in files[layer.UNLISTED]
    (paths.fleet_dir(where) / machines.FILE).write_text(listed + "#" * layer.EACH_MOST + "\n")
    files = layer.files(where, ENV)
    assert files[layer.LISTED] == "" and "more than a job is handed" in files[layer.UNLISTED]
    (paths.fleet_dir(where) / machines.FILE).write_text(listed)
    aliases.write_text("#" * (layer.EACH_MOST + 1))
    files = layer.files(where, {**ENV, "HOME": str(tmp_path / "person")})
    assert (files[layer.LISTED], files[layer.ALIASES]) == (listed, "") and str(aliases) in files[layer.UNLISTED]
    # Review 670's L4: a taken file that is not UTF-8 is a layer that cannot be read (the service hands no layer).
    taken.path(where).write_bytes(b"\xff\n")
    with pytest.raises(layer.Unread, match="the VMs taken cannot be read"):
        layer.files(where, ENV)
    assert layer.own(None, ENV) == {} and layer.of(where, held, ENV, ("lab",))[layer.HOSTS] == {"lab": lab}
    reached = layer.resolved(json.loads(text), "lab", environ=ENV, controller={**own, "ssh_executable": "/x"})
    assert (reached["network_proxy"].value, reached["network_proxy"].layer) == (PROXY, overrides.CLIENT)
    assert reached["ssh_executable"].layer == overrides.DEFAULT
    assert sorted(given[layer.HOSTS]) == ["bad", "lab"] and given[layer.HOSTS]["bad"] is None
    handed = json.loads(layer.text(given))
    for each in (given, handed):
        values = layer.resolved(each, "lab", environ=ENV)
        assert (values["vm_cores"].value, values["vm_cores"].layer) == (4, overrides.FLEET)
        assert values["claude_code_version"].value == "2.0.1" and values["agents_vm_cap"].value == 3
        assert (values["proxmox_template_route"].value, values["proxmox_template_route"].layer) == ("api", "host")
        assert values["git_user_name"].value != TOKEN and values["ssh_executable"].layer == overrides.DEFAULT
    with pytest.raises(layer.Unread, match="host bad"):
        layer.resolved(handed, "bad", environ=ENV)
    assert layer.resolved(handed, None, environ=ENV)["vm_cores"].value == 4
    assert layer.of(None, held, ENV) == {
        layer.FLEET: {"claude_code_version": "2.0.1", "github_projects": ["a"], "vm_cores": 4},
        layer.MACHINES: {},
        layer.HOSTS: {},
    }
    with pytest.raises(layer.Unread, match="bytes"):
        layer.of(None, {"vm_extra_packages": ["p" * 1000] * (layer.MOST // 1000)}, ENV)
    assert (cap, capped) == (3, 5)


class Unit:
    """The job's unit stood in: started, alive until the test ends."""

    def __init__(self) -> None:
        self.living: set[str] = set()

    async def start(
        self, job: str, folder: Path, method: str, arguments: Mapping[str, object], hosts: tuple[str, ...] = ()
    ) -> None:
        self.living.add(job)

    def busy(self) -> bool:
        return False

    async def alive(self, job: str) -> bool:
        return job in self.living


LAPTOP = api.Caller(frozenset({"deploy", "destroy"}), 1000, names.Role.BRIDGE, "laptop1")


def _device(connection: sqlite3.Connection) -> None:
    connection.execute(
        "INSERT INTO devices (name, kind, public_key, fingerprint, added_at) VALUES ('laptop1', 'computer',"
        " 'ssh-ed25519 laptop1', 'SHA256:laptop1', 0)"
    )


@contextlib.asynccontextmanager
async def _jobs(tmp_path: Path, kept: store.Store, where: paths.Home | None) -> AsyncIterator[api.Api]:
    async def layered() -> Mapping[str, object] | None:
        try:
            return {layer.INPUT: layer.of(where, await kept.read(settings.kept), ENV), layer.OWN: layer.own(where, ENV)}
        except layer.Unread:
            return None

    (tmp_path / "jobs").mkdir()
    trail = await audit.Trail.open(kept, str(tmp_path / "journal"), lambda: 100, lambda fault: None)
    made = jobs.Jobs(kept, Unit(), trail.job, tmp_path / "jobs", 0.01, lambda: 100, handed=layered)
    plan = jobs.Plan(lambda arguments: {}, lambda arguments: ["run"])
    operations = (made.operation("deploy", "deploy", plan), made.operation("destroy", "destroy", plan))
    try:
        yield api.Api("3.1.0", operations)
    finally:
        await made.aclose()
        await trail.aclose()


def _layered(where: paths.Home) -> settings.Layered:
    async def held(kept: Mapping[str, object]) -> Mapping[str, object]:
        return layer.of(where, kept, ENV)

    return held


async def _started(served: api.Api, method: str, request: str) -> str:
    reply = await served.dispatch(api.Request(method, {"request_id": request}), LAPTOP)
    assert "result" in reply, reply
    return str(cast("dict[str, object]", reply["result"])["id"])


@pytest.mark.anyio
async def test_every_job_is_handed_the_layer_and_a_kept_row_a_kind_last_read_otherwise_is_said_stale(
    tmp_path: Path,
) -> None:
    """Each job's compact inputs hold the fleet's layer and the controller's own rows, which its context reads its
    settings from (no layer handed refused), no secret in them; each kind's last is kept, never a secret; settings says
    each row it takes with the kinds whose last job was handed another value of it or none (a row kept after both ran),
    none once each kind has run again since its change, and a reset as a change (review 630's M3). The key check's and
    the App's making's settings are the layer's."""
    where = _home(tmp_path / "fleet")
    async with await store.Store.open(tmp_path / "s.sqlite") as kept:
        await kept.write(_device)
        await kept.write(functools.partial(_keep, {"vm_cores": 4, "git_user_name": TOKEN}))
        async with _jobs(tmp_path, kept, where) as served:
            first = await _started(served, "deploy", "1" * 32)
            await kept.write(functools.partial(_keep, {"vm_cores": 6}))
            await _started(served, "destroy", "2" * 32)
            shown = await settings._shown(kept, _layered(where), {}, LAPTOP)
            await kept.write(functools.partial(_keep, {"claude_code_version": "2.0.1", "git_user_name": "dev"}))
            later = await settings._shown(kept, _layered(where), {}, LAPTOP)
            await _started(served, "deploy", "3" * 32)
            await _started(served, "destroy", "4" * 32)
            settled = await settings._shown(kept, _layered(where), {}, LAPTOP)
            gone = "DELETE FROM settings WHERE name IN ('vm_cores', 'git_user_name')"
            await kept.write(lambda connection: connection.execute(gone))
            reset = await settings._shown(kept, _layered(where), {}, LAPTOP)
        rows = await kept.read(lambda connection: connection.execute("SELECT fleet FROM settings_handed").fetchall())
        states = await kept.read(lambda connection: connection.execute("SELECT state FROM jobs").fetchall())
    written = (tmp_path / "jobs" / first / jobs.INPUTS).read_text()
    inputs = json.loads(written)
    assert inputs[layer.INPUT][layer.FLEET]["vm_cores"] == 4 and inputs["arguments"] == {}
    assert inputs[layer.OWN]["network_proxy"] == PROXY and "\n" not in written.strip()
    assert TOKEN not in written and "claude_code_settings" not in written
    assert cast("dict[str, Any]", shown)["stale"] == {"vm_cores": ["deploy"]}
    both = ["deploy", "destroy"]
    stale = {"claude_code_version": both, "git_user_name": both, "vm_cores": ["deploy"]}
    assert cast("dict[str, Any]", later)["stale"] == stale
    assert cast("dict[str, Any]", settled)["stale"] == {}
    assert cast("dict[str, Any]", reset)["stale"] == {"git_user_name": both, "vm_cores": both}
    assert states == [("running",)] * 4
    assert len(rows) == 2 and not any(TOKEN in fleet for (fleet,) in rows)
    ctx = job_main.Context(cast("Any", SimpleNamespace(layer=inputs[layer.INPUT], controller=inputs[layer.OWN])))
    assert ctx.settings("lab")["vm_cores"] == 4 and ctx.values("lab")["proxmox_template_route"].value == "api"
    assert ctx.settings()["network_proxy"] == PROXY and ctx.values()["tls_ca_file"].layer == overrides.CLIENT
    assert await github_manifest.fleet(ctx) == ctx.settings() == await apikey.fleet(ctx)
    assert apikey.Check().settings is apikey.fleet and await github.opted_in(ctx) is True
    with pytest.raises(job_main.Refused, match="no fleet's settings"):
        job_main.Context(cast("Any", SimpleNamespace(layer=None, controller={}))).settings()
    with pytest.raises(job_main.Refused, match="host bad"):
        ctx.settings("bad")


def test_the_controller_s_own_route_for_a_host_and_its_hop_s_host_keys_are_handed_and_read_as_a_run_s(
    tmp_path: Path,
) -> None:
    """Card L59b: client.yml's vm_ssh_route for a host (its hosts map), the controller's own, is handed beside ROWS
    (own's HOSTS) and is that host's run's (layers); a host without one, and a run of no host, take auto. Each host's
    hop's host keys (fleet/hopkeys.py) are handed with its host.yml (HOP_KEYS), another host's never."""
    from claude_vm.control.keys import service
    from claude_vm.control.keys import store as kept
    from claude_vm.fleet import hopkeys

    where = _home(tmp_path / "fleet")
    client = paths.client_file(where)
    hosted = "hosts:\n  lab:\n    vm_ssh_route: host\n"
    client.write_text(client.read_text() + hosted)
    line = kept.public(Secret(service._ed25519()))
    hopkeys.path(where).write_text(f"lab {line}\nlabs {line}\n")
    own = layer.own(where, ENV)
    assert own[layer.HOSTS] == {"lab": {"vm_ssh_route": "host"}}, own
    given = json.loads(layer.text(layer.of(where, {}, ENV)))
    routes = [layer.resolved(given, host, environ=ENV, controller=own)["vm_ssh_route"].value for host in ("lab", None)]
    assert routes == ["host", "auto"]
    assert layer.files(where, ENV)[layer.HOSTS]["lab"][layer.HOP_KEYS] == [line]


@pytest.fixture
def short() -> Iterator[Path]:
    """The test's own sockets' folder: a hop's socket past route.SOCKET_MOST is refused, and tmp_path's length is the
    lane's (its account, xdist's worker)."""
    with tempfile.TemporaryDirectory(prefix="l80-", dir="/tmp") as folder:
        yield Path(folder)


def test_one_vm_has_one_road_from_a_controller_its_sign_in_s_ssh_line_and_its_deploy_s_the_same(
    tmp_path: Path, short: Path
) -> None:
    """Review 695's L5: the controller's own vm_ssh_options, client.yml's for every machine and for one, are handed to
    a deploy job (own's ROWS and MACHINES) and read from that layer alone (routes.own_options); the line a deploy job
    builds for a VM and the one a sign-in builds from its place (service/opened.py's place, reach.Machines) are the
    same, the person's IdentityAgent put aside in both (layer.unsigned): the sign-in names the job's relay, the deploy
    signs through it (SSH_AUTH_SOCK). Through the host, the VM's hop the same, naming the hop's agent (review 696's
    L-A)."""
    import asyncio
    import dataclasses

    from claude_vm import route
    from claude_vm.control.job import reach
    from claude_vm.engine import routes
    from claude_vm.ssh import runner

    where, identity, address, relay = _home(tmp_path / "fleet"), f"agent-warehouse-{UUID}", "192.0.2.21", "/relay"
    client = paths.client_file(where)
    every = "vm_ssh_options:\n  ServerAliveInterval: '15'\n  identityagent: /elsewhere\n"
    one = "machines:\n  lab/alpha:\n    vm_ssh_options:\n      Compression: 'yes'\n"
    client.write_text(client.read_text() + every + one)
    service = opened.Opened(where, cast("Any", None), cast("Any", None), ENV)
    service.held = {"lab": (opened.Found("lab", "alpha", identity, 101, "running", address),)}
    place = reach.placed(service.place(identity))
    own = json.loads(layer.text(layer.own(where, ENV)))
    given = json.loads(layer.text(layer.of(where, {}, ENV)))
    assert own[layer.MACHINES] == {"lab/alpha": {"vm_ssh_options": {"Compression": "yes"}}}, own
    assert own["vm_ssh_options"] == {"ServerAliveInterval": "15"}, own
    handed = paths.Handed("", "", "", lambda host: layer.layers(given, host, ENV, controller=own))
    home = dataclasses.replace(paths.held(tmp_path / "job"), handed=handed)
    values = layer.resolved(given, "lab", environ=ENV, controller=own)
    vm = fleet.Target(
        kind=fleet.KIND, name="alpha", identity=identity, host="lab", node="pve", vmid=101, user="dev", address=address
    )
    deploying = routes.own_options(home, "lab", values, ENV, vm)
    signing = {**layer.unsigned(place.options), reach.AGENT_OPTION: relay}

    async def line(options: Mapping[str, str]) -> list[str]:
        target = await routes.controller_target(
            cast("Any", None), identity, address, "dev", str(short), known_hosts=str(tmp_path / "known"), ssh="ssh",
            settled={"route": "direct", "hop": {}, "policy": "yes"}, given=options, environ=ENV,
        )  # fmt: skip
        return runner.options(target)

    signed, deployed = asyncio.run(line(signing)), asyncio.run(line(deploying))
    assert " ".join(signed).replace(f" -o {reach.AGENT_OPTION}={relay}", "") == " ".join(deployed), (signed, deployed)
    assert "Compression=yes" in deployed, deployed
    assert not any(each.lower().startswith("identityagent=") for each in deployed), deployed
    # Through the host, each road as its own code settles it around the hop reach.hopped makes, its agent named.
    hop_agent = str(tmp_path / "hop-agent")
    hop = dict(route.hop_settings("ssh", "root", "192.0.2.5", 22, "", str(short), "lab", agent=hop_agent))
    at_sign_in = route.vm_hop({"route": "host", "hop": hop, "policy": "yes"}, address)
    at_deploy = route.vm_hop({**routes._direct("host"), "route": "host", "hop": hop}, address)
    assert at_sign_in == at_deploy and f"IdentityAgent={hop_agent}" in at_deploy["option"], (at_sign_in, at_deploy)


def test_a_job_takes_the_layer_from_its_inputs(tmp_path: Path) -> None:
    """The layer and the controller's own rows the service writes into a job's inputs are the ones its context reads;
    inputs with none give none."""
    own = {"network_proxy": PROXY}
    for given in ({layer.FLEET: {}, layer.MACHINES: {}, layer.HOSTS: {}}, None):
        folder = tmp_path / str(given is None) / JOB
        folder.mkdir(parents=True)
        handed = {} if given is None else {layer.INPUT: given, layer.OWN: own}
        inputs = {"method": "deploy", "arguments": {}, **handed}
        (folder / jobs.INPUTS).write_text(json.dumps(inputs))
        here, there = socket.socketpair()
        handle = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        with here, there:
            made = job_main.Job(here, "unit", invocation="0f" * 16, runtime=tmp_path, account=os.getuid() + 1)
            made._named({"id": JOB}, [handle])
            os.close(handle)
        assert made.layer == given and made.controller == ({} if given is None else own)


class Hub:
    """The App's API stood in: one installation, every repository, contents: write granted; each mint's push kept."""

    def __init__(self) -> None:
        self.asked: list[bool] = []

    def __enter__(self) -> Hub:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def installation(self, owner: str, jwt: Secret) -> int:
        return 7

    def minted(self, jwt: Secret, installation: int, repositories: tuple[str, ...], push: bool) -> object:
        self.asked.append(push)
        return SimpleNamespace(token=Secret("ghs_" + "b" * 36), push=push)


def test_a_machine_given_push_is_minted_contents_write_from_its_own_settings_over_the_layer(tmp_path: Path) -> None:
    """A stand-in reach builds a machine's settings with configure.settings_of over the layer's values for its host:
    its repositories the kept row's, its owner the fleet file's, and push its record's, so a machine given push is
    minted contents: write and one not given it contents: read."""
    where = _home(tmp_path / "fleet")
    given = json.loads(layer.text(layer.of(where, {"github_projects": ["a"]}, ENV)))
    ctx = job_main.Context(cast("Any", SimpleNamespace(layer=given, controller={})))
    lab = {"name": "lab", "values": ctx.values("lab"), "own": ctx.layers("lab").fleet.machines}
    host = SimpleNamespace(**lab, secrets={}, host_flag="", fleet=SimpleNamespace(controller="c"))
    for pushed in (True, False):
        held = engine_record.Record(kind="vm", uuid=UUID, stage="finished", push=pushed)
        vm = fleet.Target("vm", "alpha", "id", "lab", "pve", 4013, "dev", "192.0.2.51", record=held)
        found = configure.settings_of(cast("Any", host), vm)
        owner, repositories = github_app.listed("id", found)
        hub = Hub()
        mint = github_app.Mint(client=lambda _, stood_in=hub: stood_in)  # type: ignore[arg-type,misc,return-value]
        reached = SimpleNamespace(machine="id", settings=found)
        mint._minted(cast("Any", reached), Secret("jwt"), owner, repositories, github_app.pushes(found))
        assert (owner, repositories, hub.asked) == ("o", ("a",), [pushed])
        assert found["github_app"] is True


def test_the_service_hands_no_layer_with_no_fleet_but_the_kept_rows() -> None:
    """With no fleet opened the layer is the kept rows alone."""
    import asyncio

    found = asyncio.run(main.Unopened().layer({"vm_cores": 4}))
    assert found == {layer.FLEET: {"vm_cores": 4}, layer.MACHINES: {}, layer.HOSTS: {}}


@pytest.mark.anyio
async def test_a_character_past_the_bmp_and_a_float_with_an_exponent_are_the_job_s_as_a_computer_s_and_never_stale(
    tmp_path: Path,
) -> None:
    """A kept row and a row of the fleet's file holding a character outside the Basic Multilingual Plane, and a float
    written with an exponent, reach a job as overrides.resolve reads them at a computer, encode as UTF-8, and are not
    said stale once a kind was handed them; the client's Controlled reads a kept one whole too (review 630's H1)."""
    from claude_vm.control.client import settings as client_settings
    from claude_vm.fleet import registry

    where = _home(tmp_path / "fleet")
    fleet_file = paths.fleet_dir(where) / "settings.yml"
    lines = "claude_code_global_instructions: Ship it 🚀\ndev_tools_uv_arch_map:\n  big: 1.0e+20\n  small: 1.0e-05\n"
    fleet_file.write_text(fleet_file.read_text().replace("machines:", lines + "machines:"), encoding="utf-8")
    at_a_computer = overrides.resolve(where, "lab", {}, environ=ENV)
    async with await store.Store.open(tmp_path / "s.sqlite") as kept:
        await kept.write(_device)
        await kept.write(functools.partial(_keep, {"git_user_name": "Dev 😀"}))
        async with _jobs(tmp_path, kept, where) as served:
            first = await _started(served, "deploy", "1" * 32)
            shown = await settings._shown(kept, _layered(where), {}, LAPTOP)
    inputs = json.loads((tmp_path / "jobs" / first / jobs.INPUTS).read_text())
    ctx = job_main.Context(cast("Any", SimpleNamespace(layer=inputs[layer.INPUT], controller={})))
    found = ctx.settings("lab")
    instructions = at_a_computer["claude_code_global_instructions"].value
    assert found["git_user_name"] == "Dev 😀" and found["claude_code_global_instructions"] == instructions
    assert "Ship it 🚀" == instructions and "Dev 😀🚀".encode() == (found["git_user_name"] + "🚀").encode()
    fleet = layer.layers(inputs[layer.INPUT], "lab", ENV).fleet.settings
    assert fleet["dev_tools_uv_arch_map"] == {"big": 1e20, "small": 1e-05}
    assert cast("dict[str, Any]", shown)["stale"] == {}
    held = client_settings.Controlled(where, ENV, {"git_user_name": "Dev 😀"}, "c")
    assert held.row(registry.row("git_user_name"))["value"] == "Dev 😀"
